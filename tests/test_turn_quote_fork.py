"""Unit tests for multi-turn quote references, quoted_turns prompt anchoring, and fork_task branching."""
from __future__ import annotations

import json
import tempfile
import unittest
from http.server import ThreadingHTTPServer
import threading
from urllib.request import Request, urlopen

from workbench.agents import _build_prompt
from workbench.server import handler
from workbench.store import (
    Problem,
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    digest,
    finish,
    fork_task,
    now,
    task_turns,
)


def _complete_round(db, agent="codex", output="round output"):
    j0 = claim(db, {agent})
    assert j0 is not None
    finish(db, j0, {"output": output})
    j1 = claim(db, {agent})
    if j1:
        finish(db, j1, {"pass": True, "output": "ok"})
    return j0


class TurnQuoteAndForkTests(unittest.TestCase):
    def test_continue_task_persists_quotes_and_injects_quoted_turns_into_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(tmp)
            with st.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "问题A：token怎么算",
                    "body": "问题A：这个token是怎么计算的，准吗？",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])
                _complete_round(db, output="结论A：当前按字符数硬除以 2.2 估算，不准。")

                # Insert off-topic round B
                continue_task(db, tid, {
                    "prompt": "问题B：顺便帮我看下今天天气",
                    "agent": "codex",
                })
                _complete_round(db, output="结论B：今天晴天 22 度。")

                # Round 3 explicitly quotes Round 1 (A)
                res = continue_task(db, tid, {
                    "prompt": "回到前面说的，按方案1改准吧",
                    "agent": "codex",
                    "quotes": [{
                        "round": 1,
                        "role": "assistant",
                        "title": "第 1 轮 · 问题A",
                        "excerpt": "当前按字符数硬除以 2.2 估算，不准。",
                        "anchor": "ses-r-1",
                    }],
                })
                self.assertEqual(res["round"], 3)
                turns = task_turns(db, tid)
                r3_user = [tr for tr in turns if tr["round"] == 3 and tr["role"] == "user"][0]
                self.assertEqual(len(r3_user["quotes"]), 1)
                self.assertEqual(r3_user["quotes"][0]["round"], 1)
                self.assertIn("2.2", r3_user["quotes"][0]["excerpt"])

                job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                self.assertEqual(len(job["quoted_turns"]), 1)
                self.assertEqual(job["quoted_turns"][0]["round"], 1)
                self.assertIn("结论A", job["quoted_turns"][0]["assistant_reply"])
                self.assertIn("问题A", job["quoted_turns"][0]["user_prompt"])

                prompt_txt = _build_prompt(job, False, False, [])
                self.assertIn("quoted_turns", prompt_txt)
                self.assertIn("显式引用历史节点", prompt_txt)

    def test_fork_task_truncates_subsequent_rounds_and_preserves_line_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(tmp)
            with st.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "问题A：token计算",
                    "body": "问题A：token怎么算？",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])
                _complete_round(db, output="回答A：按 2.2 字符估算。")

                continue_task(db, tid, {"prompt": "问题B：插播无关样式问题", "agent": "codex"})
                _complete_round(db, output="回答B：已调亮样式。")

                continue_task(db, tid, {"prompt": "问题C：另一个无关话题", "agent": "codex"})
                _complete_round(db, output="回答C：收到。")

                forked = fork_task(db, tid, 1)
                new_tid = forked["id"]
                self.assertNotEqual(new_tid, tid)
                self.assertEqual(forked["line"], "personal")
                self.assertEqual(forked["round"], 1)
                self.assertEqual(forked["fork_origin"]["parent_task"], tid)
                self.assertIn("分支#1", forked["title"])

                f_turns = task_turns(db, new_tid)
                self.assertEqual([tr["round"] for tr in f_turns], [1, 1])
                self.assertTrue(all("问题B" not in tr["text"] and "问题C" not in tr["text"] for tr in f_turns))

                # Original task must remain untouched with all 3 rounds
                orig_turns = task_turns(db, tid)
                self.assertEqual(max(tr["round"] for tr in orig_turns), 3)

                # Invalid round raises Problem(400)
                with self.assertRaises(Problem):
                    fork_task(db, tid, 9)

                # Continuing on the forked task must only pass round 1 + new round 2 (zero B/C noise)
                continue_task(db, new_tid, {"prompt": "接着问题A，把分子改成实测值", "agent": "codex"})
                job = claim(db, {"codex"})
                conv_text = "\n".join(tr["text"] for tr in job["conversation"])
                self.assertIn("回答A", conv_text)
                self.assertNotIn("问题B", conv_text)
                self.assertNotIn("回答B", conv_text)

    def test_http_fork_endpoint_and_detail_fork_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(tmp)
            with st.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "A话题",
                    "body": "A话题内容",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])
                _complete_round(db, output="A回复")
                continue_task(db, tid, {"prompt": "B话题插播", "agent": "codex"})
                _complete_round(db, output="B回复")
                db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("tok-test"), now() + 600, "s1", "test"))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                req = Request(
                    f"http://127.0.0.1:{port}/api/task/fork",
                    data=json.dumps({"id": tid, "round": 1}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": "apliot=tok-test"},
                    method="POST",
                )
                with urlopen(req) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["round"], 1)
                new_tid = body["id"]

                get_req = Request(
                    f"http://127.0.0.1:{port}/api/task/{new_tid}",
                    headers={"Cookie": "apliot=tok-test"},
                )
                with urlopen(get_req) as resp:
                    detail = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(detail["fork_origin"]["parent_task"], tid)
                self.assertEqual(detail["fork_origin"]["round"], 1)
                self.assertEqual(len(detail["turns"]), 2)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
