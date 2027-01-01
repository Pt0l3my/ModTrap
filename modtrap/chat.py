"""The Chat tab (MT111, DESIGN§63): the owner's own Claude Code, run by ModTrap for each message.

ModTrap keeps no key and no login, and speaks with no server for this: it starts the `claude` program the owner has
installed and is signed in to, gives it the message on its standard input, and reads what it writes, a JSON
message to a line. The conversation goes on by the session id Claude Code itself gives.

What that Claude Code may do is set by how it is started: none of its own tools (no files, no commands, no web, unless
the owner switches the web search on), only ModTrap's, through the bridge (mcp.py); whatever else it might want is
denied. It runs in an empty folder of ModTrap's own, and is given no instructions file, memory or connector of the owner's.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import agent as agent_mod, agentdefs, agenttools, crashpage, knowncrashes, logbook, mcp, paths, shelf, version
from .server import Bad

log = logbook.get("chat")
MODELS = ("", "opus", "sonnet", "haiku")            # Claude Code's own short names; "" is what it uses by itself
KEPT = 400                                          # rows of a chat kept
SAID_MOST = 20_000
GIVEN_WITH = 20                                     # files that go with one message
SILENT_MOST = 30 * 60.0                             # an answer with no word for so long is ended (an ask waits 15 minutes)
# What the User guide shows and the owner types or opens themself (Anthropic's own pages, read 2026-12-24: MT123). The page
# holds no address of the web, so these are handed to it.
GUIDE = {"install": "irm https://claude.ai/install.ps1 | iex", "login": "claude auth login", "about": "https://code.claude.com/docs/en/setup"}
STATUS_WAIT = 25.0                                  # how long it is waited for Claude Code to say whether it is signed in
FILE = "chat.json"
LOGIN = "Claude Code is not signed in on this PC. Open a terminal (Windows: PowerShell), run claude once and sign in there; then send this again."


def find_claude() -> tuple[list[str], str]:
    """How the owner's Claude Code is started: (its command, "") or ([], why not)."""
    home = Path(os.path.expanduser("~"))
    names = ["claude.exe", "claude"] if sys.platform == "win32" else ["claude"]
    for n in names:
        hit = shutil.which(n)
        if hit and Path(hit).suffix.lower() not in (".cmd", ".bat", ".ps1"):
            return [hit], ""
    for p in (home / ".local" / "bin" / names[0], home / ".claude" / "local" / names[0]):
        if p.is_file():
            return [str(p)], ""
    # Installed with npm on Windows there is a claude.cmd: a script of the command window, which reads its arguments
    # by rules of its own. The program it stands for is started instead.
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


def _env() -> dict:
    """What Claude Code is started with: this program's own surroundings, less what would tell it that it runs in another
    Claude Code, or where another program's Python keeps its modules."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "PYTHONPATH"))}


def signed_in(cmd: list[str]) -> bool | None:
    """Whether Claude Code says that it is signed in; None when it does not say. Its answer names the account too: the yes
    or no is all that is taken from it, and nothing of it is kept, logged or shown (MT123)."""
    more: dict = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
    try:
        got = subprocess.run([*cmd, "auth", "status"], cwd=str(work_folder()), env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=STATUS_WAIT, **more)
        said = json.loads(got.stdout.decode("utf-8", "replace"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    yes = said.get("loggedIn") if isinstance(said, dict) else None
    return yes if isinstance(yes, bool) else None


def work_folder() -> Path:
    """The empty folder Claude Code runs in. It names that folder to the model by itself, so on Windows it is one whose
    path does not hold the account's name; where that cannot be made, one in ModTrap's own folder."""
    if sys.platform == "win32" and os.environ.get("ProgramData"):
        shared = Path(os.environ["ProgramData"]) / "ModTrap" / "chat"
        try:
            shared.mkdir(parents=True, exist_ok=True)
            if not any(shared.iterdir()):
                return shared
        except OSError:
            pass
    own = paths.home() / "chat" / "empty"
    own.mkdir(parents=True, exist_ok=True)
    return own


def bridge(talk: str = "") -> dict:
    """The bridge as Claude Code is told to start it; `talk` names the conversation of ModTrap's own it is for."""
    env = {"PYTHONPATH": str(version.ROOT.parent), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if talk:
        env[mcp.IN_CHAT] = talk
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


class Chat:
    NAME = "chat"                                   # which conversation this is, for the tools it calls (agent.py)

    def __init__(self, api, agent: agent_mod.Agent) -> None:
        self.api, self.agent = api, agent
        self._lock = threading.RLock()
        self.rows: list[dict] = []                  # {"id", "rev", "who", "text", ...}: what the page shows
        self.rev = 0
        self.epoch = 0                              # goes up when the rows are others than before (another session, a new chat)
        self.sid = ""                               # Claude Code's own id of the conversation
        self.model = ""
        self._for: str | None = None                # the ModTrap session these rows belong to
        self.proc: subprocess.Popen | None = None
        self.going = False
        self._stopped = False
        self._found: tuple[list[str], str] | None = None
        self.finder = find_claude                   # both replaced in tests
        self.asker = signed_in

    # --- the rows ------------------------------------------------------------------------------------------------------

    def _add(self, who: str, text: str = "", **more) -> dict:
        with self._lock:
            self.rev += 1
            row = {"id": self.rev, "rev": self.rev, "who": who, "text": text, "t": time.strftime("%H:%M"), **more}
            self.rows.append(row)
            if len(self.rows) > KEPT:
                del self.rows[:len(self.rows) - KEPT]
            return row

    def share(self, files: list[dict], note: str) -> bool:
        """Files Claude made, put into the conversation that goes; False where none goes (it was asked from the owner's own
        Claude Code window)."""
        with self._lock:
            if self.going:
                self._add("file", note, files=[dict(f) for f in files])
            return self.going

    def _change(self, row: dict, **what) -> None:
        with self._lock:
            self.rev += 1
            row.update(what, rev=self.rev)

    def instructions(self) -> str:
        """What Claude is told before the first message."""
        return agentdefs.CHAT

    def ended(self, turn: "_Turn", why: str) -> None:
        """An answer has ended: `why` says what went wrong, "" for nothing. Nothing waits on it here."""

    def _file(self) -> Path | None:
        return self.api.store.dir(self._for) / FILE if self._for else None

    def _keep(self) -> None:
        f = self._file()
        if f is None:
            return
        with self._lock:
            data = {"sid": self.sid, "model": self.model, "rows": [{k: v for k, v in r.items() if k != "rev"} for r in self.rows]}
        try:
            paths.write_atomic(f, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            log.warn("the chat could not be saved: %s", logbook.why(e))

    def _follow(self) -> None:
        """The chat is the session's: another session in use brings its own. Not while an answer is going."""
        s = self.api.session
        sid = s.id if s is not None else None
        with self._lock:
            if self.going or sid == self._for:
                return
            self._for, self.rows, self.sid, self.epoch = sid, [], "", self.epoch + 1
            f = self._file()
            try:
                data = json.loads(f.read_text(encoding="utf-8")) if f is not None else {}
                self.sid = str(data.get("sid", ""))
                self.model = data.get("model") if data.get("model") in MODELS else ""
                for r in data.get("rows", [])[-KEPT:]:
                    self.rev += 1
                    self.rows.append(dict(r, id=self.rev, rev=self.rev))
            except (OSError, ValueError, TypeError, AttributeError):
                pass

    # --- what the page asks ------------------------------------------------------------------------------------------------

    def found(self, again: bool = False) -> tuple[list[str], str]:
        if self._found is None or again:
            self._found = self.finder()
        return self._found

    def guide(self) -> dict:
        return dict(GUIDE)

    def brief(self) -> dict:
        """What the page's round is told: whether something is going, and what waits for the owner."""
        with self._lock:
            return {"on": self.agent.on(), "going": self.going, "waiting": self.agent.asks.waiting("chat"), "rev": self.rev, "epoch": self.epoch}

    def public(self, after: int = 0) -> dict:
        self._follow()
        on = self.agent.on()
        cmd, why = self.found() if on else ([], "")
        with self._lock:
            out = {**self.brief(), "rows": [r for r in self.rows if r["rev"] > after], "model": self.model, "models": list(MODELS), "web": bool(self.api.settings().get("agent_web")),
                   "ready": bool(cmd), "why": why, "asks": [r for r in self.agent.asks.public() if r["talk"] != "mission"], "modlist": self.api.status == "ready", "talking": bool(self.sid)}
        try:
            out["workshop"] = self.agent.workshop.public()
        except OSError:
            out["workshop"] = None
        out["package"] = self.api._self_root() is not None
        out["notes"] = agenttools.notes_text(self.api) if on else ""
        out["known"] = knowncrashes.brief()
        out["files"], out["given"] = self.agent.shelf.rows(), self.agent.given.rows()
        return out

    def do(self, what: str, body: dict) -> tuple[dict, object]:
        """The page's own presses. (the answer, what to do after it is sent)"""
        after = None
        if what == "send":
            self.send(body.get("text"), body.get("files"))
        elif what == "stop":
            self.stop()
        elif what == "new":
            self.new()
        elif what == "look":
            self.found(True)
        elif what == "setup":                       # the User guide's own check, at a press, switched on or not
            cmd, why = self.found(True)
            return {"found": bool(cmd), "why": why, "signed": self.asker(cmd) if cmd else None}, None
        elif what == "terminal":
            return {"command": terminal_command()}, None
        elif what == "model":
            if body.get("model") not in MODELS:
                raise Bad("that is not a model that can be chosen here")
            self.model = body["model"]
            self._keep()
        elif what == "decide":
            self.agent.asks.decide(body.get("id"), body.get("allow"))
        elif what == "notes/clear":
            agenttools.notes_file(self.api).unlink(missing_ok=True)
        elif what in ("files/look", "files/delete"):
            return self.files(what, body), None
        elif what in ("known", "known/seen", "known/confirm", "known/forget"):
            return self.known(what, body), None
        elif what == "work/diff":
            return {"diff": self.agent.workshop.diff()}, None
        elif what == "work/discard":
            self.agent.workshop.discard()
            log.info("the change to ModTrap in the workshop was discarded")
        elif what == "work/apply":
            return self.put_in_place()
        else:
            raise Bad("that is not something the chat does")
        return self.brief(), after

    def files(self, what: str, body: dict) -> dict:
        """The files of the chat, for the page: those Claude made (MT125), or those given to it (MT127, `given`). One looked
        at, one deleted, or all of them."""
        given = body.get("given") is True
        here, words = (self.agent.given, "given to Claude") if given else (self.agent.shelf, "Claude made")
        try:
            if what == "files/look":
                return self._look(body.get("name"), body.get("inside")) if given else here.look(body.get("name"), body.get("inside"))
            if body.get("all") is True:
                log.info("the owner deleted the files %s: %d", words, here.forget_all())
            else:
                log.info("the owner deleted a file %s: %s", words, here.forget(body.get("name")))
        except shelf.Refused as e:
            raise Bad(str(e)) from None
        return self.brief()

    def _look(self, name: object, inside: object) -> dict:
        """A given file as Claude gets to read it: with the private parts taken out."""
        path = self.agent.given.path(name)
        inside = inside if isinstance(inside, str) else ""
        if self.agent.given.packed(path.name) and not inside:
            return self.agent.given.look(path.name)
        if self.agent.given.pictured(path.name):
            data, kind, _wide, _high = self.agent.given.picture(path.name)
            return {"name": path.name, "size": len(data), "picture": "data:%s;base64,%s" % (kind, base64.b64encode(data).decode("ascii"))}
        text, cut, _crash = agenttools.given_text(self.agent, path.name, inside)
        return {"name": path.name, "size": path.stat().st_size, "text": self.agent.clean().text(text[:shelf.SHOWN]), "cut": cut or len(text) > shelf.SHOWN}

    def give(self, name: str, length: int, stream, shown: bool = False) -> dict:
        """A file the owner drops on the chat, as its bytes (MT127). It is only kept: Claude is told of it with the message
        it goes with, and reads it with a tool of ModTrap's. `shown`: a picture, which the owner has seen on the page and given
        by a press of its own (MT128)."""
        if not self.agent.on():
            raise Bad("Claude Code is not switched on here yet")
        try:
            got = self.agent.given.take(name, length, stream, shown)
        except shelf.Refused as e:
            raise Bad(str(e)) from None
        log.info("the owner gave Claude a file: %s (%s bytes)", got["name"], format(got["size"], ","))
        return got

    def _given(self, names: object) -> list[dict]:
        """The files that go with a message, among those that are there."""
        if names is None:
            return []
        if not isinstance(names, list) or len(names) > GIVEN_WITH:
            raise Bad("at most %d files go with one message" % GIVEN_WITH)
        there = {r["name"]: r for r in self.agent.given.rows()}
        for n in names:
            if not isinstance(n, str) or n not in there:
                raise Bad("“%s” is no longer among the files given to Claude: take it off, or give it again" % str(n)[:80])
        return [there[n] for n in dict.fromkeys(names)]

    def _told_of(self, files: list[dict]) -> str:
        """What Claude is told of the files that go with a message. The names are the owner's words, so they are cleaned too."""
        given, lines = self.agent.given, []
        for r in files:
            try:
                kind = "an archive of %d files" % len(given.holds(r["name"])) if given.packed(r["name"]) else \
                    "a picture of %d × %d, for do=see" % given.picture(r["name"])[2:] if given.pictured(r["name"]) else "a text"
            except (OSError, shelf.Refused, *shelf.UNREADABLE):
                kind = "a file"
            lines.append("- “%s”: %s, %d KB" % (r["name"], kind, (r["size"] + 1023) // 1024))
        return "[ModTrap: with this message the owner gave you %s, to be read with given_files:\n%s]" % ("a file" if len(files) == 1 else "%d files" % len(files), "\n".join(lines))

    def file(self, name: object) -> Path:
        """Where a file Claude made stands, for the server to hand to the page."""
        try:
            return self.agent.shelf.path(name)
        except shelf.Refused as e:
            raise Bad(str(e)) from None

    def known(self, what: str, body: dict) -> dict:
        """The list of known crashes for the page (MT119). It is there with Claude Code switched off too."""
        try:
            if what == "known/confirm":
                if not isinstance(body.get("yes"), bool):
                    raise Bad("yes or no was not said")
                e = knowncrashes.confirm(body.get("id"), body["yes"])
                log.info("the fix of a known crash was %s: “%s”", "confirmed" if e["confirmed"] else "opened again", e["title"])
            elif what == "known/forget":
                log.info("a known crash was forgotten: “%s”", knowncrashes.forget(body.get("id"))["title"])
            rows = knowncrashes.entries()
        except knowncrashes.Refused as e:
            raise Bad(str(e)) from None
        if what == "known/seen":                            # apart from the list: the first look through many crash logs takes a while
            got = crashpage.look(self.api)
            return {"seen": got["seen"], "logs": got["logs"]}
        return {"known": crashpage.known_rows(rows)}

    def put_in_place(self) -> tuple[dict, object]:
        """The workshop's change, put in as an update of ModTrap's own (MT58, MT115), at the owner's press."""
        from . import workshop
        root = self.api._self_root()
        if root is None:
            raise Bad("this ModTrap runs from its source folder: copy the change and apply it there")
        if self.going:
            raise Bad("Claude is still at work; let it end, or stop it, first")
        import secrets
        ident = secrets.token_hex(6)
        target = paths.home() / "updates" / "incoming" / (ident + ".zip")
        try:
            new = self.agent.workshop.pack(target, root)
        except (workshop.Refused, OSError) as e:
            target.unlink(missing_ok=True)
            raise Bad(str(e) if isinstance(e, workshop.Refused) else logbook.why(e)) from None
        log.info("putting Claude's change to ModTrap in place, as version %s", new)
        self._add("note", "ModTrap's program is being changed to version %s, with Claude's change in it. The version before is kept aside." % new)
        self._keep()
        return self.api.self_apply({"id": ident})

    def new(self) -> None:
        with self._lock:
            if self.going:
                raise Bad("Claude is still answering: stop it first")
            self.rows, self.sid = [], ""
            self.epoch += 1
            self.rev += 1
        self._keep()

    # --- one message and its answer ------------------------------------------------------------------------------------------

    def command(self, folder: Path) -> list[str]:
        """How Claude Code is started for a message. The message itself is never on the command line."""
        cmd, why = self.found()
        if not cmd:
            raise Bad(why)
        web = bool(self.api.settings().get("agent_web"))
        folder = folder if self.NAME == "chat" else folder / self.NAME
        folder.mkdir(parents=True, exist_ok=True)
        paths.write_atomic(folder / "bridge.json", (json.dumps({"mcpServers": {agentdefs.SERVER: bridge(self.NAME)}}, indent=1) + "\n").encode("utf-8"))
        paths.write_atomic(folder / "instructions.md", self.instructions().encode("utf-8"))
        out = [*cmd, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--mcp-config", str(folder / "bridge.json"), "--strict-mcp-config",
               "--tools", "WebSearch" if web else "", "--allowedTools", "mcp__%s__*" % agentdefs.SERVER + (",WebSearch" if web else ""), "--permission-mode", "dontAsk",
               "--disable-slash-commands", "--setting-sources", "user", "--system-prompt-file", str(folder / "instructions.md")]
        if self.model:
            out += ["--model", self.model]
        if self.sid:
            out += ["--resume", self.sid]
        return out

    def send(self, text: object, names: object = None, shown: str | None = None) -> None:
        """One message to Claude. `shown` is for a message ModTrap itself sends: what stands in the conversation for it, or
        "" for nothing."""
        files = self._given(names)
        if not isinstance(text, str) or not text.strip() and not files:
            raise Bad("write something first")
        if len(text) > SAID_MOST:
            raise Bad("that is longer than one message can be (%d characters)" % SAID_MOST)
        if not self.agent.on():
            raise Bad("Claude Code is not switched on here yet")
        self._follow()
        with self._lock:
            if self.going:
                raise Bad("Claude is still answering: wait for it, or stop it")
            folder, work = paths.home() / "chat", work_folder()
            cmd = self.command(folder)
            env = _env()
            env.update(CLAUDE_CODE_DISABLE_ARTIFACT="1", ENABLE_CLAUDEAI_MCP_SERVERS="false", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_DISABLE_CLAUDE_MDS="1")
            more: dict = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {"start_new_session": True}
            try:
                proc = subprocess.Popen(cmd, cwd=str(work), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more)
            except OSError as e:
                raise Bad("Claude Code could not be started: %s" % logbook.why(e)) from None
            self.proc, self.going, self._stopped = proc, True, False
            text = text.strip()
            clean = self.agent.clean()
            sent = clean.text(text)
            if shown is None:
                self._add("you", text, **({"sent": sent} if sent != text else {}), **({"files": files} if files else {}))
            elif shown:
                self._add("note", shown)
            if files:
                sent = (sent + "\n\n" + clean.text(self._told_of(files))).strip()
        log.info("a message was handed to Claude Code (%d characters%s)", len(text), ", %d file(s) with it" % len(files) if files else "")
        threading.Thread(target=self._run, args=(proc, sent), name="chat", daemon=True).start()

    def _run(self, proc: subprocess.Popen, text: str) -> None:
        errors: list[str] = []
        heard = [time.monotonic()]

        def stderr() -> None:
            for line in iter(proc.stderr.readline, b""):
                if len(errors) < 40:
                    errors.append(line.decode("utf-8", "replace").strip()[:300])

        def watch() -> None:
            while proc.poll() is None:
                time.sleep(2.0)
                if time.monotonic() - heard[0] > SILENT_MOST:
                    log.warn("Claude Code said nothing for %d minutes: it is ended", SILENT_MOST // 60)
                    self._end(proc)
                    return
        listener = threading.Thread(target=stderr, name="chat-errors", daemon=True)
        listener.start()
        threading.Thread(target=watch, name="chat-watch", daemon=True).start()
        turn = _Turn(self)
        try:
            try:
                proc.stdin.write(text.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass                                       # it ended at once: what it said tells why
            for raw in iter(proc.stdout.readline, b""):
                heard[0] = time.monotonic()
                try:
                    turn.take(json.loads(raw.decode("utf-8")))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if turn.refused:                           # it would try ten times over some minutes: the login does not mend by that
                    self._end(proc)
                    break
            code = proc.wait(timeout=20)
            listener.join(5)
        except Exception as e:
            log.error("the chat stopped: %s", logbook.why(e))
            self._end(proc)
            code = -1
        finally:
            for f in (proc.stdout, proc.stderr):
                try:
                    f.close()
                except OSError:
                    pass
        self.agent.asks.stop(self.NAME) if self._stopped else None
        turn.close()
        why = "stopped" if self._stopped else ""
        if self._stopped:
            self._add("note", "Stopped.")
        elif not turn.ended or turn.failed:
            said = " ".join(x for x in [turn.failed if turn.failed != "error_during_execution" or not errors else "", *errors[-3:]] if x) or "it ended with code %s and said nothing" % code
            if self.sid and "no conversation found" in said.lower():
                self.sid = ""
                why = "Claude Code no longer has the earlier part of this conversation. Send your message again: it begins anew."
            else:
                why = LOGIN if turn.refused or _login(said) else "Claude Code could not answer: %s" % self.agent.clean().text(said)[:500]
            self._add("note", why, bad=True)
            log.warn("Claude Code gave no answer (code %s)", code)
        self._keep()                                        # before it is called done: whoever sees that finds it kept
        with self._lock:
            self.proc, self.going = None, False
            self.rev += 1
        try:
            self.ended(turn, why)
        except Exception as e:
            log.error("what follows an answer failed: %s", logbook.why(e))

    def _end(self, proc: subprocess.Popen) -> None:
        """Ends the Claude Code this chat started, and what that started (the bridge); nothing else."""
        if proc.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def stop(self) -> None:
        with self._lock:
            proc = self.proc
            self._stopped = self.going
        self.agent.asks.stop(self.NAME)
        if proc is not None:
            threading.Thread(target=self._end, args=(proc,), name="chat-end", daemon=True).start()

    def close(self) -> None:
        """ModTrap closes: the answer that is going ends with it."""
        with self._lock:
            proc, self._stopped = self.proc, True
        self.agent.asks.stop(self.NAME)
        if proc is not None:
            self._end(proc)


def _login(said: str) -> bool:
    low = said.lower()
    return any(x in low for x in ("not logged in", "/login", "invalid api key", "please run", "oauth token has expired", "authentication_error"))


class _Turn:
    """Reads what Claude Code writes for one message into the chat's rows."""

    def __init__(self, chat: Chat) -> None:
        self.chat = chat
        self.text: dict | None = None               # the row being written
        self.streamed: set[str] = set()             # messages whose text came piece by piece
        self.now = ""
        self.tools: dict[str, dict] = {}
        self.ended, self.failed = False, ""
        self.refused = False                        # the login was not taken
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
            if m.get("session_id"):
                self.chat.sid = str(m["session_id"])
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
                    self.chat._add("claude", b["text"])
                elif b.get("type") == "tool_use":
                    self._tool(b)
        elif kind == "user" and not m.get("parent_tool_use_id"):
            content = (m.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                row = self.tools.get(b.get("tool_use_id", "")) if b.get("type") == "tool_result" else None
                if row is not None:
                    self.chat._change(row, going=False, bad=bool(b.get("is_error")), text=_words(b.get("content"))[:300] if b.get("is_error") else "")
        elif kind == "result":
            self.ended = True
            if m.get("session_id"):
                self.chat.sid = str(m["session_id"])
            if m.get("is_error"):
                self.failed = str(m.get("result") or " ".join(map(str, m.get("errors") or [])) or m.get("subtype") or "an error")[:600]

    def _piece(self, e: dict) -> None:
        kind = e.get("type")
        if kind == "message_start":
            self.now = (e.get("message") or {}).get("id") or ""
        elif kind == "content_block_start" and (e.get("content_block") or {}).get("type") == "text":
            self.close()
            self.text = self.chat._add("claude", "", going=True)
            self.streamed.add(self.now)
        elif kind == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta" and self.text is not None:
            self.chat._change(self.text, text=self.text["text"] + e["delta"].get("text", ""))
        elif kind == "content_block_stop":
            self.close()

    def _tool(self, b: dict) -> None:
        name = str(b.get("name", ""))
        short = name.rsplit("__", 1)[-1]
        known = agentdefs.BY_NAME.get(short)
        given = b.get("input") if isinstance(b.get("input"), dict) else {}
        words = agentdefs.said(known, given.get("do")) if known else "searched the web" if name == "WebSearch" else name
        if (short, given.get("do")) in agentdefs.SAID:        # the words say it already
            given = {k: v for k, v in given.items() if k != "do"}
        if short in ("mission", "ask_owner"):                 # the page shows these themselves
            given = {}
        some = ", ".join("%s: %s" % (k, (", ".join(map(str, v)) if isinstance(v, list) else str(v)).replace("\n", " ")[:80]) for k, v in given.items() if k not in ("old", "new", "why", "cause", "fix", "note") and not (k == "text" and short == "make_files") and v not in ("", None))
        self.tools[str(b.get("id"))] = self.chat._add("tool", "", tool=words, given=some[:240], going=True)

    def close(self) -> None:
        if self.text is not None:
            if self.text["text"].strip():
                self.chat._change(self.text, going=False)
            else:
                with self.chat._lock:
                    self.chat.rows.remove(self.text)
            self.text = None


def _words(content: object) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict)) if isinstance(content, list) else ""


__all__ = ["Chat", "MODELS", "bridge", "find_claude", "terminal_command", "work_folder"]
