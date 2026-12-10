import tempfile
import unittest
from unittest.mock import patch

from workbench import feishu_proxy as proxy
from workbench.store import Problem, Store


class ProxyThreadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO feishu_proxy_chats(chat_id,chat_type,name,updated_at) VALUES('oc_demo','p2p','同事',1)")
        auth = patch.object(proxy.ceo_channels, "feishu_auth_status", return_value={"user_logged_in": True, "user_open_id": "me"})
        auth.start()
        self.addCleanup(auth.stop)
        llm = patch.object(proxy, "_maybe_llm_refine_items", return_value={})
        llm.start()
        self.addCleanup(llm.stop)

    def test_page_cursor_and_thread_access(self):
        first = {"message_id": "a", "sender": {"id": "peer"}, "content": "请帮忙核对方案吗？", "create_time": "100"}
        second = dict(first, message_id="b", content="还有两处需要确认")
        with patch.object(proxy, "_run_lark_cli", side_effect=[
            (True, {"data": {"messages": [first], "has_more": True, "page_token": "next"}}, ""),
            (True, {"data": {"messages": [first, second]}}, ""),
        ]) as cli:
            for _ in range(2):
                proxy.scan_feishu_once(self.store, sync_chats=False)
        args1, args2 = [c.args[0] for c in cli.call_args_list]
        self.assertEqual(args2[args2.index("--page-token") + 1], "next")
        for flag in ("--start", "--end"):
            self.assertEqual(args1[args1.index(flag) + 1], args2[args2.index(flag) + 1])
        with self.store.read() as db:
            items = db.execute("SELECT id, source_msg_ids_json FROM feishu_proxy_items").fetchall()
            ids = [mid for item in items for mid in proxy._json_loads(item["source_msg_ids_json"], [])]
            self.assertCountEqual(ids, ["a", "b"])
            row = items[0]
        mine = dict(first, message_id="mine", sender={"id": "me"})
        with patch.object(proxy, "_run_lark_cli", return_value=(True, {"data": {"messages": [second, mine, first]}}, "")):
            thread = proxy.recent_chat_messages(self.store, row["id"])
            self.assertEqual([m["isSelf"] for m in thread["messages"]], [False, True, False])
            self.assertEqual(thread["messages"][-1]["text"], second["content"])
        with self.store.tx() as db:
            proxy.update_chat_watch(db, "oc_demo", watch_mode="exclude")
        with patch.object(proxy, "_run_lark_cli") as cli, self.assertRaises(Problem):
            try:
                proxy.recent_chat_messages(self.store, row["id"])
            finally:
                cli.assert_not_called()
