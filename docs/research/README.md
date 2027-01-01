# Research index

What MO2's and xEdit's own sources say, kept apart from the design so that a fact and its source can be checked.
Every statement carries a label: **FACT** (read in the named source at the named commit), **LIKELY** (inferred, not
yet proven), **SPECULATION**, **METHOD** (how something is or will be found out). The reasoning that follows from
these notes is in [REASONING.md](../REASONING.md) (`WHY§n`).

Sources are read only, never built or run, each cloned in its own folder outside this repository.

| Code | Note | Source |
|---|---|---|
| MO01 | [MO2: the instance and the command line](mo2/01-instance-and-command-line.md) | `github.com/ModOrganizer2/modorganizer`, `master` at `4ba22f0` (2026-10-05); GPL-3.0 by its `LICENSE` |
| MO02 | [A mod's installer file, as MO2 reads it](mo2/02-installer-file.md) | `github.com/ModOrganizer2/modorganizer-installer_fomod`, `master` at `7c39956` (2026-10-06); no licence file at its root, read only |
| MO03 | [Where MO2 puts a mod's plugins, and how it renames a mod](mo2/03-plugin-placement.md) | the same MO2 source as MO01, at `4ba22f0` |
| MO04 | [What MO2's Conflicts, Installation and Notes columns show](mo2/04-columns.md) | the same MO2 source as MO01, at `4ba22f0` |
| MO05 | [MO2's plugin groups: the plugin manager extension and its `plugingroups.txt`](mo2/05-plugin-groups.md) | `github.com/Exit-9B/modorganizer-bsplugins`, `main` at `5c535d7` (2024-02-15); GPL-3.0 by its `LICENSE`; and the owner's own file, as a session's pack had it |
| XE01 | [xEdit: the command line and scripting](xedit/01-command-line-and-scripting.md) | `github.com/TES5Edit/TES5Edit`, tag `xedit-4.1.5f` at `f5c00f3` (2024-04-27); MPL-2.0 by its `LICENSE.txt` |
| XE02 | [The plugin file header](xedit/02-plugin-header.md) | the same xEdit source: its record definitions |
| TL01 | [How patching tools name and mark their output](tools/01-outputs.md) | the repositories of Wrye Bash, Synthesis and ParallaxGen, and of the frameworks whose settings files ModTrap reads (§23 to §27), each at a named commit |
| CC01 | [Claude Code as ModTrap starts it, and the files its tools read](claude/01-claude-code.md) | Claude Code's documentation and Claude Code 2.1.358 itself, as seen on 2026-12-24 (§7 and §8: 2027-01-01); §5 and §6 from general knowledge |
| AG01 | [Google Antigravity as ModTrap starts it](antigravity/01-antigravity.md) | Antigravity's manual and terms at `antigravity.google`, as read on 2026-12-31 and 2027-01-01; the program itself was not run |

XE01 is supplemented by the source of the script engine xEdit uses, JVCL's interpreter (`github.com/project-jedi/jvcl`
at `b045b99`, MPL 1.1, `jvcl/run/JvInterpreter*.pas`): see WHY§34.

MO01 also draws on MO2's Bethesda game plugins (`github.com/ModOrganizer2/modorganizer-game_bethesda` at
`a6a2340`), for the two plugin list files.

Not yet researched: the virtual file system's handling of a changed file (MO01§5); xEdit versions other than
4.1.5f (WHY§15); and DynDOLOD's own documentation, for its output's names (TL01§5).
