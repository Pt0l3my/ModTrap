# CC01. Claude Code as ModTrap starts it, and the files its tools read

## 1. Sources

- Claude Code's own documentation (`code.claude.com/docs`, the pages on headless use, the command line, settings,
  environment variables and MCP), read on 2026-12-24.
- Claude Code 2.1.358 for Linux, run by ModTrap in an empty account against a stand-in for Anthropic's server on
  the same machine, which wrote down each request (2026-12-24). What Claude Code does on Windows was not tried.
- The Model Context Protocol's published description (versions 2024-11-05 to 2025-11-25).
- For §5 and §6, general knowledge of the script extender's published plugin header and of the save format as the
  modding wikis describe it; no source was at hand, so nothing there is above **LIKELY**.

## 2. Starting it for one message

- **FACT (documentation, and seen).** `claude -p --output-format stream-json --verbose --include-partial-messages`
  takes the message on its standard input and writes one JSON message to a line: `system/init` (the conversation's id,
  the state of each MCP server), `stream_event` (the text piece by piece), `assistant` (whole blocks, tool calls among
  them), `user` (a tool's result), and `result` at the end. `--resume ID` goes on with a conversation.
- **FACT (seen).** `--tools ""` takes every built-in tool away, `--tools WebSearch` leaves that one;
  `--allowedTools "mcp__modtrap__*"` with `--permission-mode dontAsk` lets ModTrap's tools run and denies the rest.
- **FACT (seen).** With `--strict-mcp-config`, `--setting-sources user`, `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` and
  `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, a `CLAUDE.md`, a `.mcp.json` and a `.claude/settings.json` planted in the folder it
  runs in had no effect, and the account's own `CLAUDE.md` was not sent.
- **FACT (documentation).** `--bare` does not use a subscription's login, so ModTrap does not use it.

## 3. What it sends that ModTrap did not give it

- **FACT (seen).** Beside the system prompt ModTrap gives, each conversation holds an "Environment" note of Claude
  Code's own: the full path of the folder it runs in, the system and its version, the shell, the date, the model.
  Run in the account's own folders, that path would hold the account's name.
- **LIKELY.** It also tells Anthropic whose account it is, as with any use of it: that is how it is signed in.

## 4. When it cannot answer

- **FACT (seen).** A login the server does not take is tried ten times with growing pauses (`system/api_retry` with
  `error_status` 401), over a minute and more. A conversation it no longer has ends at once with
  `error_during_execution`; the reason ("No conversation found") is on its error output only.

## 5. A script extender plugin's record of the versions it fits

- **LIKELY.** A plugin for the game from 1.6 on exports `SKSEPlugin_Version`, 848 bytes: the record's version (1) at 0,
  its name at 8, its author at 264, two sets of flags on version independence at 772 (extended) and 776, up to
  sixteen game versions at 780, each packed as `major << 24 | minor << 16 | build << 4`. Older plugins export
  `SKSEPlugin_Query` only.
- **METHOD.** The proof is `skse64.log`, which names each plugin and whether it loaded. ModTrap shows both apart.

## 6. The head of a save

- **LIKELY.** `TESV_SAVEGAME`, the header's size, then its fields (the save's number, the character's name, level, place,
  the game's date, race, a picture's size, and from version 12 how the rest is packed: 0 not, 1 zlib, 2 LZ4), the
  picture, then the body, which begins with its form version and the plugins: a count of one byte and their names, and
  from form version 78 on the light plugins, with a count of two bytes.
- Tried on invented saves in each packing only, not on a real one.

## 7. Long calls and long conversations (2027-01-01)

Read in Claude Code's documentation on 2027-01-01; not tried with a real one.

- **FACT (documentation).** A tool of a local MCP server that sends nothing is given up after 30 minutes. In `-p` runs a call is not moved
  to the background: Claude waits for it.
- **FACT (documentation).** A conversation that grows too long is summed up by itself and goes on, in `-p` runs too.
- **FACT (documentation).** An answer of a tool over 25,000 tokens is refused, and a text over 50,000 characters is put into a file that
  Claude would have to open. ModTrap cuts its answers at 45,000 characters.
- **SO:** no call of ModTrap's waits longer than 25 minutes, and the bridge gives up after 28.

## 8. Which model, and how hard it thinks (2027-01-01)

Read in Claude Code's documentation (model configuration, command line) on 2027-01-01; not tried with a real one.

- **FACT (documentation).** `--model` takes a family's name (`fable`, `opus`, `sonnet`, `haiku`), which stands for the newest of it the account has.
- **FACT (documentation).** `--effort` takes `low`, `medium`, `high`, `xhigh` and `max`. A level a model does not have falls to the next one below
  that it has, so that none of the five ends a run.
- **FACT (documentation).** What counts first is the environment's `CLAUDE_CODE_EFFORT_LEVEL`, then the session, then `--effort`, then the settings.
- **SO:** where the owner chose a level in ModTrap, that variable is left out of what Claude Code is started with; where they chose none, all is as
  they have it.
