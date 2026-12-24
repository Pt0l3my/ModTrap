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
word = text.split()[0]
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
