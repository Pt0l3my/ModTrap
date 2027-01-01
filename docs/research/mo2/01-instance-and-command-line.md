# MO01. MO2: the instance and the command line

## 1. Source

`github.com/ModOrganizer2/modorganizer`, `master` at `4ba22f0` (2026-10-05). Licence: GPL-3.0 (its `LICENSE`).
Cited as `file:line` under `src/`. Read only; nothing copied.

## 2. The instance's files

- **FACT.** `ModOrganizer.ini` holds, under `[General]`, `gamePath`, `gameName` and `selected_profile`
  (`settings.cpp:663-706`), and under `[Settings]`, `base_directory`, `download_directory`, `mod_directory`,
  `profiles_directory` and `overwrite_directory` when they differ from the defaults (`settings.cpp:1706-1770`).
- **FACT.** A profile folder holds `modlist.txt`, `plugins.txt`, `loadorder.txt`, `lockedorder.txt`, `archives.txt`
  and `settings.ini` (`profile.cpp:94-99`, `:946-966`).
- **FACT.** A portable instance is one whose files sit in MO2's own folder; MO2 uses it when it exists
  (`instancemanager.cpp:559-566`).
- **FACT.** `modlist.txt` is UTF-8 with CRLF line ends. Its first line is a `#` comment; then one mod a line,
  highest priority first, each with `+` (enabled), `-` (disabled) or `*` (not managed by MO2) before its name
  (`profile.cpp:243-281`). On reading, the order of the lines gives the priorities, empty and `#` lines are
  skipped, a line with no sign counts as enabled, and a mod folder the file does not name is added above the others
  (`profile.cpp:392-470`).
- **FACT.** MO2 writes the file itself from what it holds in memory, and writes pending changes before it re-reads
  (`profile.cpp:426`). So a change made to the file while MO2 is open can be lost.
- **FACT.** The executables set up in MO2 are stored as the `customExecutables` array of `ModOrganizer.ini`
  (`settings.cpp:369-401`); an entry has `title`, `binary`, `arguments`, `workingDirectory`, `steamAppID` and the
  flags `toolbar`, `ownicon` and `hide` (`executableslist.cpp:79-125`).
- **FACT.** For each executable, the profile can name a mod that receives the files the program creates, in place
  of `overwrite`: the profile setting `custom_overwrites`, keyed by the executable's title
  (`editexecutablesdialog.cpp:140-148`, `:210`). This ties a tool to the mod its output lands in.
- **FACT (MO2's Bethesda game plugins, `github.com/ModOrganizer2/modorganizer-game_bethesda` at `a6a2340`,
  2026-10-06; no licence file at its root, read only).** For Skyrim SE, `plugins.txt` starts with a `#` comment and
  has one plugin a line, in load order, CRLF line ends, in the system's text encoding: `*Name` for an active plugin,
  the bare name for an inactive one; the game's own primary plugins are not written
  (`src/creation/creationgameplugins.cpp:39-104`). Reading skips `#` lines, and a plugin the file does not name
  counts as inactive (`:106-175`).
- **FACT (same source).** For Skyrim SE the game's primary plugins are `Skyrim.esm`, `Update.esm`, `Dawnguard.esm`,
  `HearthFires.esm` and `Dragonborn.esm`, then every plugin named in `Skyrim.ccc` in the game's folder (the Creation
  Club list) (`src/games/skyrimse/gameskyrimse.cpp:247-307`).
- **FACT (same source).** `loadorder.txt` has every plugin, one a line, in load order, in UTF-8
  (`src/gamebryo/gamebryogameplugins.cpp:87-116`). MO2 reads the order from whichever of the two files is newer
  (`:39-61`; `creationgameplugins.cpp:22-37`).
  *Corrected 2026-12-26 (same source and lines, read again):* not "whichever is newer". Newer means written since MO2 last read or
  wrote the lists itself, and at its start it has read nothing yet: then `loadorder.txt` gives the order. `plugins.txt` gives it
  only at a refresh while MO2 runs, where it was written since and `loadorder.txt` was not.
- **FACT (an owner's profile, 2026-12-26).** Skyrim writes `plugins.txt` too. Its first line is then "# This file is used by Skyrim to
  keep track of your downloaded content.", and the inactive plugins stand first, before all active ones.
- **FACT.** At a refresh MO2 empties its plugin list and builds it again from the plugin files then present in the
  virtual folder, so a disabled mod's plugins are no longer in it; a plugin it has not placed yet starts with no
  place (`pluginlist.cpp:211-294`). The saved lists are then read for the order and the active marks.
- **LIKELY.** So when a mod is enabled again, its plugins come back at the end unless `loadorder.txt` still places
  them. Not read to the end; to be confirmed on the owner's PC before Re-enable is built.

## 3. Running a program in the virtual file system

- **FACT.** `ModOrganizer.exe [-i <instance>] [-p <profile>] run [-e] [-a <arguments>] [-c <folder>] NAME` runs a
  program, a file or a configured executable with the virtual file system (`commandline.cpp:700-735`; the global
  options at `:315-330`). With `-e`, NAME is the name of an executable configured in the instance, matched with
  case first and then without (`:756-773`); `-a` replaces its arguments and `-c` its working folder (`:779-785`).
- **FACT.** The command waits for the program to end (`commandline.cpp:787`).
- **FACT.** Other commands include `refresh`, the same as F5 (`commandline.cpp:934`).

## 4. MO2 open or closed

- **FACT.** If MO2 is already open, a `run` command is passed to the open MO2, which carries it out
  (`commandline.cpp:195-202`, `:740`; `main.cpp:55`).
- **LIKELY.** The second, short-lived process then returns at once, without waiting for the program. Not read to
  the end in the source; to be seen on the owner's PC.
- **FACT.** MO2's own help advises against several MO2 processes on the same instance, which `--multiple` would
  allow (`commandline.cpp:446-465`).

## 5. What a program's writes do

- **LIKELY.** A file a program changes inside the virtual file system is changed where it lives, in its mod's
  folder; a file it creates goes to `overwrite`, or to a mod chosen for that executable in MO2's settings. From long
  use of MO2 and from how the modding community describes saving in xEdit; not read in the source of MO2 or of its
  file system library.

## 6. Open points

- **METHOD.** §2's last LIKELY item (what MO2 does with a re-enabled mod's plugins): read `pluginlist.cpp` before
  Re-enable is built, and confirm on the owner's PC.
- **METHOD.** §4 and §5: the probe on the owner's PC (DESIGN§9).

## 7. A mod's meta.ini, and the downloads folder

- **FACT.** When MO2 installs a mod from an archive it writes `installationFile` into the mod's `meta.ini`, in the
  first, unnamed group, which Qt writes as `[General]` (`installationmanager.cpp:526, 550`). The value is the
  archive's file name alone when the archive is in MO2's downloads folder, and its full path otherwise
  (`installationmanager.cpp:719-721`).
- **FACT.** The downloads folder is the `download_directory` setting, `downloads` under the base folder by default
  (`settings.cpp:1711`, `shared/appconfig.inc:5`).
- **METHOD.** ModTrap reads that one line of each mod's `meta.ini`, and takes the file name after the last slash, to
  tell which mod a dropped archive was installed as (DESIGN§16.1).

## 8. No command to install an archive

- **FACT.** What MO2's command line takes beside its options is a shortcut, a download link of the Nexus site
  (`nxm:`), or a program to run (`commandline.cpp:163-174`, `277-281`); the `run` and `refresh` commands are §3's.
  There is no way to hand MO2 an archive file to install.
- **METHOD.** So a dropped archive is unpacked by ModTrap (DESIGN§16.1). MO2 takes a folder that appears in its
  mods folder as a mod, disabled, at its next refresh (§2).

## 9. What the first passing probe showed (2026-11-21), and the source behind it

- **FACT (the owner's PC).** Twice in one probe MO2 was started by its `run` command on lists ModTrap had just
  written (two new mods placed and enabled; three new plugins placed and activated in both plugin lists). After
  MO2 had closed, the lists were byte for byte what ModTrap had written: the probe's comparison passed, and the
  safe folder's Revert, which refuses a file changed by anything else, put the whole files back. So a MO2 started
  by `run` did not rewrite its lists. Not shown: what a MO2 opened as a window by the owner writes.
- **FACT (the owner's PC).** A folder ModTrap created in MO2's mods folder, with a `meta.ini` of one line, was
  taken as a mod: its plugins were in the game's Data folder as xEdit saw it.
- **FACT.** After the program ends, MO2 calls what its plugins registered for "a run has finished"
  (`organizercore.cpp:2062`). The `run` command catches an error raised there and shows it in a message window
  that begins "Failed to run", though the program ran, then ends with exit code 1 (`commandline.cpp:797-805`).
- **FACT (the owner's PC).** One of the modlist's own MO2 plugins raised such an error after every run started
  this way, so MO2 stopped at that message until it was dismissed. LIKELY: that plugin sets itself up when MO2's
  window is ready (`organizercore.cpp:340-343`), which never happens in a `run` without a window. It is not
  ModTrap's to fix; ModTrap asks a MO2 it started itself to close when it does not go by itself (XE01§11).

## 10. What a `run` does to the lists after all, and its `-a` (2026-11-22)

- **FACT (the owner's PC; a session file of ModTrap 0.3.15).** With three mods disabled by a demaster, a tool was
  started by MO2's `run` command. Afterwards the profile's `plugins.txt` and `loadorder.txt` no longer named the
  ten plugins of those mods: the modlist read 3,741 plugins where it had read 3,751. So a MO2 started by `run`
  does write its lists, and drops from them the plugins of mods that are disabled. §9 saw the lists untouched
  because nothing in them was to be dropped. Enabling such a mod again does not bring its plugins back to where
  they stood (WHY§83).
- **FACT (`src/commandline.cpp:712-716` and `:779-781` at commit `4ba22f0`).** The `run` command takes
  `--arguments` (`-a`), "override arguments": with it the program is started with that argument string in place
  of the arguments the executable has in MO2's list. They are replaced, not added to.
- **FACT (`src/uilocker.cpp:220-230`, `src/commandline.cpp:790-805`, same commit).** While the program runs, a
  `run` without a main window shows a bare dialog made for the purpose, which is given no caption of its own.
  The message after a failed run is shown by another call, with MO2's message caption. LIKELY: the two can be
  told apart by caption, which is what ModTrap goes by when it closes only the message (WHY§84).

## 11. The programs MO2's virtual file system leaves alone (2026-11-22)

- **FACT (MO2, `src/settings.cpp:288-302` at commit `4ba22f0`).** MO2 keeps a list of program names in its
  settings file, section `Settings`, key `executable_blacklist`, the names joined by semicolons. While the file
  does not hold the key, the list is ten names of browsers, launchers and the like that the source gives.
- **FACT (`src/usvfsconnector.cpp:157-161`, `src/settingsdialogworkarounds.cpp:84-110`, same commit).** MO2 hands
  each name to its virtual file system when it sets that up. The owner edits the list in MO2's settings, on the
  Workarounds page ("Executables Blacklist"); MO2's own words there: to keep programs from reaching the virtual
  file system, since hooking a program not meant for it may disturb it.
- **FACT (usvfs, `src/usvfs_dll/hooks/kernel32.cpp:310-337` at commit `57f1ea5`).** When a hooked program
  starts another, usvfs starts it and then puts its hook into it, unless the new program is on the list.
- **FACT (usvfs, `src/usvfs_dll/sharedparameters.cpp:153-189` at the same commit).** A program is on the list when the path of its file ends with
  a backslash and a listed name, or when its command line holds a backslash and a listed name; letter case does
  not count.
- **LIKELY.** A program on the list, started inside MO2, runs as if started outside it: it sees none of the
  modlist's files and is not touched by the hook.

## 12. What MO2 records of where a mod came from (2026-11-22)

Read at `4ba22f0`; facts only, nothing copied.

- **FACT (`src/modinforegular.cpp:87-104`, `:155-178`).** A mod's `meta.ini` holds, under `General`: `modid` (the
  mod's number at Nexus, -1 when none), `version`, `newestVersion` (the newest MO2 last saw), `ignoredVersion`,
  `installationFile` (the archive it was installed from), `repository`, `gameName` (MO2's short name of the
  game), `url` with `hasCustomURL`, `lastNexusQuery`, `lastNexusUpdate`, `nexusLastModified`.
- **FACT (`src/modinforegular.cpp:227-231`, `:290-300`).** The files installed are kept as a list
  `installedFiles`, each entry with `modid` and `fileid`.
- **FACT (`src/downloadmanager.cpp:1770-1797`).** Beside each downloaded archive MO2 keeps `<archive>.meta` with
  `gameName`, `modID`, `fileID`, `url` (several joined by `;`), `version`, `newestVersion`, `repository`.
- **FACT (`modorganizer-game_bethesda`, `src/games/skyrimse/gameskyrimse.cpp:276-279`, `skyrim/gameskyrim.cpp:174`,
  `enderalse/gameenderalse.cpp:286`).** The games' names in Nexus's addresses: `skyrimspecialedition`, `skyrim`,
  `enderalspecialedition`.

## 13. How MO2 asks Nexus whether a mod has a newer file (2026-11-22)

Read at `4ba22f0`; facts only, nothing copied. ModTrap asks the same questions in its own code (WHY§101).

- **FACT (`src/nexusinterface.cpp:1254`, `:899-926`).** The service is at `https://api.nexusmods.com/v1`. The
  mods of a game with a new file in a period: `/games/<game>/mods/updated?period=1d`, `1w` or `1m`. A mod's
  files: `/games/<game>/mods/<number>/files`.
- **FACT (`src/nexusinterface.cpp:1018`, `src/nxmaccessmanager.cpp:1003-1005`).** The account's key goes in the
  header `APIKEY`; a program names itself in `Application-Name`, `Application-Version`, `Protocol-Version`.
- **FACT (`src/nexusinterface.cpp:258-264`).** Each answer says what the account has left: `x-rl-daily-limit`,
  `x-rl-daily-remaining`, `x-rl-hourly-limit`, `x-rl-hourly-remaining`.
- **FACT (`src/modinfo.cpp:389-414`).** Of the period's list MO2 reads `mod_id` and `latest_file_update` (seconds),
  and asks about a mod whose `latest_file_update` is later than its own last asking, less an hour; and about any
  mod last asked over a month ago.
- **FACT (`src/mainwindow.cpp:3180-3330`).** Of a mod's files MO2 reads `files` (`file_id`, `file_name`, `version`,
  `category_id`, `uploaded_timestamp`) and `file_updates` (`old_file_id`, `new_file_id`, `old_file_name`,
  `new_file_name`). The installed file is found by its number, else by the archive's name among the files, else
  among the old and new names of the replacements. From it the replacements are followed; the newest one that is
  current is the update.
- **FACT (`src/nexusinterface.h:181-210`).** A file's `category_id`: 1 main, 2 update, 3 optional, 4 old version,
  5 miscellaneous, 6 removed, 7 archived. Current are 1, 2, 3 and 5.
- **LIKELY (not read today).** GitHub's public interface gives a repository's newest release at
  `https://api.github.com/repos/<owner>/<name>/releases/latest` (`tag_name`, `published_at`), allows a program
  without an account some 60 questions an hour, and says what is left in `x-ratelimit-remaining`. This is from
  GitHub's public documentation as known; the first real scan on the owner's PC is the check.

## 14. How a download from Nexus is started, for a paying account and for a free one (2026-11-22)

Read at `4ba22f0`; facts only, nothing copied.

- **FACT (`src/nexusinterface.cpp:936-961`).** MO2 asks Nexus for a file's download address in one of two ways.
  For a paying account: `/games/<game>/mods/<number>/files/<file>/download_link`, with nothing more. For any
  other account: the same with `?key=…&expires=…`, and only when it holds such a key for that file and the key
  was made for the same account; otherwise it gives up and says so.
- **FACT (`src/downloadmanager.cpp:867-868`).** That key and its end come from the link the site hands to the mod
  manager when the owner presses the site's own download button.
- **So.** A free account can download, and through MO2: but each download begins with a press on the site, which
  makes a key for that one file, for a short time. A program cannot ask for a download by itself for a free
  account; for a paying one it can. The slower speed for free accounts is the site's own doing and was not read
  in source.

## 15. What Nexus says of an account, and the answer to a request for a download address (2026-11-22)

Read at `4ba22f0`; facts only, nothing copied.

- **FACT (`src/nxmaccessmanager.cpp:199`, `:357-365`).** MO2 checks a key at the service's `users/validate`; the answer holds
  `user_id` and `is_premium`.
- **FACT (`src/downloadmanager.cpp:2187`, `:1977`).** The answer to a request for a file's download address (§14) is
  a list of servers, each with `URI`, the address, and `short_name`.
- **LIKELY, not read.** The addresses Nexus names are on hosts of its own (names ending in `nexus-cdn.com` or
  `nexusmods.com`); GitHub hands a release's file on to a host ending in `githubusercontent.com`. ModTrap fetches a
  file only from such hosts (WHY§105); if Nexus or GitHub names another, the fetch is refused in words and the
  file's page is still there to open.

## 16. When a `run` writes MO2's plugin lists, and why it sometimes does not (2026-12-07)

- **FACT (`src/organizercore.cpp:2044-2063` at commit `4ba22f0`).** After the program has ended, `afterRun` starts
  a new reading of the virtual folders (`refreshDirectoryStructure`), then asks for the plugin list to be read
  again and saved (`refreshESPList(true)`, `savePluginList()`), and last calls what MO2's plugins registered for
  "a run has finished".
- **FACT (`:1590-1609`, `:1267-1276`, `:1974-1982`, `:1295-1312`).** The reading of the folders runs in a thread;
  while it runs, the reading and the saving of the plugin list are not done but kept for when it has finished
  (`onNextRefresh`). So the lists are written only once the folders have been read again, some time after the
  program ended; on a large modlist that is many seconds.
- **FACT (`src/commandline.cpp:790-805`).** An error raised by a plugin's "a run has finished" leaves `afterRun`
  at once; the `run` command shows it ("Failed to run …") and then ends MO2 with exit code 1 (§9).
- **LIKELY, from the three together.** While that message stands, MO2's own loop runs, the folders' reading
  finishes and the lists are written: what §10 saw. Where the message is closed before the reading has
  finished (by the owner, or by ModTrap, which closes it as it shows, WHY§84), MO2 ends first and the lists
  are never written. Seen on the owner's PC (a session file of ModTrap 0.3.81, a modlist of 3,580 mods and some
  590,000 files): after two tools had been run by `run` following a demaster, both lists still named every
  plugin of the mods the demaster had disabled, one of them with its star.
- **FACT (a tool's own log, the same session).** The patcher framework reads `Plugins.txt` in the game's own
  settings folder, which MO2's virtual file system gives it from the profile, and refuses to run where the list
  names a plugin that is not in the Data folder, starred or not: "Load order had mods that were missing".

## 17. A MO2 plugin that is disabled is not told that a run has finished (2026-12-07)

- **FACT (`src/organizerproxy.cpp:431-435` and `:51-53` at commit `4ba22f0`).** What a plugin registers for "a
  run has finished" is called only while the plugin is active (`callIfPluginActive`).
- **FACT (`src/organizerproxy.cpp:437-442`).** What a plugin registers for "the user interface is ready" is
  called whether it is active or not, "to allow plugin to initialize themselves". A `run` without a window
  never gets there (§9): a plugin that sets itself up in that call and uses what it set up after a run fails
  after every run started by command. That is §9's LIKELY, now read.
- **FACT (`src/plugincontainer.cpp:638-660`, `src/settings.cpp:1533-1556`).** A plugin is active when its
  "enabled" value says so: kept in MO2's settings file in the section `PluginPersistance`, under the plugin's own
  name (the one its code gives, not its file's) and `enabled`. It is what the tick in MO2's Settings, Plugins,
  sets.
- **FACT (`src/plugincontainer.cpp:1138-1157`).** MO2's list of plugins it does not load at all
  (`pluginBlacklist`) is asked only for the files and folders at the top of its plugins folder that it loads
  as libraries. A plugin written in Python is loaded through another plugin and is not asked for there.
- So: with that plugin unticked in MO2's Settings, MO2 raises no "Failed to run" after a run by command. The
  plugin then does nothing in the owner's own use of MO2 either, until it is ticked again.

## 18. MO2's own log, and what the message after a run says (2026-12-11)

- **FACT (`src/commandline.cpp:789-806` at commit `4ba22f0`).** The message a `run` ends with reads "Failed to run
  '…'. The logs might have more information." and, where an error was raised, the error's own words after it.
  It names the program that was run, not the plugin of MO2's that raised the error.
- **FACT (`src/shared/appconfig.inc:10` and `:14`; `src/loglist.cpp:394-397`; `src/instancemanager.cpp:453`).**
  MO2 writes its log to `mo_interface.log` in the folder `logs` of the instance's own folder, the one that
  holds its settings file.
- **FACT (the owner's PC, earlier sessions).** The message is a window of MO2's own drawing: its words cannot be
  read from another program, only its caption (§9, WHY§54).
- NOT READ: how a plugin's error is written to that log, and whether the plugin is named in it. METHOD: ModTrap
  keeps the last part of that log with the session whenever it has closed such a message (MT92); the next
  session's file shows it.
- **Later, 2026-12-11. FACT (the owner's PC; MO2 2.5.2, five messages in one session).** The log holds, at the
  moment of the message, lines marked `E`: the message's own sentence with the error's words after it, then
  `At:`, then the path of a Python file under the instance's `plugins` folder, with a line number in brackets
  and the name of the function that failed, the one the plugin registered for "a run has finished" (§17). So the
  failing plugin's file is named; its own name, the one MO2's settings know it by, is not in the log.

## 19. A plugin's switch in MO2's settings file, as it is written (2026-12-20)

- **FACT (`src/plugincontainer.cpp:638-660` at commit `4ba22f0`).** A plugin that has a master is on or off as its
  master is; only then is its own switch, `persistent(name, "enabled", enabledByDefault)`, looked at.
- **FACT (Qt, `src/corelib/io/qsettings.cpp:509-533` at tag `v6.7.2` of `github.com/qt/qtbase`, LGPL-3.0; read
  only).** A key is written to an INI file with "/" as "\\", ASCII letters, digits, "_", "-" and "." as they are,
  any other character up to 255 as "%" and two capital hex digits, and beyond that as "%U" and four. So the
  switch of a plugin named "Crash Log Labeler" is the line `Crash%20Log%20Labeler\enabled=…` in the section
  `[PluginPersistance]`.
- **FACT (§18, the owner's PC).** The failing plugin's file and line are in MO2's log after its message. A Python
  plugin's name, as MO2 knows it, is what its class's `name` method returns (MO2's plugin interface).

## 20. Which file numbers a mod's records keep (2026-12-20)

Read at `4ba22f0`; facts only, nothing copied.

- **FACT (`src/installationmanager.cpp:557-562`).** Installing into a mod folder clears its list `installedFiles`
  unless the install is a merge into the existing mod.
- **FACT (`src/modinforegular.cpp:943-953`, `src/organizercore.cpp:909`, `:943`).** After an install from a download,
  the download's mod and file numbers are added to that list, at its end, once. So a mod merged from two downloads
  names both files; a mod replaced by an install names only the newer one.

## 21. The list of programs in the settings file, and a profile's outputs (2027-01-01)

Read at the same commit, `4ba22f0`.

- **FACT (`src/executableslist.cpp:113-134`).** Each program is stored with nine values: `title`, `toolbar`, `ownicon`, `hide`, `binary`,
  `arguments`, `workingDirectory`, `steamAppID`, `minimizeToSystemTray`.
- **FACT (`src/settings.cpp:387-402`, `src/settingsutilities.cpp:116-131`).** They are written as an array of Qt's under `customExecutables`:
  `1\title=…` and so on, counted from 1, with `size` beside them. MO2 clears the section first when the list has become shorter.
- **FACT (the same lines).** MO2 writes the list it holds, not what the file says meanwhile. So an entry made while MO2 is open is lost.
- **LIKELY.** Which mod a program's new files go to stands in the profile's own `settings.ini`, under `custom_overwrites`, by the program's
  title (§2). A profile copied as a folder therefore sends its tools' files to the same mods.
- **FACT (`src/profile.cpp:160-191`).** Whether a profile has its own saves and its own game settings stands in the same file, as `LocalSaves`
  and `LocalSettings`.
- NOT READ: what MO2's file system does with a file that is there already and is opened for writing (§5). Taken as **LIKELY**, from general
  knowledge: it is changed where it lies, in the mod it belongs to.
