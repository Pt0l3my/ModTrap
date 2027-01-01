"""Getting a mod that is not in the modlist yet, for Claude (MT132, DESIGN§79): from Nexus or from a release at GitHub, to the
point where it is unpacked and ready to install.

A file is never fetched twice: one that is on the PC already is used, known by its name and records (MT126). ModTrap fetches it
itself where the site lets a program do that: a release at GitHub, and Nexus with the key of a paying account. Else the download
is the owner's press: its page is opened by their click, and the watch for downloads takes the file when it is whole (MT42).
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from . import downloads, logbook, lookup, paths, secret, updates, updating
from .server import Bad

log = logbook.get("getting")
ROWS = 120
KEY = "new mod "                        # what the watch knows such a download by: no mod's name begins so


class Getting:
    def __init__(self, api, look: lookup.Lookup) -> None:
        self.api, self.look = api, look
        self._lock = threading.RLock()
        self.came: Callable[[dict], None] | None = None     # told when a download the owner had to press for is here (mission.py)
        self.rows: dict[str, dict] = {}     # by id: {"id", "source", "name", "state", "text", "page", "staged", ...}

    def public(self) -> list[dict]:
        with self._lock:
            return [{k: r[k] for k in ("id", "source", "name", "file", "state", "text", "page", "staged", "size")} for r in self.rows.values()]

    def one(self, ident: str) -> dict:
        r = self.rows.get(ident) or next((r for r in self.rows.values() if r["source"].lower() == ident.lower() or r["staged"] == ident), None)
        if r is None:
            raise Bad("there is no download %s" % ident[:60])
        return r

    def waiting(self, talk: str | None = None) -> list[dict]:
        """Those that stand until the owner presses on the site's page; of one conversation only, where it is named."""
        with self._lock:
            return [r for r in self.rows.values() if r["state"] in ("press", "coming") and (talk is None or r["_talk"] == talk)]

    def give_up(self, talk: str) -> None:
        """Nobody waits any more for what this conversation asked for and the owner has not pressed for."""
        for row in self.waiting(talk):
            self.api.updating.stop_waiting(KEY + row["id"])
            row.update(state="failed", text="no longer waited for")

    # --- which file ------------------------------------------------------------------------------------------------------

    def _nexus(self, number: int, file: str) -> dict:
        files = self.look.files(number)
        mine = [f for f in files if str(f["file"]) == file] if file else [f for f in files if f["main_one"]] or [f for f in files if f["kind"] == "main"]
        if len(mine) != 1:
            raise Bad("%s: say which with file=<number>. There is: %s" % ("that file is not on offer" if file else "the page has %d main files and marks none as the one" % len(mine),
                                                                      "; ".join("%d “%s” %s (%s, %s)" % (f["file"], f["name"], f["version"], f["kind"], f["date"]) for f in files[:25]) or "nothing"))
        f = mine[0]
        name = f["_uri"].rsplit("/", 1)[-1] if updates.ARCHIVE.search(f["_uri"]) else ""
        return {"host": "nexus", "game": lookup.GAME, "mod_id": number, "file_id": f["file"], "version": f["version"], "label": f["name"], "size": f["size"], "code": f["_code"], "time": f["_time"], "name": name,
                "url": "", "page": "https://www.nexusmods.com/%s/mods/%d?tab=files&file_id=%d" % (lookup.GAME, number, f["file"])}

    def _github(self, repo: str, file: str) -> dict:
        got = self.look.repo(repo)
        releases = got["releases"]
        if not releases:
            raise Bad("“%s” has no release to fetch a file from" % repo)
        full = [r for r in releases if not r.get("pre")] or releases
        found = [(r, f) for r in (releases if file else full[:1]) for f in r["files"] if updates.ARCHIVE.search(f["name"]) and (not file or f["name"].lower() == file.lower())]
        if not found or not file and len(found) > 1:
            raise Bad("%s: say which with file=<its name>. There is: %s" % ("no such archive is in its newest releases" if not found else "the release has several archives",
                                                                       "; ".join("%s (%s, %d KB)" % (f["name"], r["tag"], f["size"] // 1024) for r in releases for f in r["files"])[:1500] or "nothing"))
        r, f = found[0]
        return {"host": "github", "game": "", "mod_id": 0, "file_id": 0, "version": r["tag"], "label": "", "size": f["size"], "code": "", "time": 0, "name": f["name"], "url": f["_url"], "page": "https://github.com/%s/releases" % got["repository"],
                "repo": got["repository"]}

    # --- the fetching -------------------------------------------------------------------------------------------------------

    def begin(self, source: str, file: str = "", called: str = "", replaces: str = "", talk: str = "") -> dict:
        """Starts getting one; the row tells how it stands. Another ask for the same file gives the row there is. `replaces`: the
        mod of the modlist it is a newer version of."""
        m = self.api._need()
        kind, _, what = source.partition(":")
        kind = kind.lower()
        if kind == "hub":
            p = self.look.plugin(what)
            if not p["mod"]:
                raise Bad("“%s” is no mod of its own: it is installed in the game, on SkyrimNet's own page (Content Library). Put it on the plan as something for the owner to do" % p["title"])
            if not p["source"]:
                raise Bad("“%s” is not at Nexus or GitHub, so ModTrap cannot fetch it. Its page: %s" % (p["title"], p["link"]))
            called = called or p["title"].strip()
            kind, _, what = p["source"].partition(":")
        if kind == "nexus" and re.fullmatch(r"\d{1,9}", what):
            want = self._nexus(int(what), file)
        elif kind == "github" and re.fullmatch(r"[\w.-]{1,80}/[\w.-]{1,120}", what):
            want = self._github(what, file)
        else:
            raise Bad("a source is nexus:<number>, github:<owner>/<repository> or hub:<id>")
        with self._lock:
            same = next((r for r in self.rows.values() if r["_want"]["page"] == want["page"] and r["_want"]["name"] == want["name"] and r["state"] not in ("failed", "installed")), None)
            if same is not None:
                return same
            row = {"id": secrets.token_hex(3), "source": "%s:%s" % (kind, what), "name": called or want["label"] or want["name"], "file": want["label"] or want["name"], "state": "asking", "text": "", "page": want["page"], "staged": "",
                   "size": want["size"], "_want": want, "_for": replaces, "_pressed": False, "_talk": talk}
            for old in [k for k, r in self.rows.items() if r["state"] in ("failed", "installed")][:max(0, len(self.rows) - ROWS)]:
                del self.rows[old]
            self.rows[row["id"]] = row
        here = None
        try:
            here = self.api.updater._on_this_pc(m, want)
        except Exception as e:
            log.warn("whether the file is on this PC could not be told: %s", logbook.why(e))
        if here is not None:
            self._take(row, self.api.stage_where_it_lies(here["path"], here["name"], row["_for"], want["version"], self._meta(want)))
            return row
        if kind == "github":
            threading.Thread(target=self._fetch, args=(row, want["url"]), name="get", daemon=True).start()
            return row
        key = secret.read(updating.KEY)
        if key and self.api.updating.premium is None:
            self.api.updating._account()
        if key and self.api.updating.premium:
            threading.Thread(target=self._fetch, args=(row, ""), name="get", daemon=True).start()
        else:
            row.update(state="press", text="waits for you to press the download button on its page")
        return row

    def _meta(self, want: dict) -> dict:
        """What the mod's own record gets to say of where it came from."""
        if want["host"] == "github":
            return {"url": "https://github.com/" + want["repo"], "version": want["version"]}
        return {"mod_id": want["mod_id"], "file_id": want["file_id"], "version": want["version"], "game": self.api._source_said({"mod_id": want["mod_id"]}).get("game", "")}

    def _take(self, row: dict, staged: dict) -> None:
        row.update(state="unpacking", text="", staged=staged["id"])
        threading.Thread(target=self._unpacked, args=(row,), name="get-unpack", daemon=True).start()

    def _unpacked(self, row: dict) -> None:
        end = time.monotonic() + 3600
        while time.monotonic() < end:
            rec = self.api._staged.get(row["staged"])
            if rec is None:
                row.update(state="failed", text="it was taken off ModTrap's list")
                return
            if rec["state"] not in ("copying", "unpacking"):
                row.update(state={"ready": "ready", "installer": "questions", "installed": "installed"}.get(rec["state"], "failed"), text=rec.get("note") or "")
                if row["_pressed"] and self.came is not None:
                    self.came(row)
                return
            time.sleep(0.2)
        row.update(state="failed", text="it could not be unpacked in time")

    def _fetch(self, row: dict, url: str) -> None:
        want, up = row["_want"], self.api.updating
        row.update(state="fetching", text="")
        try:
            if not url:
                url, why = updates.nexus_link(secret.read(updating.KEY), up.net, want["game"], want["mod_id"], want["file_id"])
                if not url:
                    if "Premium" in why:
                        up.premium = False
                        row.update(state="press", text="waits for you to press the download button on its page")
                        return
                    raise updates.Refused(why)
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", want["name"] or "%s-%d-%s.7z" % (want["label"], want["mod_id"], want["version"].replace(".", "-")))[:180]
            to = paths.home() / "fetched" / row["id"]
            to.mkdir(parents=True, exist_ok=True)

            def progress(done: int, total: int) -> None:
                row["text"] = "%d of %d MB" % (done // 1048576, total // 1048576) if total else "%d MB" % (done // 1048576)
            up.net.download(url, to / name, progress)
            log.info("fetched “%s” from %s", name, "Nexus" if want["host"] == "nexus" else "GitHub")
            self._take(row, self.api.stage_fetched(to / name, name, row["_for"], want["version"], self._meta(want)))
        except Exception as e:
            why = str(e) if e.__class__.__name__ in ("Bad", "Refused") else logbook.why(e)
            log.warn("“%s” was not fetched: %s", row["name"], why)
            row.update(state="failed", text=why)

    def pressed(self, ident: str) -> dict:
        """The owner pressed for its page: from now on the watch looks for the file. {"open": the page}."""
        row = self.one(ident)
        if row["state"] not in ("press", "coming"):
            raise Bad("that download waits for nothing")
        want, up = row["_want"], self.api.updating
        up._ctx = (self.api._need(), self.api.updater.arrived)
        up.fetching.pop(KEY + row["id"], None)
        up._expect({"mod": KEY + row["id"], "host": "nexus", "mod_id": want["mod_id"], "game": want["game"], "archive": "", "files": [], "url": ""},
                   {"file_id": want["file_id"], "file_name": want["name"], "file": want["label"], "time": want["time"], "size": want["size"], "code": want["code"], "newest": want["version"]})
        row["_pressed"] = True
        row.update(state="coming", text="press the download button on its page; ModTrap takes the file when it is whole")
        threading.Thread(target=self._await, args=(row,), name="get-wait", daemon=True).start()
        return {"open": want["page"]}

    def _await(self, row: dict) -> None:
        """Tells how a download comes in, until it is here or is no longer waited for."""
        up = self.api.updating
        while row["state"] == "coming":
            w = up.waiting.get(KEY + row["id"])
            if w is None:
                time.sleep(1.0)
                if row["state"] == "coming":
                    row.update(state="press", text=(up.fetching.get(KEY + row["id"]) or {}).get("error") or "the download did not come: open its page again")
                return
            if w.get("saw"):
                row["text"] = w["saw"]
            time.sleep(0.5)

    def mine(self, name: str) -> bool:
        return name.startswith(KEY) and name[len(KEY):] in self.rows

    def arrived(self, path: Path, as_name: str, name: str, version: str) -> dict:
        """The watch has the file."""
        row = self.rows[name[len(KEY):]]
        want, m = row["_want"], self.api._need()
        if m.instance.downloads_dir is not None and Path(path).parent == m.instance.downloads_dir:
            rec = downloads.refer(Path(path), want, "downloaded through MO2, used from MO2's downloads folder")
        else:
            rec = self.api.updater._keep(Path(path), as_name, want, "downloaded in your browser")
        got = self.api.stage_where_it_lies(downloads.path_of(rec), rec.get("file") or as_name, row["_for"], version, self._meta(want))
        self._take(row, got)
        return got

    def drop(self, ident: str) -> None:
        row = self.one(ident)
        self.api.updating.stop_waiting(KEY + row["id"])
        with self._lock:
            self.rows.pop(row["id"], None)
        if row["state"] in ("press", "coming") and self.came is not None:
            row.update(state="failed", text="left out")
            self.came(row)


__all__ = ["Getting", "KEY"]
