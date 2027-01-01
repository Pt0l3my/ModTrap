# AG01. Google Antigravity as ModTrap starts it

What Antigravity's own manual and terms say, as far as ModTrap's Chat rests on it (MT137, DESIGN§84). Read on 2026-12-31 and 2027-01-01 at
`antigravity.google`. Its command line program is `agy`.

**Nothing here was tried with the program itself.** It was not downloaded and not run; the tests have a stand-in that writes the lines the
manual shows. So every statement is what the manual says, and the first talk on a real PC is the first trial.

## 1. Whether ModTrap may start it

- **FACT (terms, section 7; FAQ).** Running the unmodified program through its supported ways is permitted: headless mode, a page of
  someone else's around it, MCP servers, custom agents. Forbidden are: using its login in another program, changing or going round it, making it a
  mere passage to the model for another agent, and sharing an account.
- **SO:** ModTrap starts the owner's own installed program, signed in by them, as it is. It never reads or copies its login.

## 2. What Google does with what it reads

- **FACT (terms, sections 3 and 5).** What goes to it is used to provide the service, and to evaluate, develop and improve Google's products and
  machine learning. Employees and contractors may see it. The terms ask not to send confidential things.
- **FACT (terms; settings).** "Enable Telemetry" turns that second use off: in the app under Settings, Account; in `agy` by `/config`. It is
  the account's, and ModTrap cannot see it. Some models of other makers need it on, and keep what they get for 30 days.
- **SO:** it is a consent of its own, told in these words, before the first line goes to Google (MT137).

## 3. Starting it for one message

- **FACT (headless mode).** `--input-format stream-json --output-format stream-json`: one message a line on the input, one event a line on the
  output (`init`, `step_update`, `result`). `--print-timeout` is 0 by default: no limit. A failed run tells its reason in `error` and on the error
  output. Statuses: SUCCESS, ERROR, CANCELED, INTERRUPTED, INVALID, WAITING, RUNNING.
- **FACT (command reference).** `--conversation <id>` goes on with one; `--agent` picks a custom agent; `--settings <file>` lays settings over the
  owner's own for this run, never saved; `--no-server` keeps it out of a server shared with other windows; `agy login --status` ends with 0
  when signed in and 1 when not.
- **FACT (headless mode).** What would need an approval is refused by itself, since nobody is there to give it.
- **FACT.** Conversations stay in Antigravity's own folder on the PC until `agy conversations clean`.

## 4. Models and thinking

- **FACT (models).** On every plan: Gemini Helium (usual level high) and Hydrogen. On paid ones also Neon (usual: high), Carbon, and two of
  Anthropic's. Most have low, medium and high; some `xhigh` ("Extra"), Anthropic's `max`. The level is the end of the model's name
  (`gemini-4-neon-xhigh`). A name it does not know ends the run with an error.
- **FACT (command reference).** `agy models` writes what the account may use, a name and a title to a line.
- **FACT (subagents).** An Orchestrator plans with one model and hands the steps to further agents, which have tools of Antigravity's own.
- **SO:** ModTrap asks `agy models` once in a session, keeps the answer, and has the manual's list until then. Orchestrators are left out.

## 5. Its own tools, and how they are shut

- **FACT (custom agents).** `excludeDefaultComponents: true` leaves out the default prompt and every default tool; what `tools` names is there
  besides. `inheritMcp: true` keeps the MCP servers; `commandExecutionPolicy: off` runs no command.
- **FACT (permissions).** Deny goes before Ask, and Ask before Allow. `read_file(*)` denied also denies writing.
- **FACT (customisation).** Agents and MCP servers are read from `.agents/` in the folder it is started in; the owner's own rules, skills, hooks
  and servers from `~/.gemini/`.
- **LIKELY.** So a folder of ModTrap's own, with its own agent and its own server file, gives Antigravity ModTrap's tools and the owner's own servers,
  if they have any. Those servers are the owner's; a tool of theirs that is used here is a foreign one (below).
- **SO, three locks, one behind the other:** the agent has no tool of Antigravity's, the run's settings deny files, commands and addresses, and a
  run that names tools of its own at its start, or begins one that is not ModTrap's, is ended with a line that says so (WHY§208, WHY§215).
- **NOT KNOWN.** Whether the settings of a run stand in the place of the owner's own or beside them: the manual does not say. Beside them, a server the
  owner always allows would stay allowed; the third lock still ends a run that uses it. Nor does it say whether `agy login --status` asks Google.

## 6. ModTrap's tools in it

- **FACT (MCP).** Tools come "lazy": the model is told of them only when it looks, by `call_mcp_tool`. With `eager: true` each is there from the
  start as `mcp_<server>_<tool>`. ModTrap marks all of its own so.
- **FACT (MCP).** A call is given up after 180 seconds, unless the server's `timeoutSeconds` says more. An ask can wait for the owner (CC01§7), so
  ModTrap has 1,800.
- **FACT (MCP).** A long answer can be put into a file the model would have to open. It cannot here, so it is told to ask for less.

## 7. What was weighed and left

- **ACP** (its way for editors): a process that stays, and approvals of its own. The headless run is one process for one message, as with Claude
  Code, and is ended by ending it.
- **The owner's own Antigravity window** with ModTrap's tools: it would keep its other tools there, and Google's memory of its own. Not offered.

## Sources

`https://antigravity.google/docs/cli/headless/`, `/docs/cli/reference/`, `/docs/models/`, `/docs/permissions/`, `/docs/mcp/`, `/docs/subagents/`,
`/docs/customization-discovery/`, `/docs/settings/`, `/docs/install/`, `/docs/faq/`, `/docs/ide/extensions/acp/`, and `https://antigravity.google/terms`.
