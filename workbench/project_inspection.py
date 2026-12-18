"""Bounded read-only lookups for the secretary. Never accept a project ID from a model."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

from . import line_context, uploads
from .store import Problem, now

SOURCE = frozenset(".py .js .ts .jsx .tsx .vue .svelte .html .css .scss .swift .kt .java .go .rs .md .mjs .cjs .rb .dart .cpp .h .cs".split())


MAX_AGE = 1800


def pending(history, kind):
    """An offer applies only to the user message that generated it."""
    if len(history) < 2:
        return None
    question, reply = history[-2:]
    if (question["role"] != "user" or reply["role"] != "assistant"
            or not 0 <= now() - reply.get("created", 0) <= MAX_AGE):
        return None
    card = next((c for c in reply.get("cards", []) if isinstance(c, dict) and c.get("kind") == kind
                 and c.get("source_message") == question.get("id") and c.get("choices")), None)
    if not card or "origin" not in card:
        return card
    # Only one disambiguation hop. The new reply cannot renew the original
    # expiry or introduce new choices, files, references or instructions.
    if len(history) < 4 or history[-4]["id"] != card["origin"]:
        return None
    previous = pending(history[-4:-2], kind)
    if not previous or {**previous, "origin": previous["source_message"],
                        "source_message": question["id"]} != card:
        return None
    return card


def offer_origin(history, offer):
    target_id = str(offer.get("origin") or offer.get("source_message") or "").strip() if isinstance(offer, dict) else ""
    if target_id:
        for msg in reversed(history or ()):
            if isinstance(msg, dict) and msg.get("role") == "user" and str(msg.get("id") or "") == target_id:
                return msg
        if any(isinstance(m, dict) and m.get("id") for m in (history or ())):
            return {"id": target_id, "role": "user", "content": str(offer.get("user_request") or "")}
    return history[-4] if "origin" in offer else history[-2]


def lookup(decision):
    """Keep a small data-only request. Never replay actions supplied in a proposal."""
    request = {}
    for key, limit in (("path", 400), ("search", 100), ("grep", 96)):
        value = decision.get(key)
        if isinstance(value, str) and 0 < len(value.strip()) <= limit and value.isprintable():
            request[key] = value.strip()
    if type(decision.get("line")) is int and 1 <= decision["line"] <= 200000:
        request["line"] = decision["line"]
    terms = _terms(decision.get("terms"))
    if terms:
        request["terms"] = list(terms[:6])
    return request


def _binding(db, project):
    row = db.execute("SELECT root_path FROM line_contexts WHERE line=?", (project["id"],)).fetchone()
    if not row or not row[0]:
        return ""
    return hashlib.sha256((project["name"] + "\0" + row[0]).encode()).hexdigest()


@dataclass
class Inspection:
    """A short-lived read scope, never an executor selection or a grant to run tools."""
    thread: str
    message: str
    confirmed: dict | None = None
    scope: object | None = None

    def _binding(self, db, project):
        if self.scope:
            if not self.scope.projects[project["id"]][1]:
                return ""
            return self.scope.binding(project["id"])
        return _binding(db, project)

    @property
    def key(self):
        return "secretary:inspection:" + self.thread

    def previous(self, db, projects, history):
        if not history or history[-1]["role"] != "assistant":
            return None
        row = db.execute("SELECT value FROM meta WHERE key=?", (self.key,)).fetchone()
        if not row:
            return None
        try:
            saved = json.loads(row[0])
            if (saved["reply"] != history[-1].get("id") or not 0 <= now() - saved["at"] <= MAX_AGE
                    or not 0 <= now() - history[-1]["created"] <= MAX_AGE):
                return None
            project = next((p for p in projects if p["id"] == saved["line"]), None)
            if project and saved["binding"] and saved["binding"] == self._binding(db, project):
                return saved
        except (KeyError, ValueError, TypeError):
            pass
        return None

    def remember(self, db, project, *, original=None):
        self.confirmed = {"line": project["id"], "at": now(), "binding": self._binding(db, project),
                          "question": original or self.message}

    def dialogue(self, db, prior):
        """Restore only a confirmed scope, after the model has chosen to continue it."""
        if not self.scope or not prior:
            return []
        self.scope.verify(db, prior["line"], latest=True)
        row = db.execute("""
            SELECT q.content, a.content FROM secretary_turns t
            JOIN agent_messages a ON a.id=t.reply AND a.thread=?
            JOIN agent_messages q ON q.id=? AND q.thread=a.thread AND q.role='user'
            WHERE t.reply=? AND t.owner=? AND t.line=? AND t.binding=?
              AND t.intent='inspect' AND t.result='ok'
        """, (self.thread, prior.get("question"), prior["reply"], self.scope.owner,
              prior["line"], prior["binding"])).fetchone()
        if not row:
            return []
        return [{"role":"user", "content": row[0]}, {"role":"assistant", "content":row[1]}]

    def save(self, db, reply):
        if not self.confirmed or not self.confirmed["binding"]:
            return
        last = db.execute("SELECT id FROM agent_messages WHERE thread=? ORDER BY rowid DESC LIMIT 1",
                          (self.thread,)).fetchone()
        if last and last[0] == self.message:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)",
                       (self.key, json.dumps({**self.confirmed, "reply": reply})))


def resume(db, target, history, root):
    question = history[-2]
    qid = question["id"]
    saved = uploads.message_attachments_map(db, "agent_msg_attachments", [qid]).get(qid, [])
    pictures = []
    for item in saved:
        if item.get("kind") != "image":
            continue
        try:
            path, _, meta = uploads.load_upload_path(db, root, item["id"])
        except (OSError, Problem):
            continue
        if meta["line"] in ("personal", target["id"]):
            pictures.append({**item, "path": str(path)})
    return target, question["content"], pictures


def search(root, terms, relative=""):
    """Search one or more literal strings. Never turn a model term into a regex or command."""
    return _evidence(root, _terms(terms), relative, samples=False)


def has_source_lines(observation):
    """A flat list of filenames or a host error is not a completed evidence read."""
    if isinstance(observation, list):
        return any(isinstance(item, str) and re.match(r"^.+:[1-9][0-9]* ", item) for item in observation)
    return isinstance(observation, str) and bool(re.search(r"\n[1-9][0-9]*: ", observation))


def initial_evidence(root, question, *, terms=()):
    """Prefer the model's search terms, then literal identifiers and a small source outline."""
    query = _terms(terms)
    if not query:
        identifiers = re.findall(r"[A-Za-z_][A-Za-z_0-9.-]{1,63}|[\u3400-\u9fff]{2,32}", str(question or "")[:2000])
        query = _terms(identifiers)
    return _evidence(root, query, "", samples=True)


_SOURCE_TYPES = SOURCE | {".txt", ".rst", ".mdx", ".markdown", ".sass", ".less", ".kts", ".hpp"}
_FILE_BYTES = 2 * 1024 * 1024
_SCAN_BYTES = 16 * 1024 * 1024
_RESPONSE_CHARS = 6000
_DENIED = "请指定当前项目的普通文件。"
_SENSITIVE_PATH = re.compile(
    r"(?:^|[._-])(?:secrets?|credentials?|passwords?|passwd|service[_-]?account|"
    r"private[_-]?key|api[_-]?key|id_rsa|id_ed25519|id_ecdsa|id_dsa)(?:[._-]|$)", re.I)
_SENSITIVE_LINE = re.compile(
    r"(?:api[_-]?key|password|passwd|secret(?:[_-]?(?:access[_-]?)?key)?|token|authorization|private[_-]?key)['\"]?\s*[:=]"
    r"|\bbearer\s+\S+|(?:sk-|ghp_|github_pat_)[\w-]{12,}|://[^\s/:]+:[^\s/@]+@", re.I)
_DECLARATION = re.compile(
    r"(?:(?:public|private|static|export|default|async|final|abstract)\s+)*"
    r"(?:class|struct|enum|interface|trait|def|fn|func|function|fun|let|var|const|type)\s+[\w$]"
    r"|[\w$]+(?:\s*:\s*\w+)?\s*=(?!=)")
_PRIVATE_BLOCK = re.compile(rb"-----BEGIN [^-]{0,64}PRIVATE KEY-----", re.I)


def _terms(raw):
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (tuple, list)):
        return ()
    return tuple(dict.fromkeys(t.strip().casefold() for t in raw[:32]
                               if isinstance(t, str) and 2 <= len(t.strip()) <= 96 and t.strip().isprintable()))[:8]


def _safe_name(name):
    return (name.isprintable() and not name.startswith(".") and name not in line_context._LIST_IGNORE_DIRS
            and not _SENSITIVE_PATH.search(name) and "\\" not in name and ":" not in name)


def safe_source_path(root, relative):
    """Only ordinary files in the selected root. Check all path components, including direct lookups."""
    import stat
    if not root or not isinstance(relative, str) or not relative or len(relative) > 400:
        return None
    path = Path(relative)
    if path.is_absolute() or relative != path.as_posix() or path.suffix.lower() not in _SOURCE_TYPES:
        return None
    if not all(_safe_name(part) for part in path.parts) or line_context._is_secret_workspace_file(path):
        return None
    try:
        base = Path(root)
        if base.is_symlink() or not _safe_name(base.name):
            return None
        target = base.resolve(strict=True) / path
        if target.resolve(strict=True) != target:
            return None
        info = target.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= _FILE_BYTES:
            return target
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _read_source(root, relative, budget):
    """Recheck the opened descriptor; never sample the beginning of a file larger than the remaining budget."""
    import stat
    file = safe_source_path(root, relative)
    if file is None:
        return "", 0
    try:
        original = file.lstat()
        if original.st_size > min(budget, _FILE_BYTES):
            return "", 0
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(file, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or not os.path.samestat(original, opened)
                    or opened.st_size != original.st_size or file.resolve(strict=True) != file):
                return "", 0
            data = stream.read(original.st_size)
    except (OSError, RuntimeError, ValueError):
        return "", 0
    if b"\x00" in data or _PRIVATE_BLOCK.search(data):
        return "", len(data)
    try:
        return data.decode("utf-8-sig"), len(data)
    except UnicodeDecodeError:
        return "", len(data)


def preview(root, relative, number=1):
    import io
    body, _ = _read_source(root, relative, _FILE_BYTES)
    if not body:
        return _DENIED
    number = number if type(number) is int and number > 0 else 1
    if number > 200000:
        return "行号超出可预览范围。"
    output = [relative]
    for index, raw in enumerate(io.StringIO(body, newline=None), 1):
        if index < number - 10:
            continue
        if index > number + 80:
            break
        text = "[敏感内容已隐藏]" if _SENSITIVE_LINE.search(raw) else raw.rstrip()[:320]
        output.append(f"{index}: {text}")
    if index < number:
        return f"{relative}\n第 {number} 行超出文件范围。"
    return "\n".join(output)[:_RESPONSE_CHARS]


def _candidate_files(root, needles):
    """Bound the directory walk independently of how many source files it finds."""
    if not root:
        return []
    base = Path(root)
    if not _safe_name(base.name) or base.is_symlink() or not base.is_dir():
        return []
    folders = [base]
    files = []
    remaining = 5000
    for folder in folders:
        if remaining <= 0:
            break
        depth = len(folder.relative_to(base).parts)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    remaining -= 1
                    if remaining < 0:
                        break
                    if not _safe_name(entry.name) or entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < 5 and len(folders) < 400:
                            folders.append(Path(entry.path))
                    elif Path(entry.name).suffix.lower() in _SOURCE_TYPES:
                        files.append(Path(entry.path).relative_to(base).as_posix())
        except OSError:
            continue
    files.sort(key=lambda name: (not any(n in name.casefold() for n in needles),
                                 name.count("/"), len(name), name))
    return files[:420]


_STYLESHEETS = frozenset({".css", ".scss", ".less", ".sass"})
_CSS_REF = re.compile(r"(?<![\w-])var\(\s*(--[\w-]{1,96})\s*(?=[,)])", re.I)
_CSS_DEF = re.compile(r"^(--[\w-]{1,96})\s*:\s*\S")
_CSS_QUOTED = re.compile(r"""(?:'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")""")
_CSS_PART = re.compile(_CSS_QUOTED.pattern + r"|[{};]")


def _index_css(name, body, definitions, contexts, deadline):
    """Keep selectors and custom property declarations as evidence, without inferring the CSS cascade."""
    import io
    import time
    parents = []

    def remember(number, fragment):
        match = _CSS_DEF.match(fragment)
        if not match or not parents or not all(parents[-4:]):
            return
        key = match[1]  # Custom property names are case sensitive.
        if key in definitions or len(definitions) < 2048:
            options = definitions.setdefault(key, [])
            if len(options) < 8:
                options.append((*parents[-4:], (name, number, fragment[:240])))

    pending = None
    for number, raw in enumerate(io.StringIO(body, newline=None), 1):
        if number % 256 == 0 and time.monotonic() >= deadline:
            break
        if len(raw) > 8192:
            parents.clear()
            pending = None
            continue
        if not raw.strip():
            continue
        if pending and raw.lstrip().startswith("}"):
            remember(*pending)  # A final declaration can omit its semicolon.
        pending = None
        if (name, number) in contexts:
            contexts[name, number][:0] = [p for p in parents[-4:] if p]
        hidden = bool(_SENSITIVE_LINE.search(raw))
        start = 0
        for part in _CSS_PART.finditer(raw):
            end = part[0]
            if end not in ("{", "}", ";"):
                continue
            fragment = raw[start:part.end() if end != "}" else part.start()].strip()
            start = part.end()
            if end == "{":
                if len(parents) >= 64:
                    return
                parents.append((name, number, fragment[:160]) if len(fragment) > 1 and not hidden else None)
                continue
            if not hidden:
                remember(number, fragment)
            if end == "}" and parents:
                parents.pop()
        if not hidden and _CSS_DEF.match(raw[start:].strip()):
            pending = number, raw[start:].strip()


def _adjacent_lines(name, body, best, deadline):
    """Add context only around actual matches. Outline samples never expand into file contents."""
    import io
    import time
    css = Path(name).suffix.lower() in _STYLESHEETS
    offsets = range(0, 7) if css else range(-1, 4)
    wanted = {index + offset for _, index, _ in best for offset in offsets}
    last = max(wanted)
    nearby = {}
    for number, raw in enumerate(io.StringIO(body, newline=None), 1):
        if number > last or (number % 512 == 0 and time.monotonic() >= deadline):
            break
        if number in wanted and not _SENSITIVE_LINE.search(raw):
            nearby[number] = raw.strip()[:240]
    for _, index, _ in best:
        context = []
        for offset in offsets:
            number = index + offset
            line = nearby.get(number)
            if not line or not offset:
                continue
            if offset > 0:
                if css and "}" in nearby.get(index, ""):
                    break
                if not css and _DECLARATION.match(line):
                    break
            context.append((name, number, line))
            if css and offset > 0 and "}" in line:
                break
        yield (name, index), context


def _expand_hits(hits, contexts, definitions):
    """Join snippets by source location. Resolve only referenced CSS variables, with a cycle bound."""
    from collections import deque
    snippets = {}
    pending = deque()
    visited = set()

    def collect(name, number, text):
        key = (name, number)
        if len(snippets) >= 64 and key not in snippets:
            return
        current = snippets.get(key, "")
        if text in current:
            return
        snippets[key] = (current + " " + text).strip()
        if Path(name).suffix.lower() in _STYLESHEETS:
            pending.extend(_CSS_REF.findall(_CSS_QUOTED.sub(" ", text)))

    for _, _, _, name, number, snippet in sorted(hits)[:14]:
        collect(name, number, snippet.removeprefix(f"{name}:{number} "))
        for source in contexts.get((name, number), []):
            collect(*source)
        while pending and len(visited) < 12:
            variable = pending.popleft()
            if variable in visited:
                continue
            visited.add(variable)
            for definition in definitions.get(variable, ()):
                for source in definition:
                    collect(*source)
    # Select in relevance order, present each file in source order so theme declarations stay together.
    sections = {}
    remaining = _RESPONSE_CHARS
    for (name, number), text in snippets.items():
        entry = f"{name}:{number} {text}"
        if len(entry) <= remaining:
            sections.setdefault(name, []).append((number, entry))
            remaining -= len(entry) + 1
    return [entry for section in sections.values() for _, entry in sorted(section)]


def _evidence(root, needles, relative, *, samples):
    import heapq
    import io
    import time
    if not root or (not needles and not samples):
        return []
    deadline = time.monotonic() + 0.8
    budget = _SCAN_BYTES
    hits, outline, paths = [], [], []
    contexts, definitions = {}, {}
    for name in ([relative] if relative else _candidate_files(root, needles)):
        if budget <= 0 or time.monotonic() >= deadline or (not needles and len(outline) >= 14):
            break
        body, size = _read_source(root, name, budget)
        budget -= size
        if not body:
            continue
        suffix = Path(name).suffix.lower()
        css = samples and suffix in _STYLESHEETS
        if css and "/*" in body:
            # Disabled rules cannot establish a definition or a reference. Keep line positions intact.
            body = re.sub(r"/\*.*?(?:\*/|\Z)", lambda m: "\n" * m[0].count("\n"), body, flags=re.S)
        low = body.casefold()
        found = tuple(n for n in needles if n in low)
        if css and not found and needles and "--" in body:
            _index_css(name, body, definitions, contexts, deadline)
        if not found and (not samples or hits or len(outline) >= 14):
            continue
        paths.append(name)
        penalty = 3 if any(p in ("test", "tests", "fixtures") for p in Path(name).parts) else 0

        def matches():
            for index, raw in enumerate(io.StringIO(body, newline=None), 1):
                if index % 512 == 0 and time.monotonic() >= deadline:
                    break
                line = raw.strip()
                if not line:
                    continue
                folded = line.casefold()
                terms = [t for t in found if t in folded]
                if found and not terms:
                    continue
                symbol = bool(_DECLARATION.match(line) or
                              (suffix in (".md", ".mdx", ".markdown") and line.startswith("#")) or
                              (suffix in _STYLESHEETS and ("{" in line or ":" in line)))
                if not (symbol or terms) or _SENSITIVE_LINE.search(line):
                    continue
                pos = min((folded.index(t) for t in terms), default=0)
                start = max(0, pos - 80)
                snippet = ("…" if start else "") + line[start:start+240]
                yield penalty - len(terms) - 2 * symbol, index, f"{name}:{index} {snippet}"

        best = heapq.nsmallest(10 if relative else 3, matches())
        if samples and found and best:
            contexts.update(_adjacent_lines(name, body, best, deadline))
            if css:
                _index_css(name, body, definitions, contexts, deadline)
        for order, (score, index, snippet) in enumerate(best):
            (hits if found else outline).append((score, order, len(name), name, index, snippet))

    if hits and samples:
        return _expand_hits(hits, contexts, definitions)
    if not hits and (not samples or not paths):
        return []
    results = [] if hits else ["未找到直接匹配，以下文件或符号仅供定位。"]
    if not hits and not outline:
        return results + paths[:8]
    for *_, snippet in sorted(hits or outline)[:14-len(results)]:
        if sum(map(len, results)) + len(results) + len(snippet) > _RESPONSE_CHARS:
            break
        results.append(snippet)
    return results
