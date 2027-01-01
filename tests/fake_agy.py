"""Stands in for Google's Antigravity in the chat's tests: reads the message as its manual says it is given, writes the kind of
lines the manual shows, and does what the message's first word says. Nothing of Antigravity is in it."""

import json
import os
import sys
import time

ID = "aaaaaaaa-1111-4222-8333-bbbbbbbbbbbb"
END = "The owner's message:]"
args = sys.argv[1:]


def say(event: str, **m) -> None:
    sys.stdout.write(json.dumps({"event": event, **m}) + "\n")
    sys.stdout.flush()


def step(n: int, state: str, kind: str, **m) -> None:
    say("step_update", step_update={"conversation_id": ID, "step_index": n, "state": state, "step_type": kind, **m})


def result(status: str = "SUCCESS", response: str = "", **m) -> None:
    say("result", result={"conversation_id": ID, "status": status, "response": response, "duration_seconds": 1, "num_turns": 1, **m})


def log(**m) -> None:
    with open(os.environ["FAKE_AGY_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(m) + "\n")


if args == ["models"]:
    log(asked="models")
    sys.stdout.write("gemini-helium-high       Gemini Helium (High)\ngemini-helium-low        Gemini Helium (Low)\ngemini-9-invented-xhigh  Gemini Invented (XHigh)\n"
                     "gemini-pro-orchestrator  Orchestrator (Carbon)\nplain-one                Plain One\n")
    sys.exit(0)
lines = sys.stdin.buffer.read().decode("utf-8").splitlines()
assert len(lines) == 1
m = json.loads(lines[0])
assert m["event"] == "user" and "-p" not in args
text = m["message"]["content"]
word = (text.rsplit(END, 1)[1] if END in text else text).split()[0]
word = os.environ.get("FAKE_AGY_DOES") or word
settings = json.load(open(args[args.index("--settings") + 1], encoding="utf-8"))
config = json.load(open(os.path.join(".agents", "mcp_config.json"), encoding="utf-8"))["mcpServers"]
told = open(os.path.join(".agents", "agents", args[args.index("--agent") + 1] + ".md"), encoding="utf-8").read()
log(args=args, text=text, cwd=os.getcwd(), settings=settings, servers=config, told=told)
if word == "login":
    sys.stderr.write("authentication required: run agy login\n")
    sys.exit(1)
if word == "lost":
    result("ERROR", error="conversation %s not found" % ID)
    sys.exit(1)
if word == "limit":
    result("ERROR", error="RESOURCE_EXHAUSTED: weekly limit reached")
    sys.exit(1)
if word == "model":
    result("ERROR", error='invalid model selection (--model "x" --effort "")')
    sys.exit(1)
say("init", conversation_id=ID, init={"cwd": os.getcwd(), "tools": ["mcp_modtrap_" + t for t in config["modtrap"]["tools"]] + ["mcp_another_look", "call_mcp_tool"] + (["run_command", "write_file"] if word == "equipped" else []), "permission_mode": "request-review"})
step(0, "DONE", "user_input")
if word in ("wait", "equipped"):
    time.sleep(30)
step(2, "ACTIVE", "agent_response", text_delta="Let me ")
step(2, "DONE", "agent_response", text_delta="look.\n")
if word == "foreign":
    step(3, "ACTIVE", "tool", tool_name="run_command")
    time.sleep(30)
if word == "elsewhere":
    step(3, "ACTIVE", "tool", tool_name="call_mcp_tool")
    step(3, "ACTIVE", "tool", tool_name="call_mcp_tool", tool_info={"name": "call_mcp_tool", "parameters": {"ServerName": "another", "ToolName": "status", "Arguments": {}}})
    time.sleep(30)
if word == "denied":
    step(3, "DONE", "tool", tool_name="read_file", tool_info={"name": "read_file", "parameters": {"Path": "x"}, "error": {"type": "denied", "message": "not allowed"}})
if word == "search":
    step(3, "DONE", "tool", tool_name="search_web", tool_info={"name": "search_web", "parameters": {"query": "lantern"}, "output": "x"})
given = {"do": "list"}
if word == "call":
    sys.path.insert(0, config["modtrap"]["env"]["PYTHONPATH"])
    os.environ.update(config["modtrap"]["env"])
    from modtrap import mcp
    log(answer=mcp.ask("crashes", given))
step(4, "ACTIVE", "tool", tool_name="mcp_modtrap_crashes")
step(4, "DONE", "tool", tool_name="mcp_modtrap_crashes", tool_info={"name": "mcp_modtrap_crashes", "parameters": given, **({"error": {"type": "x", "message": "a fault"}} if word == "toolfault" else {"output": "none"})})
step(5, "DONE", "tool", tool_name="call_mcp_tool", tool_info={"name": "call_mcp_tool", "parameters": {"ServerName": "modtrap", "ToolName": "status", "Arguments": {}}, "output": "x"})
step(6, "ACTIVE", "checkpoint")
sys.stdout.write("this line is no JSON\n")
step(7, "DONE", "agent_response", text_delta="You said: " + (text.rsplit(END, 1)[1].strip() if END in text else text))
result(response="You said: …")
