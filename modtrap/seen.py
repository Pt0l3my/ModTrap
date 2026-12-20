"""Where each plugin last stood in the load order (MT107).

MO2 takes a plugin off its lists when its mod is disabled (MO01§10), and nothing of MO2's remembers where it stood.
So ModTrap remembers it: each time it reads the modlist, for every plugin in the load order, the plugin just above it
and the one just below. A plugin that is no longer in the load order keeps its last entry.

When a mod is installed or updated and brings a plugin the load order does not hold, it goes back where it last
stood: directly after the plugin that stood above it, where that one is still there, or else directly before the one
that stood below it. Kept with the session, for this modlist; only names, nothing of any mod's contents.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import paths
from .instance import fold

NAME = "plugin-places.json"
MAX = 50000                       # plugins remembered at most


def load(session_dir: Path | None) -> dict:
    if session_dir is None:
        return {}
    try:
        with open(session_dir / NAME, "rb") as f:
            got = json.loads(f.read(32 * 1024 * 1024).decode("utf-8"))
        return got if isinstance(got, dict) and isinstance(got.get("plugins"), dict) else {}
    except (OSError, ValueError):
        return {}


def note(session_dir: Path | None, order: list[str]) -> dict:
    """Remembers where each plugin of `order` (the load order's names, first first) stands now. Written only when
    something changed. Returns what is remembered."""
    kept = load(session_dir)
    plugins = dict(kept.get("plugins") or {})
    changed = False
    for i, n in enumerate(order):
        entry = [n, order[i - 1] if i > 0 else "", order[i + 1] if i + 1 < len(order) else ""]
        if plugins.get(fold(n)) != entry:
            plugins[fold(n)] = entry
            changed = True
    if len(plugins) > MAX:
        listed = {fold(n) for n in order}
        for k in [k for k in plugins if k not in listed][: len(plugins) - MAX]:
            del plugins[k]
        changed = True
    out = {"format": "modtrap-plugin-places/1", "plugins": plugins}
    if changed and session_dir is not None:
        try:
            paths.write_atomic(session_dir / NAME, (json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        except OSError:
            pass
    return out


def place(kept: dict, name: str, order: list[str]) -> tuple[str, str] | None:
    """Where a plugin that the load order does not hold goes back to: (the plugin it goes directly before, "" for
    the end; why, in words), or None where it was never seen, or neither plugin beside it then is there now."""
    entry = (kept.get("plugins") or {}).get(fold(name))
    if not isinstance(entry, list) or len(entry) != 3:
        return None
    _n, above, below = entry
    at = {fold(x): i for i, x in enumerate(order)}
    if fold(name) in at:
        return None
    if above and fold(above) in at:
        i = at[fold(above)] + 1
        return (order[i] if i < len(order) else ""), "where it last stood in the load order: directly after %s" % above
    if below and fold(below) in at:
        return below, "where it last stood in the load order: directly before %s" % below
    return None


__all__ = ["load", "note", "place"]
