"""The endpoints that change a modlist (DESIGN§8, DESIGN§16.8). Loaded only when ModTrap is started with
`--allow-changes`: without it this module is never imported and the page's "Add it" stays switched off (WHY§44).

What is here: the probe (DESIGN§9), which must pass before the rest works; adding the mods on the Install mods tab,
and taking them out again; and the demaster with its Revert. Each goes through the job modules, which keep the
rules: MO2 closed, the lists in the safe folder first, the result checked, any failure put back, everything in the
history.
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

import json

import shutil

from . import addjob, demaster, dryrun, history, instance, listjob, loadcheck, logbook, paths, places, plugin, plugingroups, probejob, profile, safe, sources
from . import process
from .adding import LAST
from .instance import fold
from .instance import fold as instance_fold
from .server import Bad

log = logbook.get("add")
TOOL_KEEP_FILES = 5000                 # a tool's output is kept for Revert up to this many files
TOOL_KEEP_BYTES = 1024 * 1024 * 1024   # and this much in all; a larger one is to be made again after a Revert

PATHS = ("/api/add/plan", "/api/add/run", "/api/add/revert", "/api/separator/add", "/api/transfer/place", "/api/steps/settings/fix",
         "/api/list/set", "/api/list/move", "/api/list/rename", "/api/list/uninstall", "/api/list/undo", "/api/list/plugins/set", "/api/list/plugins/move",
         "/api/list/plugins/group", "/api/demaster/plan", "/api/demaster/start", "/api/demaster/install", "/api/demaster/revert",
         "/api/demaster/drop", "/api/demaster/retire", "/api/demaster/places", "/api/demaster/purge", "/api/demaster/forget",
         "/api/jobs/clear", "/api/probe/start", "/api/probe/stop", "/api/probe/cleanup", "/api/probe/reset")


FORGOTTEN = "forgotten.json"          # in a demaster's folder: the owner said to forget it (MT108)
PURGE_WAIT = 600.0                    # seconds the purge waits for the modlist to be read again after a Revert


class Changes:
    PATHS = PATHS

    def __init__(self, api, require_probe: bool = True) -> None:
        self.api = api
        self._lock = threading.Lock()
        self.require_probe = require_probe              # DESIGN§9: no real job before the probe has passed
        self.probe: probejob.Probe | None = None
        self.dm: demaster.Demaster | None = None        # the demaster in hand, if any
        self.dm_state = ""                              # working, verified, installed, failed
        self._hashes: dict[tuple, str] = {}             # (path, size, time) -> sha256, for the stale check
        self._gap_memo: tuple = (None, [])              # what a reverted demaster's lists still lack, per state of the lists
        self.dm_message = ""
        self.dm_check: dict | None = None
        self._dm_thread: threading.Thread | None = None

    def busy(self) -> bool:
        return self.dm_state == "working" or (self.probe is not None and self.probe.state == "working")

    # --- the probe (DESIGN§9, WHY§47) --------------------------------------------------------------------------------

    def gate(self) -> str:
        """Why a real job is not allowed yet, or ""."""
        api = self.api
        if not self.require_probe:
            return ""
        if api.session is None or api.model is None:
            return "no modlist is open"
        return probejob.passed(api.store.dir(api.session.id), api.model.instance)

    def probe_start(self, body: dict) -> dict:
        self.api.wait_mo2_gone()                # a MO2 of ModTrap's own last run may still be leaving (WHY§67)
        api = self.api
        with self._lock:
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            if api._locked():
                raise Bad(api._locked())
            if self.closed() is not True:
                raise Bad("close MO2 first: the probe begins by writing its test mods into MO2's lists" if self.closed() is False
                          else "ModTrap cannot tell whether MO2 is open on this PC, so the probe cannot run here")
            base = self._jobs_dir()
            work = base / ("probe-" + time.strftime("%Y%m%d-%H%M%S"))
            n = 2
            while work.exists():
                work, n = base / ("probe-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), n)), n + 1
            work.mkdir(parents=True)
            pr = probejob.Probe(m, work, api.store.dir(api.session.id), launcher=api._launch, running=api.running,
                                closed=self.closed, poll=api.poll, read=api._cache.read, closer=api.closer,
                                presser=api.presser, settle=api.wait_mo2_gone)

            def ended() -> None:
                api.save_log()
                api.open(api.folder, api.profile or None, session=api.session)
            pr.on_end = ended
            self.probe = pr
        log.info("the probe starts: invented test plugins only; everything it changes it puts back")
        pr.start()
        return self.probe_public()

    def probe_stop(self, body: dict) -> dict:
        if self.probe is None:
            raise Bad("no probe is going")
        self.probe.stop()
        return self.probe_public()

    def probe_cleanup(self, body: dict) -> dict:
        api = self.api
        if self.probe is None or self.probe.state == "working":
            raise Bad("there is nothing of a probe to remove from here; the test mods can be removed in MO2")
        if self.closed() is not True:
            raise Bad("MO2 must be closed while ModTrap removes its test mods")
        left = self.probe.clean_up_again()
        api.open(api.folder, api.profile or None, session=api.session)
        return {"left": left}

    def probe_reset(self, body: dict) -> dict:
        """Forgets that the probe passed on this modlist (MT108), so that it is made again before the next real job.
        Its record is moved aside in the session's folder, never deleted. Nothing in the modlist changes."""
        api = self.api
        with self._lock:
            if api.session is None:
                raise Bad("no modlist is open")
            if self.probe is not None and self.probe.state == "working":
                raise Bad("the probe is running; wait for it to end")
            sdir = api.store.dir(api.session.id)
            kept = sdir / "probe.json"
            was = kept.is_file()
            if was:
                aside = sdir / ("probe-reset-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
                try:
                    os.replace(kept, aside)
                except OSError as e:
                    raise Bad("the probe's record could not be set aside: %s" % logbook.why(e)) from None
            self.probe = None
            history.History(sdir).add("probe reset", why="the owner asked", had=was)
            log.info("the probe's result was set aside%s: it is made again before the next demaster", "" if was else " (there was none)")
        return self.probe_public()

    def probe_public(self) -> dict:
        api = self.api
        out: dict = {"needed": self.require_probe, "reason": self.gate() if api.model is not None else "",
                     "state": "", "steps": [], "when": ""}
        if self.probe is not None:
            out.update(self.probe.public())
            return out
        if api.session is not None:
            try:
                with open(api.store.dir(api.session.id) / "probe.json", "rb") as f:
                    data = json.loads(f.read(4 * 1024 * 1024).decode("utf-8"))
                out.update(data.get("result", {}))
                out["when"] = data.get("when", "")
            except (OSError, ValueError, AttributeError):
                pass
        return out

    def closed(self) -> bool | None:
        """Is MO2 closed? None when it cannot be told; then nothing is changed."""
        return self.api.mo2_closed()            # this modlist's MO2; another modlist's does not count (WHY§58)

    def _jobs_dir(self) -> Path:
        s = self.api.session
        if s is None:
            raise Bad("there is no session to keep the job in")
        return self.api.store.dir(s.id) / "jobs"

    def _hidden(self) -> set[str]:
        """The finished jobs the owner cleared from the lists (WHY§67). Their folders, and the history of what
        ModTrap changed, stay."""
        try:
            with open(self._jobs_dir() / "hidden.json", "rb") as f:
                data = json.loads(f.read(4 * 1024 * 1024).decode("utf-8"))
            return {x for x in data if isinstance(x, str)}
        except (OSError, ValueError, Bad, TypeError):
            return set()

    def elsewhere(self, work: Path) -> str:
        """The profile a job was done in, where that is another one than is open now and it is still there; else "". A
        modlist's profiles have lists of their own (MT129): what was done to one is put back in that one. The job's safe folder
        says it, by where the lists it kept a copy of lie."""
        m = self.api.model
        if m is None:
            return ""
        kept = self.__dict__.setdefault("_of_profile", {})
        if work.name not in kept:
            try:
                lists = [Path(i["path"]) for i in safe.Safe(work / "safe").items if Path(i["path"]).name in addjob.LISTS]
            except (safe.Refused, KeyError, TypeError):
                lists = []
            if not lists:                       # a job that has kept no list (yet)
                return ""
            # A rename or an uninstall writes every profile's mod list; the plugins' lists are the one profile's.
            kept[work.name] = {p.parent for p in lists if p.name != "modlist.txt"} or {p.parent for p in lists}
        inst = m.instance
        if any(p.parent != inst.profiles_dir or fold(p.name) == fold(inst.profile) for p in kept[work.name]):
            return ""
        return next((p.name for p in sorted(kept[work.name]) if p.is_dir()), "")

    def _here_only(self, work: Path) -> None:
        other = self.elsewhere(work)
        if other:
            raise Bad("that was done in the profile “%s”, and “%s” is open: open that profile first, then it can be put back" % (other, self.api.model.instance.profile))

    def jobs(self) -> list[dict]:
        """The adds this session carried out, newest first. Read from the jobs' own folders. What a folder said is
        kept for as long as its files are as they were (WHY§155): several answers to the page ask for this list, and
        reading every job's plan back for each made every answer slower with each install."""
        try:
            base = self._jobs_dir()
        except Bad:
            return []
        try:
            folders = sorted((p for p in base.iterdir() if p.is_dir() and p.name.startswith("add-")), reverse=True)
        except OSError:
            return []
        hidden = self._hidden()
        kept = self.__dict__.setdefault("_jobs_memo", {})
        out, seen = [], set()
        for p in folders:
            if p.name in hidden:
                continue
            try:
                st = (p / "plan.json").stat()
                mark = (st.st_mtime_ns, st.st_size, (p / "added.json").is_file(), (p / "reverted.json").is_file())
            except OSError:
                continue
            seen.add(str(p))
            had = kept.get(str(p))
            if had is None or had[0] != mark:
                had = kept[str(p)] = (mark, addjob.AddJob.summary(p))
            if had[1] is not None:
                out.append(dict(had[1]))
        for gone in [k for k in kept if k not in seen]:
            del kept[gone]
        return out

    def _jobs_changed(self) -> None:
        self.__dict__.pop("_jobs_memo", None)

    def jobs_clear(self, body: dict) -> dict:
        """Takes the jobs that no longer stand (reverted, or failed) off the lists. A job that is still in place
        stays: its Revert needs it. Nothing is deleted, and the history of changes is not touched."""
        gone = [j["job"] for j in self.jobs() if j["state"] != "added"] + \
               [j["job"] for j in self.demaster_jobs() if j["state"] != "installed" and not j["unfinished"] and not j["left_behind"]]
        hidden = sorted(self._hidden() | set(gone))
        try:
            paths.write_atomic(self._jobs_dir() / "hidden.json", (json.dumps(hidden, indent=1) + "\n").encode("utf-8"))
        except OSError as e:
            raise Bad("the list could not be cleared: %s" % logbook.why(e)) from None
        self._jobs_changed()
        return {"cleared": len(gone)}

    def _planned(self, body: dict) -> tuple[object, addjob.Plan]:
        api = self.api
        m = api._need()
        if api._busy():
            raise Bad("something else is going; wait for it to end")
        if api._locked():
            raise Bad(api._locked())
        got = api.add(body)
        if got.get("looking") or got.get("unpacking"):
            raise Bad("ModTrap is still reading the mods; try again in a moment")
        if got.get("failed"):
            raise Bad(got["failed"])
        staged = {r["name"]: {"root": r["root"], "archive": r["archive"], "id": r["id"], "meta": r.get("meta") or {},
                              "keep_meta": r.get("source") == "transfer"}
                  for r in api._staged.values() if r["state"] == "ready" and r["id"] in body.get("staged", [])}
        try:
            return m, addjob.plan(m, got, staged)
        except addjob.Refused as e:
            raise Bad(str(e)) from None

    def plan(self, body: dict) -> dict:
        _m, p = self._planned(body)
        out = p.public()
        out["mo2_closed"] = self.closed()
        out["nothing"] = not p.plugins and all(x["enabled"] for x in p.mods)
        return out

    def run(self, body: dict) -> dict:
        self.api.wait_mo2_gone()                # a MO2 of ModTrap's own last run may still be leaving (WHY§67)
        api = self.api
        with self._lock:
            if self.gate():
                raise Bad(self.gate())
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            m, p = self._planned(body)
            base = self._jobs_dir()
            work = base / ("add-" + time.strftime("%Y%m%d-%H%M%S"))
            n = 2
            while work.exists():
                work, n = base / ("add-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), n)), n + 1
            job = addjob.AddJob(m.instance, m, p, work, api.store.dir(api.session.id), self.closed)
            log.info("adding %d mod(s) and %d plugin(s)", len(p.mods), len(p.plugins))
            try:
                done = job.run()
            except addjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
            finally:
                self._jobs_changed()
            names = {x["name"] for x in p.mods if x["staged"]}
            for rec in list(api._staged.values()):
                if rec["name"] in names and rec["state"] == "ready" and rec.get("source") == "transfer":
                    api.transfer_done(rec)             # a mod of another modlist (MT89): ModTrap's notes of it go with it
                    continue
                if rec["name"] in names and rec["state"] == "ready":
                    rec["state"] = "installed"
                    api._save_staged(rec)
                    api._choices_keep(rec)             # the answers its installer was given, for its next version (MT84)
            api._prune_staged()                    # the unpacked copies of the newest installs are kept, the older removed (MT81)
            for x in done["mods"]:
                log.info("  %s: enabled at priority %s", x["name"], x["priority"])
            for x in done["plugins"]:
                log.info("  %s: active at position %s", x["name"], x["position"])
            olds = [x["updates"] for x in p.mods if x.get("updates")] if api.settings().get("update_removes_old") and not api.in_copy() else []      # in a copied profile the mods are the other one's too (MT135)
        # The modlist is read as it now is. Where an older version is to be removed too (MT82), that reading is
        # waited for: the removal is planned on the modlist with the newer version in it.
        api.open(api.folder, api.profile or None, session=api.session, wait=bool(olds))
        out = {"job": work.name, "done": done}
        if olds:
            out["removed"] = self._remove_old(work, olds)
        return out

    REMOVED_NOTE = "removed.json"

    def _remove_old(self, add_work: Path, names: list[str]) -> dict:
        """After an update, the older version is taken out too (MT82, the owner's setting): through the uninstall
        of MT66, so that its folder is moved aside whole and nothing is deleted. Only an older version that is
        disabled now, and that no other profile has enabled, goes. The update's own job notes which uninstall this
        was, so that taking the update out again puts the older version back first. A removal that cannot be made
        is told and leaves the update as it stands: the older version is then disabled, as without the setting."""
        api = self.api
        out = {"mods": [], "kept": [], "job": ""}
        try:
            with self._lock:
                m, job = self._list_job()
                inst = m.instance
                going = []
                for n in names:
                    y = inst.mod(n)
                    if y is None or y.kind != "mod":
                        continue                                  # it is gone already
                    if y.enabled:
                        out["kept"].append({"mod": n, "why": "it is still enabled"})
                        continue
                    others = []
                    for other in inst.profiles:
                        if other == inst.profile:
                            continue
                        try:
                            rows = instance.parse_modlist(instance._decode(instance._read_bytes(inst.profiles_dir / other / "modlist.txt")))
                        except (OSError, instance.Unusable):
                            continue
                        if any(sign == "+" and instance.fold(name) == instance.fold(n) for sign, name in rows):
                            others.append(other)
                    if others:
                        out["kept"].append({"mod": n, "why": "the profile %s has it enabled" % ", ".join("“%s”" % o for o in others[:3])})
                        continue
                    going.append(n)
                if going:
                    rows = {r["mod"]: r for r in api._rows(m)}
                    original = {n for n in going if (rows.get(n) or {}).get("origin") == "list"}
                    log.info("removing the older version%s after the update: %s", "s" if len(going) > 1 else "", ", ".join(going))
                    job.uninstall(going, original)
                    out["mods"], out["job"] = going, job.dir.name
                    paths.write_atomic(add_work / self.REMOVED_NOTE, (json.dumps({"job": job.dir.name, "mods": going}) + "\n").encode("utf-8"))
        except (Bad, listjob.Refused, OSError) as e:
            why = str(e) if isinstance(e, (Bad, listjob.Refused)) else logbook.why(e)
            log.warn("the older version was not removed after the update: %s. It is disabled, and stays in the modlist.", why)
            out["kept"] += [{"mod": n, "why": why} for n in names if n not in out["mods"] and not any(k["mod"] == n for k in out["kept"])]
        for k in out["kept"]:
            log.info("  “%s”, the older version, stays in the modlist, disabled: %s", k["mod"], k["why"])
        if out["mods"]:
            api.open(api.folder, api.profile or None, session=api.session)
        return out

    def _old_back(self, add_name: str) -> list[str]:
        """Before an update is taken out again: the older version that was removed after it (MT82) is put back, by
        the undo of that uninstall. Returns the mods put back. Called without the lock."""
        api = self.api
        try:
            with open(self._jobs_dir() / add_name / self.REMOVED_NOTE, "rb") as f:
                note = json.loads(f.read(1024 * 1024).decode("utf-8"))
            name = note["job"]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        if not isinstance(name, str) or not re.fullmatch(r"list-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name):
            return []
        work = self._jobs_dir() / name
        was = listjob.ListJob.summary(work)
        if was is None or was["undone"]:
            return []                                   # the owner put it back already
        with self._lock:
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.status != "ready":
                raise Bad("the modlist is being read; try again in a moment")
            try:
                listjob.ListJob(m.instance, m, work, api.store.dir(api.session.id), self.closed).undo()
            except listjob.Refused as e:
                raise Bad("the older version, removed after the update, could not be put back: %s. The update stays as it is." % e) from None
            log.info("the older version removed after the update is back: %s", ", ".join(was["mods"]))
        api.open(api.folder, api.profile or None, session=api.session, wait=True)
        return list(was["mods"])

    def separator(self, body: dict) -> dict:
        """Adds a separator to MO2's mod list right below a mod or separator (MT55): an empty folder named
        "<name>_separator" in MO2's mods folder, which is how MO2 itself keeps a separator, and its line in the
        profile's list. It goes through the add job like any mod ModTrap puts in: the list is copied into the job's
        safe folder first, the result is read back and checked, the change is in the history, and "Uninstall" on
        Installed mods takes it out again."""
        self.api.wait_mo2_gone()
        api = self.api
        name, below = body.get("name"), body.get("below")
        if not isinstance(name, str) or not isinstance(below, str) or len(below) > 300:
            raise Bad("the separator's name did not arrive")
        name = re.sub(r"\s+", " ", name).strip()
        if name.lower().endswith("_separator"):
            name = name[:-len("_separator")].strip()
        if not name or len(name) > 100 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name[0] in "+-*#" or name.endswith("."):
            raise Bad("give the separator a name of up to 100 characters, without any of  < > : \" / \\ | ? *  and not beginning with + - * or #")
        full = name + "_separator"
        with self._lock:
            if self.gate():
                raise Bad(self.gate())
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            inst = m.instance
            target = inst.mod(below)
            if target is None or target.kind not in ("mod", "separator", "foreign"):
                raise Bad("that is not an entry of MO2's mod list a separator can go below")
            if inst.mod(full) is not None or (inst.mods_dir / full).exists():
                raise Bad("MO2 already has a separator called “%s”" % name)
            listed = sorted((y for y in inst.mods if y.kind in ("mod", "separator", "foreign")), key=lambda y: y.priority)
            i = next(k for k, y in enumerate(listed) if y.name == target.name)
            before = listed[i + 1].name if i + 1 < len(listed) else ""        # right below `below`: before what follows it
            base = self._jobs_dir()
            work = base / ("add-" + time.strftime("%Y%m%d-%H%M%S"))
            n = 2
            while work.exists():
                work, n = base / ("add-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), n)), n + 1
            empty = api._incoming() / ("separator-" + work.name)
            empty.mkdir(parents=True, exist_ok=True)
            pdir = inst.profiles_dir / inst.profile
            p = addjob.Plan(mods=[{"name": full, "before": before, "staged": True, "root": str(empty), "archive": "", "enabled": False, "meta": {},
                                   "updates": "", "replaces": "", "separator": True}],
                            lists={x: profile.checksum(pdir / x) for x in addjob.LISTS})
            job = addjob.AddJob(inst, m, p, work, api.store.dir(api.session.id), self.closed)
            log.info("adding the separator “%s” below “%s”", name, below)
            try:
                done = job.run()
            except addjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
            finally:
                self._jobs_changed()
        api.open(api.folder, api.profile or None, session=api.session)
        return {"job": work.name, "name": full, "priority": done["mods"][0]["priority"]}

    def transfer_place(self, body: dict) -> dict:
        """Separators and disabled mods of the other modlist (MT89): each copied in as it is, its own `meta.ini`
        with it, and listed at the place, a mod disabled as it was there. No plugin is touched and nothing is
        asked of what the mod needs: it is not enabled. One job, with its Revert. {"items": [names], "before"}."""
        api = self.api
        names, before = body.get("items"), body.get("before") or ""
        if not isinstance(names, list) or not names or len(names) > 200 or not all(isinstance(x, str) and 0 < len(x) <= 300 for x in names):
            raise Bad("what to transfer did not arrive")
        if not isinstance(before, str) or len(before) > 300:
            raise Bad("the place did not arrive")
        api.wait_mo2_gone()
        with self._lock:
            if self.gate():
                raise Bad(self.gate())
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            if api._locked():
                raise Bad(api._locked())
            src, src_key = api._other_inst()
            inst = m.instance
            place = ""
            if before and before != LAST:
                target = inst.mod(before)
                if target is None or target.kind not in ("mod", "separator", "foreign"):
                    raise Bad("that is not an entry of MO2's mod list a mod can be put before")
                place = target.name
            taken = api._names_taken()
            mods, skipped = [], []
            base = self._jobs_dir()
            work = base / ("add-" + time.strftime("%Y%m%d-%H%M%S"))
            n = 2
            while work.exists():
                work, n = base / ("add-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), n)), n + 1
            for name in names:
                mod = src.mod(name)
                if mod is None or mod.kind not in ("mod", "separator"):
                    skipped.append({"mod": name, "why": "it is not a mod or a separator of that modlist"})
                    continue
                if mod.kind == "mod" and mod.enabled:
                    skipped.append({"mod": mod.name, "why": "it is enabled there: it is installed like any mod, not only placed"})
                    continue
                if fold(mod.name) in taken or (inst.mods_dir / mod.name).exists():
                    skipped.append({"mod": mod.name, "why": "the open modlist already has %s of that name" % ("a separator" if mod.kind == "separator" else "a mod")})
                    continue
                root = mod.folder
                if root is None or not root.is_dir():
                    if mod.kind != "separator":
                        skipped.append({"mod": mod.name, "why": "its folder is not there"})
                        continue
                    root = api._incoming() / ("separator-%s-%d" % (work.name, len(mods)))      # a separator is a heading: an empty folder will do
                    root.mkdir(parents=True, exist_ok=True)
                taken.add(fold(mod.name))
                mods.append({"name": mod.name, "before": place, "staged": True, "root": str(root), "archive": "", "enabled": False, "meta": {},
                             "updates": "", "replaces": "", "keep_meta": True, "off": True, **({"separator": True} if mod.kind == "separator" else {})})      # a separator's line is written as MO2 writes it
            if not mods:
                return {"job": "", "placed": [], "skipped": skipped}
            pdir = inst.profiles_dir / inst.profile
            p = addjob.Plan(mods=mods, lists={x: profile.checksum(pdir / x) for x in addjob.LISTS})
            job = addjob.AddJob(inst, m, p, work, api.store.dir(api.session.id), self.closed)
            log.info("transfer: placing %d separator(s) and disabled mod(s) of another modlist", len(mods))
            try:
                done = job.run()
            except addjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
            finally:
                self._jobs_changed()
            for x in mods:
                api.transfer_notes(src_key, x["name"])
        api.open(api.folder, api.profile or None, session=api.session)
        return {"job": work.name, "placed": [x["name"] for x in done["mods"]], "skipped": skipped}

    # --- settings files of other mods: what was only for the mod, taken out (MT91) ------------------------------------

    SETTINGS_KEPT = "settings-before"

    def settings_fix(self, body: dict) -> dict:
        """Takes out of one settings file what it holds only for a mod the demaster in place took out: a section
        headed by the plugin's name, the part of a distributor's line that leaves the mod's things out, and, with
        `unsure`, a line of a file ModTrap does not read the layout of (`settingsfix`). The file is one the scanner
        found for these mods, never a path of the page's own; it lies in a mod's folder or Overwrite of this
        modlist, never in the game's. A copy of it as it was is kept with the demaster first, and the demaster's
        Revert puts it back. {"mods": [the library's mods], "path", "unsure"}."""
        from . import settingsfix, steps
        api = self.api
        mods, path, unsure = body.get("mods"), body.get("path"), body.get("unsure") is True
        if not isinstance(mods, list) or not mods or len(mods) > 50 or not all(isinstance(x, str) and x for x in mods):
            raise Bad("the ticked mods did not arrive")
        if not isinstance(path, str) or not path or len(path) > 1000:
            raise Bad("which file was not said")
        with self._lock:
            if self.gate():
                raise Bad(self.gate())
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api._locked():
                raise Bad(api._locked())
            work = self._placed()
            if work is None:
                raise Bad("no demaster is in place: a line is taken out of a settings file only once the mod is taken out")
            inst = m.instance
            picked = [inst.mod(n) for n in mods]
            if any(x is None or x.kind != "mod" for x in picked):
                raise Bad("one of the ticked mods is not a mod of this modlist")
            plugins = sorted({p for x in picked for p in x.plugins}, key=fold)
            still = [p for p in plugins if (r := m.row(p)) is not None and r.source is not None]
            if still:
                raise Bad("%s is still in the modlist: what a file says of it is taken out only once its mod is taken out" % still[0])
            # The files the scanner found for these mods in this reading of the modlist: kept from the steps' own look,
            # also while that look is being made anew after an edit just made.
            deep = next((v for k, v in api._deep.items() if k[0] == id(m) and k[1] == tuple(sorted(mods)) and v), None)
            known = self.__dict__.setdefault("_mentioned", {})
            mark = (id(m), tuple(sorted(mods)))
            if deep is not None:
                known.clear()
                known[mark] = {x["path"]: {"mod": x["mod"], "file": x["file"], "names": list(x.get("names") or [])}
                               for x in deep.get("mentions", []) if x.get("path")}
            hit = known.get(mark, {}).get(path)
            if hit is None:
                raise Bad("that file is not among the ones the scanner found naming these mods' plugins: press “Rescan to check” on the Steps tab")
            p = Path(path)
            src = inst.mod(hit["mod"])
            try:
                inside = src is not None and src.kind in ("mod", "overwrite") and src.folder is not None and p.resolve().is_relative_to(src.folder.resolve())
            except OSError:
                inside = False
            if not inside:
                raise Bad("that file lies in the game's own folder, or outside this modlist's mods: ModTrap changes no file there")
            shared = api.shared_with(hit["mod"])
            if shared:
                raise Bad("that file belongs to “%s”, which your profile “%s” uses as well: it is left as it is. A line that names a plugin that is not there does no harm" % (hit["mod"], shared[0]))
            maker = next((t for t, mod in inst.output_mods.items() if fold(mod) == fold(hit["mod"])), "")
            if maker and maker not in self.tools_run():
                raise Bad("“%s” makes that file: it is written anew, without the mod, at its run. Run it first" % maker)
            try:
                with open(p, "rb") as f:
                    raw = f.read(steps.census.SETTINGS_BYTES + 1)
            except OSError as e:
                raise Bad("the file could not be read: %s" % logbook.why(e)) from None
            got = settingsfix.decode(raw) if len(raw) <= steps.census.SETTINGS_BYTES else None
            if got is None:
                raise Bad("the file is not text ModTrap can write back unchanged, so it leaves it alone")
            text, codec = got
            fresh = steps.read_mention(p, hit["mod"], hit["file"], plugins)
            edits = [e for e in (fresh or {}).get("fixes", []) if e["sure"] or unsure]
            if not edits:
                raise Bad("there is nothing in that file now that ModTrap can take out%s" % (
                    "" if unsure or not (fresh or {}).get("fixes") else " without your word for each line"))
            new_raw = settingsfix.apply(text, edits).encode(codec)
            keep = work / self.SETTINGS_KEPT
            entries = self._settings_kept(work)
            entry = next((x for x in entries if x["path"] == str(p)), None)
            try:
                keep.mkdir(parents=True, exist_ok=True)
                if entry is None:                           # the first copy is the file as it was before ModTrap's first edit
                    entry = {"path": str(p), "copy": "%04d-%s" % (len(entries) + 1, p.name), "mod": hit["mod"], "file": hit["file"],
                             "sha_before": safe.sha256(p), "edits": []}
                    paths.write_atomic(keep / entry["copy"], raw)
                    if safe.sha256(keep / entry["copy"]) != entry["sha_before"]:
                        raise OSError("the copy kept with the demaster is not whole")
                    entries.append(entry)
                entry["edits"] += [e["what"] for e in edits]
                entry["when"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                paths.write_atomic(keep / "manifest.json", (json.dumps(entries, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
                paths.write_atomic(p, new_raw)
                entry["sha_after"] = safe.sha256(p)
                paths.write_atomic(keep / "manifest.json", (json.dumps(entries, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError as e:
                raise Bad("the file was not changed: %s" % logbook.why(e)) from None
            history.History(api.store.dir(api.session.id)).add(
                "settings file changed", mod=hit["mod"], file=hit["file"], lines=[e["what"] for e in edits],
                kept="%s/%s/%s" % (work.name, self.SETTINGS_KEPT, entry["copy"]),
                why="it held this only for %s, which the demaster took out; the demaster's Revert puts the file back" % ", ".join(hit.get("names") or plugins[:3]))
            log.info("“%s”: %s: %s. A copy as it was is kept with the demaster (%s)", hit["mod"], hit["file"], "; ".join(e["what"] for e in edits[:6]), entry["copy"])
            with api._lock:
                api._deep = {}                              # the steps read the file again
        return {"mod": hit["mod"], "file": hit["file"], "edits": [e["what"] for e in edits]}

    def _settings_kept(self, work: Path) -> list[dict]:
        try:
            with open(work / self.SETTINGS_KEPT / "manifest.json", "rb") as f:
                data = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
            return [x for x in data if isinstance(x, dict) and isinstance(x.get("path"), str) and isinstance(x.get("copy"), str)] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _settings_back(self, work: Path) -> dict:
        """On a demaster's Revert: each settings file ModTrap took lines out of gets back the copy kept before its
        first edit, where the file is still as ModTrap left it; one changed since stays, and is named. Never raises."""
        out: dict = {"back": [], "left": []}
        for x in self._settings_kept(work):
            p = Path(x["path"])
            name = "%s: %s" % (x.get("mod", ""), x.get("file", p.name))
            try:
                if not p.is_file() or safe.sha256(p) == x.get("sha_before"):
                    continue                                # gone, or as it was already
                if safe.sha256(p) != x.get("sha_after"):
                    out["left"].append(name)
                    log.warn("%s was changed again since ModTrap took lines out of it: it is left as it is; the copy as it was is %s", name, x["copy"])
                    continue
                tmp = p.with_name(p.name + ".modtrap-revert")
                shutil.copy2(work / self.SETTINGS_KEPT / x["copy"], tmp)
                os.replace(tmp, p)
                out["back"].append(name)
                log.info("%s is as it was before the demaster again", name)
            except OSError as e:
                out["left"].append(name)
                log.warn("%s could not be put back: %s", name, logbook.why(e))
        return out

    # --- MO2's plugin lists, tidied before a tool reads them (MT90) ---------------------------------------------------

    def stale_plugins(self) -> list[dict]:
        """The plugins MO2's lists name that have no file in the game's Data folder as MO2 builds it: no enabled mod,
        nor the game's folder, nor Overwrite holds one. MO2 takes such lines off at its next write (MO03§2); until
        then a tool that reads `plugins.txt` finds plugins that are not there. Each as `ListJob.tidy` takes it.
        Nothing where the game's own folder could not be read: a plugin may then lie there unseen."""
        m = self.api.model
        if m is None:
            return []
        inst = m.instance
        if not any(x.kind == "game" and x.folder is not None and x.plugins for x in inst.mods):
            return []
        order = [n for n, _a in inst.load_order]
        pdir = inst.profiles_dir / inst.profile
        try:                                                # the lists as they are on disk now: a tidying made since the modlist was read counts
            named = {fold(n) for n in instance.parse_loadorder(instance._decode(instance._read_bytes(pdir / "loadorder.txt")))} | {
                fold(n) for n, _a in instance.parse_plugins(instance._decode(instance._read_bytes(pdir / "plugins.txt")))}
        except OSError:
            return []
        gone = [r for r in (m.row(n) for n in order) if r is not None and r.source is None and not r.primary and r.position is not None
                and fold(r.name) in named]
        dropping = {fold(r.name) for r in gone}
        owner: dict[str, str] = {}
        for x in inst.mods:                                 # the disabled mod whose plugin it is, for the History
            if x.kind == "mod" and not x.enabled:
                for p in x.plugins:
                    owner.setdefault(fold(p), x.name)
        out = []
        for r in gone:
            at = next((i for i, n in enumerate(order) if fold(n) == fold(r.name)), None)
            out.append({"name": r.name, "mod": owner.get(fold(r.name), ""), "kind": r.kind, "active": bool(r.active), "position": r.position,
                        "was_before": next((n for n in order[at + 1:] if fold(n) not in dropping), "") if at is not None else ""})
        return out

    def tidy_lists(self) -> dict:
        """Takes the plugins without a file off MO2's two plugin lists: one change, in the History, with its undo.
        Only with MO2 closed. {"job", "text", "plugins": [names]}; `job` is "" where nothing was to tidy."""
        api = self.api
        with self._lock:
            rows = self.stale_plugins()
            if not rows:
                return {"job": "", "text": "", "plugins": []}
            m, job = self._list_job()
            try:
                done = job.tidy(rows)
            except listjob.Refused as e:
                raise Bad(str(e)) from None
            log.info("MO2's plugin lists no longer name %d plugin(s) without a file: %s%s", len(rows), ", ".join(r["name"] for r in rows[:12]),
                     " and %d more" % (len(rows) - 12) if len(rows) > 12 else "")
        return {"job": done.get("job", ""), "text": done.get("text", ""), "plugins": [r["name"] for r in rows]}

    # --- the Modlist page's own changes (MT56): enable, disable, move, rename a separator, undo ----------------------

    def _list_job(self) -> tuple[object, listjob.ListJob]:
        """The guards of a change made on the Modlist page, and a job for it. Called with the lock held."""
        api = self.api
        if self.gate():
            raise Bad(self.gate())
        m = api._need()
        if api._busy():
            raise Bad("something else is going; wait for it to end")
        if api._locked():
            raise Bad(api._locked())
        if api.status != "ready":
            raise Bad("the modlist is being read; try again in a moment")
        base = self._jobs_dir()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        work, n = base / ("list-" + stamp), 2
        while work.exists():
            work, n = base / ("list-%s-%d" % (stamp, n)), n + 1
        return m, listjob.ListJob(m.instance, m, work, api.store.dir(api.session.id), self.closed)

    def _names(self, body: dict, key: str = "mods") -> list[str]:
        names = body.get(key)
        if not isinstance(names, list) or not names or len(names) > 5000 or not all(isinstance(n, str) and 0 < len(n) <= 300 for n in names):
            raise Bad("which mods was not said")
        return names

    @staticmethod
    def _as_shown(body: dict, plan: dict) -> None:
        """A change that waited for the owner's Allow (MT114) brings the plan they were shown: `look` gave it, and
        `expect` brings it back. It is done only while ModTrap comes to that same plan."""
        if body.get("expect") is not None and body["expect"] != plan:
            raise Bad("the modlist has changed since this was shown, so nothing was done: look again and ask anew")

    def list_set(self, body: dict) -> dict:
        """Enables or disables mods as MO2 does (MT56): the mods' lines, and their plugins by MO2's own rule
        (MO03). Without `sure`, a change with something unsafe about it is only told, for the owner to say yes."""
        self.api.wait_mo2_gone()
        api = self.api
        names, on = self._names(body), body.get("on")
        if not isinstance(on, bool):
            raise Bad("enable or disable was not said")
        with self._lock:
            m, job = self._list_job()
            try:
                plan = loadcheck.plan_set(m, names, on, read=api._cache.read)
            except loadcheck.Refused as e:
                raise Bad(str(e)) from None
            self._as_shown(body, plan)
            if not plan["mods"]:
                return {"done": False, "nothing": True, "plan": plan}
            if body.get("look") or (plan["ask"] and body.get("sure") is not True):
                return {"done": False, "ask": plan["ask"], "plan": plan}
            log.info("%s %d mod(s) on the Modlist page: %s", "enabling" if on else "disabling", len(plan["mods"]),
                     ", ".join(x["name"] for x in plan["mods"][:5]))
            try:
                done = job.set(plan)
            except listjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
            for x in plan["plugins"]:
                log.info("  %s: %s%s", x["name"], "active, " + x["why"] if on else "not active any more", "")
            for w in plan["warnings"]:
                log.warn("  %s", w["text"])
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, "plan": plan, **done}

    def list_move(self, body: dict) -> dict:
        """Moves mods or separators to another place in MO2's list (MT56): directly before `before`, or with ""
        to the highest priority. With `look`, only what would be done is told."""
        self.api.wait_mo2_gone()
        api = self.api
        names, before = self._names(body), body.get("before")
        if not isinstance(before, str) or len(before) > 300:
            raise Bad("where to was not said")
        with self._lock:
            _m, job = self._list_job()
            plans: list[dict] = []

            def look(plan: dict) -> bool:
                plans.append(plan)
                self._as_shown(body, plan)
                return not body.get("look")
            try:
                done = job.move(names, before, look)
            except listjob.Refused as e:
                raise Bad(str(e)) from None
            if not done:
                return {"done": False, "plan": plans[0]}
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, **done}

    def list_rename(self, body: dict) -> dict:
        """Renames a mod or a separator (MT56, MT66), in MO2's own way: its folder, and its line in every profile's
        list. What ModTrap keeps for the mod under its name (a source link, a favourite's mark) goes with it."""
        self.api.wait_mo2_gone()
        api = self.api
        old, new = body.get("name"), body.get("to")
        if not isinstance(old, str) or not isinstance(new, str) or len(old) > 300:
            raise Bad("the name did not arrive")
        new = re.sub(r"\s+", " ", new).strip()
        with self._lock:
            m, job = self._list_job()
            mod = m.instance.mod(old)
            sep = mod is not None and mod.kind == "separator"
            if new.lower().endswith("_separator"):
                new = new[:-len("_separator")].strip()
            if not new or len(new) > (100 if sep else 200) or re.search(r'[<>:"/\\|?*\x00-\x1f]', new) or new[0] in "+-*#" or new.endswith("."):
                raise Bad("give it a name of up to %d characters, without any of  < > : \" / \\ | ? *  and not beginning with + - * or #" % (100 if sep else 200))
            to = new + "_separator" if sep else new
            try:
                done = job.rename(old, to)
            except listjob.Refused as e:
                raise Bad(str(e)) from None
            if not sep:
                self._given_renamed(old, to)
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, "name": to, **done}

    def _given_renamed(self, old: str, new: str) -> None:
        """What ModTrap keeps for a mod by its name, in its own folder: carried over to the new name."""
        try:
            key = self.api._updates_for()[0]
            given = sources.given_load()
            a, b = sources.fold(old), sources.fold(new)
            changed = False
            for part in ("links", "mods", "choices"):
                d = given.get(part, {}).get(key)
                if isinstance(d, dict) and a in d:
                    d[b] = d.pop(a)
                    changed = True
            favs = given.get("favourites", {}).get(key)
            if isinstance(favs, list) and a in favs:
                given["favourites"][key] = sorted(set(favs) - {a} | {b})
                changed = True
            if changed:
                sources.given_save(given)
        except Exception as e:                      # the rename itself stands; only ModTrap's own notes did not follow
            log.warn("what ModTrap keeps for “%s” could not be carried to its new name: %s", old, logbook.why(e))

    def list_uninstall(self, body: dict) -> dict:
        """Takes mods out of MO2 (MT66): out of every profile's list and out of MO2's mods folder, into ModTrap's
        own folder beside it, whole. Without `sure` it only says what follows from it and which of the mods came
        with the modlist, for the owner to say yes."""
        self.api.wait_mo2_gone()
        api = self.api
        names = self._names(body)
        with self._lock:
            m, job = self._list_job()
            for n in names:
                x = m.instance.mod(n)
                if x is None or x.kind not in ("mod", "separator"):
                    raise Bad("“%s” is not a mod or a separator of this modlist that can be taken out" % n)
            seps = [n for n in names if m.instance.mod(n).kind == "separator"]      # a separator alone: what stands under it stays (MT93)
            rows = {r["mod"]: r for r in api._rows(m)}
            original = [n for n in names if n not in seps and (rows.get(n) or {}).get("origin") == "list"]
            unknown = [n for n in names if n not in seps and (rows.get(n) or {}).get("origin", "") == ""]
            live = [n for n in names if n not in seps and m.instance.mod(n).enabled]
            try:
                plan = loadcheck.plan_set(m, live, False, read=api._cache.read) if live else {"mods": [], "plugins": [], "ask": False, "warnings": []}
            except loadcheck.Refused as e:
                raise Bad(str(e)) from None
            if body.get("sure") is not True:
                return {"done": False, "ask": plan["ask"], "plan": plan, "original": original, "unknown": unknown}
            if len(seps) == len(names):
                log.info("deleting %d separator(s): %s", len(names), ", ".join(names[:5]))
            else:
                log.info("uninstalling %d mod(s): %s%s", len(names), ", ".join(names[:5]), " (part of the modlist as it came: %s)" % ", ".join(original[:5]) if original else "")
            try:
                done = job.uninstall(names, set(original))
            except listjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, "plan": plan, **done}

    def plugins_set(self, body: dict) -> dict:
        """Activates or deactivates plugins on the Plugins tab (MT58), as their tick in MO2 does. Nothing is asked:
        what follows from it (plugins that now lack a master) is told, and shows on the rows. With `look`, only what
        would be done and what is not safe about it is told."""
        self.api.wait_mo2_gone()
        api = self.api
        names, on = self._names(body, "plugins"), body.get("on")
        if not isinstance(on, bool):
            raise Bad("activate or deactivate was not said")
        with self._lock:
            m, job = self._list_job()
            try:
                plan = loadcheck.plan_plugins(m, names, on)
            except loadcheck.Refused as e:
                raise Bad(str(e)) from None
            self._as_shown(body, plan)
            if body.get("look"):
                return {"done": False, "nothing": not plan["plugins"], "plan": plan}
            rows, new = [], []
            for r in (m.row(x["name"]) for x in plan["plugins"]):
                rows.append({"name": r.name, "kind": r.kind, "mod": r.source or "", "listed": r.position is not None, "before": ""})
                if on and r.position is None:
                    new.append({"name": r.name, "master": loadcheck._is_master(r), "masters": r.masters, "listed": False})
            if not rows:
                return {"done": False, "nothing": True}
            if new:                                         # not in the load order yet: placed by MO2's rule (MO03§2 to §4)
                order = [(x["name"], x["master"]) for x in loadcheck.load_order(m)]
                after, _followed = loadcheck.place(order, new)
                at = {instance_fold(n): i for i, n in enumerate(after)}
                for x in rows:
                    i = at.get(instance_fold(x["name"]))
                    if not x["listed"] and i is not None:
                        x["before"] = after[i + 1] if i + 1 < len(after) else ""
                rows.sort(key=lambda x: -at.get(instance_fold(x["name"]), 0))
            # What follows from it, told and not asked: the active plugins that lack a master once these are off.
            lack = []
            if not on:
                off = {instance_fold(x["name"]) for x in rows}
                for x in rows:
                    for d in m.row(x["name"]).dependants:
                        dr = m.row(d)
                        if dr is not None and dr.active and instance_fold(d) not in off and d not in lack:
                            lack.append(d)
            try:
                done = job.plugin_set(rows, on)
            except listjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, "lack": lack[:50], "lacking": len(lack), **done}

    def plugins_move(self, body: dict) -> dict:
        """Moves a plugin in the load order (MT58), within the limits MO2 keeps (MO03§3, §4): the answer says where
        it stands and, when that is not the place asked for, why."""
        self.api.wait_mo2_gone()
        api = self.api
        name, before, into = body.get("plugin"), body.get("before"), body.get("group", "")
        if not isinstance(name, str) or not isinstance(before, str) or not 0 < len(name) <= 300 or len(before) > 300:
            raise Bad("which plugin, and where to, was not said")
        if not isinstance(into, str) or into != plugingroups.clean(into):
            raise Bad("which group was not said")
        with self._lock:
            m, job = self._list_job()
            r = m.row(name)
            if r is None or r.position is None:
                raise Bad("%s is not in this profile's load order" % name)
            order = loadcheck.load_order(m)
            try:
                final, why = loadcheck.place_moved(order, r.name, before)
            except loadcheck.Refused as e:
                raise Bad(str(e)) from None
            names = [x["name"] for x in order]
            i = names.index(r.name)
            was_before = names[i + 1] if i + 1 < len(names) else ""
            if instance_fold(final) == instance_fold(was_before):
                # It stands there already. Let go on a group's line whose first plugin it stands before: it joins it.
                pdir = m.instance.profiles_dir / m.instance.profile
                groups = plugingroups.read(pdir) or {}
                if into and not why and groups.get(instance_fold(final), "") == into and groups.get(instance_fold(r.name), "") != into:
                    try:
                        done = job.plugin_group([{"name": r.name, "group": into, "was": groups.get(instance_fold(r.name), ""), "kind": r.kind, "mod": r.source or ""}])
                    except listjob.Refused as e:
                        log.error("%s", e)
                        raise Bad(str(e)) from None
                    api.open(api.folder, api.profile or None, session=api.session)
                    return {"done": True, "before": final, "why": "", **done}
                return {"done": False, "nothing": True, "why": why}
            try:
                done = job.plugin_move(r.name, final, was_before, r.kind, r.source or "", into=into)
            except listjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, "before": final, "why": why, **done}

    def plugins_group(self, body: dict) -> dict:
        """Gives plugins their group in MO2's plugin list (MT73): the one named for them all, "" for none, or, with
        `suggest`, each the group MT73's rule for a new plugin gives it. Only where this MO2 keeps groups."""
        self.api.wait_mo2_gone()
        api = self.api
        names, group, suggest = self._names(body, "plugins"), body.get("group", ""), body.get("suggest") is True
        if not isinstance(group, str) or len(group) > 300:
            raise Bad("which group was not said")
        if not suggest and group.strip() != plugingroups.clean(group):
            raise Bad("a group's name cannot have a | in it, and is at most %d letters long" % plugingroups.NAME_CAP)
        group = plugingroups.clean(group)
        with self._lock:
            m, job = self._list_job()
            pdir = m.instance.profiles_dir / m.instance.profile
            groups = plugingroups.read(pdir)
            if groups is None:
                raise Bad("this MO2 keeps no plugin groups: there is no %s in the profile" % plugingroups.NAME)
            order = [x["name"] for x in loadcheck.load_order(m)]
            mods = [("+" if x.enabled else "-", x.name) for x in reversed(m.instance.mods) if x.kind in ("mod", "separator", "foreign")]
            rows = []
            for name in names:
                r = m.row(name)
                if r is None or r.position is None:
                    raise Bad("%s is not in this profile's load order" % name)
                if any(x["name"] == r.name for x in rows):
                    continue
                was = groups.get(instance_fold(r.name), "")
                want = plugingroups.for_new(order, groups, r.name, plugingroups.separator_of(mods, r.source or "")) if suggest else group
                if suggest:
                    groups[instance_fold(r.name)] = want
                rows.append({"name": r.name, "group": want, "was": was, "kind": r.kind, "mod": r.source or ""})
            if all(x["group"] == x["was"] for x in rows):
                return {"done": False, "nothing": True}
            try:
                done = job.plugin_group(rows)
            except listjob.Refused as e:
                log.error("%s", e)
                raise Bad(str(e)) from None
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, **done}

    def list_jobs(self) -> list[dict]:
        """The changes made on the Modlist page in this session, newest first."""
        try:
            folders = sorted((p for p in self._jobs_dir().iterdir() if p.is_dir() and p.name.startswith("list-")), reverse=True)
        except (OSError, Bad):
            return []
        return [x for x in (listjob.ListJob.summary(p) for p in folders[:200]) if x is not None]

    def list_undo(self, body: dict) -> dict:
        """Undoes a change made on the Modlist page: the newest one that still stands, or the one named. With `look`,
        only which one it would be is told, and whether the lists were changed since (`by_line`: then only that
        change's own lines are turned back). `expect` brings that back: it must still be the newest one."""
        self.api.wait_mo2_gone()
        api = self.api
        name = body.get("job")
        if name is not None and (not isinstance(name, str) or not re.fullmatch(r"list-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name)):
            raise Bad("that is not one of this session's changes")
        with self._lock:
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.status != "ready":
                raise Bad("the modlist is being read; try again in a moment")
            newest = None
            if name is None or body.get("look") or body.get("expect") is not None:
                newest = next((j for j in self.list_jobs() if not j["undone"] and j["profile"] in ("", m.instance.profile)), None)
                if newest is None:
                    raise Bad("there is no change of the mod list to undo")
                name = newest["job"]
            work = self._jobs_dir() / name
            if not work.is_dir():
                raise Bad("that change is not in this session")
            self._here_only(work)
            try:
                job = listjob.ListJob(m.instance, m, work, api.store.dir(api.session.id), self.closed)
                if newest is not None and (body.get("look") or body.get("expect") is not None):
                    plan = {"job": name, "text": newest["text"] or newest["op"], "when": newest["when"], "by_line": bool(job.safe.check()["foreign"])}
                    self._as_shown(body, plan)
                    if body.get("look"):
                        return {"done": False, "plan": plan}
                done = job.undo()
            except listjob.Refused as e:
                raise Bad(str(e)) from None
            if job.record.get("op") == "rename" and job.record.get("kind") == "mod":
                self._given_renamed(job.record["new"], job.record["old"])
        api.open(api.folder, api.profile or None, session=api.session)
        return {"done": True, **done}

    def revert(self, body: dict) -> dict:
        self.api.wait_mo2_gone()                # a MO2 of ModTrap's own last run may still be leaving (WHY§67)
        api = self.api
        name = body.get("job")
        if not isinstance(name, str) or not re.fullmatch(r"add-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name):
            raise Bad("that is not one of this session's adds")
        self._here_only(self._jobs_dir() / name)
        back = self._old_back(name)             # an older version removed after this update comes back first (MT82)
        with self._lock:
            m = api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            work = self._jobs_dir() / name
            try:
                job = addjob.AddJob.reopen(m.instance, m, work, api.store.dir(api.session.id), self.closed)
                got = job.revert()
            except addjob.Refused as e:
                raise Bad(str(e)) from None
            finally:
                self._jobs_changed()
            names = {x["name"] for x in job.plan.mods if x["staged"]}
            restored = []
            for rec in api._staged.values():
                if rec["name"] in names and rec["state"] == "installed" and rec.get("root") and Path(rec["root"]).is_dir():
                    rec["state"] = "ready"
                    api._save_staged(rec)
                    restored.append({"id": rec["id"], "name": rec["name"]})
            log.info("the add %s was put back%s", name, (" (left in place: %s)" % ", ".join(got["left"])) if got["left"] else "")
        api.open(api.folder, api.profile or None, session=api.session)
        return {"job": name, "left": got["left"], "how": got.get("how", "whole"), "restored": restored, "back": back}

    # --- the demaster (DESIGN§6.3 to §6.5, WHY§39, WHY§46) -----------------------------------------------------------

    def _dry(self) -> tuple[object, dryrun.Job]:
        api = self.api
        m = api._need()
        job = api.job
        if not isinstance(job, dryrun.Job) or job.state != "done" or job.model is not m:
            raise Bad("a finished dry run of the modlist as it is now is needed first: run the dry run (again)")
        return m, job

    def _dm_plan(self) -> tuple[object, dryrun.Job, demaster.Plan]:
        m, job = self._dry()
        try:
            return m, job, demaster.plan(m, job.public())
        except demaster.Refused as e:
            raise Bad(str(e)) from None

    @staticmethod
    def _plan_public(pl: demaster.Plan) -> dict:
        return {"mods": pl.trapped_mods, "trapped": pl.trapped, "mod_name": pl.mod_name,
                "demaster": [{"plugin": k, "actions": len(v)} for k, v in pl.demaster.items()],
                "switch_off": pl.switch_off, "disable_mods": pl.disable_mods, "also_mods": pl.also_mods, "needs_you": pl.needs_you, "notes": pl.notes, "blocked": pl.blocked}

    def demaster_plan(self, body: dict) -> dict:
        _m, job, pl = self._dm_plan()
        out = self._plan_public(pl)
        # What of the plugins left to the owner one press of theirs settles (MT96): the plan says so.
        files = {fold(f["name"]): f for f in (job.public().get("result") or {}).get("files", [])}
        out["can_decide"] = [n for n in pl.needs_you if any(not ch["taken"] for ch in (files.get(fold(n)) or {}).get("choices") or [])]
        return out

    def demaster_start(self, body: dict) -> dict:
        api = self.api
        with self._lock:
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            if api._locked():
                raise Bad(api._locked())
            if self.dm is not None and self.dm_state == "verified":
                raise Bad("a demaster is waiting to be put in place; finish that one first")
            if self.gate():
                raise Bad(self.gate())
            m, job, pl = self._dm_plan()
            base = self._jobs_dir()
            work = base / ("demaster-" + time.strftime("%Y%m%d-%H%M%S"))
            n = 2
            while work.exists():
                work, n = base / ("demaster-%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), n)), n + 1
            work.mkdir(parents=True)
            dm = demaster.Demaster(m, job.plan, pl, work, api.store.dir(api.session.id), launcher=api._launch,
                                   running=api.running, closed=self.closed, poll=api.poll, closer=api.closer,
                                   presser=api.presser)
            self.dm, self.dm_state, self.dm_message, self.dm_check = dm, "working", "", None

        def work_it() -> None:
            try:
                dm.make_safe()
                dm.run_xedit()
                good = dm.verify()
                if not good and not dm.plan.switch_off and not dm.plan.disable_mods:
                    # Nothing to put in place: say why, and stop here. The modlist is as it was.
                    raise demaster.Refused("nothing could be demastered this time. " + " ".join(dm.plan.notes[:6]))
                self.dm_state = "verified"
                log.info("the demaster's new plugins are verified: %s", ", ".join(good) or "none")
            except (demaster.Refused, safe.Refused) as e:
                self.dm_state, self.dm_message = "failed", logbook.mask(str(e))
                log.error("the demaster stopped: %s. Nothing in the modlist was changed.", e)
                process.BOARD.stop("change", self.dm_message)
            except Exception as e:
                self.dm_state, self.dm_message = "failed", "an error inside ModTrap: " + logbook.why(e)
                log.error("the demaster stopped: %s", logbook.why(e))
                process.BOARD.stop("change", self.dm_message)
            api.save_log()
        self._dm_thread = threading.Thread(target=work_it, name="demaster", daemon=True)
        self._dm_thread.start()
        return self.demaster_public()

    def demaster_install(self, body: dict) -> dict:
        api = self.api
        with self._lock:
            dm = self.dm
            if dm is None or self.dm_state != "verified":
                raise Bad("there is no verified demaster to put in place")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            # The MO2 of the xEdit run may still be leaving; and in the one go, the plan the owner confirmed said
            # MO2 would be closed for this step (WHY§67).
            board = process.BOARD
            board.begin("install", process.INSTALL)
            board.mark("install", "mo2", process.GOING, "waiting for MO2 to close")
            api.wait_mo2_gone(owners_too=body.get("close_mo2") is True)
            try:
                done = dm.install()
                board.mark("install", "reread", process.GOING)
                self.dm_check = dm.check()
            except demaster.Refused as e:
                if dm.stage == "reverted":
                    self.dm_state, self.dm_message = "failed", logbook.mask(str(e))
                else:
                    board.begin("install", process.INSTALL)        # refused before anything was changed: as before
                    board.mark("install", "mo2", process.YOURS, logbook.mask(str(e)))
                raise Bad(str(e)) from None
            ok = bool(self.dm_check and self.dm_check.get("ok"))
            board.mark("install", "reread", process.DONE)
            # Each plugin the demaster touched, at the place it had (MT104): read back from the list on disk.
            try:
                pdir = dm.inst.profiles_dir / dm.inst.profile
                stands = places.read(done, None, instance.parse_loadorder(instance._decode(instance._read_bytes(pdir / "loadorder.txt"))))
            except OSError:
                stands = None
            rows = [p for g in (stands or {}).get("mods", []) for p in g["plugins"] if p["role"] != places.OUT]
            if stands is None:
                board.mark("install", "order", process.SKIPPED, "the load order could not be read back")
            elif stands["moved"]:
                board.mark("install", "order", process.FAILED, "%d plugin(s) do not stand where they stood: %s. The Steps tab puts them back" % (
                    len(stands["moved"]), ", ".join(stands["moved"][:6])))
                log.warn("after the demaster, %d plugin(s) do not stand where they stood in the load order: %s", len(stands["moved"]), ", ".join(stands["moved"][:12]))
            else:
                board.mark("install", "order", process.DONE, "%d plugin(s), each at its place" % len(rows))
                for p in rows[:60]:
                    log.info("load order: %s", places.line(p))
            problems = bool(self.dm_check and self.dm_check.get("new_problems"))
            board.mark("install", "health", process.FAILED if problems else process.DONE,
                       "the check found something: see the Library tab" if problems else "clean")
            self.dm_state = "installed"
            paths.write_atomic(dm.dir / "plan.json", (json.dumps(dict(self._plan_public(dm.plan), when=time.strftime(
                "%Y-%m-%dT%H:%M:%S"), written=dm.written), indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
            log.info("the demaster is in place: %d plugin(s) in “%s”, %d mod(s) disabled, %d patch(es) deactivated",
                     len(done["plugins"]), done["mod"], len(done["disabled"]), len(done["deactivated"]))
        api.open(api.folder, api.profile or None, session=api.session)
        return self.demaster_public()

    def places_public(self) -> dict | None:
        """Where the plugins of the demaster in place stood in the load order and where they stand now (MT104), by
        mod; None where no demaster is in place, or it kept no note of the places. Worked out once for a reading
        of the modlist."""
        m = self.api.model
        work = self._placed() if m is not None else None
        if work is None:
            return None
        kept = self.__dict__.get("_places_seen")
        if kept is not None and kept[0] is m and kept[1] == work.name:
            return kept[2]
        try:
            with open(work / "installed.json", "rb") as f:
                done = json.loads(f.read(64 * 1024 * 1024).decode("utf-8"))
        except (OSError, ValueError):
            done = None
        got = places.read(done, m)
        if got is not None:
            try:
                with open(work / "plan.json", "rb") as f:
                    of = [n for n in (json.loads(f.read(4 * 1024 * 1024).decode("utf-8")).get("mods") or []) if isinstance(n, str)]
            except (OSError, ValueError, AttributeError):
                of = []
            got = {"job": work.name, "mod": str((done or {}).get("mod") or ""), "for": of, "mods": got["mods"], "moved": got["moved"],
                   "moves": [list(x) for x in got["moves"]]}
        self._places_seen = (m, work.name, got)
        return got

    def places_back(self, body: dict) -> dict:
        """Puts the plugins of the demaster in place that no longer stand where they stood back at their places in
        the load order (MT104): each directly after the plugin it stood after. One change of the list for each, in
        the History, with its own undo, as a move on the Plugins tab is. Only with MO2 closed."""
        self.api.wait_mo2_gone()
        api = self.api
        back: list[dict] = []
        with self._lock:
            got = self.places_public()
            if got is None:
                raise Bad("no demaster is in place that noted its plugins' places")
            if not got["moves"]:
                return {"moved": [], "text": "Every plugin of the demaster stands where it stood."}
            try:
                for name, before in got["moves"]:
                    m, job = self._list_job()
                    r = m.row(name)
                    names = [n for n, _a in m.instance.load_order]
                    at = next((i for i, n in enumerate(names) if fold(n) == fold(name)), None)
                    was_before = names[at + 1] if at is not None and at + 1 < len(names) else ""
                    done = job.plugin_move(name, before, was_before, r.kind if r is not None else "", (r.source or "") if r is not None else "")
                    back.append({"plugin": name, "before": before, "position": done.get("position"), "was": done.get("was")})
                    log.info("load order: %s is back at its place, directly before %s (place %s; it stood at %s)", name, before or "the end",
                             done.get("position"), done.get("was"))
            except listjob.Refused as e:
                log.error("%s", e)
                if not back:
                    raise Bad(str(e)) from None
            self.__dict__.pop("_places_seen", None)
        api.open(api.folder, api.profile or None, session=api.session)
        return {"moved": back, "text": "%d plugin(s) are back at their places in the load order." % len(back)}

    def demaster_forget(self, body: dict) -> dict:
        """Forgets a demaster (MT108): ModTrap no longer counts it as in place, shows it in the Library or offers its
        Revert. For a modlist deleted and installed anew, where the demaster's changes are gone though ModTrap's
        record is not. Nothing in the modlist changes; the job's folder and the History stay."""
        api = self.api
        name = body.get("job")
        if not isinstance(name, str) or not re.fullmatch(r"demaster-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name):
            raise Bad("that is not one of this session's demasters")
        with self._lock:
            work = self._jobs_dir() / name
            if not (work / "installed.json").is_file():
                raise Bad("that demaster was never put in place")
            try:
                if safe.Safe(work / "safe").reverted:
                    raise Bad("that demaster has been put back already: there is nothing to forget")
            except safe.Refused:
                pass
            if self.dm is not None and self.dm.dir.name == name:
                self.dm, self.dm_state, self.dm_check = None, "", None
            try:
                paths.write_atomic(work / FORGOTTEN, (json.dumps({"when": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n").encode("utf-8"))
            except OSError as e:
                raise Bad("the demaster could not be forgotten: %s" % logbook.why(e)) from None
            self._jobs_changed()
            self.__dict__.pop("_places_seen", None)
            history.History(api.store.dir(api.session.id)).add("demaster forgotten", job=name, why="the owner asked: its changes are no longer in the modlist")
            log.info("the demaster %s is forgotten: ModTrap no longer counts it as in place; nothing in the modlist was changed", name)
        return self.demaster_public()

    def demaster_purge(self, body: dict) -> dict:
        """Takes out every demaster that is in place, newest first, each by its own Revert (MT108): the modlist as
        it was before any of them. After each the modlist is read again, and a Revert that left plugins out of
        place is finished. Stops at the first that cannot be reverted, and says which."""
        api = self.api
        jobs = [j["job"] for j in self.demaster_jobs() if j["state"] == "installed"]
        if not jobs:
            return {"reverted": [], "left": [], "text": "No demaster is in place."}
        done: list[str] = []
        said: list[str] = []
        for name in sorted(jobs, reverse=True):
            try:
                self._purge_ready()
                r = self.demaster_revert({"job": name})
                self._purge_ready()
                j = next((x for x in self.demaster_jobs() if x["job"] == name), None)
                if j is not None and (j["unfinished"] or j["left_behind"]):
                    self.demaster_revert({"job": name, "finish": True})
                    self._purge_ready()
            except Bad as e:
                left = [n for n in sorted(jobs, reverse=True) if n not in done]
                log.warn("the purge stopped at %s: %s", name, e)
                return {"reverted": done, "left": left, "text": "%d demaster(s) reverted; it stopped at %s: %s" % (len(done), name, e)}
            done.append(name)
            said += [logbook.mask(n) for n in (r.get("notes") or [])]
        log.info("purged: %d demaster(s) reverted, newest first: %s", len(done), ", ".join(done))
        return {"reverted": done, "left": [], "notes": said[:20],
                "text": "Every demaster is taken out: %d reverted, newest first." % len(done)}

    def _purge_ready(self) -> None:
        end = time.monotonic() + PURGE_WAIT
        while time.monotonic() < end:
            if self.api.status == "ready" and not self.api.unsettled():
                return
            time.sleep(0.1)
        raise Bad("the modlist was not read again in time")

    def demaster_jobs(self) -> list[dict]:
        """The demasters this session put in place, newest first."""
        try:
            folders = sorted((p for p in self._jobs_dir().iterdir() if p.is_dir() and p.name.startswith("demaster-")),
                             reverse=True)
        except (OSError, Bad):
            return []
        out = []
        hidden = self._hidden()
        seen = False                 # has the newest demaster that was put in place been met yet
        for d in folders:
            if seen and d.name in hidden or self.elsewhere(d):
                continue
            try:
                with open(d / "plan.json", "rb") as f:
                    data = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
                with open(d / "installed.json", "rb") as f:
                    done = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
            except (OSError, ValueError):
                continue
            newest, seen = not seen, True
            if d.name in hidden and not newest:
                continue
            try:
                reverted = bool(safe.Safe(d / "safe").reverted)
            except safe.Refused:
                reverted = False
            forgotten = (d / FORGOTTEN).is_file()
            if forgotten and not reverted:
                if d.name in hidden:
                    continue
                out.append({"job": d.name, "when": data.get("when", ""), "mods": data.get("mods", []),
                            "mod_name": done.get("mod", ""), "plugins": done.get("plugins", []),
                            "disabled": done.get("disabled", []), "deactivated": done.get("deactivated", []),
                            "state": "forgotten", "retired": [], "stale": [], "remade": [], "unfinished": [], "left_behind": []})
                continue
            # Only the newest demaster is looked at: an older one's plugins are a later one's business. A Revert that
            # left plugins out of their places stays on the list, cleared or not, until it is finished (WHY§83).
            unfinished = self._unfinished(d, done) if reverted and newest else []
            left_behind = self._left_behind(d) if reverted and newest else []
            if d.name in hidden and not unfinished and not left_behind:
                continue
            retired = [n for n in done.get("retired", []) if isinstance(n, str)]
            # ModTrap's copies that hide a plugin made anew (WHY§56), and for each whether the copy can go: the new
            # original must stand without the mod (WHY§80).
            remade = [] if reverted else self._remade(d, [n for n in done.get("plugins", []) if n not in retired],
                                                    data.get("trapped", []))
            out.append({"job": d.name, "when": data.get("when", ""), "mods": data.get("mods", []),
                        "mod_name": done.get("mod", ""), "plugins": done.get("plugins", []),
                        "disabled": done.get("disabled", []), "deactivated": done.get("deactivated", []),
                        "state": "reverted" if reverted else "installed", "retired": retired,
                        "stale": [x["plugin"] for x in remade], "remade": remade,
                        "unfinished": unfinished, "left_behind": left_behind})
        return out

    # --- the demaster library (MT87) ----------------------------------------------------------------------------------

    def library(self) -> dict:
        """The demaster library of this session (MT87): every mod a demaster that is in place took out, newest
        demaster first, each with the demaster it belongs to; and the tools that have had a run noted with any of
        those demasters, in the order of their last runs. Read from the jobs' own folders: a demaster cleared from
        the History's list is still in place, and so still here.
        {"standing": [{"mod", "job", "when", "mod_name", "there", "enabled"}], "tools": [{"title", "when", "files", "there"}]}"""
        try:
            folders = sorted((p for p in self._jobs_dir().iterdir() if p.is_dir() and p.name.startswith("demaster-")), reverse=True)
        except (OSError, Bad):
            return {"standing": [], "tools": []}
        m = self.api.model
        inst = m.instance if m is not None else None
        standing, seen, ran = [], set(), {}
        for d in folders:
            try:
                with open(d / "plan.json", "rb") as f:
                    data = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
                with open(d / "installed.json", "rb") as f:
                    done = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
                if safe.Safe(d / "safe").reverted or (d / FORGOTTEN).is_file() or self.elsewhere(d):
                    continue
            except (OSError, ValueError, safe.Refused):
                continue
            off = {fold(x) for x in done.get("disabled", []) if isinstance(x, str)}
            for name in data.get("mods", []):
                if not isinstance(name, str) or fold(name) in seen or fold(name) not in off:
                    continue                             # a mod the demaster left enabled (something in it needed the owner) is not taken out yet
                seen.add(fold(name))
                mod = inst.mod(name) if inst is not None else None
                standing.append({"mod": mod.name if mod is not None else name, "job": d.name, "when": data.get("when", ""),
                                 "mod_name": done.get("mod", ""), "there": mod is not None, "enabled": bool(mod is not None and mod.enabled)})
            for title, note in self._tools_run_of(d).items():
                when = str(note.get("when", ""))
                if title not in ran or when > ran[title]["when"]:
                    ran[title] = {"title": title, "when": when, "files": int(note.get("files", 0) or 0), "_job": d.name}
        titles = {e.title for e in inst.executables} if inst is not None else set()
        return {"standing": standing, "tools": [{"title": x["title"], "when": x["when"], "files": x["files"], "there": x["title"] in titles}
                                                for x in sorted(ran.values(), key=lambda x: (x["when"], x["_job"]))]}

    def waiting(self, mods: list[str]) -> list[str]:
        """Of the library's mods as the page names them, those still to be demastered: a mod a demaster in place
        took out, and that is still disabled, is not demastered a second time (MT87)."""
        done = {fold(x["mod"]) for x in self.library()["standing"] if not x["enabled"]}
        return [n for n in mods if fold(n) not in done]

    # --- the tools run after a demaster (MT29, WHY§91) ----------------------------------------------------------------

    def _placed(self) -> Path | None:
        """The folder of the demaster that is in place now (the newest one put in place and not reverted)."""
        job = next((j for j in self.demaster_jobs() if j["state"] == "installed"), None)
        return self._jobs_dir() / job["job"] if job is not None else None

    def tool_ran(self, title: str, files: int) -> None:
        """Notes, with the demaster in place, that a tool ModTrap started after it has closed with its output
        written. That note, and nothing the owner says, is what makes the tool's step done. Never raises."""
        try:
            work = self._placed()
            if work is None or files <= 0:
                return
            ran = self._tools_run_of(work)
            ran[title] = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": int(files)}
            # A run made while a mod of the demaster was still enabled (the demaster left a plugin to the owner)
            # built its output with the mod in it: noted, and it does not make the tool's step done (MT95).
            on = self._mods_still_on(work)
            if on:
                ran[title]["with_mod"] = on
                log.warn("“%s” ran while %s still enabled: what it wrote was made with the mod in the load order, so this "
                         "run does not count for the demaster", title, "“%s” is" % on[0] if len(on) == 1 else "%d of the demaster's mods are" % len(on))
            paths.write_atomic(work / "tools-run.json", (json.dumps(ran, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception as e:
            log.warn("the run of “%s” could not be noted with the demaster: %s", title, logbook.why(e))

    def _mods_still_on(self, work: Path) -> list[str]:
        """The mods of the demaster in `work` that are enabled in the modlist as it is read now."""
        try:
            with open(work / "plan.json", "rb") as f:
                names = json.loads(f.read(4 * 1024 * 1024).decode("utf-8")).get("mods") or []
            m = self.api.model
            if m is None:
                return []
            return [n for n in names if isinstance(n, str) and (x := m.instance.mod(n)) is not None and x.enabled]
        except (OSError, ValueError, AttributeError):
            return []

    @staticmethod
    def _tools_run_of(work: Path) -> dict:
        try:
            with open(work / "tools-run.json", "rb") as f:
                data = json.loads(f.read(4 * 1024 * 1024).decode("utf-8"))
            return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def tools_run(self) -> dict:
        """The tools that have had their run since the demaster in place was put in place: {title: {"when", "files"}}.
        Empty when no demaster is in place: a Revert, or a new demaster, starts every tool's step afresh."""
        try:
            work = self._placed()
            return self._tools_run_of(work) if work is not None else {}
        except Exception:
            return {}

    def remade_in(self, mod_name: str) -> list[dict]:
        """What was made anew under the copies of a demaster that is in place, by the name of ModTrap's mod (MT124)."""
        try:
            return next((j["remade"] for j in self.demaster_jobs() if j["state"] == "installed" and j["mod_name"] == mod_name), [])
        except Exception:                                   # no session, or its records cannot be read: nothing is known of it
            return []

    def _remade(self, job_dir: Path, plugins: list[str], trapped: list[str]) -> list[dict]:
        """The demastered plugins whose original a tool has made anew, each with whether ModTrap's copy of it can be
        retired: the original as it is now names no ticked plugin as a master, and every master it names is in the
        load order and active. {"plugin", "ok", "why", "original"}."""
        names = self._stale(job_dir, plugins)
        if not names:
            return []
        try:
            where = {fold(Path(i["path"]).name): Path(i["path"]) for i in safe.Safe(job_dir / "safe").items}
        except safe.Refused:
            where = {}
        m = self.api.model
        tf = {fold(t) for t in trapped}
        out = []
        for name in names:
            orig = where.get(fold(name))
            ok, why = False, "its original could not be found"
            if orig is not None:
                masters = None
                try:
                    masters = plugin.read(orig).masters
                except (plugin.Unreadable, OSError) as e:
                    why = "the new original cannot be read: %s" % logbook.why(e)
                if masters is not None:
                    still = [x for x in masters if fold(x) in tf]
                    absent = [x for x in masters if m is not None and (m.row(x) is None or not m.row(x).active)]
                    if still:
                        why = "the new original still names %s as a master: it was made while the mod was enabled" % ", ".join(still)
                    elif absent:
                        why = "the new original names a master that is missing or not active: %s" % ", ".join(absent[:4])
                    else:
                        ok, why = True, "the new original stands without the mod"
            out.append({"plugin": name, "ok": ok, "why": why, "original": orig.parent.name if orig is not None else ""})
        return out

    def demaster_retire(self, body: dict, quiet: bool = False) -> dict:
        """Takes ModTrap's own demastered copy of a plugin out of ModTrap's mod once a tool has made the plugin anew
        without the mod (WHY§80): the copy has the higher priority and would hide the new one. The copy is moved
        into the job's folder, not deleted; nothing else is touched, and the plugin keeps its place in the load
        order under its new provider."""
        api = self.api
        name = body.get("job")
        wanted = body.get("plugins")
        if not isinstance(name, str) or not re.fullmatch(r"demaster-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name):
            raise Bad("that is not one of this session's demasters")
        api.wait_mo2_gone()
        gone = []
        with self._lock:
            api._need()
            if api._busy() or self.busy():
                raise Bad("something else is going; wait for it to end")
            if not quiet and api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            if self.closed() is not True:
                raise Bad("MO2 must be closed while ModTrap takes its copy out of its mod. Close MO2, then go on.")
            job = next((j for j in self.demaster_jobs() if j["job"] == name), None)
            if job is None or job["state"] != "installed":
                raise Bad("that demaster is not in place")
            can = [x for x in job["remade"] if x["ok"] and (not isinstance(wanted, list) or x["plugin"] in wanted)]
            if not can:
                if quiet:
                    return {"retired": []}
                raise Bad("no copy of ModTrap's can be retired there: " + ("; ".join(
                    "%s: %s" % (x["plugin"], x["why"]) for x in job["remade"]) or "no original has been made anew"))
            work = self._jobs_dir() / name
            mod_dir = api.model.instance.mods_dir / job["mod_name"]
            hist = history.History(api.store.dir(api.session.id))
            for x in can:
                src, dst = mod_dir / x["plugin"], work / "retired" / x["plugin"]
                try:
                    if not src.is_file():
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                    if safe.sha256(dst) != safe.sha256(src):
                        raise OSError("the copy kept in the job's folder is not whole")
                    src.unlink()
                except OSError as e:
                    raise Bad("%s could not be retired: %s. What was retired before it stays so." % (x["plugin"], logbook.why(e))) from None
                gone.append(x["plugin"])
                hist.add("copy retired", plugin=x["plugin"], mod=job["mod_name"], now_in=x["original"],
                         why="a tool made the plugin anew, without the mod")
                log.info("ModTrap's copy of %s is retired from “%s”: the plugin a tool made anew in “%s” now counts",
                         x["plugin"], job["mod_name"], x["original"])
            if gone:
                try:
                    with open(work / "installed.json", "rb") as f:
                        done = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
                    done["retired"] = sorted(set(done.get("retired", [])) | set(gone))
                    paths.write_atomic(work / "installed.json", (json.dumps(done, indent=1) + "\n").encode("utf-8"))
                except (OSError, ValueError) as e:
                    log.warn("the retiring could not be written down: %s", logbook.why(e))
        if gone:
            api.open(api.folder, api.profile or None, session=api.session)
        return {"retired": gone}

    def retire_remade(self) -> None:
        """After a tool's run that ModTrap started: every copy of ModTrap's that the run made needless is retired,
        if the owner's setting says so. Never raises: a tool's run must end cleanly whatever comes of this."""
        try:
            if self.api.settings().get("retire_copies") is False:
                return
            for job in self.demaster_jobs():
                if job["state"] == "installed" and any(x["ok"] for x in job["remade"]):
                    self.demaster_retire({"job": job["job"]}, quiet=True)
        except Bad as e:
            log.warn("ModTrap's copy was not retired by itself: %s", e)
        except Exception as e:
            log.warn("ModTrap's copy was not retired by itself: %s", logbook.why(e))

    def _stale(self, job_dir: Path, plugins: list[str]) -> list[str]:
        """The demastered plugins whose original has changed since. ModTrap's copy lies in ModTrap's own mod, above
        the original; when a tool makes the original again, the copy hides the newer file (WHY§56). The original
        as it was is known from the job's safe folder; a file is hashed again only when its size or time changed."""
        try:
            items = safe.Safe(job_dir / "safe").items
        except safe.Refused:
            return []
        want = {fold(n) for n in plugins}
        out = []
        for item in items:
            p = Path(item["path"])
            if fold(p.name) not in want:
                continue
            try:
                st = p.stat()
            except OSError:
                continue                                    # gone: nothing newer is being hidden
            key = (str(p), st.st_size, st.st_mtime_ns)
            if key not in self._hashes:
                try:
                    self._hashes[key] = safe.sha256(p)
                except OSError:
                    continue
            if self._hashes[key] != item["sha256"]:
                out.append(p.name)
        return out

    def demaster_revert(self, body: dict) -> dict:
        self.api.wait_mo2_gone()                # a MO2 of ModTrap's own last run may still be leaving (WHY§67)
        api = self.api
        name = body.get("job")
        if not isinstance(name, str) or not re.fullmatch(r"demaster-[0-9]{8}-[0-9]{6}(-[0-9]+)?", name):
            raise Bad("that is not one of this session's demasters")
        self._here_only(self._jobs_dir() / name)
        if body.get("finish") is True:
            with self._lock:
                api._need()
                if api._busy():
                    raise Bad("something else is going; wait for it to end")
                if api.unsettled():
                    raise Bad(api.unsettled() + "; try again in a moment")
                if self.closed() is not True:
                    raise Bad("MO2 must be closed while ModTrap puts the plugins back in the load order. Close MO2, then go on.")
                work = self._jobs_dir() / name
                if not (work / "installed.json").is_file():
                    raise Bad("that demaster was never put in place")
                out = self._revert_finish(name, work, safe.Safe(work / "safe"))
            api.open(api.folder, api.profile or None, session=api.session)
            return out
        with self._lock:
            api._need()
            if api._busy():
                raise Bad("something else is going; wait for it to end")
            if api.unsettled():
                raise Bad(api.unsettled() + "; try again in a moment")
            if self.closed() is not True:
                raise Bad("MO2 must be closed while ModTrap puts the mod list back. Close MO2, then go on.")
            work = self._jobs_dir() / name
            if not (work / "installed.json").is_file():
                raise Bad("that demaster was never put in place")
            the_safe = safe.Safe(work / "safe")
            if the_safe.reverted:
                raise Bad("that demaster has been put back already")
            if (work / FORGOTTEN).is_file():
                raise Bad("ModTrap was told to forget that demaster: it no longer reverts it")
            try:
                what = the_safe.revert(False)
            except safe.Refused:
                # The lists changed since (MO2 has run): take back ModTrap's own changes line by line instead.
                try:
                    with open(work / "installed.json", "rb") as f:
                        done = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
                    m = api._need()
                    what = demaster.undo_by_line(m.instance.profiles_dir / m.instance.profile, the_safe, done, m.instance)
                except (OSError, ValueError) as e:
                    raise Bad("this demaster's record cannot be read: %s" % logbook.why(e)) from None
            # Back to how things stood before the demaster, whatever came after it (WHY§81): a plugin ModTrap
            # demastered that a tool has since made anew gets its original back, and so does a tool's output that
            # ModTrap kept before it started the tool. What is there now is set aside in the job's folder first.
            m = api._need()
            originals = self._originals_back(the_safe, work, m.instance.profiles_dir / m.instance.profile)
            settings_back = self._settings_back(work)        # before the tools' output: a file ModTrap edited after a tool's run is first as the tool left it
            tools_back = self._tools_back(work)
            # A plugin of ModTrap's own mod that a tool has written anew in place (MO2 writes to the file that wins, and
            # ModTrap's copy won): not as ModTrap made it, so Revert left it there. It is set aside, kept, so that
            # ModTrap's mod can go and the original, back in force, is the only one (WHY§95).
            rewritten = 0
            for path in list(what.get("left", [])):
                p = Path(path)
                try:
                    if p.is_file():
                        self._aside(p, work / "set-aside-by-revert" / "modtraps-own-mod")
                        p.unlink()
                        rewritten += 1
                        log.info("%s in ModTrap's own mod had been written anew by a tool: it is set aside in the job's folder", p.name)
                        try:
                            p.parent.rmdir()
                        except OSError:
                            pass
                except OSError as e:
                    log.warn("%s in ModTrap's own mod could not be set aside: %s", p.name, logbook.why(e))
            what["left"] = [x for x in what.get("left", []) if Path(x).exists()]
            what["restore"] = list(what["restore"]) + originals
            history.History(api.store.dir(api.session.id)).add(
                "reverted", why="the owner asked", job=name, restored=[Path(p).name for p in what["restore"]],
                removed=[Path(p).name for p in what["remove"]], tools=tools_back["titles"], not_kept=tools_back["not_kept"],
                placed=list(what.get("placed", [])), notes=[logbook.mask(n) for n in what.get("notes", [])],
                settings=settings_back["back"], settings_left=settings_back["left"])
            # Whatever the page still shows of a demaster describes the modlist as it was before this Revert: the
            # one that was reverted, or one still waiting to be put in place (WHY§62). It goes.
            if self.dm is not None and (self.dm.dir.name == name or self.dm_state in ("verified", "failed")):
                self._drop("the modlist was put back by Revert")
            log.info("the demaster %s was put back%s: %d file(s) restored, %d of ModTrap's removed%s", name,
                     " line by line, because the lists had changed since" if what.get("how") == "by line" else "",
                     len(what["restore"]), len(what["remove"]),
                     ", %d plugin(s) back at their places in the load order" % len(what["placed"]) if what.get("placed") else "")
        process.BOARD.drop("dry", "change", "install")     # put back: the Process tab shows a demaster still to come
        api.open(api.folder, api.profile or None, session=api.session)
        return {"job": name, "restored": len(what["restore"]), "removed": len(what["remove"]),
                "how": what.get("how", "whole"), "left": [Path(p).name for p in what.get("left", [])],
                "placed": len(what.get("placed", [])), "notes": [logbook.mask(n) for n in what.get("notes", [])],
                "tools": tools_back["titles"], "tools_not_kept": tools_back["not_kept"], "set_aside": tools_back["aside"] + len(originals) + rewritten}

    def _installed(self, work: Path) -> dict:
        try:
            with open(work / "installed.json", "rb") as f:
                done = json.loads(f.read(16 * 1024 * 1024).decode("utf-8"))
        except (OSError, ValueError) as e:
            raise Bad("this demaster's record cannot be read: %s" % logbook.why(e)) from None
        if not isinstance(done, dict):
            raise Bad("this demaster's record cannot be read")
        return done

    def _unfinished(self, work: Path, done: dict) -> list[str]:
        """For a demaster that was reverted: the plugins it had taken out of the game that are not back at their
        places in the load order (WHY§83). Only said while every mod it had disabled is enabled: a later demaster
        of the same mods has them out again by intent. Never raises."""
        try:
            m = self.api.model
            if m is None:
                return []
            inst = m.instance
            pdir = inst.profiles_dir / inst.profile
            key = (work.name, id(m)) + tuple((pdir / n).stat().st_mtime_ns for n in ("modlist.txt", "plugins.txt", "loadorder.txt"))
            if self._gap_memo[0] == key:
                return self._gap_memo[1]
            mods = [inst.mod(n) for n in done.get("disabled", []) if isinstance(n, str)]
            names: list[str] = []
            if not any(x is None or not x.enabled for x in mods):
                gap = demaster.lists_gap(pdir, safe.Safe(work / "safe"), inst, done)
                names = [] if gap is None else [n for n, _b, _a in gap["place"]] + list(gap["activate"])
            self._gap_memo = (key, names)
            return names
        except Exception:
            return []

    @staticmethod
    def _left_behind(work: Path) -> list[str]:
        """For a demaster that was reverted: the plugins of ModTrap's own mod that are still on disk. A Revert leaves
        one that is no longer as ModTrap made it (a tool wrote it anew in place); from 0.3.25 it sets it aside, and
        one made before that left it, with ModTrap's mod folder around it (WHY§96). Never raises."""
        try:
            return [Path(a["path"]).name for a in safe.Safe(work / "safe").added if Path(a["path"]).is_file()]
        except Exception:
            return []

    def _revert_finish(self, name: str, work: Path, the_safe: safe.Safe) -> dict:
        """A Revert made before ModTrap put plugin lines back (or cut short): the plugins the demaster had taken out
        go back to their places in the load order. Nothing else is touched. Called with the lock held, MO2 closed;
        the caller reads the modlist again."""
        api = self.api
        if not the_safe.reverted:
            raise Bad("that demaster is still in place: Revert it first")
        done = self._installed(work)
        m = api._need()
        pdir = m.instance.profiles_dir / m.instance.profile
        gap = demaster.lists_gap(pdir, the_safe, m.instance, done)
        behind = [Path(a["path"]) for a in the_safe.added if Path(a["path"]).is_file()]
        if gap is None and not behind:
            raise Bad("the safe folder's copies of the plugin lists are not there any more, so ModTrap cannot say "
                      "where the plugins stood")
        gap = gap or {"place": [], "activate": []}
        placed, notes = demaster.lists_back(pdir, gap, the_safe)
        # What the Revert left of ModTrap's own mod (WHY§96): set aside, kept, and the emptied folder taken away. Only
        # while the mod is not in MO2's list any more: a folder MO2 has listed again is MO2's and the owner's.
        aside = 0
        listed = m.instance.mod(str(done.get("mod", ""))) if done.get("mod") else None
        if behind and listed is not None and listed.listed:
            notes.append("ModTrap's own mod “%s” is in MO2's list again, so ModTrap leaves it alone: remove it in MO2" % done.get("mod"))
        else:
            for p in behind:
                try:
                    self._aside(p, work / "set-aside-by-revert" / "modtraps-own-mod")
                    p.unlink()
                    aside += 1
                    try:
                        p.parent.rmdir()
                    except OSError:
                        pass
                except OSError as e:
                    notes.append("%s could not be set aside: %s" % (p.name, logbook.why(e)))
        history.History(api.store.dir(api.session.id)).add(
            "revert finished", job=name, placed=placed + list(gap["activate"]), notes=[logbook.mask(n) for n in notes],
            left=[p.name for p in behind] if aside else [])
        log.info("the Revert of %s is finished: %d plugin(s) back at their places in the load order, %d left in ModTrap's "
                 "own mod set aside%s", name, len(placed) + len(gap["activate"]), aside, "; " + "; ".join(notes) if notes else "")
        return {"job": name, "placed": len(placed) + len(gap["activate"]), "notes": [logbook.mask(n) for n in notes],
                "how": "finish", "restored": 0, "removed": 0, "left": [], "tools": [], "tools_not_kept": [], "set_aside": aside}

    # --- a strong Revert (WHY§81) ------------------------------------------------------------------------------------

    @staticmethod
    def _aside(path: Path, folder: Path) -> None:
        """Moves a file that is about to be replaced into the job's folder, so that nothing made since is lost."""
        folder.mkdir(parents=True, exist_ok=True)
        dst, n = folder / path.name, 2
        while dst.exists():
            dst, n = folder / ("%s.%d" % (path.name, n)), n + 1
        shutil.copy2(path, dst)

    def _originals_back(self, the_safe: safe.Safe, work: Path, profile_dir: Path) -> list[str]:
        """Every plugin whose original ModTrap copied into the safe folder and that is no longer that original (a
        tool has made it anew, or it is gone) is put back as it was. The profile's lists are not touched here."""
        back = []
        for item in the_safe.items:
            p = Path(item["path"])
            if p.parent == profile_dir:
                continue
            try:
                if p.is_file() and safe.sha256(p) == item["sha256"]:
                    continue
                src = the_safe.files / item["copy"]
                if safe.sha256(src) != item["sha256"]:
                    log.warn("the safe folder's copy of %s is no longer what was taken; it was not put back", p.name)
                    continue
                if p.is_file():
                    self._aside(p, work / "set-aside-by-revert")
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_name(p.name + ".modtrap-revert")
                shutil.copy2(src, tmp)
                os.replace(tmp, p)
                back.append(str(p))
                log.info("%s is put back as it was before the demaster; what a tool made of it since is kept in the job's folder", p.name)
            except OSError as e:
                log.warn("%s could not be put back as it was: %s", p.name, logbook.why(e))
        return back

    def before_tool(self, title: str, made: list[Path], folder: Path | None) -> None:
        """Before ModTrap starts a tool while a demaster is in place: a copy of what the tool is about to write over
        (its output mod's files and the plugins it made) goes into that demaster's folder, once for each tool, so
        that Revert can bring the modlist back to how it stood before the demaster. Too large an output is not
        kept, and Revert then says that the tool is to run again. Never raises."""
        try:
            job = next((j for j in self.demaster_jobs() if j["state"] == "installed"), None)
            if job is None:
                return
            work = self._jobs_dir() / job["job"] / "tool-before" / re.sub(r"[^A-Za-z0-9._-]+", "_", title)[:60]
            if (work / "manifest.json").is_file():
                return                                   # the first copy is the state before the demaster's tools
            files: list[Path] = []
            if folder is not None and folder.is_dir():
                for here, _dirs, names in os.walk(folder):
                    files += [Path(here) / n for n in names]
                    if len(files) > TOOL_KEEP_FILES:
                        break
            files += [x for x in made if x.is_file() and x not in files]
            total = 0
            for f in files:
                try:
                    total += f.stat().st_size
                except OSError:
                    pass
            work.mkdir(parents=True, exist_ok=True)
            record: dict = {"title": title, "folder": str(folder) if folder is not None else "", "files": [],
                            "when": time.strftime("%Y-%m-%dT%H:%M:%S")}
            if len(files) > TOOL_KEEP_FILES or total > TOOL_KEEP_BYTES:
                record["skipped"] = "%d file(s), %d MB: more than ModTrap keeps a copy of" % (len(files), total // (1024 * 1024))
                log.warn("“%s”: its output is too large to keep a copy of (%s). After a Revert, run it again.", title, record["skipped"])
            else:
                for i, f in enumerate(files):
                    copy = "%05d-%s" % (i + 1, f.name)
                    (work / "files").mkdir(exist_ok=True)
                    shutil.copy2(f, work / "files" / copy)
                    record["files"].append({"path": str(f), "copy": copy, "sha256": safe.sha256(f)})
                log.info("“%s”: a copy of its output as it is now (%d file(s)) is kept with the demaster, for Revert", title, len(files))
            paths.write_atomic(work / "manifest.json", (json.dumps(record, indent=1) + "\n").encode("utf-8"))
        except Exception as e:
            log.warn("a copy of “%s”'s output could not be kept for Revert: %s", title, logbook.why(e))

    def _tools_back(self, work: Path) -> dict:
        """Puts back each tool's output that was kept before ModTrap started the tool (`before_tool`): files changed
        since are replaced by the kept ones, files the run added are set aside. What was too large to keep is named."""
        out = {"titles": [], "not_kept": [], "aside": 0}
        base = work / "tool-before"
        try:
            kept = sorted((d for d in base.iterdir() if (d / "manifest.json").is_file()), reverse=True)
        except OSError:
            return out
        for d in kept:
            try:
                with open(d / "manifest.json", "rb") as f:
                    rec = json.loads(f.read(64 * 1024 * 1024).decode("utf-8"))
            except (OSError, ValueError):
                continue
            title = str(rec.get("title", d.name))
            if rec.get("skipped"):
                out["not_kept"].append(title)
                continue
            aside = work / "set-aside-by-revert" / d.name
            known = set()
            changed = 0
            for item in rec.get("files", []):
                p = Path(item["path"])
                known.add(str(p))
                try:
                    if p.is_file() and safe.sha256(p) == item["sha256"]:
                        continue
                    if p.is_file():
                        self._aside(p, aside)
                        out["aside"] += 1
                    p.parent.mkdir(parents=True, exist_ok=True)
                    tmp = p.with_name(p.name + ".modtrap-revert")
                    shutil.copy2(d / "files" / item["copy"], tmp)
                    os.replace(tmp, p)
                    changed += 1
                except OSError as e:
                    log.warn("%s of “%s” could not be put back: %s", p.name, title, logbook.why(e))
            folder = Path(rec["folder"]) if rec.get("folder") else None
            if folder is not None and folder.is_dir():
                for here, _dirs, names in os.walk(folder):
                    for n in names:
                        p = Path(here) / n
                        if str(p) not in known:               # the run added it: out of the way, kept
                            try:
                                self._aside(p, aside)
                                p.unlink()
                                out["aside"] += 1
                                changed += 1
                            except OSError as e:
                                log.warn("%s of “%s” could not be set aside: %s", n, title, logbook.why(e))
            out["titles"].append(title)
            log.info("“%s”: its output is put back as it was before the demaster (%d file(s) changed back or set aside)", title, changed)
        return out

    def _drop(self, why: str) -> None:
        """Forgets the demaster in hand that was not put in place. Its files stay in its job folder; nothing in
        the modlist was changed by it."""
        if self.dm is not None and self.dm_state == "verified":
            log.info("the demaster that was waiting to be put in place is dropped: %s. Nothing of it was in the "
                     "modlist; run “Demaster Selected” again when you want it.", why)
        self.dm, self.dm_state, self.dm_check, self.dm_message = None, "", None, ""
        process.BOARD.drop("change", "install")           # the Process tab starts these over (WHY§71)

    def demaster_drop(self, body: dict) -> dict:
        with self._lock:
            if self.dm_state == "working":
                raise Bad("the demaster is still running; wait for it to end")
            if self.dm_state in ("verified", "failed"):
                self._drop("you said not now")
        return self.demaster_public()

    def demaster_public(self) -> dict:
        dm = self.dm
        # New plugins that wait to be put in place were made for the modlist as it was read then. Once it has
        # been read again (a Rescan, an add, a Revert, a change in MO2) they are no longer offered (WHY§62).
        if dm is not None and self.dm_state == "verified" and self.api.status == "ready" \
                and self.api.model is not None and dm.model is not self.api.model:
            self._drop("the modlist has been read again since")
            dm = None
        out: dict = {"state": self.dm_state, "message": self.dm_message, "jobs": self.demaster_jobs(), "library": self.library()}
        if dm is not None:
            out.update({"job": dm.dir.name, "plan": self._plan_public(dm.plan), "written": list(dm.written),
                        "check": self.dm_check})
            if self.dm_state == "verified":
                out["mo2_closed"] = self.closed()
        return out

    def post(self, path: str, body: dict) -> dict:
        if path == "/api/probe/start":
            return self.probe_start(body)
        if path == "/api/probe/stop":
            return self.probe_stop(body)
        if path == "/api/probe/cleanup":
            return self.probe_cleanup(body)
        if path == "/api/demaster/plan":
            return self.demaster_plan(body)
        if path == "/api/demaster/start":
            return self.demaster_start(body)
        if path == "/api/demaster/install":
            return self.demaster_install(body)
        if path == "/api/demaster/revert":
            return self.demaster_revert(body)
        if path == "/api/demaster/drop":
            return self.demaster_drop(body)
        if path == "/api/demaster/retire":
            return self.demaster_retire(body)
        if path == "/api/jobs/clear":
            return self.jobs_clear(body)
        if path == "/api/add/plan":
            return self.plan(body)
        if path == "/api/transfer/place":
            return self.transfer_place(body)
        if path == "/api/steps/settings/fix":
            return self.settings_fix(body)
        if path == "/api/demaster/places":
            return self.places_back(body)
        if path == "/api/demaster/purge":
            return self.demaster_purge(body)
        if path == "/api/demaster/forget":
            return self.demaster_forget(body)
        if path == "/api/probe/reset":
            return self.probe_reset(body)
        if path == "/api/separator/add":
            return self.separator(body)
        if path == "/api/list/set":
            return self.list_set(body)
        if path == "/api/list/move":
            return self.list_move(body)
        if path == "/api/list/uninstall":
            return self.list_uninstall(body)
        if path == "/api/list/rename":
            return self.list_rename(body)
        if path == "/api/list/undo":
            return self.list_undo(body)
        if path == "/api/list/plugins/set":
            return self.plugins_set(body)
        if path == "/api/list/plugins/move":
            return self.plugins_move(body)
        if path == "/api/list/plugins/group":
            return self.plugins_group(body)
        if path == "/api/add/run":
            return self.run(body)
        return self.revert(body)
