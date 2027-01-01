"""The bridge between Claude Code and a running ModTrap (MT112, DESIGN§63): `python -m modtrap mcp`.

Claude Code starts it and speaks the Model Context Protocol with it over its standard input and output, one JSON
message to a line. It holds nothing and decides nothing: it names the tools, and hands each call to the ModTrap that
is running on this PC, which it finds by the note ModTrap leaves in its own folder (handover.py). The note's `agent`
key opens the tools and nothing else. With no ModTrap running, each call says so.

Written from the protocol's own published description; no library is used."""

from __future__ import annotations

import http.client
import functools
import json
import os
import socket
import sys
import threading
from typing import BinaryIO, Callable

from . import NAME, VERSION, agentdefs, handover

PATH = "/api/agent/call"
HEADER = "X-ModTrap-Agent"
KNOWN = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ANSWER_MOST = 16 * 1024 * 1024          # bytes of one answer: a picture is up to 4 MB, and more as text
WAIT = 28 * 60.0                        # an answer may wait for the owner's Allow (agent.ASK_WAIT, agentwork.MISSION_WAIT); Claude Code gives it half an hour
IN_CHAT = "MODTRAP_IN_CHAT"
AGENT = "MODTRAP_AGENT"                 # which agent the bridge was started for
CLOSED = "ModTrap is not running, or is too old for this. Start ModTrap on this PC, then try again."


def ask(tool: str, args: dict, opened: Callable[[http.client.HTTPConnection], None] | None = None) -> dict:
    """One call, handed to the running ModTrap. `opened` is told the connection it goes over."""
    r = handover.running()
    key = r.get("agent") if r else None
    if not isinstance(key, str) or not key:
        return {"text": CLOSED, "error": True}
    try:
        conn = http.client.HTTPConnection(handover.HOST, r["port"], timeout=WAIT)
        try:
            conn.request("POST", PATH, body=json.dumps({"tool": tool, "args": args, "talk": os.environ.get(IN_CHAT, ""), "agent": os.environ.get(AGENT, "")}).encode("utf-8"), headers={HEADER: key, "Content-Type": "application/json"})
            if opened is not None:
                opened(conn)
            resp = conn.getresponse()
            got = json.loads(resp.read(ANSWER_MOST).decode("utf-8"))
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
        result = {"tools": agentdefs.listing(os.environ.get(IN_CHAT, ""))}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        if not isinstance(name, str) or name not in agentdefs.BY_NAME:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "there is no tool of that name"}}
        got = call(name, args if isinstance(args, dict) else {})
        image = got.get("image")
        result = {"content": [{"type": "text", "text": got["text"]}, *([{"type": "image", **image}] if isinstance(image, dict) else [])], "isError": bool(got.get("error"))}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "not something this server does"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(source: BinaryIO | None = None, sink: BinaryIO | None = None, call: Callable[[str, dict], dict] = ask) -> int:
    """Answers until the input ends. Calls are answered as they finish, several at a time. One that Claude Code gives
    up (its user pressed Esc) is hung up on, so that ModTrap takes back what it was asking the owner for it."""
    source, sink = source or sys.stdin.buffer, sink or sys.stdout.buffer
    lock, open_calls = threading.Lock(), []
    lines: dict[object, http.client.HTTPConnection] = {}     # the calls that are going, by their id
    given_up: set[object] = set()

    def hang_up(ident: object) -> None:
        with lock:
            given_up.add(ident)
            conn = lines.get(ident)
        if conn is not None and conn.sock is not None:
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def opened(ident: object, conn: http.client.HTTPConnection) -> None:
        with lock:
            lines[ident] = conn
            late = ident in given_up
        if late:
            hang_up(ident)

    def one(msg: dict) -> None:
        ident = msg.get("id")
        out = answer(msg, functools.partial(ask, opened=functools.partial(opened, ident)) if call is ask else call)
        with lock:
            lines.pop(ident, None)
            unwanted = ident in given_up
        if not unwanted:                                     # the protocol wants no answer to what was given up
            send(out)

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
            t = threading.Thread(target=one, args=(msg,), name="call", daemon=True)
            t.start()
            open_calls = [x for x in open_calls if x.is_alive()] + [t]
        elif isinstance(msg, dict) and msg.get("method") == "notifications/cancelled":
            params = msg.get("params")
            ident = params.get("requestId") if isinstance(params, dict) else None
            if isinstance(ident, (str, int)):
                hang_up(ident)
        else:
            send(answer(msg, call))
    for t in open_calls:                                     # the input ended: what is nearly done is let finish
        t.join(2.0)
    return 0


__all__ = ["HEADER", "PATH", "answer", "ask", "serve"]
