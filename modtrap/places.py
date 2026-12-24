"""The places in the load order of the plugins a demaster touched (MT104).

When a demaster is put in place it notes the load order as it stands, and for every plugin it touches where that
plugin stood and which mod gave it: the plugins it demastered (their new copies are in ModTrap's own mod, under the
same file names), the patches it switched off, and the plugins of the mods it disabled.

From that note and the modlist as it is read now, `read` says for each of them where it stands now and whether that
is its place still. A place is told by the plugins around it, not by its number: when the mods' own plugins leave
the list, every plugin below them moves up by as many places and has not moved at all. So a plugin is at its place
while it stands between the same two plugins that kept their order, of those the demaster did not touch.

`moves` gives what would put back the ones that are not: each (plugin, the plugin it goes directly before), to be
made one after the other. Nothing here writes a file.
"""

from __future__ import annotations

import bisect

from . import model
from .instance import fold

DEMASTERED, OFF, OUT = "demastered", "switched off", "taken out"
ROLE_WORDS = {DEMASTERED: "demastered: its new copy is in ModTrap's mod, under the same name",
              OFF: "a patch made only for the mod: switched off, and left where it stands",
              OUT: "the mod's own plugin: its mod is disabled"}


def note(order: list[str], rows: list[tuple[str, str, str]]) -> dict:
    """What a demaster keeps when it is put in place: the load order's names as they stand, and for each plugin it
    touches (name, the mod that gave it, its role) its place in that order."""
    at = {fold(n): i for i, n in enumerate(order)}
    seen: set[str] = set()
    places = []
    for name, mod, role in rows:
        if fold(name) in seen:
            continue
        seen.add(fold(name))
        places.append({"plugin": name, "mod": mod, "role": role, "position": at.get(fold(name))})
    return {"order": list(order), "places": places}


def _steady(before: list[str], now_at: dict[str, int], touched: set[str]) -> set[str]:
    """Of the plugins the demaster did not touch that are in both orders: the most that still stand in the same
    order among themselves (the longest run that only rises). The others moved since, by something else."""
    names = [n for n in before if fold(n) in now_at and fold(n) not in touched]
    seq = [now_at[fold(n)] for n in names]
    tails: list[int] = []
    tail_at: list[int] = []
    prev: list[int | None] = [None] * len(seq)
    for i, v in enumerate(seq):
        j = bisect.bisect_left(tails, v)
        if j == len(tails):
            tails.append(v)
            tail_at.append(i)
        else:
            tails[j] = v
            tail_at[j] = i
        prev[i] = tail_at[j - 1] if j else None
    keep: set[str] = set()
    k = tail_at[-1] if tail_at else None
    while k is not None:
        keep.add(fold(names[k]))
        k = prev[k]
    return keep


def read(kept: dict | None, m: model.Model | None, order: list[str] | None = None) -> dict | None:
    """Where each plugin of the demaster's note stands now, in the modlist `m` as it was read, or, without one, in
    the load order's names alone (`order`). None where the demaster kept no such note (one put in place by an
    earlier ModTrap). {"mods": [{"mod", "plugins": [{"plugin", "role", "was", "now", "state",
    "words", "left_above", "new_above", "mod_now"}]}], "moved": [names], "moves": [(plugin, before)]}; `state` is
    "at its place", "moved", "gone" (no longer in the load order) or "unknown" (it was not in the load order when
    the demaster went in place)."""
    if not isinstance(kept, dict) or not isinstance(kept.get("order"), list) or not isinstance(kept.get("places"), list):
        return None
    before = [n for n in kept["order"] if isinstance(n, str)]
    now = [n for n, _a in m.instance.load_order] if m is not None else list(order or [])
    before_at = {fold(n): i for i, n in enumerate(before)}
    now_at = {fold(n): i for i, n in enumerate(now)}
    rows = [x for x in kept["places"] if isinstance(x, dict) and isinstance(x.get("plugin"), str)]
    touched = {fold(x["plugin"]) for x in rows}
    steady = _steady(before, now_at, touched)
    # For each place of the order as it was: the nearest plugin above it and below it that kept its order.
    above: list[str] = [""] * len(before)
    last = ""
    for i, n in enumerate(before):
        above[i] = last
        if fold(n) in steady:
            last = n
    below: list[str] = [""] * len(before)
    last = ""
    for i in range(len(before) - 1, -1, -1):
        below[i] = last
        if fold(before[i]) in steady:
            last = before[i]
    gone_before = [fold(n) not in now_at for n in before]
    gone_up_to = [0] * (len(before) + 1)
    for i, g in enumerate(gone_before):
        gone_up_to[i + 1] = gone_up_to[i] + int(g)
    new_now = [fold(n) not in before_at for n in now]
    new_up_to = [0] * (len(now) + 1)
    for i, g in enumerate(new_now):
        new_up_to[i + 1] = new_up_to[i] + int(g)

    out_rows: list[dict] = []
    moved: list[str] = []
    for x in rows:
        name, role = x["plugin"], x.get("role") if x.get("role") in ROLE_WORDS else DEMASTERED
        f = fold(name)
        was, at = before_at.get(f), now_at.get(f)
        r = m.row(name) if m is not None else None
        row = {"plugin": name, "role": role, "mod": str(x.get("mod") or ""), "was": was, "now": at,
               "mod_now": (r.source or "") if r is not None else "", "active": bool(r is not None and r.active),
               "left_above": gone_up_to[was] if was is not None else 0, "new_above": new_up_to[at] if at is not None else 0}
        if was is None:
            row["state"], row["words"] = "unknown", "it was not in the load order when the demaster went in place"
        elif at is None:
            row["state"] = "gone"
            row["words"] = ("no longer in the load order: MO2 takes a disabled mod's plugins off its lists; a Revert of the demaster puts it back at its place"
                            if role == OUT else "no longer in the load order")
        else:
            lo, hi = above[was], below[was]
            ok = (not lo or now_at[fold(lo)] < at) and (not hi or at < now_at[fold(hi)])
            row["state"] = "at its place" if ok else "moved"
            if ok:
                bits = []
                if row["left_above"]:
                    bits.append("%d plugin(s) that stood above it left the list" % row["left_above"])
                if row["new_above"]:
                    bits.append("%d new one(s) stand above it" % row["new_above"])
                row["words"] = "at its place" + (": its number changed because " + " and ".join(bits) if bits and at != was else "")
            else:
                row["words"] = "moved: it stood %s, and now stands %s" % (
                    "between %s and %s" % (lo, hi) if lo and hi else "after %s" % lo if lo else "before %s" % hi,
                    "after %s" % now[at - 1] if at > 0 else "first")
                if role != OUT:
                    moved.append(name)
        out_rows.append(row)

    # What puts the moved ones back, one after the other: each goes directly after the nearest plugin that stood
    # above it and is at its place (or was put back before it), that is: directly before whatever follows that one.
    cur = [n for n in now]
    moved_f = {fold(n) for n in moved}
    fixed = {fold(x["plugin"]) for x in out_rows if x["state"] == "at its place"} | steady
    moves: list[tuple[str, str]] = []
    for name in sorted(moved, key=lambda n: before_at[fold(n)]):
        f = fold(name)
        cur = [n for n in cur if fold(n) != f]
        anchor = next((before[i] for i in range(before_at[f] - 1, -1, -1) if fold(before[i]) in fixed and fold(before[i]) not in moved_f | {f}), "")
        at = (next(i for i, n in enumerate(cur) if fold(n) == fold(anchor)) + 1) if anchor else 0
        moves.append((name, cur[at] if at < len(cur) else ""))
        cur.insert(at, name)
        fixed.add(f)
        moved_f.discard(f)

    by_mod: dict[str, dict] = {}
    for row in out_rows:
        by_mod.setdefault(fold(row["mod"]), {"mod": row["mod"], "plugins": []})["plugins"].append(row)
    mods = sorted(by_mod.values(), key=lambda g: min((p["was"] if p["was"] is not None else 10 ** 9) for p in g["plugins"]))
    for g in mods:
        g["plugins"].sort(key=lambda p: p["was"] if p["was"] is not None else 10 ** 9)
    return {"mods": mods, "moved": moved, "moves": moves}


def line(p: dict) -> str:
    """One plugin's place, in words: for the log, the Process page and the History."""
    was = "place %d" % p["was"] if p["was"] is not None else "no place"
    now = "place %d" % p["now"] if p["now"] is not None else "not in the load order"
    return "%s (%s): %s before, %s now; %s" % (p["plugin"], p["role"], was, now, p["words"])


__all__ = ["DEMASTERED", "OFF", "OUT", "ROLE_WORDS", "line", "note", "read"]
