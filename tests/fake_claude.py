"""Stands in for Claude Code in the chat's tests: reads the message, writes the kind of lines Claude Code writes, and
does what the message's first word says. Nothing of Claude Code is in it."""

import json
import os
import sys
import time


def say(**m) -> None:
    sys.stdout.write(json.dumps(m) + "\n")
    sys.stdout.flush()


args = sys.argv[1:]
text = sys.stdin.buffer.read().decode("utf-8")
END = "The owner's message:]"                       # of what an agent is given that takes a conversation up
word = os.environ.get("FAKE_CLAUDE_DOES") or (text.rsplit(END, 1)[1] if END in text else text).split()[0]


def job(steps: list) -> None:
    """A job's conversation (MT129): this message's own steps, each a tool of ModTrap's with what it is given, called over the
    real bridge. "@last.x" stands for x of the answer before; a step that is a text is said."""
    sys.path.insert(0, os.environ.get("FAKE_ROOT", os.getcwd()))
    config = json.load(open(args[args.index("--mcp-config") + 1], encoding="utf-8"))["mcpServers"]["modtrap"]
    os.environ.update(config.get("env", {}))
    sys.path.insert(0, config["env"]["PYTHONPATH"])
    from modtrap import mcp
    say(type="system", subtype="init", session_id="11111111-2222-4333-8444-666666666666", mcp_servers=[{"name": "modtrap", "status": "connected"}])
    last: dict = {}

    def put(v):
        return [put(x) for x in v] if isinstance(v, list) else {k: put(x) for k, x in v.items()} if isinstance(v, dict) else last.get(v[6:], "") if isinstance(v, str) and v.startswith("@last.") else v
    for n, step in enumerate(steps):
        if isinstance(step, str):
            say(type="assistant", message={"id": "m%d" % n, "content": [{"type": "text", "text": step}]})
            continue
        if isinstance(step, (int, float)):
            time.sleep(step)
            continue
        tool, given = step[0], put(step[1])
        say(type="assistant", message={"id": "m%d" % n, "content": [{"type": "tool_use", "id": "t%d" % n, "name": "mcp__modtrap__" + tool, "input": given}]})
        got = mcp.ask(tool, given)
        said, bad = got.get("text", ""), bool(got.get("error"))
        with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"tool": tool, "given": given, "said": said, "error": bad}) + "\n")
        try:
            last = json.loads(said)
        except ValueError:
            last = {}
        say(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "t%d" % n, "content": [{"type": "text", "text": said[:2000]}], "is_error": bad}]})
    say(type="result", subtype="success", is_error=False, result="", session_id="11111111-2222-4333-8444-666666666666")


if os.environ.get("FAKE_JOB") and "mission" in args[args.index("--mcp-config") + 1].replace("\\", "/").split("/"):
    with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": args, "text": text}) + "\n")
    with open(os.environ["FAKE_JOB"], encoding="utf-8") as f:
        turns = json.load(f)
    at = os.environ["FAKE_JOB"] + ".at"
    n = int(open(at).read()) if os.path.exists(at) else 0
    with open(at, "w") as f:
        f.write(str(n + 1))
    job(turns[n] if n < len(turns) else [])
    sys.exit(0)
with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "text": text, "cwd": os.getcwd(), "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ENABLE_"))}}) + "\n")
if word == "lost":
    sys.stderr.write("No conversation found with session ID: x\n")
    say(type="result", subtype="error_during_execution", is_error=True, session_id="x")
    sys.exit(1)
if word == "login":
    say(type="system", subtype="api_retry", attempt=1, max_retries=10, error_status=401, error="authentication_failed")
    time.sleep(30)
if word == "silent":
    sys.stderr.write("a fault of its own\n")
    sys.exit(3)
say(type="system", subtype="init", session_id="11111111-2222-4333-8444-555555555555", mcp_servers=[{"name": "modtrap", "status": "failed" if word == "nobridge" else "connected"}])
if word == "wait":
    time.sleep(30)


def event(**e) -> None:
    say(type="stream_event", event=e)


event(type="message_start", message={"id": "msg_1"})
event(type="content_block_start", index=0, content_block={"type": "text", "text": ""})
for piece in ("Let me ", "look."):
    event(type="content_block_delta", index=0, delta={"type": "text_delta", "text": piece})
event(type="content_block_stop", index=0)
say(type="assistant", message={"id": "msg_1", "content": [{"type": "text", "text": "Let me look."}, {"type": "tool_use", "id": "t1", "name": "mcp__modtrap__crashes", "input": {"do": "list"}}]})
say(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "a fault"}], "is_error": word == "toolfault"}]})
sys.stdout.write("this line is no JSON\n")
say(type="assistant", message={"id": "msg_2", "content": [{"type": "text", "text": "You said: " + text}]})
say(type="result", subtype="success", is_error=False, result="You said: " + text, session_id="11111111-2222-4333-8444-555555555555")
