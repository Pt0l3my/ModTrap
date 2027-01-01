"""The workshop (MT115, DESIGN§66): a copy of ModTrap's own program in ModTrap's own folder, where Claude Code may
write a fix. The running program is never written to from here, and nothing written here is ever run from here.

What can happen to a change, each at the owner's own press: its text is copied, to be handed to whoever develops
ModTrap; or it is put in place: packed as a release file and put in by ModTrap's own update (MT58), which keeps the
version in use aside and puts it back when the new one does not start.

The version such a ModTrap has is a local one, with a fourth number (0.3.98.1): newer than the release it was made
from, older than the next, so that the next release file is still an update."""

from __future__ import annotations

import difflib
import json
import shutil
import threading
import time
import zipfile
from pathlib import Path

from . import paths, selfupdate, sweep, version

FILE_CAP = 1024 * 1024
KINDS = version.KINDS + (".md", ".txt")
# What keeps ModTrap safe: a change to one of these is pointed out before it is put in place.
GUARDS = ("agent.py", "agents.py", "agentwork.py", "private.py", "sweep.py", "agentdefs.py", "agenttools.py", "shelf.py", "chat.py", "chat.js", "mcp.py", "workshop.py", "server.py", "api.py", "secret.py", "savelog.py", "safe.py", "handover.py", "selfupdate.py", "changes.py",
          "listjob.py", "demaster.py", "__main__.py")


class Refused(Exception):
    """Not done; the text says why."""


class Workshop:
    def __init__(self, root: Path = version.ROOT, home: Path | None = None) -> None:
        self.root = root
        self.home = home
        self._lock = threading.RLock()
        self._seen: tuple[float, dict] | None = None

    @property
    def base(self) -> Path:
        return (self.home or paths.home()) / "workshop"

    @property
    def copy(self) -> Path:
        return self.base / "modtrap"

    # --- the copy ---------------------------------------------------------------------------------------------------

    def _files(self, root: Path) -> dict[str, Path]:
        out = {}
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if f.is_file() and "__pycache__" not in rel.split("/") and rel != version.RECORD:
                out[rel] = f
        return out

    def _made(self) -> dict:
        try:
            got = json.loads((self.base / "made.json").read_text(encoding="utf-8"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _differ(self) -> dict[str, str]:
        """What is not as in the program in use: file -> "changed", "new" or "gone"."""
        mine, theirs = self._files(self.copy), self._files(self.root)
        out = {}
        for rel in sorted(set(mine) | set(theirs)):
            if rel not in theirs:
                out[rel] = "new"
            elif rel not in mine:
                out[rel] = "gone"
            elif mine[rel].stat().st_size != theirs[rel].stat().st_size or mine[rel].read_bytes() != theirs[rel].read_bytes():
                out[rel] = "changed"
        return out

    def _open(self) -> None:
        """The copy is there, and is one of the program in use: made anew where it holds no change of its own."""
        here = version.code_mark(self.root)
        if self.copy.is_dir() and (self._made().get("mark") == here or self._differ() and self._made().get("touched")):
            return
        shutil.rmtree(self.base, ignore_errors=True)
        for rel, f in self._files(self.root).items():
            target = self.copy.joinpath(*rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, target)
        self._note(mark=here, version=version.recorded(self.root)[0], touched=False)

    def _note(self, **what) -> None:
        paths.write_atomic(self.base / "made.json", (json.dumps(dict(self._made(), **what), indent=1) + "\n").encode("utf-8"))
        self._seen = None

    def _at(self, rel: str) -> tuple[str, Path]:
        parts = [p for p in str(rel).replace("\\", "/").split("/") if p not in ("", ".")]
        if parts and parts[0].lower() == "modtrap" and len(parts) > 1:
            parts = parts[1:]
        if not parts or len(parts) > 6 or any(p == ".." or ":" in p or "\0" in p or p.startswith(".") for p in parts):
            raise Refused("that is not a file of ModTrap's program")
        name = "/".join(parts)
        if not name.lower().endswith(KINDS) or name == version.RECORD:
            raise Refused("only ModTrap's own text files can be worked on (%s), and its version is ModTrap's to write" % ", ".join(KINDS))
        return name, self.copy.joinpath(*parts)

    # --- reading and writing it --------------------------------------------------------------------------------------

    def files(self, find: str = "") -> list[str]:
        with self._lock:
            self._open()
            return ["%s (%d lines)" % (rel, f.read_bytes().count(b"\n") + 1) for rel, f in self._files(self.copy).items()
                    if rel.lower().endswith(KINDS) and find.lower() in rel.lower()]

    def text(self, rel: str) -> tuple[str, str]:
        with self._lock:
            self._open()
            name, path = self._at(rel)
            try:
                return name, path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                raise Refused("there is no such file in ModTrap's program: list them first") from None

    def search(self, text: str, limit: int = 80) -> list[str]:
        if len(text) < 2:
            raise Refused("say what to look for")
        out = []
        with self._lock:
            self._open()
            for rel, f in self._files(self.copy).items():
                if not rel.lower().endswith(KINDS):
                    continue
                for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if text.lower() in line.lower():
                        out.append("%s:%d: %s" % (rel, n, line.strip()[:220]))
                        if len(out) >= limit:
                            return out + ["(more: look for something narrower)"]
        return out

    def _put(self, path: Path, text: str) -> None:
        raw = text.replace("\r\n", "\n").encode("utf-8")
        if len(raw) > FILE_CAP:
            raise Refused("that is larger than a file of ModTrap's may be")
        if self._stale():
            raise Refused("this workshop was made from ModTrap %s and ModTrap is %s now: discard everything first, then make the change anew" % (self._made().get("version", "?"), version.recorded(self.root)[0]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        self._note(touched=True, when=time.time())

    def edit(self, rel: str, old: str, new: str) -> str:
        with self._lock:
            name, body = self.text(rel)
            body = body.replace("\r\n", "\n")
            old = old.replace("\r\n", "\n")
            n = body.count(old) if old else 0
            if n != 1:
                raise Refused("the text to replace stands %s in %s: give a piece that stands there exactly once" % ("nowhere" if n == 0 else "%d times" % n, name))
            self._put(self._at(rel)[1], body.replace(old, new, 1))
            return name

    def new(self, rel: str, text: str) -> str:
        with self._lock:
            self._open()
            name, path = self._at(rel)
            if path.exists():
                raise Refused("%s is there already: edit it" % name)
            self._put(path, text)
            return name

    def discard(self, rel: str = "") -> str:
        with self._lock:
            if not rel:
                shutil.rmtree(self.base, ignore_errors=True)
                self._seen = None
                return "everything"
            self._open()
            name, path = self._at(rel)
            theirs = self.root.joinpath(*name.split("/"))
            if theirs.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(theirs, path)
            else:
                path.unlink(missing_ok=True)
            self._note(touched=bool(self._differ()))
            return name

    # --- what the change is ------------------------------------------------------------------------------------------

    def _stale(self) -> bool:
        return self._made().get("mark") != version.code_mark(self.root)

    def diff(self) -> str:
        with self._lock:
            if not self.copy.is_dir():
                return ""
            out = []
            for rel, what in self._differ().items():
                if not rel.lower().endswith(KINDS):
                    out.append("%s: %s (not a text)\n" % (rel, what))
                    continue

                def of(root: Path) -> list[str]:
                    f = root.joinpath(*rel.split("/"))
                    return f.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines(keepends=True) if f.is_file() else []
                a, b = of(self.root), of(self.copy)
                out += [x if x.endswith("\n") else x + "\n" for x in difflib.unified_diff(a, b, "/dev/null" if what == "new" else "a/modtrap/" + rel, "/dev/null" if what == "gone" else "b/modtrap/" + rel)]
            return "".join(out)

    def check(self) -> dict:
        """Does what was changed read as what it is? The text is compiled, never run."""
        with self._lock:
            self._open()
            faults, unchecked = [], []
            changed = self._differ()
            for rel, what in changed.items():
                f = self.copy.joinpath(*rel.split("/"))
                if what == "gone":
                    continue
                try:
                    if rel.endswith(".py"):
                        compile(f.read_text(encoding="utf-8"), rel, "exec", dont_inherit=True)
                    elif rel.endswith(".json"):
                        json.loads(f.read_text(encoding="utf-8"))
                    elif rel.endswith((".js", ".html", ".css", ".pas")):
                        unchecked.append(rel)
                except (SyntaxError, ValueError) as e:
                    faults.append("%s: %s" % (rel, e))
            return {"changed": changed, "faults": faults, "not_checked": unchecked}

    def public(self) -> dict | None:
        """The change as the page shows it; None while there is none. Looked at anew every few seconds at most."""
        with self._lock:
            if not self._made().get("touched"):
                return None
            if self._seen is not None and time.monotonic() - self._seen[0] < 5:
                return self._seen[1]
            changed = self._differ()
            out = {"files": [{"file": k, "what": v} for k, v in changed.items()], "from": self._made().get("version", ""), "stale": self._stale(),
                   "guards": [k for k in changed if k.rsplit("/", 1)[-1] in GUARDS], "faults": self.check()["faults"],
                   "sends": ["%s, line %d: %s" % (r["where"], r["line"], r["shown"]) for r in sweep.sends(self.diff())][:20]} if changed else None     # what could send something out (MT136)
            self._seen = (time.monotonic(), out)
            return out

    # --- put in place, at the owner's press ----------------------------------------------------------------------------

    def next_version(self) -> str:
        now = version.recorded(self.root)[0]
        return version.raised(now) if now.count(".") > 2 else now + ".1"

    def pack(self, target: Path, package: Path) -> str:
        """The change as a release file at `target`, made of the package in use with this program in it. Its version."""
        with self._lock:
            found = self.check()
            if not found["changed"]:
                raise Refused("there is no change to put in place")
            if found["faults"]:
                raise Refused("the change does not compile: %s" % found["faults"][0])
            if self._stale():
                raise Refused("ModTrap was updated since this change was made: it is to be made anew on the version you have now")
            new = self.next_version()
            program = {rel: f.read_bytes() for rel, f in self._files(self.copy).items()}
            program[version.RECORD] = (json.dumps({"version": new, "mark": selfupdate._mark_of(program)}, indent=1) + "\n").encode("utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            lead = selfupdate.PROGRAM + "/"
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
                for rel, p in selfupdate._tree(package).items():
                    if not rel.startswith(lead) and not rel.endswith((".old", ".new")):
                        z.write(p, selfupdate.TOP + "/" + rel)
                for rel, data in sorted(program.items()):
                    z.writestr(selfupdate.TOP + "/" + lead + rel, data)
            selfupdate.read(target)
            return new


__all__ = ["GUARDS", "Refused", "Workshop"]
