"""What the web says of mods, for Claude to choose with (MT130, MT117, DESIGN§78): Nexus's public service (TL01§29, TL01§34),
GitHub, and the plugin hub of SkyrimNet (TL01§35). Each is asked only when Claude asks, with the words or numbers it gives; no
key, no sign-in, and nothing of the modlist goes along. What they answer is other people's text: it is cut short, its markup is
taken out, and it is data, never an instruction.

The hub is a public repository with one index of every plugin for SkyrimNet. It is fetched whole, kept for some hours, and looked
through here, so that what is looked for stays on the PC.
"""

from __future__ import annotations

import base64
import html
import json
import re
import time
from pathlib import Path
from typing import Callable

from . import logbook, paths, updates
from .instance import fold

log = logbook.get("lookup")
GAME, GAME_ID, SITE = "skyrimspecialedition", 1704, "site"      # tools that serve several games have their page under "site"
HUB = "https://raw.githubusercontent.com/FatelessAI/SkyrimNet-Plugins/main/index.json"
HUB_PAGE = "https://fateless.ai/plugins"
HUB_FOR = 6 * 3600                      # seconds the hub's index is good for
HUB_KEPT = 1
PAGE_MOST = 40
TEXT_MOST = 9000                        # characters of a page's description that are given
NODE = "modId name version summary endorsements downloads updatedAt createdAt adultContent category uploader { name } game { domainName }"
_TAG = re.compile(r"\[/?(?:b|i|u|s|center|left|right|size|color|font|quote|code|spoiler|heading|line|list|img|youtube|url|email|\*)(?:=[^\]]{0,300})?\]", re.IGNORECASE)
_HTML = re.compile(r"<[^<>]{1,300}>")


class Refused(Exception):
    """It could not be looked up; the text says why."""


def plain(text: object, most: int = TEXT_MOST) -> str:
    """A page's text without its markup: pictures go, an address in a link stays beside its words."""
    s = str(text or "")
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)\[img[^\]]*\].*?\[/img\]", "", s)
    s = re.sub(r"(?is)\[url=([^\]]{1,300})\](.*?)\[/url\]", lambda m: m.group(2) if m.group(1) in m.group(2) else "%s (%s)" % (m.group(2), m.group(1).strip("\"' ")), s)
    s = re.sub(r"(?i)\[\*\]", "\n- ", s)
    s = html.unescape(html.unescape(_HTML.sub("", _TAG.sub("", s))))          # Nexus writes some marks as entities of entities
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r" ?\n ?", "\n", re.sub(r"\n{3,}", "\n\n", s.replace("\r", ""))).strip()
    return s if len(s) <= most else s[:most].rstrip() + "\n[cut here: %d of %d characters]" % (most, len(s))


def _said(words: str) -> str:
    """Words as they stand in a question: a text in quotes, with nothing in it that could end it."""
    return json.dumps(re.sub(r"[*\x00-\x1f]", " ", words).strip()[:200])


def _day(text: object) -> str:
    return str(text or "")[:10]


def page_of(source: str) -> str:
    """The address of what a source names, for the owner to open."""
    kind, _, what = source.partition(":")
    return {"nexus": "https://www.nexusmods.com/%s/mods/%s" % (GAME, what), "github": "https://github.com/" + what, "hub": HUB_PAGE}.get(kind.lower(), "") if what else ""


class Lookup:
    def __init__(self, net: Callable[[], updates.Net], home: Callable[[], Path] | None = None) -> None:
        self._net, self._home = net, home
        self._hub: dict | None = None
        self._site = 0                  # the number Nexus keeps the tools' own pages under, once it was asked

    @property
    def net(self) -> updates.Net:
        return self._net()

    # --- Nexus --------------------------------------------------------------------------------------------------------

    def _nexus(self, query: str) -> dict:
        headers = {"Application-Name": "ModTrap", "Application-Version": self.net.agent.split("/", 1)[-1]}
        status, h, body = self.net.ask(updates.PUBLIC, query, headers)
        if status == 200 and isinstance(body, dict) and isinstance(body.get("data"), dict):
            return body["data"]
        errors = body.get("errors") if isinstance(body, dict) else None
        raise Refused("Nexus could not be reached (%s)" % h.get("why", "no answer") if status == 0 else "Nexus asks to wait a while (%d)" % status if status in (429, 503)
                      else "Nexus did not take the question%s" % (": " + str(errors[0].get("message", ""))[:200] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else " (%d)" % status))

    @staticmethod
    def _node(n: dict) -> dict:
        game = (n.get("game") or {}).get("domainName") or GAME
        return {"id": int(n.get("modId") or 0), "name": str(n.get("name") or ""), "version": str(n.get("version") or ""), "updated": _day(n.get("updatedAt")), "made": _day(n.get("createdAt")),
                "endorsements": int(n.get("endorsements") or 0), "downloads": int(n.get("downloads") or 0), "adult": bool(n.get("adultContent")), "category": str(n.get("category") or ""),
                "by": str((n.get("uploader") or {}).get("name") or ""), "summary": plain(n.get("summary"), 300), **({"game": game} if game != GAME else {})}

    def search(self, words: str = "", *, text: str = "", category: str = "", since_days: int = 0, sort: str = "endorsements", limit: int = 15, offset: int = 0, adult: bool = False, tools: bool = False) -> dict:
        """Mods by words of their name, or by `text` in their description; of a category; changed since some days. `tools`:
        the pages of programs that serve several games."""
        parts = ['gameDomainName: [{value: "%s", op: EQUALS}]' % (SITE if tools else GAME)]
        if category:
            parts.append("categoryName: [{value: %s, op: EQUALS}]" % _said(category))
        if text:
            parts.append("description: [{value: %s, op: MATCHES}]" % _said(text))
        if since_days:
            parts.append('updatedAt: [{value: "%d", op: GTE}]' % int(time.time() - since_days * 86400))
        if not adult:
            parts.append("adultContent: [{value: false, op: EQUALS}]")
        order = {"endorsements": "endorsements", "updated": "updatedAt", "new": "createdAt", "downloads": "downloads"}.get(sort, "endorsements")

        def ask(name: str) -> dict:
            q = "{ mods(filter: {%s}, sort: [{%s: {direction: DESC}}], count: %d, offset: %d) { totalCount nodes { %s } } }" % (
                ", ".join([*parts, name] if name else parts), order, max(1, min(PAGE_MOST, limit)), max(0, offset), NODE)
            got = self._nexus(q).get("mods")
            if not isinstance(got, dict) or not isinstance(got.get("nodes"), list):
                raise Refused("Nexus answered in a form ModTrap does not know")
            return got
        got = ask("nameStemmed: [{value: %s, op: MATCHES}]" % _said(words) if words else "")
        if words and not got["nodes"] and not offset:           # no whole words: parts of words, next
            got = ask("name: [{value: %s, op: WILDCARD}]" % _said(words))
        return {"found": int(got.get("totalCount") or 0), "mods": [self._node(n) for n in got["nodes"] if isinstance(n, dict)]}

    def _game(self, tools: bool) -> int:
        if not tools:
            return GAME_ID
        if not self._site:
            got = self._nexus('{ game(domainName: "%s") { id } }' % SITE).get("game")
            self._site = int((got or {}).get("id") or 0) if isinstance(got, dict) else 0
            if not self._site:
                raise Refused("Nexus did not say where its pages of tools for several games are")
        return self._site

    def mod(self, number: int, tools: bool = False) -> dict:
        """One mod's page: what it says of itself, what it needs, its files."""
        game = self._game(tools)
        got = self._nexus('{ mod(modId: "%d", gameId: "%d") { %s status description legacyModRequirementsEnabled modRequirements { dlcRequirements { notes gameExpansion { name } } '
                          'nexusRequirements { totalCount nodes { modId modName notes url externalRequirement } } } } }' % (number, game, NODE)).get("mod")
        if not isinstance(got, dict):
            raise Refused("Nexus has no mod %d there" % number)
        out = {**self._node(got), "about": plain(got.get("description"))}
        if got.get("status") and got["status"] != "published":
            out["status"] = str(got["status"])
        need = got.get("modRequirements") if isinstance(got.get("modRequirements"), dict) else {}
        rows = [r for r in (need.get("nexusRequirements") or {}).get("nodes") or [] if isinstance(r, dict)]
        out["needs"] = ["%s%s%s" % (r.get("modName") or "", " (nexus:%s)" % r["modId"] if str(r.get("modId") or "0") != "0" else " (%s)" % r["url"] if r.get("url") else "", ": " + plain(r["notes"], 200) if r.get("notes") else "") for r in rows[:60]]
        out["needs"] += ["the game's %s" % (d.get("gameExpansion") or {}).get("name", "expansion") for d in need.get("dlcRequirements") or [] if isinstance(d, dict)]
        if not rows:
            out["needs_note"] = "No requirement is listed in the page's own list. That does not say that there is none: read what the page says."
        return out

    def files(self, number: int, tools: bool = False, old: bool = False) -> list[dict]:
        """A mod's files that are on offer, the newest first."""
        got = self._nexus('{ modFiles(modId: "%d", gameId: "%d") { fileId uri name version category categoryId primary description changelogText date groupId sizeInBytes sqid } }' % (number, self._game(tools))).get("modFiles")
        if not isinstance(got, list):
            raise Refused("Nexus gave no files for mod %d" % number)
        out = []
        for f in sorted((f for f in got if isinstance(f, dict)), key=lambda f: -int(f.get("date") or 0)):
            kind = str(f.get("category") or "").upper()
            if not old and kind in ("OLD_VERSION", "REMOVED", "ARCHIVED"):
                continue
            log_ = f.get("changelogText")
            out.append({"file": int(f.get("fileId") or 0), "name": str(f.get("name") or ""), "version": str(f.get("version") or ""), "kind": kind.lower().replace("_", " "), "main_one": f.get("primary") == 1,
                        "date": time.strftime("%Y-%m-%d", time.gmtime(int(f.get("date") or 0))), "size": int(str(f.get("sizeInBytes") or "0") or 0), "about": plain(f.get("description"), 400),
                        "changes": plain("\n".join(map(str, log_)), 600) if isinstance(log_, list) and log_ else "", "_time": int(f.get("date") or 0), "_code": str(f.get("sqid") or ""), "_uri": str(f.get("uri") or "")})
        return out

    def asked_for_by(self, number: int, limit: int = 20) -> dict:
        """The mods that name this one among what they need."""
        got = self._nexus('{ mod(modId: "%d", gameId: "%d") { name modRequirements { modsRequiringThisMod(count: %d) { totalCount nodes { modId modName notes } } } } }' % (number, GAME_ID, max(1, min(80, limit)))).get("mod")
        rows = ((got or {}).get("modRequirements") or {}).get("modsRequiringThisMod") or {} if isinstance(got, dict) else {}
        return {"found": int(rows.get("totalCount") or 0), "mods": ["%s (nexus:%s)" % (r.get("modName"), r.get("modId")) for r in rows.get("nodes") or [] if isinstance(r, dict)]}

    # --- GitHub -------------------------------------------------------------------------------------------------------

    def _github(self, path: str) -> object:
        status, h, body = self.net.get("https://api.github.com/" + path, {"X-GitHub-Api-Version": "2022-11-28"})
        if status == 200:
            return body
        raise Refused("GitHub could not be reached (%s)" % h.get("why", "no answer") if status == 0 else "GitHub shows no such repository" if status == 404
                      else "GitHub allows no more questions for now: try again within the hour" if status in (403, 429) else "GitHub answered with an error (%d)" % status)

    def repo(self, name: str) -> dict:
        if not re.fullmatch(r"[\w.-]{1,80}/[\w.-]{1,120}", name):
            raise Refused("a repository is named owner/name")
        about = self._github("repos/" + name)
        about = about if isinstance(about, dict) else {}
        out = {"repository": str(about.get("full_name") or name), "about": plain(about.get("description"), 400), "stars": int(about.get("stargazers_count") or 0), "last_change": _day(about.get("pushed_at")),
               **({"archived": True} if about.get("archived") else {}), "releases": []}
        got = self._github("repos/%s/releases?per_page=5" % name)
        for r in got if isinstance(got, list) else []:
            if isinstance(r, dict) and r.get("tag_name") and not r.get("draft"):
                out["releases"].append({"tag": str(r["tag_name"]), "date": _day(r.get("published_at")), **({"pre": True} if r.get("prerelease") else {}), "about": plain(r.get("body"), 800),
                                        "files": [{"name": str(a.get("name")), "size": int(a.get("size") or 0), "_url": str(a.get("browser_download_url") or "")} for a in (r.get("assets") or [])[:30] if isinstance(a, dict)]})
        try:
            read = self._github("repos/%s/readme" % name)
            out["readme"] = plain(base64.b64decode(read.get("content") or "").decode("utf-8", "replace")) if isinstance(read, dict) else ""
        except (Refused, ValueError):
            out["readme"] = ""
        return out

    # --- the plugin hub of SkyrimNet --------------------------------------------------------------------------------------

    def _hub_file(self) -> Path | None:
        return self._home() / "cache" / "hub.json" if self._home is not None else None

    def hub(self, again: bool = False) -> dict:
        """{"when", "rows"}: every plugin of the hub, as it is now or some hours ago at most; older where it cannot be reached."""
        if self._hub is None and self._hub_file() is not None:
            try:
                got = json.loads(self._hub_file().read_text(encoding="utf-8"))
                self._hub = got if got.get("form") == HUB_KEPT and isinstance(got.get("rows"), list) else None
            except (OSError, ValueError, AttributeError):
                pass
        if self._hub is not None and not again and 0 <= time.time() - self._hub["when"] < HUB_FOR:
            return self._hub
        status, h, body = self.net.get(HUB, {})
        rows = body.get("plugins") if status == 200 and isinstance(body, dict) else None
        if not isinstance(rows, list):
            if self._hub is not None:
                log.warn("the plugin hub could not be reached: its list of %s is used", time.strftime("%Y-%m-%d %H:%M", time.localtime(self._hub["when"])))
                return dict(self._hub, old=True)
            raise Refused("the plugin hub could not be reached (%s)" % (h.get("why") or status))
        self._hub = {"form": HUB_KEPT, "when": time.time(), "rows": [self._plugin(p) for p in rows if isinstance(p, dict) and p.get("plugin_id") and not p.get("hidden")]}
        log.info("the plugin hub of SkyrimNet was read: %d plugins", len(self._hub["rows"]))
        if self._hub_file() is not None:
            try:
                self._hub_file().parent.mkdir(parents=True, exist_ok=True)
                paths.write_atomic(self._hub_file(), json.dumps(self._hub, ensure_ascii=False).encode("utf-8"))
            except OSError as e:
                log.warn("the hub's list could not be kept: %s", logbook.why(e))
        return self._hub

    @staticmethod
    def _plugin(p: dict) -> dict:
        stats, newest = p.get("stats") or {}, next((x for x in p.get("history") or [] if isinstance(x, dict)), {})
        link = str(p.get("external_url") or "")
        hit = re.match(r"https://(?:www\.)?nexusmods\.com/(?:games/)?skyrimspecialedition/mods/(\d+)", link)
        repo = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)", link)
        return {"id": str(p["plugin_id"]), "title": str(p.get("title") or ""), "about": str(p.get("tagline") or ""), "by": str(p.get("author") or ""), "tags": [str(t) for t in p.get("tags") or []][:12], "adult": bool(p.get("nsfw")),
                "mod": p.get("type") == "listing", "source": "nexus:%s" % hit.group(1) if hit else "github:%s" % repo.group(1) if repo else "", "link": link, "version": str(p.get("version") or ""), "updated": _day(p.get("last_updated")),
                "needs_skyrimnet": str(p.get("min_skyrimnet_version") or ""), "for": [[str(x.get("file") or "").lower(), x.get("required") is True] for x in p.get("mods") or [] if isinstance(x, dict) and x.get("file")],
                "downloads": int(stats.get("downloads") or 0), "endorsements": int(stats.get("endorsements") or 0), "curated": bool(p.get("curated")), "changes": str(newest.get("changelog") or "")[:1200],
                "holds": {k: v for k, v in (p.get("contents") or {}).items() if v}}

    def plugins(self, words: str = "", *, mods: bool | None = None, adult: bool = False, limit: int = 30, offset: int = 0, sort: str = "downloads") -> dict:
        """The hub's plugins: `mods` True for the ones that are mods of their own, False for those installed from SkyrimNet's
        own page, None for both."""
        got = self.hub()
        want = fold(words).split()
        rows = [p for p in got["rows"] if (adult or not p["adult"]) and (mods is None or p["mod"] == mods) and all(w in fold(" ".join((p["title"], p["about"], p["by"], *p["tags"]))) for w in want)]
        rows.sort(key=(lambda p: p["updated"]) if sort == "updated" else (lambda p: (p["curated"], p["downloads"])), reverse=True)
        return {"found": len(rows), "read": time.strftime("%Y-%m-%d %H:%M", time.localtime(got["when"])), "plugins": rows[offset:offset + limit]}

    def real(self, source: str) -> str:
        """Where a source leads in the end: a plugin of the hub that is a mod of its own lies at Nexus or GitHub."""
        kind, _, what = source.partition(":")
        if kind.lower() == "hub":
            return (self.plugin(what)["source"] or source).lower()
        return source.strip().lower()

    def plugin(self, ident: str) -> dict:
        got = next((p for p in self.hub()["rows"] if fold(p["id"]) == fold(ident)), None)
        if got is None:
            raise Refused("the hub has no plugin “%s”" % ident[:80])
        return got

    def made_for(self, files: set[str]) -> dict[str, list[dict]]:
        """For plugin files of a modlist (folded): the hub's plugins made for them, such as hand-written characters' bios."""
        out: dict[str, list[dict]] = {}
        for p in self.hub()["rows"]:
            for name, must in p["for"]:
                if must and name in files and name != "skyrimnet.esp":
                    out.setdefault(name, []).append(p)
        return out


__all__ = ["GAME", "HUB", "HUB_PAGE", "Lookup", "Refused", "SITE", "page_of", "plain"]
