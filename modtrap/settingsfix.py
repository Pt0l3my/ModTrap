"""What ModTrap can take out of a settings file that names a plugin of a mod that was taken out (MT91, WHY§161).

A settings file of another mod can hold lines that are only there for the mod: a section headed by the plugin's
name, or the part of a distributor's line that leaves the mod's things out. Where ModTrap can say what taking such
a thing out means, it offers to do it; where it cannot, the line stays the owner's. Three kinds of edit:

    section     a line that is exactly "[<the plugin's name>]", with every line under it up to the next section.
                What is keyed to the plugin goes with the plugin; nothing of another section is touched.
    exclusion   in a line of a file laid out with pipes (TL01§23), the part of a filter that begins with "-" and
                names the plugin. The rest of the line stays; a filter left empty becomes NONE, the layout's own
                word for "no filter".
    line        a line of a file ModTrap does not read the layout of. It is taken out whole, on the owner's word
                only, never by itself: what the line is for is not known.

    pieces      in Tailor's saved outfits (TL01§27): the pieces of one outfit that come from the plugin, where the outfit
                keeps a piece of another plugin. Tailor passes such a piece over as it is, so taking it out changes
                nothing in the game. An outfit made only of the plugin's pieces is left as it is: its number is
                named in Tailor's other files.

Nothing here opens or writes a file: `plan` works on text, `apply` gives the new text. A file is written by
`changes.Changes.settings_fix`, with a copy kept first.
"""

from __future__ import annotations

import json
import re

HEADER = re.compile(r"\[\s*(.+?)\s*\]\s*(?:[;#].*)?")
EDITS = 400                    # the edits of one file that are planned


def decode(raw: bytes) -> tuple[str, str] | None:
    """The file's text and the name of what it is written in, or None where writing the text back would not give
    the same bytes: such a file is not ModTrap's to edit."""
    for codec in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            text = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        if text.encode(codec) == raw:
            return text, codec
    return None


def without_exclusion(line: str, lows: list[str]) -> str | None:
    """A line laid out with pipes, without the parts of its filters that begin with "-" and name one of these
    plugins. None where the line has no such part."""
    if "=" not in line:
        return None
    head, rest = line.split("=", 1)
    fields = rest.split("|")
    changed = False
    for i in range(1, len(fields)):
        items, here = [], False
        for item in fields[i].split(","):
            parts = item.split("+")
            kept = [p for p in parts if not (p.strip().startswith("-") and any(low in p.lower() for low in lows))]
            here = here or len(kept) != len(parts)
            if kept:
                items.append("+".join(kept))
        if not here:
            continue
        changed = True
        if not "".join(items).strip():
            tail = fields[i][len(fields[i].rstrip()):]
            fields[i] = (" " if fields[i].startswith(" ") else "") + "NONE" + tail
        else:
            fields[i] = ",".join(items)
    return head + "=" + "|".join(fields) if changed else None


def plan(text: str, lows: list[str], layout: str, wheres: dict[int, str], is_json: bool = False) -> list[dict]:
    """The edits ModTrap can make to this text. `wheres` gives, for each line that names one of the plugins (by its
    number, from 1), where in the line (`steps.where_named`). Each edit: {"kind", "n", "to", "sure", "what", and
    for an exclusion "new"}; lines `n` to `to` are taken out, or line `n` is replaced by `new`. `sure` says that
    ModTrap knows what the edit means, and may make it without being asked each time."""
    if is_json or layout == "conditions":
        return []                                       # a condition belongs to a structure; a line of it is not taken out alone
    lines = text.splitlines()
    out: list[dict] = []
    covered = 0                                         # the last line a section's edit already takes
    for n in sorted(wheres):
        if n <= covered or not 0 < n <= len(lines) or len(out) >= EDITS:
            continue
        where, line = wheres[n], lines[n - 1]
        if where == "leaves out":
            new = without_exclusion(line, lows)
            if new is not None and new != line:
                out.append({"kind": "exclusion", "n": n, "to": n, "sure": True, "new": new,
                            "what": "line %d: the part that leaves the mod's things out is taken out of it; the rest of the line stays" % n})
            continue
        if where != "":
            continue                                    # a line its framework deals with by itself (or a condition): nothing to take out
        head = HEADER.fullmatch(line.strip())
        if head and head.group(1).lower() in lows:
            end = n
            while end < len(lines) and not lines[end].lstrip().startswith("["):
                end += 1
            under = sum(1 for x in lines[n:end] if x.strip())
            out.append({"kind": "section", "n": n, "to": end, "sure": True,
                        "what": "lines %d to %d: the section headed %s, with the %d line(s) under it; they are keyed to the plugin" % (
                            n, end, line.strip(), under) if end > n else "line %d: the section headed %s, which has nothing under it" % (n, line.strip())})
            covered = end
        else:
            out.append({"kind": "line", "n": n, "to": n, "sure": False,
                        "what": "line %d is taken out whole; what it is for is not something ModTrap knows" % n})
    return out


def _tailor_text(tree: object, like: str) -> str:
    """Tailor's saved outfits as Tailor itself writes them (TL01§27): two spaces to a level, nothing escaped that
    need not be, with the line ends and the last line end of `like`."""
    body = json.dumps(tree, indent=2, ensure_ascii=False)
    crlf = "\r\n" in like
    end = like[len(like.rstrip("\r\n")):]
    return (body.replace("\n", "\r\n") if crlf else body) + end


def tailor_tree(text: str) -> dict | None:
    """The file as a tree, where it is laid out exactly as Tailor writes it, so that ModTrap can write it back the
    same but for what it takes out. None for anything else: such a file is read, never written."""
    try:
        tree = json.loads(text)
    except ValueError:
        return None
    if not isinstance(tree, dict) or not isinstance(tree.get("outfits"), list):
        return None
    if "\r\n" in text and "\n" in text.replace("\r\n", ""):
        return None                                      # line ends of two kinds
    return tree if _tailor_text(tree, text) == text else None


def tailor_pieces(outfit: object, lows: list[str]) -> tuple[list, list] | None:
    """One saved outfit's pieces: those that come from one of these plugins, and the others. None where it is not
    an outfit with a list of pieces."""
    items = outfit.get("items") if isinstance(outfit, dict) else None
    if not isinstance(items, list):
        return None
    mine = [i for i in items if isinstance(i, dict) and isinstance(i.get("plugin"), str) and i["plugin"].strip().lower() in lows]
    return mine, [i for i in items if not any(i is x for x in mine)]


def tailor_plan(text: str, lows: list[str]) -> list[dict]:
    """The edits ModTrap can make to Tailor's saved outfits: for each outfit that keeps a piece of another plugin,
    its pieces from these plugins are taken out (TL01§27). One edit to an outfit, by the outfit's own number."""
    tree = tailor_tree(text)
    if tree is None:
        return []
    out: list[dict] = []
    seen: set[int] = set()
    for o in tree["outfits"]:
        got = tailor_pieces(o, lows)
        oid = o.get("id") if isinstance(o, dict) else None
        if isinstance(oid, bool) or not isinstance(oid, int):
            continue
        first = oid not in seen
        seen.add(oid)
        if got is None or not got[0] or not got[1] or not first or len(out) >= EDITS:
            continue
        out.append({"kind": "pieces", "n": 0, "to": 0, "sure": True, "outfit": oid, "plugins": sorted(lows),
                    "what": "the saved outfit “%s”: %d piece(s) that come from the mod are taken out of it; its %d other piece(s) stay. "
                            "Tailor passes over a piece whose plugin is not loaded, so nothing changes in the game" % (
                                str(o.get("name", ""))[:80], len(got[0]), len(got[1]))})
    return out


def _tailor_apply(text: str, edits: list[dict]) -> str:
    tree = tailor_tree(text)
    if tree is None:
        return text
    by_id = {e["outfit"]: [str(x).lower() for x in e.get("plugins", [])] for e in edits}
    for o in tree["outfits"]:
        oid = o.get("id") if isinstance(o, dict) else None
        if isinstance(oid, bool) or not isinstance(oid, int) or oid not in by_id:
            continue
        got = tailor_pieces(o, by_id.pop(oid))             # the first outfit of that number, as planned
        if got is not None and got[0] and got[1]:
            o["items"] = got[1]
    return _tailor_text(tree, text)


def apply(text: str, edits: list[dict]) -> str:
    """The text with these edits made. Line ends are kept as they are."""
    pieces = [e for e in edits if e["kind"] == "pieces"]
    if pieces:
        return _tailor_apply(text, pieces)               # a file of Tailor's has no other kind of edit
    lines = text.splitlines(keepends=True)
    gone: set[int] = set()
    for e in edits:
        if e["kind"] == "exclusion":
            old = lines[e["n"] - 1]
            body = old.rstrip("\r\n")
            lines[e["n"] - 1] = e["new"] + old[len(body):]
        else:
            gone.update(range(e["n"], e["to"] + 1))
    return "".join(ln for i, ln in enumerate(lines, 1) if i not in gone)


__all__ = ["apply", "decode", "plan", "tailor_pieces", "tailor_plan", "tailor_tree", "without_exclusion"]
