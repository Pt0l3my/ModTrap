"""The bridge between Claude Code and a running ModTrap (MT112, DESIGN§63): `python -m modtrap mcp`.

Claude Code starts it and speaks the Model Context Protocol with it over its standard input and output, one JSON
message to a line. It holds nothing and decides nothing: it names the tools, and hands each call to the ModTrap that
is running on this PC, which it finds by the note ModTrap leaves in its own folder (handover.py). The note's `agent`
key opens the tools and nothing else. With no ModTrap running, each call says so.

Written from the protocol's own published description; no library is used."""

from __future__ import annotations

import http.client
import json
import os
import sys
import threading
from typing import BinaryIO, Callable

from . import NAME, VERSION, agentdefs, handover

PATH = "/api/agent/call"
HEADER = "X-ModTrap-Agent"
KNOWN = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
WAIT = 20 * 60.0                        # an answer may wait for the owner's Allow (agent.ASK_WAIT)
IN_CHAT = "MODTRAP_IN_CHAT"
CLOSED = "ModTrap is not running, or is too old for this. Start ModTrap on this PC, then try again."


def ask(tool: str, args: dict) -> dict:
    """One call, handed to the running ModTrap."""
    r = handover.running()
    key = r.get("agent") if r else None
    if not isinstance(key, str) or not key:
        return {"text": CLOSED, "error": True}
    try:
        conn = http.client.HTTPConnection(handover.HOST, r["port"], timeout=WAIT)
        try:
            conn.request("POST", PATH, body=json.dumps({"tool": tool, "args": args}).encode("utf-8"), headers={HEADER: key, "Content-Type": "application/json"})
            resp = conn.getresponse()
            got = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8"))
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError):
        return {"text": CLOSED, "error": True}
    if resp.status != 200 or not isinstance(got, dict) or not isinstance(got.get("text"), str):
        return {"text": "ModTrap did not take the call: %s" % (got.get("error") if isinstance(got, dict) else resp.status), "error": True}
    return got


def answer(msg: object, call: Callable[[str, dict], dict] = ask) -> dict | None:
    """The answer to one message; None for one that wants none."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "not a request"}}
    ident, method, params = msg.get("id"), msg.get("method"), msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if ident is None or not isinstance(method, str):
        return None                                          # a notification, or an answer to something never asked
    if method == "initialize":
        want = params.get("protocolVersion")
        result: dict = {"protocolVersion": want if want in KNOWN else KNOWN[0], "capabilities": {"tools": {}}, "serverInfo": {"name": agentdefs.SERVER, "title": NAME, "version": VERSION}}
        if not os.environ.get(IN_CHAT):                      # the Chat tab has them in its own instructions already
            result["instructions"] = agentdefs.INSTRUCTIONS
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": agentdefs.listing()}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        if not isinstance(name, str) or name not in agentdefs.BY_NAME:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "there is no tool of that name"}}
        got = call(name, args if isinstance(args, dict) else {})
        result = {"content": [{"type": "text", "text": got["text"]}], "isError": bool(got.get("error"))}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "not something this server does"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(source: BinaryIO | None = None, sink: BinaryIO | None = None, call: Callable[[str, dict], dict] = ask) -> int:
    """Answers until the input ends. Calls are answered as they finish, several at a time."""
    source, sink = source or sys.stdin.buffer, sink or sys.stdout.buffer
    lock, open_calls = threading.Lock(), []

    def send(out: dict | None) -> None:
        if out is None:
            return
        with lock:
            try:
                sink.write(json.dumps(out, ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n")
                sink.flush()
            except (OSError, ValueError):
                pass
    for line in iter(source.readline, b""):
        if not line.strip():
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}})
            continue
        if isinstance(msg, dict) and msg.get("method") == "tools/call":
            t = threading.Thread(target=lambda m=msg: send(answer(m, call)), name="call", daemon=True)
            t.start()
            open_calls = [x for x in open_calls if x.is_alive()] + [t]
        else:
            send(answer(msg, call))
    for t in open_calls:                                     # the input ended: what is nearly done is let finish
        t.join(2.0)
    return 0


__all__ = ["HEADER", "PATH", "answer", "ask", "serve"]
