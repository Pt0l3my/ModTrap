"""The agents the owner can talk to on the Chat tab (MT111, MT137; DESIGN§63, DESIGN§84): their own Claude Code, or their own
Antigravity of Google's. Both are programs the owner installed and signed in to themself. ModTrap starts one for each message,
hands the message to its standard input, and reads the JSON it writes, a message to a line. It keeps no key and no login, and
speaks with no server for this.

What an agent may do is set by how it is started, and is the same for both: none of its own tools (no files, no commands, no web
unless the owner switches the web search on), only ModTrap's, through the bridge (mcp.py). It runs in a folder of ModTrap's own.
What was read in the two programs' manuals is in CC01 and AG01.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import agentdefs, logbook, mcp, paths, version

log = logbook.get("chat")
STATUS_WAIT = 25.0                                  # how long it is waited for an agent to say whether it is signed in
MODELS_WAIT = 60.0                                  # and to name its models
LEVELS = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}
# What the User guide shows and the owner types or opens themself (the makers' own pages: MT123, MT137). The page holds no address
# of the web, so these are handed to it.
GUIDE = {"install": "irm https://claude.ai/install.ps1 | iex", "login": "claude auth login", "about": "https://code.claude.com/docs/en/setup",
         "agy_install": "irm https://antigravity.google/cli/install.ps1 | iex", "agy_login": "agy login", "agy_config": "/config",
         "agy_about": "https://antigravity.google/docs/install/", "agy_terms": "https://antigravity.google/terms"}


def _quiet() -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}


def _program(names: list[str], places: list[Path]) -> str:
    """Where a program stands: on the path, or in the places its installer uses. Never a script of the command window, which
    reads its arguments by rules of its own."""
    for n in names:
        hit = shutil.which(n)
        if hit and Path(hit).suffix.lower() not in (".cmd", ".bat", ".ps1"):
            return hit
    return next((str(p) for p in places if p.is_file()), "")


def find_claude() -> tuple[list[str], str]:
    """How the owner's Claude Code is started: (its command, "") or ([], why not)."""
    home = Path(os.path.expanduser("~"))
    names = ["claude.exe", "claude"] if sys.platform == "win32" else ["claude"]
    hit = _program(names, [home / ".local" / "bin" / names[0], home / ".claude" / "local" / names[0]])
    if hit:
        return [hit], ""
    # Installed with npm on Windows there is a claude.cmd: a script of the command window. The program it stands for is started
    # instead.
    places = [Path(hit).parent for hit in [shutil.which("claude.cmd")] if hit] + ([Path(os.environ["APPDATA"]) / "npm"] if os.environ.get("APPDATA") else [])
    for place in places:
        pack = place / "node_modules" / "@anthropic-ai" / "claude-code"
        for exe in (pack / "bin" / "claude.exe",):
            if exe.is_file():
                return [str(exe)], ""
        node = shutil.which("node")
        if node and (pack / "cli.js").is_file():
            return [node, str(pack / "cli.js")], ""
    return [], "Claude Code was not found on this PC. Install it (claude.com/claude-code), run claude once in a terminal to sign in, then press “Look again”."


def find_antigravity() -> tuple[list[str], str]:
    """How the owner's Antigravity is started from a command line: (its command, "") or ([], why not)."""
    home = Path(os.path.expanduser("~"))
    if sys.platform == "win32":
        names, places = ["agy.exe"], [Path(os.environ["LOCALAPPDATA"]) / "agy" / "bin" / "agy.exe"] if os.environ.get("LOCALAPPDATA") else []
    else:
        names, places = ["agy"], [home / ".local" / "bin" / "agy"]
    hit = _program(names, places)
    return ([hit], "") if hit else ([], "Antigravity's command line program (agy) was not found on this PC. Install it (the User guide shows how), run agy login once in a terminal, then press “Look again”.")


def _env(drop: tuple[str, ...] = ()) -> dict:
    """What an agent is started with: this program's own surroundings, less what would tell it that it runs in another Claude
    Code, or where another program's Python keeps its modules."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "PYTHONPATH", *drop))}


def signed_in(cmd: list[str]) -> bool | None:
    """Whether Claude Code says that it is signed in; None when it does not say. Its answer names the account too: the yes
    or no is all that is taken from it, and nothing of it is kept, logged or shown (MT123)."""
    try:
        got = subprocess.run([*cmd, "auth", "status"], cwd=str(work_folder()), env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=STATUS_WAIT, **_quiet())
        said = json.loads(got.stdout.decode("utf-8", "replace"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    yes = said.get("loggedIn") if isinstance(said, dict) else None
    return yes if isinstance(yes, bool) else None


def agy_signed_in(cmd: list[str]) -> bool | None:
    """Whether Antigravity says that it is signed in: it tells by how it ends, and what it writes is not even read (AG01)."""
    try:
        code = subprocess.run([*cmd, "login", "--status"], cwd=str(work_folder()), env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=STATUS_WAIT,
                              **_quiet()).returncode
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(code)


def _shared(*parts: str) -> Path | None:
    """A folder whose path does not hold the account's name: an agent names the folder it runs in to its model by itself."""
    if sys.platform == "win32" and os.environ.get("ProgramData"):
        return Path(os.environ["ProgramData"]).joinpath("ModTrap", *parts)
    return None


def work_folder() -> Path:
    """The empty folder Claude Code runs in; where one without the account's name cannot be had, one in ModTrap's own folder."""
    shared = _shared("chat")
    if shared is not None:
        try:
            shared.mkdir(parents=True, exist_ok=True)
            if not any(shared.iterdir()):
                return shared
        except OSError:
            pass
    own = paths.home() / "chat" / "empty"
    own.mkdir(parents=True, exist_ok=True)
    return own


def bridge(talk: str = "", who: str = "") -> dict:
    """The bridge as Claude Code is told to start it; `talk` names the conversation of ModTrap's own it is for, and `who`
    the agent: what it asks is asked in that one's name."""
    env = {"PYTHONPATH": str(version.ROOT.parent), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if talk:
        env[mcp.IN_CHAT] = talk
    if who:
        env[mcp.AGENT] = who
    if os.environ.get("MODTRAP_HOME"):
        env["MODTRAP_HOME"] = os.environ["MODTRAP_HOME"]
    # The Python without a console (pythonw) is not sure to have an input and an output: its sister is taken.
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").is_file():
        python = python.with_name("python.exe")
    return {"type": "stdio", "command": str(python), "args": ["-m", "modtrap", "mcp"], "env": env, "alwaysLoad": True}


def terminal_command() -> str:
    """The line that gives the owner's own Claude Code window the same tools."""
    b = bridge()
    q = (lambda s: '"%s"' % s) if sys.platform == "win32" else (lambda s: "'%s'" % s.replace("'", "'\\''"))
    return "claude mcp add %s --scope user %s -- %s %s" % (agentdefs.SERVER, " ".join("-e %s" % q("%s=%s" % kv) for kv in b["env"].items()), q(b["command"]), " ".join(b["args"]))


# --- an agent ---------------------------------------------------------------------------------------------------------------

class Started:
    """How an agent is started for one message."""

    def __init__(self, args: list[str], cwd: Path, env: dict, given: bytes) -> None:
        self.args, self.cwd, self.env, self.given = args, cwd, env, given


class Kind:
    """What ModTrap knows of one agent. `find` and `asker` are replaced in tests."""
    id = name = speaker = maker = option = login = terms = ""

    def __init__(self) -> None:
        self._found: tuple[list[str], str] | None = None

    def find(self) -> tuple[list[str], str]:
        raise NotImplementedError

    def asker(self, cmd: list[str]) -> bool | None:
        raise NotImplementedError

    def found(self, again: bool = False) -> tuple[list[str], str]:
        if self._found is None or again:
            self._found = self.find()
        return self._found

    def models(self) -> list[dict]:
        """{"id", "name", "efforts", "usual", "note"}: what can be chosen, the agent's own choice first."""
        raise NotImplementedError

    def ask_models(self, chat) -> None:
        """Has the agent name its models, where it can, and keeps them (not waited for)."""

    def start(self, chat, cmd: list[str], folder: Path, told: str, text: str, web: bool, model: str, effort: str, sid: str) -> Started:
        raise NotImplementedError

    def turn(self, chat, web: bool) -> "Turn":
        raise NotImplementedError

    def refuses(self, said: str) -> bool:
        """Whether an error says that nobody is signed in."""
        raise NotImplementedError

    def forgot(self, said: str) -> bool:
        """Whether an error says that the agent no longer has the conversation."""
        low = said.lower()
        return "no conversation found" in low or "conversation" in low and ("not found" in low or "does not exist" in low)


class ClaudeCode(Kind):
    id, name, speaker, maker, option = "claude", "Claude Code", "Claude", "Anthropic", "agent_claude"
    login = "Claude Code is not signed in on this PC. Open a terminal (Windows: PowerShell), run claude once and sign in there; then send this again."
    # Claude Code's own short names, each of which stands for the newest of its kind; "" is what it uses by itself (CC01§8).
    MODELS = (("", "Its own choice", ""), ("fable", "Fable", "the hardest work"), ("opus", "Opus", ""), ("sonnet", "Sonnet", ""), ("haiku", "Haiku", "the fastest"))

    find = staticmethod(find_claude)
    asker = staticmethod(signed_in)

    def models(self) -> list[dict]:
        return [{"id": i, "name": n, "efforts": list(LEVELS), "usual": "", "note": note} for i, n, note in self.MODELS]

    def start(self, chat, cmd, folder, told, text, web, model, effort, sid) -> Started:
        folder.mkdir(parents=True, exist_ok=True)
        paths.write_atomic(folder / "bridge.json", (json.dumps({"mcpServers": {agentdefs.SERVER: bridge(chat.NAME, self.id)}}, indent=1) + "\n").encode("utf-8"))
        paths.write_atomic(folder / "instructions.md", told.encode("utf-8"))
        args = [*cmd, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--mcp-config", str(folder / "bridge.json"), "--strict-mcp-config",
                "--tools", "WebSearch" if web else "", "--allowedTools", "mcp__%s__*" % agentdefs.SERVER + (",WebSearch" if web else ""), "--permission-mode", "dontAsk",
                "--disable-slash-commands", "--setting-sources", "user", "--system-prompt-file", str(folder / "instructions.md")]
        args += ["--model", model] if model else []
        args += ["--effort", effort] if effort else []
        args += ["--resume", sid] if sid else []
        env = _env(("CLAUDE_CODE_EFFORT_LEVEL",) if effort else ())     # it would outrank what the owner chose here (CC01§8)
        env.update(CLAUDE_CODE_DISABLE_ARTIFACT="1", ENABLE_CLAUDEAI_MCP_SERVERS="false", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_DISABLE_CLAUDE_MDS="1")
        return Started(args, work_folder(), env, text.encode("utf-8"))

    def turn(self, chat, web) -> "Turn":
        return ClaudeTurn(chat, self)

    def refuses(self, said: str) -> bool:
        low = said.lower()
        return any(x in low for x in ("not logged in", "/login", "invalid api key", "please run", "oauth token has expired", "authentication_error"))


class Antigravity(Kind):
    id, name, speaker, maker, option = "antigravity", "Antigravity", "Antigravity", "Google", "agent_google"
    terms = GUIDE["agy_terms"]
    login = "Antigravity is not signed in on this PC. Open a terminal (Windows: PowerShell), run agy login and sign in in the browser; then send this again."
    OWN = {"id": "", "name": "Its own choice", "efforts": ["low", "medium", "high"], "usual": "", "note": ""}
    # What its manual names (read 2026-12-31, AG01§4), until the program itself has said what this account may use.
    KNOWN = (("gemini-helium", "Gemini Helium", "low medium high xhigh", "high", ""), ("gemini-4-hydrogen", "Gemini Hydrogen", "low medium high xhigh", "medium", ""),
             ("gemini-4-neon", "Gemini Neon", "low medium high xhigh", "high", "paid plans"), ("gemini-4-carbon", "Gemini Carbon", "low medium high", "medium", "paid plans"),
             ("claude-sonnet-5-5", "Claude Sonnet 5.5", "low medium high max", "medium", "paid plans"), ("claude-opus-5-5", "Claude Opus 5.5", "low medium high max", "medium", "paid plans"))
    AGENT = "modtrap"
    # None of its own tools is to be had: not to read, write, run or fetch anything, whatever its own settings allow.
    DENY = ("command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "download_url(*)")
    FILES = (".agents", ".agents/agents", ".agents/agents/modtrap.md", ".agents/mcp_config.json")
    NOTE = ("\n- A long answer of a tool can reach you cut short, or as a file you cannot open: ask again for less (limit, find, start, offset)."
            "\n- You have ModTrap's tools alone. Files, commands, the browser and other agents are not there for you; do not try them.")

    find = staticmethod(find_antigravity)
    asker = staticmethod(agy_signed_in)

    def __init__(self) -> None:
        super().__init__()
        self._told: list[dict] | None = None
        self._asking = threading.Lock()
        self._asked = False

    def models(self) -> list[dict]:
        rows = self._told or [{"id": i, "name": n, "efforts": e.split(), "usual": u, "note": note} for i, n, e, u, note in self.KNOWN]
        return [self.OWN, *rows]

    def keep_models(self, rows: object) -> None:
        """What it named the last time, as it was kept."""
        good = [r for r in rows if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("id", "name", "usual", "note")) and _SLUG.fullmatch(r["id"])
                and isinstance(r.get("efforts"), list) and all(e in LEVELS for e in r["efforts"])] if isinstance(rows, list) else []
        if good:
            self._told = [{k: r[k] for k in ("id", "name", "efforts", "usual", "note")} for r in good[:60]]

    def ask_models(self, chat) -> None:
        cmd, _why = self.found()
        if not cmd or self._asked or not self._asking.acquire(blocking=False):
            return
        self._asked = True

        def ask() -> None:
            try:
                got = subprocess.run([*cmd, "models"], cwd=str(work_folder()), env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=MODELS_WAIT, **_quiet())
                rows = read_models(got.stdout.decode("utf-8", "replace")) if got.returncode == 0 else []
                if rows:
                    self.keep_models(rows)
                    log.info("Antigravity named %d models", len(rows))
                    chat.agent.models_told(chat)
            except (OSError, subprocess.SubprocessError) as e:
                log.warn("Antigravity did not name its models: %s", logbook.why(e))
            finally:
                self._asking.release()
        threading.Thread(target=ask, name="agy-models", daemon=True).start()

    def work(self, name: str) -> Path:
        """The folder it runs in, with ModTrap's own settings for it. It takes what stands there as its orders, so a shared folder in
        which anything else was put is not used."""
        shared = _shared("antigravity", name)
        if shared is not None:
            try:
                shared.mkdir(parents=True, exist_ok=True)
                if all(p.relative_to(shared).as_posix() in self.FILES and not p.is_symlink() for p in shared.rglob("*")):
                    (shared / ".agents" / "agents").mkdir(parents=True, exist_ok=True)
                    return shared
                log.warn("something that is not ModTrap's stands in Antigravity's folder: another one is used")
            except OSError:
                pass
        own = paths.home() / "chat" / "antigravity" / name
        (own / ".agents" / "agents").mkdir(parents=True, exist_ok=True)
        return own

    def start(self, chat, cmd, folder, told, text, web, model, effort, sid) -> Started:
        work = self.work(chat.NAME)
        b = bridge(chat.NAME, self.id)
        server = {"command": b["command"], "args": b["args"], "env": b["env"], "timeoutSeconds": 1800, "tools": {t["name"]: {"eager": True} for t in agentdefs.TOOLS}}
        paths.write_atomic(work / ".agents" / "mcp_config.json", (json.dumps({"mcpServers": {agentdefs.SERVER: server}}, indent=1) + "\n").encode("utf-8"))
        head = ["---", "name: " + self.AGENT, "description: Works on a Skyrim modlist with ModTrap's tools.", "mainAgent: true", "subagent: false", "excludeDefaultComponents: true", "commandExecutionPolicy: off",
                "inheritMcp: true", "inheritCustomizations: false", *(["tools:", "  - search_web"] if web else []), "---", ""]
        paths.write_atomic(work / ".agents" / "agents" / "modtrap.md", ("\n".join(head) + told + self.NOTE + "\n").encode("utf-8"))
        # For this session alone, over the owner's own settings, which are not touched: nothing is done by itself, ModTrap's tools may
        # be used, and its own may not (a Deny goes before every Allow).
        rules = {"agentMode": "", "toolPermission": "request-review", "permissions": {"allow": ["mcp(%s/*)" % agentdefs.SERVER], "deny": list(self.DENY)}, "trustedWorkspaces": [str(work)],
                 "allowNonWorkspaceAccess": False, "showFeedbackSurvey": False}
        folder = folder / self.id
        folder.mkdir(parents=True, exist_ok=True)
        paths.write_atomic(folder / "settings.json", (json.dumps(rules, indent=1) + "\n").encode("utf-8"))
        args = [*cmd, "--no-server", "--input-format", "stream-json", "--output-format", "stream-json", "--disable-slash-commands", "--settings", str(folder / "settings.json"), "--agent", self.AGENT]
        row = next((m for m in self.models() if m["id"] == model), self.OWN)
        if row["id"]:
            level = effort if effort in row["efforts"] else row["usual"]
            args += ["--model", row["id"] + ("-" + level if level else "")]
        elif effort:
            args += ["--effort", effort]
        args += ["--conversation", sid] if sid else []
        return Started(args, work, _env(), (json.dumps({"event": "user", "message": {"content": text}}, ensure_ascii=False) + "\n").encode("utf-8"))

    def turn(self, chat, web) -> "Turn":
        return AntigravityTurn(chat, self, web)

    def refuses(self, said: str) -> bool:
        low = said.lower()
        return any(x in low for x in ("authentication required", "not signed in", "not logged in", "agy login", "unauthenticated"))


_SLUG = re.compile(r"[a-z0-9][a-z0-9.\-]{1,70}")
_MODEL = re.compile(r"\s*([a-z0-9][a-z0-9.\-]{1,70})\s{2,}(\S.{0,80}?)\s*")
_LEVEL = re.compile(r"(.+?)-(low|medium|high|xhigh|max)")


def read_models(text: str) -> list[dict]:
    """What `agy models` writes, a model and a level to a line, as one row for each model. The Orchestrators are left out: they
    hand the work on to further agents with Antigravity's own tools, which are not to be had here (AG01§4)."""
    out: dict[str, dict] = {}
    for line in text.splitlines():
        m = _MODEL.fullmatch(line)
        if m is None or "orchestrator" in m.group(1):
            continue
        slug, name = m.group(1), re.sub(r"\s*\((?:extra|x?high|medium|low|max|extra high)\)$", "", m.group(2), flags=re.I)
        part = _LEVEL.fullmatch(slug)
        ident, level = (part.group(1), part.group(2)) if part else (slug, "")
        row = out.setdefault(ident, {"id": ident, "name": name, "efforts": [], "usual": "", "note": ""})
        if level:
            row["efforts"].append(level)
    usual = {i: u for i, _n, _e, u, _note in Antigravity.KNOWN}
    for row in out.values():
        row["efforts"].sort(key=list(LEVELS).index)
        if row["efforts"]:
            row["usual"] = next((u for u in (usual.get(row["id"], ""), "medium", "high") if u in row["efforts"]), row["efforts"][0])
    return list(out.values())


def make() -> dict[str, Kind]:
    return {k.id: k for k in (ClaudeCode(), Antigravity())}


# --- what an agent writes -----------------------------------------------------------------------------------------------------

class Turn:
    """Reads what an agent writes for one message into the chat's rows."""

    def __init__(self, chat, kind: Kind) -> None:
        self.chat, self.kind = chat, kind
        self.text: dict | None = None               # the row being written
        self.tools: dict[str, dict] = {}
        self.ended, self.failed = False, ""
        self.refused = False                        # the login was not taken
        self.foreign = ""                           # what it had or used that it should not have, as the owner reads it: the answer is ended
        self.spoke = False                          # something came of the message

    def take(self, m: dict) -> None:
        raise NotImplementedError

    def _sid(self, sid: object) -> None:
        if sid:
            self.chat.sids[self.kind.id] = str(sid)

    def _begin(self) -> None:
        self.close()
        self.spoke, self.text = True, self.chat._add(self.kind.id, "", going=True)

    def _more(self, piece: str) -> None:
        if self.text is None:
            self._begin()
        self.chat._change(self.text, text=self.text["text"] + piece)

    def _whole(self, text: str) -> None:
        self.spoke = True
        self.chat._add(self.kind.id, text)

    def _step(self, ident: str, short: str, given: object, words: str = "") -> None:
        """A tool is called: a row that says so in words."""
        known = agentdefs.BY_NAME.get(short)
        given = given if isinstance(given, dict) else {}
        words = words or (agentdefs.said(known, given.get("do")) if known else short)
        if (short, given.get("do")) in agentdefs.SAID:        # the words say it already
            given = {k: v for k, v in given.items() if k != "do"}
        if short in ("mission", "ask_owner"):                 # the page shows these themselves
            given = {}
        some = ", ".join("%s: %s" % (k, (", ".join(map(str, v)) if isinstance(v, list) else str(v)).replace("\n", " ")[:80]) for k, v in given.items()
                         if k not in ("old", "new", "why", "cause", "fix", "note") and not (k == "text" and short in ("make_files", "sweep")) and v not in ("", None))
        self.spoke = True
        self.tools[ident] = self.chat._add("tool", "", tool=words, given=some[:240], going=True)

    def _stepped(self, ident: str, bad: bool, said: str) -> None:
        row = self.tools.get(ident)
        if row is not None:
            self.chat._change(row, going=False, bad=bad, text=said[:300] if bad else "")

    def close(self) -> None:
        if self.text is not None:
            if self.text["text"].strip():
                self.chat._change(self.text, going=False)
            else:
                with self.chat._lock:
                    self.chat.rows.remove(self.text)
            self.text = None


class ClaudeTurn(Turn):
    def __init__(self, chat, kind: Kind) -> None:
        super().__init__(chat, kind)
        self.streamed: set[str] = set()             # messages whose text came piece by piece
        self.now = ""
        self.again: dict | None = None              # the row that says it is being tried again

    def take(self, m: dict) -> None:
        kind = m.get("type")
        if kind == "system" and m.get("subtype") == "api_retry":
            self.refused = m.get("error_status") == 401 or m.get("error") == "authentication_failed"
            said = "Anthropic did not answer (%s); Claude Code tries again, %s of %s…" % (m.get("error_status") or m.get("error") or "no connection", m.get("attempt"), m.get("max_retries"))
            if not self.refused and self.again is None:
                self.again = self.chat._add("note", said)
            elif not self.refused:
                self.chat._change(self.again, text=said)
            return
        if kind == "system" and m.get("subtype") == "init":
            self._sid(m.get("session_id"))
            state = next((s.get("status") for s in m.get("mcp_servers") or [] if s.get("name") == agentdefs.SERVER), "absent")
            if state not in ("connected", "pending"):
                log.warn("Claude Code did not reach ModTrap's tools (%s)", state)
                self.chat._add("note", "Claude Code started but could not reach ModTrap's tools, so it sees nothing of the modlist this time.", bad=True)
        elif kind == "stream_event" and not m.get("parent_tool_use_id"):
            self._piece(m.get("event") or {})
        elif kind == "assistant" and not m.get("parent_tool_use_id"):
            msg = m.get("message") or {}
            for b in msg.get("content") or []:
                if b.get("type") == "text" and msg.get("id") not in self.streamed and b.get("text", "").strip():
                    self._whole(b["text"])
                elif b.get("type") == "tool_use":
                    name = str(b.get("name", ""))
                    self._step(str(b.get("id")), name.rsplit("__", 1)[-1], b.get("input"), "searched the web" if name == "WebSearch" else "")
        elif kind == "user" and not m.get("parent_tool_use_id"):
            content = (m.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_result":
                    self._stepped(b.get("tool_use_id", ""), bool(b.get("is_error")), _words(b.get("content")))
        elif kind == "result":
            self.ended = True
            self._sid(m.get("session_id"))
            if m.get("is_error"):
                self.failed = str(m.get("result") or " ".join(map(str, m.get("errors") or [])) or m.get("subtype") or "an error")[:600]

    def _piece(self, e: dict) -> None:
        kind = e.get("type")
        if kind == "message_start":
            self.now = (e.get("message") or {}).get("id") or ""
        elif kind == "content_block_start" and (e.get("content_block") or {}).get("type") == "text":
            self._begin()
            self.streamed.add(self.now)
        elif kind == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta" and self.text is not None:
            self._more(e["delta"].get("text", ""))
        elif kind == "content_block_stop":
            self.close()


class AntigravityTurn(Turn):
    EAGER = "mcp_%s_" % agentdefs.SERVER
    HARMLESS = ("ask_question", "list_resources", "call_mcp_tool")      # of its own: they reach nothing but ModTrap's tools, which are looked at below

    def __init__(self, chat, kind: Kind, web: bool) -> None:
        super().__init__(chat, kind)
        self.web = web
        self.at: object = None                      # the step whose text is being written

    def take(self, m: dict) -> None:
        kind = m.get("event")
        if kind == "init":
            self._sid(m.get("conversation_id"))
            had = (m.get("init") or {}).get("tools")
            own = [str(t) for t in had if not str(t).startswith("mcp_") and not self._may(str(t))] if isinstance(had, list) else []
            if own:                                 # it was to have none: what shuts them did not hold, so it is not let begin
                self.foreign = "came with tools of its own (%s)" % ", ".join(own[:6])[:200]
        elif kind == "step_update":
            self._update(m.get("step_update") or {})
        elif kind == "result":
            r = m.get("result") or {}
            self.close()
            self.ended = True
            self._sid(r.get("conversation_id"))
            if r.get("status") != "SUCCESS":
                self.failed = str(r.get("error") or "it ended as %s" % r.get("status"))[:600]
                self.refused = self.kind.refuses(self.failed)
            elif not self.spoke and str(r.get("response") or "").strip():
                self._whole(str(r["response"]).strip())

    def _may(self, name: str) -> bool:
        return name in self.HARMLESS or name == "search_web" and self.web

    def _update(self, s: dict) -> None:
        what, at, done = s.get("step_type"), str(s.get("step_index")), s.get("state") == "DONE"
        if what == "agent_response":
            if at != self.at:
                self.close()
                self.at = at
            if s.get("text_delta"):
                self._more(str(s["text_delta"]))
            if done:
                self.close()
        elif what == "tool":
            self.close()
            info = s.get("tool_info") if isinstance(s.get("tool_info"), dict) else {}
            name, given = str(s.get("tool_name") or info.get("name") or ""), info.get("parameters")
            given = given if isinstance(given, dict) else {}
            ours = name.startswith(self.EAGER)
            short = name[len(self.EAGER):] if ours else name
            if name == "call_mcp_tool" and given.get("ServerName") == agentdefs.SERVER:
                ours, short, given = True, str(given.get("ToolName") or ""), given.get("Arguments")
            error = info.get("error")
            # As it begins: once it is done, what it read is out. A call to a server is waited for until it says to which.
            wrong = not ours and not error and (bool(given) or done if name == "call_mcp_tool" else not self._may(name))
            if at not in self.tools and (given or done or wrong):      # its words come with what it was given
                self._step(at, short, given, "" if ours else "searched the web" if name == "search_web" else "wanted to use %s" % (name or "a tool"))
            if done:
                said = str(error.get("message") or error.get("type") or "an error") if isinstance(error, dict) else str(error or "")
                self._stepped(at, bool(error), said)
            if wrong:
                self.foreign = "went for a tool of its own (%s)" % (name[:60] or "one without a name")


def _words(content: object) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict)) if isinstance(content, list) else ""


__all__ = ["Antigravity", "ClaudeCode", "GUIDE", "LEVELS", "agy_signed_in", "bridge", "find_antigravity", "find_claude", "make", "read_models", "signed_in", "terminal_command", "work_folder"]
