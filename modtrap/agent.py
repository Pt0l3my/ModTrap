"""What stands between Claude Code and ModTrap (MT111 to MT114, DESIGN§63 and DESIGN§65): a tool asked for by name,
the owner's Allow for whatever acts, and everything that leaves cleaned first.

- Off until the owner switches it on (`agent_on`): until then every call is refused.
- What a tool answers leaves this PC for Anthropic, through the owner's own Claude account. So every answer has the
  folders, the account's name, this PC's name, addresses, keys and passwords taken out (`Clean`), and is cut to a size.
  What the owner writes in the Chat tab is cleaned the same way (chat.py).
- What changes the modlist, starts a program or asks a site is shown on the page in ModTrap's own words, made from
  ModTrap's own plan, and waits there for Allow or Refuse. The words that Claude gives for it are shown as Claude's.
"""

from __future__ import annotations

import base64
import getpass
import ipaddress
import json
import os
import platform
import re
import secrets
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Callable

from . import agentdefs, getting, logbook, lookup, paths, savelog, shelf, works, workshop
from .server import Bad

log = logbook.get("chat")
MOST = 45_000                           # characters of one answer: Claude Code puts longer ones aside in a file
ASK_WAIT = 15 * 60.0                    # seconds an ask waits for the owner
ASK_LOOK = 0.5                          # and how often it is looked whether the one who asked is still there
ASKS_KEPT = 30
WORDS_MOST = 4000                       # characters of an answer in the owner's own words


TALKS = ("chat", "mission")             # ModTrap's own conversations; a call with neither is from the owner's own window


class Picture:
    """A tool's answer that is a picture, with some words about it. It goes as it is: the owner saw it first (MT128)."""

    def __init__(self, words: str, data: bytes, kind: str) -> None:
        self.words, self.data, self.kind = words, data, kind


class ToolError(Exception):
    """The tool could not do it; the text says why, for Claude to read."""


# --- taking private things out -------------------------------------------------------------------------------------

SECRET = "<secret left out>"
_NAMED = re.compile(r"""(?ix)
    ( ["']? [\w.\-]* (?: api[_\-\ ]?key | secret | passw(?:or)?d | passphrase | auth[_\-]?token | access[_\-]?token | refresh[_\-]?token | bearer | authori[sz]ation | credential s? | \b token ) [\w.\-]* (?<! \.es[pml] ) ["']?
      \s* [:=] \s* )
    ( "(?:[^"\\]|\\.){4,}" | '[^']{4,}' | (?! (?:true|false|null|none|yes|no|\d{1,7}) \b ) [^\s"',;{}\[\]<>]{6,} (?:[ ][^\s"',;{}\[\]<>]{16,})? )""")
# The two slow looks are made only where one of these stands: every text they could find anything in has one.
_MAY_NAME = re.compile(r"(?i)key|secret|passw|passphrase|token|bearer|authori|credential")
_MAY_FOUR = re.compile(r"\d\.\d{1,3}\.\d")
_SHAPED = re.compile(r"""(?x) \b (?: sk-[A-Za-z0-9_\-]{16,} | gh[pousr]_[A-Za-z0-9]{20,} | github_pat_[A-Za-z0-9_]{20,} | AIza[A-Za-z0-9_\-]{30,} | hf_[A-Za-z0-9]{20,} | xox[abps]-[A-Za-z0-9\-]{10,}
    | AKIA[A-Z0-9]{16} | eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]* ) """)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9+/_\-.=]{12,}")
_MAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")
_WEB_LOGIN = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^\s/@:]+:[^\s/@]+@")
_WEB_NUMBER = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)(?!127\.0\.0\.1\b)(\d{1,3}(?:\.\d{1,3}){3})(?=[:/\s\"']|$)")
_NEAR = re.compile(r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254)\.\d{1,3}\.\d{1,3}(?![\d.])")
_STEAM = re.compile(r"\b7656119\d{10}\b")
# Addresses on the internet. Four numbers alone are as likely a version, so there a word before them or a port after them
# has to say so; and an IPv6 address is only looked for in the ranges in use (2..., 3..., fc00 to feff).
_PART = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
_FOUR = r"(?!127\.|0\.0\.0\.0|255\.255\.255\.255)" + _PART + r"(?:\." + _PART + r"){3}(?![\w.]*\w)"
_TOLD = re.compile(r"((?:(?i:host(?:name)?|server|address|addr|endpoint|connect(?:ed|ing|ion)?|peer|client|gateway|dns|proxy|remote|listen(?:ing)?|bind|ping)|(?<![A-Za-z])[iI][pP]|(?<=[a-z])IP)"
                   r"(?:v4)?(?![a-z])[\"']?[ \t]*(?:(?:to|on|at|is|from|with|address|ip|IP)[ \t]+){0,2}[=:(\[\"' \t]{0,4})" + _FOUR)
_PORT = re.compile(r"(?<![\w.])" + _FOUR + r"(?=:\d{2,5}\b)")
_SIX = re.compile(r"(?<![\w:.])(?:::ffff:[\d.]{7,15}|(?:[23][0-9a-f]{3}|f[c-f][0-9a-f]{2}):[0-9a-f:]{2,34}(?:\d{1,3}(?:\.\d{1,3}){3})?)(?:%\w{1,15})?(?!:?\w)", re.IGNORECASE)
_CARD = re.compile(r"(?<![\w:-])(?=[\d:-]{0,16}[a-f])[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}(?![\w:-])", re.IGNORECASE)      # a network card's own number
# Account names that are everyday words, or everyone's in Skyrim: taken out of paths only.
_ANYONE = {"user", "users", "admin", "administrator", "owner", "player", "guest", "default", "public", "home", "root", "windows", "skyrim", "steam", "game", "games", "gamer", "gaming", "test",
           "microsoft", "desktop", "laptop", "computer", "modding", "modder", "mods", "dragon", "dragonborn", "dovahkiin", "nord", "serana", "lydia", "inigo"}
# First names that are parts of ordinary words and of names in code (fMaxCount, normal, province): taken out where they
# stand apart, never from within a word. "<user>ince" in place of "province" would tell the name, not hide it.
_IN_WORDS = set("""ada adele alan albert alden alice allan allen amber andre andrew angel ann anna anton art arturo autumn barton bart basil bella ben bert bette bill blake blanche bob boris brain brandi brook
    carol carrie cat chance chase chris christ christi clare clark clay cliff cole colin collin crystal cyril dale dan darin darwin david dawn dean dell derek dick dolly dominic don drew dylan earl ed elise ella ellis
    ember emery emory eric erica erick ester eva eve faith felix fidel flora forest francis frank fred gene george georgia german glen grace grant guy hank harry heath helen henri holly homer hope hunter ian iris isabel
    ivy jack jacob jade jan jasper jean jen jess jewel jim joe john josh joy jules julia julian june ken kevin kim king kit lamar lance lane lara lauren lee leigh leon leona les lily linda lisa logan loren louis luke
    major mandy marc marcel maria marin marina mark marsh marsha marshall martin marty mary mason mat matt max may melody mercy merle mia mike miles misty mitch monte nat nathan nick nolan nor nora norma numbers olive
    olivia oscar pam paris pat pearl peg penny pete peter philip pierce ralph randal randi randy ray raven red reed rex ricardo rich rick ricky rita rob robert robin rocco rock rocky rod roman ron rose ross row roy royal
    ruby russel rusty ruth ryan sal sally sam sandy shari shelly sky smith sol sonny sophia stan star stella stephen sterling steve sue ted teri terri terry theo tim tina titan tom toni tonia tony tracy traci tyler
    val vance victor vince viola violet wade wanda ward warren wayne wes will young""".split())


def _forms(user: str, home: str) -> list[str]:
    """What the account is known by: its name, the name of its folder (the two can differ), the name without its accents
    or without the number at its end, and the parts of a name of several words."""
    out: list[str] = []
    for name in (user, re.split(r"[\\/]+", home.rstrip("\\/"))[-1]):
        name = name.strip()
        parts = [p for p in re.split(r"[\s._\-]+", name) if p]
        stem = re.sub(r"\d+$", "", name)
        few = [p for p in parts if p.lower() not in _IN_WORDS] if len(parts) > 1 else []
        for f in (name, *few, stem if len(stem) >= 4 and stem.lower() not in _IN_WORDS else ""):
            for g in (f, unicodedata.normalize("NFKD", f).encode("ascii", "ignore").decode()):
                if len(g) >= 3 and g.lower() not in _ANYONE and not g.isdigit() and g.lower() not in [x.lower() for x in out]:
                    out.append(g)
    return sorted(out, key=len, reverse=True)


class Clean:
    """Takes secrets, addresses, the account's name, the PC's name and the owner's folders (savelog.Cleaner) out of what
    leaves.

    The account's name goes wherever it can be told to be one: apart from other letters (NAME_backup.esp, NAME2), at the
    hump of a joined word (NAMEPatch), and, from five letters on, at either end of a longer word (namepatch). That holds in
    the names of mods and plugins too: `back` finds the real one again when Claude gives it back."""

    def __init__(self, folders: dict[str, str | None], computer: str | None = None, home: str | None = None, user: str | None = None) -> None:
        self.folders = savelog.Cleaner(folders, home=home, user=user)
        if user is None:
            try:
                user = getpass.getuser()
            except Exception:
                user = ""
        forms = _forms(user, os.path.expanduser("~") if home is None else home)
        self.user = forms[0] if user not in forms and forms else user
        spaced = [r"[\s._\-]*".join(re.escape(p) for p in re.split(r"[\s._\-]+", f) if p) for f in forms]
        self._user = re.compile("|".join(spaced), re.IGNORECASE) if spaced else None
        self.computer = platform.node() if computer is None else computer
        self._computer = re.compile(r"(?<![^\W_])" + re.escape(self.computer) + r"(?![^\W_])", re.IGNORECASE) if len(self.computer) >= 5 else None
        self._done: dict[str, str] = {}                 # short texts already cleaned: a modlist's records say the same names over and over

    @staticmethod
    def _name(m: re.Match) -> str:
        s, i, j, name = m.string, m.start(), m.end(), m.group(0)
        before, after = s[i - 1:i], s[j:j + 1]
        # In a FormID or an address a name of a to f only (Ada, Abe) is a number.
        number = re.fullmatch(r"[a-fA-F]+", name) is not None
        left, right = (not (x.isalpha() or number and x.isdigit()) for x in (before, after))
        if name.lower() in _IN_WORDS or number:         # max_count is no name; Max_patch and "Max" are
            joined = any(x == "_" or x.isdigit() for x in (before, after))
            return "<user>" if left and right and (name[0].isupper() or not joined) else name
        if left and right:
            return "<user>"
        hump = left or (before.islower() and name[0].isupper())
        ends = right or (after.isupper() and (name[-1].islower() or s[j + 1:j + 2].islower()))
        return "<user>" if hump and ends or len(name) >= 5 and (left or right) else name

    def text(self, s: str) -> str:
        """The text cleaned; one that cannot be cleaned is left out, not passed through."""
        got = self._done.get(s)
        if got is None:
            try:
                got = self._text(s)
            except Exception:
                return savelog.LEFT_OUT
            if len(s) <= 200 and len(self._done) < 100_000:
                self._done[s] = got
        return got

    def _text(self, s: str) -> str:
        s = _WEB_LOGIN.sub(r"\1", s)
        s = _SHAPED.sub(SECRET, s)
        s = _BEARER.sub(r"\1 " + SECRET, s)
        if _MAY_NAME.search(s):
            s = _NAMED.sub(lambda m: m.group(1) + (m.group(2)[0] + SECRET + m.group(2)[0] if m.group(2)[0] in "\"'" else SECRET), s)
        s = _MAIL.sub("<address>", s)
        s = _WEB_NUMBER.sub(r"\1<address>", s)
        s = _NEAR.sub("<address>", s)
        if _MAY_FOUR.search(s):
            s = _TOLD.sub(r"\1<address>", s)
        s = _PORT.sub("<address>", s)
        s = _SIX.sub(self._six, s)
        s = _CARD.sub("<address>", s)
        s = _STEAM.sub("<account>", s)
        if self._computer is not None:
            s = self._computer.sub("<computer>", s)
        s = self.folders.text(s)
        return self._user.sub(self._name, s) if self._user is not None else s

    @staticmethod
    def _six(m: re.Match) -> str:
        said = m.group(0)
        end = ":" if said.endswith(":") and not said.endswith("::") else ""        # "from ADDRESS: timed out"
        try:
            ipaddress.IPv6Address(said[:len(said) - len(end)].partition("%")[0])
        except ValueError:
            return said
        return "<address>" + end

    def back(self, v: object, known: Callable[[], list[str]] = list) -> object:
        """What Claude gives, with the real name in place of <user> and <computer>. One of `known` that Claude read under
        that very name is meant; else the account's name is put in as it is."""
        if isinstance(v, list):
            return [self.back(x, known) for x in v]
        if isinstance(v, dict):
            return {k: self.back(x, known) for k, x in v.items()}
        if not isinstance(v, str) or not ("<user>" in v or "<computer>" in v):
            return v
        meant = {k.casefold(): k for k in known() if self.text(k).casefold() == v.strip().casefold()}
        if len(meant) > 1:
            raise ToolError("%d things here read “%s” once the owner's name is taken out of theirs. Ask the owner which is meant, or name it by something else." % (len(meant), v))
        return next(iter(meant.values())) if meant else v.replace("<user>", self.user).replace("<computer>", self.computer)

    def value(self, v: object, depth: int = 0) -> object:
        if isinstance(v, str):
            return self.text(v)
        if depth > 60:
            return savelog.LEFT_OUT
        if isinstance(v, (list, tuple)):
            return [self.value(x, depth + 1) for x in v]
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                k = str(k)
                # A key's name says what its value is, where the two stand apart in a parsed file.
                named = isinstance(x, str) and len(x) >= 4 and _NAMED.search("%s: \"%s\"" % (k, "x" * 12))
                out[self.text(k)] = SECRET if named else self.value(x, depth + 1)
            return out
        return v


def folders_of(api) -> dict[str, str | None]:
    """The owner's folders, by the names that stand for them (as "Save this session" has them)."""
    out: dict[str, str | None] = {"<modlist>": api.folder or None, "<modtrap>": str(paths.home()), "<temp>": tempfile.gettempdir()}
    m = api.model
    if m is not None:
        inst = m.instance
        out.update({"<game>": str(inst.game_dir) if inst.game_dir else None, "<mods>": str(inst.mods_dir), "<overwrite>": str(inst.overwrite_dir),
                    "<profiles>": str(inst.profiles_dir), "<downloads>": str(inst.downloads_dir) if inst.downloads_dir else None})
    return out


def told(value: object) -> str:
    """An answer as text: a text as it is, anything else as compact JSON; cut where it is too long to be read."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > MOST:
        text = text[:MOST] + "\n[cut here: %d of %d characters. Ask for less: a find, a smaller limit, an offset or a start.]" % (MOST, len(text))
    return text


# --- the owner's Allow -----------------------------------------------------------------------------------------------

class Asks:
    """What waits for the owner's word, and what became of what waited."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: list[dict] = []
        self._events: dict[str, threading.Event] = {}
        self.wait = ASK_WAIT                    # shorter in tests
        self.late: Callable[[dict], None] | None = None     # told of a kept question's answer that nobody waits for any more (mission.py)

    def ask(self, title: str, lines: list[str], warnings: list[dict], why: str, button: str = "Allow", lists: bool = False, gone: Callable[[], bool] | None = None,
            kind: str = "allow", talk: str = "", keep: bool = False, wait: float | None = None, **more) -> dict:
        """Shows an ask and waits for the answer. The row that comes back has the state: allowed, refused, late, stopped,
        or left (`gone` says that the one who asked is no longer there to be answered: then nothing is done, even
        where Allow was pressed at that moment). `lists`: it changes MO2's lists, which needs MO2 closed; the page says so
        and greys Allow while it is open. Every line and warning goes to the page, what is bad first: an Allow covers
        all of it, so all of it can be read.

        `kind`: "allow"; "question", with `options` [{"label", "note"}], `many`, `words` (MT131): the row then comes back
        "answered", with `answer` {"picked": [labels], "words"}; "plan", the plan of a mission, answered on its page. `talk` is
        the conversation that asks. With `keep` a question stays when the time is up: the row comes back "later", and `late`
        is told when it is answered. `wait`: how many seconds, where it is not the usual time."""
        row = {"id": secrets.token_hex(6), "when": time.time(), "title": title, "lines": list(lines), "warnings": sorted(warnings, key=lambda w: w["level"] != "bad"),
               "why": why, "button": button, "lists": lists, "state": "waiting", "result": "", "kind": kind, "talk": talk, **more}
        event = threading.Event()
        with self._lock:
            self._rows = [r for r in self._rows if r["state"] == "waiting"] + [r for r in self._rows if r["state"] != "waiting"][-ASKS_KEPT:]
            self._rows.append(row)
            self._events[row["id"]] = event
        log.info("Claude Code asks: %s. It waits for Allow or Refuse on the Chat tab", title)
        end, left = time.monotonic() + (self.wait if wait is None else wait), False
        while not event.wait(max(0.0, min(ASK_LOOK, end - time.monotonic()))) and time.monotonic() < end and not left:
            left = gone is not None and gone()
        left = left or gone is not None and gone()
        with self._lock:
            self._events.pop(row["id"], None)
            if left and row["state"] in ("waiting", "allowed"):
                row["state"] = "left"
            elif row["state"] == "waiting" and keep:
                return dict(row, state="later")             # the row itself goes on waiting
            elif row["state"] == "waiting":
                row["state"] = "late"
        if row["state"] in ("late", "left"):
            log.info("%s “%s”: nothing was done", "nobody answered" if row["state"] == "late" else "Claude Code gave up waiting for", title)
        return row

    def decide(self, ask_id: object, allow: object) -> dict:
        with self._lock:
            row = next((r for r in self._rows if r["id"] == ask_id), None)
            if row is None or row["state"] != "waiting":
                raise Bad("that is not waiting any more")
            if not isinstance(allow, bool) or row["kind"] != "allow":
                raise Bad("allow or refuse was not said")
            row["state"] = "allowed" if allow else "refused"
            event = self._events.get(row["id"])
        log.info("you %s: %s", "allowed" if allow else "refused", row["title"])
        if event is not None:
            event.set()
        return dict(row)

    def answer(self, ask_id: object, picked: object, words: object = "") -> dict:
        """The owner's answer to a question: the labels they pressed, and their own words."""
        with self._lock:
            row = next((r for r in self._rows if r["id"] == ask_id and r["kind"] != "allow"), None)
            if row is None or row["state"] != "waiting":
                raise Bad("that is not waiting any more")
            labels = [o["label"] for o in row.get("options", [])]
            picked = picked if isinstance(picked, list) else []
            words = words.strip()[:WORDS_MOST] if isinstance(words, str) else ""
            if any(p not in labels for p in picked) or len(picked) > 1 and not row.get("many") or words and not row.get("words", True):
                raise Bad("that is not one of the answers")
            if row["kind"] == "question" and not picked and not words:
                raise Bad("choose an answer, or write one")
            row.update(state="answered", answer={"picked": [x for x in labels if x in picked], "words": words})
            row["result"] = "; ".join([*row["answer"]["picked"], *([words[:200]] if words else [])])
            event = self._events.get(row["id"])
        log.info("you answered: %s", row["title"][:160])
        if event is not None:
            event.set()
        elif self.late is not None:
            self.late(dict(row))
        return dict(row)

    def take_back(self, talk: str, kind: str = "") -> None:
        """What a conversation still asks is no longer asked."""
        with self._lock:
            for r in self._rows:
                if r["state"] == "waiting" and r["talk"] == talk and (not kind or r["kind"] == kind):
                    r["state"] = "stopped"
                    if r["id"] in self._events:
                        self._events[r["id"]].set()

    def done(self, row: dict, state: str, result: str) -> None:
        with self._lock:
            row["state"], row["result"] = state, result[:600]

    def stop(self, talk: str | None = None) -> None:
        """Whatever waits is let go, with nothing done; of one conversation only, where it is named. What the owner's own Claude
        Code window asks goes with the Chat's."""
        with self._lock:
            for r in self._rows:
                if r["state"] == "waiting" and (talk is None or (r["talk"] or "chat") == talk):
                    r["state"] = "stopped"
                    if r["id"] in self._events:
                        self._events[r["id"]].set()

    def waiting(self, talk: str | None = None) -> int:
        """How many wait; of one conversation only, where it is named (the owner's own window counts to the Chat)."""
        with self._lock:
            return sum(r["state"] == "waiting" and (talk is None or (r["talk"] or "chat") == talk) for r in self._rows)

    def brief(self) -> list[list[str]]:
        """What waits, for the page's round: [id, kind, conversation]."""
        with self._lock:
            return [[r["id"], r["kind"], r["talk"] or "chat"] for r in self._rows if r["state"] == "waiting"]

    def public(self) -> list[dict]:
        """As the page shows them; of one that is answered, only what became of it."""
        with self._lock:
            return [dict(r) if r["state"] == "waiting" else {k: r[k] for k in ("id", "when", "title", "state", "result", "kind", "talk")} for r in self._rows]


# --- the tools by name -----------------------------------------------------------------------------------------------

class Agent:
    def __init__(self, api) -> None:
        self.api = api
        self.asks = Asks()
        self.workshop = workshop.Workshop()
        self.shelf = shelf.Shelf(lambda: self._folder("chat-files"))    # the files Claude makes for the owner
        self.given = shelf.Given(lambda: self._folder("chat-given"))    # and those the owner gives Claude to read (MT127)
        self.memo: dict = {}                    # logs and files already read, by path, size and time
        self.acting = threading.Lock()          # one change at a time
        self.here = threading.local()           # .gone: whether the one who asked on this thread is still there
        self.last = 0.0                         # when a tool was last called, from anywhere
        self.works = works.Works()              # one long piece of work at a time (MT132)
        self.look = lookup.Lookup(lambda: api.updating.net, paths.home)      # Nexus, GitHub and the plugin hub, asked when Claude asks
        self.getting = getting.Getting(api, self.look)                                  # mods that are not in the modlist yet

    def place(self) -> tuple[str, str]:
        """Which modlist's session and which profile is open: what is asked for one is not done to another."""
        s = self.api.session
        return (s.id if s is not None else "", (self.api.profile or "").casefold())

    def _folder(self, name: str) -> Path | None:
        s = self.api.session
        return self.api.store.dir(s.id) / name if s is not None else None

    def on(self) -> bool:
        return bool(self.api.settings().get("agent_on"))

    def clean(self) -> Clean:
        return Clean(folders_of(self.api))

    def _named(self) -> list[str]:
        m = self.api.model
        return [r["name"] for r in self.given.rows()] + ([] if m is None else [x.name for x in m.instance.mods] + [r.name for r in m.plugins.values()])

    def _meant(self, args: dict) -> dict:
        """What Claude gives, with the owner's real names put back where they stood (`Clean.back`), but for what goes out to a site."""
        clean = self.clean()
        return {k: v if k in agentdefs.LEAVES else [self._meant(x) if isinstance(x, dict) else clean.back(x, self._named) for x in v] if isinstance(v, list) else clean.back(v, self._named) for k, v in args.items()}

    def call(self, body: dict, gone: Callable[[], bool] | None = None) -> dict:
        """One tool, as the bridge asks for it: {"tool", "args"} -> {"text", "error"}, and "image" for a picture. `gone` says whether the bridge has
        hung up meanwhile: an ask it can no longer be answered about is taken back."""
        from . import agenttools, agentwork
        self.here.gone = gone
        self.here.talk = body.get("talk") if body.get("talk") in TALKS else ""
        self.here.place = self.place()
        if not self.on():
            return {"text": "ModTrap's tools for Claude Code are switched off. The owner switches them on in ModTrap, on its Chat tab.", "error": True}
        name, args = body.get("tool"), body.get("args")
        tool = agentdefs.BY_NAME.get(name) if isinstance(name, str) else None
        if tool is None or not isinstance(args, dict):
            return {"text": "ModTrap has no tool of that name", "error": True}
        if self.here.talk == "mission" and self.api.missions.astray():
            self.api.missions.pause(self.api.missions.astray())
        if self.here.talk == "mission" and not self.api.missions.at_work():
            return {"text": "The owner has paused or stopped the job. Do nothing more: end your answer.", "error": True}
        self.last = time.time()
        try:
            args = _checked(tool, args)
            if name not in agentdefs.AS_WRITTEN:
                args = self._meant(args)
            got, error = (agenttools.HANDLERS.get(name) or agentwork.HANDLERS[name])(self, args), False
        except (ToolError, Bad, shelf.Refused, workshop.Refused, lookup.Refused) as e:
            got, error = str(e), True
        except Exception as e:
            log.error("the tool “%s” failed: %s", name, logbook.why(e))
            got, error = "the tool failed: %s" % logbook.why(e), True
        if self.here.talk == "mission":                         # what the owner wrote meanwhile goes along (MT129)
            heard = self.api.missions.heard()
            if heard and not isinstance(got, Picture):
                got = told(got) + heard
        clean, image = self.clean(), None
        if isinstance(got, Picture):
            got, image = got.words, {"data": base64.b64encode(got.data).decode("ascii"), "mimeType": got.kind}
        text = told(clean.text(got) if isinstance(got, str) else clean.value(got))
        if tool["acts"] or error:
            log.info("Claude Code %s%s%s", tool["label"], " (%s)" % args["do"] if isinstance(args.get("do"), str) else "", ": " + text[:160].splitlines()[0] if error and text else "")
        return {"text": text, "error": error, **({"image": image} if image else {})}


def _checked(tool: dict, args: dict) -> dict:
    """The arguments as the tool's own schema has them; ToolError where they are not."""
    props = tool["schema"]["properties"]
    for k in tool["schema"]["required"]:
        if k not in args:
            raise ToolError("“%s” is needed" % k)
    out = {}
    for k, v in args.items():
        p = props.get(k)
        if p is None:
            raise ToolError("there is no “%s” to give; there is: %s" % (str(k)[:40], ", ".join(props) or "nothing"))
        if v is None:
            continue
        kind = p["type"]
        if kind == "integer" and isinstance(v, str) and re.fullmatch(r"-?\d{1,9}", v):
            v = int(v)
        if kind == "boolean" and v in ("true", "false"):
            v = v == "true"
        if kind == "array" and isinstance(v, str):
            v = [v]
        rows = kind == "array" and p["items"].get("type") == "object"
        good = {"string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool), "boolean": isinstance(v, bool),
                "array": isinstance(v, list) and len(v) <= 500 and (all(isinstance(x, dict) for x in v) if rows else all(isinstance(x, str) and 0 < len(x) <= 300 for x in v))}[kind]
        if good and rows:
            v = [_checked({"schema": p["items"]}, x) for x in v]
        if not good:
            raise ToolError("“%s” is to be %s" % (k, {"string": "a text", "integer": "a whole number", "boolean": "true or false", "array": "a list of %s" % ("objects" if rows else "names")}[kind]))
        if "enum" in p and v not in p["enum"]:
            raise ToolError("“%s” is one of: %s" % (k, ", ".join(p["enum"])))
        out[k] = v
    return out


__all__ = ["Agent", "Asks", "Clean", "Picture", "ToolError", "folders_of", "told"]
