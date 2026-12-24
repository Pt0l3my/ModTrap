"""Settings files the owner has judged (MT100): a file of a kind ModTrap does not read line by line is the owner's to
look at once. What they say of it is kept, by the file's path inside its mod, and holds for every later demaster and
every modlist: the same file of the same framework is not asked about again. ModTrap's own home, never the modlist."""

from __future__ import annotations

import json
import re
import time

from . import paths
from .instance import fold

FILE = "judged.json"


def load() -> dict[str, dict]:
    """{path inside the mod, folded: {"file", "when"}}."""
    try:
        with open(paths.home() / FILE, "rb") as f:
            data = json.loads(f.read(4 * 1024 * 1024).decode("utf-8"))
        files = data.get("files") if isinstance(data, dict) else None
        return {k: v for k, v in files.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(files, dict) else {}
    except (OSError, ValueError):
        return {}


def key(rel: str) -> str:
    return fold(rel.replace("\\", "/").strip("/"))


def put(rel: str, on: bool) -> dict[str, dict]:
    """Notes that the owner has looked at files of this path and found nothing to do, or takes that back."""
    files = load()
    if on:
        files[key(rel)] = {"file": rel.replace("\\", "/").strip("/"), "when": time.strftime("%Y-%m-%dT%H:%M:%S")}
    else:
        files.pop(key(rel), None)
    paths.write_atomic(paths.home() / FILE, (json.dumps({"format": "modtrap-judged/1", "files": files}, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return files


def passed(rel: str, known: list[dict], files: dict[str, dict] | None) -> dict | None:
    """Why a file of this path is not left to the owner: {"by": "you", "when"} where the owner judged it, or
    {"by": "data", "why", "source"} where ModTrap's data names its kind (`mentions.json`, "passed")."""
    mine = (files or {}).get(key(rel))
    if mine:
        return {"by": "you", "when": str(mine.get("when", "")), "why": ""}
    low = rel.replace("\\", "/")
    for k in known:
        try:
            if re.search(str(k["pattern"]), low, re.IGNORECASE):
                return {"by": "data", "why": str(k.get("why", "")), "source": str(k.get("source", "")), "when": ""}
        except (re.error, KeyError):
            continue
    return None
