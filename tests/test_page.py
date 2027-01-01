import re
import unittest
from pathlib import Path

from modtrap import server

PAGE = Path(server.PAGE_DIR)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.html = (PAGE / "index.html").read_text(encoding="utf-8")
        self.js = "\n".join((PAGE / n).read_text(encoding="utf-8") for n in server.PAGE_JS)
        self.css = "\n".join((PAGE / n).read_text(encoding="utf-8") for n in server.PAGE_CSS)

    def test_every_element_the_script_asks_for_is_on_the_page(self):
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        wanted = set(re.findall(r'\$\("([^"]+)"\)', self.js))
        self.assertEqual(sorted(wanted - ids), [])

    def test_no_two_things_on_the_page_have_one_name(self):
        """WHY§202: with one id twice, the script finds the first, and the second never shows what it should."""
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])

    def test_claude_s_jobs_and_questions_have_their_places(self):
        """MT129, MT131, MT133."""
        for ident in ("ai-stages", "ai-plan", "ai-report", "ai-fetches", "ai-stop", "asks-pop", "demaster-ai", "process-ai"):
            self.assertIn('id="%s"' % ident, self.html)
        self.assertLess(self.html.index('id="ai-fetches"'), self.html.index('id="ai-now"'))       # shown without a job too: the Chat can ask for a mod
        asks = self.js[self.js.index("function jobAsks("):self.js.index("// The downloads a site gives only")]
        self.assertIn('if (state.tab !== "mission") return;', asks)                               # else it takes the question out of the box in view (WHY§202)
        # A new ask, and one that moves up, takes no press for a moment: a double press answers one only (WHY§204).
        for place in ("askPut(pop,", "askPut(box, now.map(", "askPut(box, [...now.map("):
            self.assertIn(place, self.js)
        go = self.js[self.js.index("async function demasterGo("):]
        self.assertLess(go.index("demasterWithAgent()"), go.index("/api/probe/start"))

    def test_nothing_is_loaded_from_outside_and_nothing_runs_inline(self):
        page = server.assemble("nonce", "token").decode("utf-8")
        self.assertEqual(re.findall(r'(?:src|href)\s*=', page), [])               # no outside file at all
        self.assertEqual(re.findall(r'https?://(?!127\.0\.0\.1)', page), [])
        self.assertEqual(re.findall(r'\son[a-z]+\s*=\s*"', self.html), [])          # no inline handlers (the policy)
        self.assertNotIn(' style="', self.html)                                     # no inline styles either
        self.assertEqual(page.count('nonce="nonce"'), 2)

    def test_every_fixed_button_that_starts_something_is_greyed_while_modtrap_works(self):
        """WHY§92, WHY§100: a button that changes the modlist or starts a program is gated, by its words. The ones
        the script makes get the mark as they are made; the page's fixed ones must carry it too."""
        words = re.search(r"const GATED = /\^\((.+?)\)/;", self.js).group(1).split("|")
        fixed = re.findall(r"<button\b([^>]*)>([^<]*)", self.html)
        named = [(attrs, text.strip()) for attrs, text in fixed if any(text.strip().startswith(w) for w in words)]
        self.assertTrue(any('id="process-go"' in a for a, _t in named))
        self.assertTrue(any('id="demaster"' in a for a, _t in named))
        for attrs, text in named:
            self.assertRegex(attrs, r'class="[^"]*\bgated\b', text)
        self.assertIn('document.querySelectorAll("button").forEach((b) => { if (GATED.test(b.textContent.trim())) b.classList.add("gated"); if (MO2_GATED.test(b.textContent.trim())) b.classList.add("mo2gate"); });', self.js)

    def test_every_tab_button_has_its_section(self):
        tabs = re.findall(r'<button data-group="[^"]+" data-tab="([^"]+)"', self.html)
        self.assertGreater(len(tabs), 12)
        for t in tabs:
            # "Pick mods" shows the mods' table too: one table serves it and the Modlist section's Mods tab (MT56).
            self.assertIn('id="tab-%s"' % ("mods" if t in ("pick", "split") else t), self.html)   # the split view shows two sections (MT59)

    def test_the_mods_list_is_modlists_own_tab_and_the_demasters_first(self):
        """MT56: Modlist › Mods is MO2's own list; the demaster's ticks are Demaster's first tab, on the same table."""
        tabs = re.findall(r'<button data-group="([^"]+)" data-tab="([^"]+)"', self.html)
        self.assertEqual([t for g, t in tabs if g == "modlist"][0], "mods")
        self.assertEqual([t for g, t in tabs if g == "demaster"][:2], ["pick", "selection"])
        self.assertIn('const pane = name === "pick" ? "mods" : name;', self.js)
        self.assertIn("#mods-table.picking .onbox, #mods-table:not(.picking) .pickbox { display: none; }", self.css)
        for path in ("/api/list/set", "/api/list/move", "/api/list/rename", "/api/list/undo", "/api/list/scan"):
            self.assertIn('"%s"' % path, self.js)
        # What changes MO2's lists is begun only with MO2 closed.
        closed = re.search(r"const NEEDS_MO2_FREE = new Set\(\[(.+?)\]\);", self.js, re.S).group(1)      # MT71: not begun while MO2 is open
        for path in ("/api/list/move", "/api/list/rename", "/api/list/undo", "/api/separator/add"):
            self.assertIn('"%s"' % path, closed)

    def test_a_file_dropped_on_the_list_is_installed_at_its_place_and_a_list_keeps_its_place(self):
        """MT57: the drop's place is read before the header folds back (WHY§122); the run asks with its own
        archives and its place; a list's place is noted while it is shown and given back when it is shown again."""
        drop = re.search(r'document\.addEventListener\("drop", \(e\) => \{(.+?)\n\}\);', self.js, re.S).group(1)
        self.assertLess(drop.index("const at = fileOver(e)"), drop.rindex("dragOn(false)"))
        self.assertIn("if (at) dropAtPlace(e, at);", drop)
        self.assertIn('const body = () => ({ mods: [], staged: run.ids.slice(), before: run.before || "" });', self.js)
        self.assertIn('api("/api/add/run", body())', self.js)
        self.assertIn("if (chosenPlace()) installNow(chosenPlace().before);", self.js)
        self.assertIn("scrollTops.set(t, t.scrollTop);", self.js)
        show = self.js[self.js.index("function showTab(name) {"):]
        self.assertLess(show.index("state.tab = name;"), show.index("restoreScroll();"))          # given back as the tab is shown
        self.assertNotIn("if (pane && !fresh) pane.scrollTop = top;", self.js)       # read after the list was hidden: always 0


    def test_the_plugins_tab_changes_the_load_order_and_the_version_is_a_button(self):
        """MT58: the Plugins tab's box, drag and row symbols; ModTrap's own update behind the version."""
        self.assertIn('<button id="version" type="button"', self.html)
        self.assertIn('$("version").addEventListener("click", () => selfUpdateBox());', self.js)
        for path in ("/api/list/plugins/set", "/api/list/plugins/move", "/api/selfupdate/upload", "/api/selfupdate/apply"):
            self.assertIn(path, self.js)
        self.assertIn('if (p.issues.length) mark("bad", "⚠"', self.js)
        # MT76: what a plugin overwrites gets no mark, and nothing is scanned unasked.
        self.assertNotIn("⇄", self.js.split("function pluginMarks(p) {")[1].split("\n}")[0])
        self.assertNotIn("scan_on_enable", self.js)
        self.assertNotIn("function scanNote(", self.js)
        for needle in ('id="plugins-undo"', 'class="c-mark"'):
            self.assertIn(needle, self.html)
        # A plugin's tick asks nothing: no question box in its function.
        body = re.search(r"function pluginSet\(names, on, box\) \{(.+?)\n\}\n", self.js, re.S).group(1)
        self.assertNotIn("modalBox", body)


    def test_the_split_view_shows_both_lists_with_a_line_to_drag(self):
        """MT59: a tab of the Modlist section with the mods' and the plugins' sections side by side."""
        tabs = re.findall(r'<button data-group="([^"]+)" data-tab="([^"]+)"', self.html)
        self.assertEqual([t for g, t in tabs if g == "modlist"][:3], ["mods", "plugins", "split"])
        # The line stands between the two sections it parts.
        self.assertRegex(self.html, r'(?s)<section id="tab-mods".+?</section>\s*<div id="split-bar" class="splitbar"[^>]*hidden></div>\s*<section id="tab-plugins"')
        self.assertIn('const panes = split ? ["tab-mods", "tab-plugins"] : ["tab-" + pane];', self.js)
        self.assertIn("split: state.splitAt || 50", self.js)
        self.assertIn(".splitbar { flex: 0 0 9px; position: relative; cursor: col-resize;", self.css)
        # "Swap sides" (MT59, note): a button of the tab row, shown on the split view alone; it is no tab.
        self.assertRegex(self.html, r'<button id="split-swap" type="button" class="tabtool"[^>]*hidden>')
        self.assertIn("main.sidebyside.swapped { flex-direction: row-reverse; }", self.css)
        self.assertIn('document.querySelectorAll("#tabs button[data-tab]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));', self.js)
        self.assertIn("swap: !!state.splitSwap", self.js)


    def test_a_star_and_a_number_in_a_search_box_goes_to_that_row_and_what_is_found_glows(self):
        """MT60: *138 in the Mods, Plugins and Updater list's search boxes; the boxes' grey text says so."""
        self.assertIn('placeholder="Search mods and plugins, or *138 for priority 138   ( / )"', self.html)
        self.assertIn('placeholder="Search plugins and their mods, or *138 for position 138   ( / )"', self.html)
        self.assertIn('placeholder: "Search by mod or note, or *138 for priority 138"', self.js)
        self.assertEqual(self.js.count("starNumber("), 4)                 # its own function, and the three lists
        self.assertIn('markFound("mods", found, there, "*" + star);', self.js)
        self.assertIn('markFound("plugins", found, there, "*" + star);', self.js)
        self.assertIn("tbody tr.found td { box-shadow:", self.css)


    def test_every_table_has_lines_to_set_its_columns_widths(self):
        """MT61: a plain line between the headings, which glows while it is held; the widths kept with the session."""
        self.assertIn('for (const t of document.querySelectorAll("main table"))', self.js)
        self.assertIn("cols: state.cols || {}", self.js)
        self.assertIn('grip.addEventListener("click", (ev) => ev.stopPropagation());', self.js)
        line = re.search(r"\.colgrip::before \{([^}]+)\}", self.css).group(1)
        self.assertNotIn("box-shadow", line)                                       # no glow as it stands
        self.assertIn("box-shadow", re.search(r"\.colguide \{([^}]+)\}", self.css).group(1))               # the glow while held: from the heading down the rows
        # MT62: the same thin lines down the rows; the table as wide as its columns; a column known by what it is.
        self.assertIn("table.cols tbody td { border-right: 1px solid", self.css)
        self.assertIn('table.style.width = sum + "px";', self.js)
        self.assertIn('const COL_FIXED = { "mods-table": 3, "plugins-table": 4 };', self.js)
        self.assertIn("const key = keys[th.dataset.c !== undefined ? Number(th.dataset.c) : i];", self.js)
        self.assertIn("main.sidebyside #mods-table .k3,", self.css)
        # MT73: side by side, the mods keep MO2's Installation and Notes columns; only their plugins' count goes.
        self.assertNotRegex(self.css, r"sidebyside #mods-table \.k[4567]")
        self.assertNotIn("nth-child(n+7)", self.css)
        self.assertIn("table.colfixed { table-layout: fixed; }", self.css)


    def test_the_plugins_list_shows_mo2s_own_groups_where_mo2_keeps_them(self):
        """MT73."""
        # MO2's groups as its file has them: a new one wherever the name changes from a plugin to the next; a plugin
        # without one under “No group”, with a button to give it one. Without the file, the mods' separators.
        self.assertIn('state.pluginGroups = p.groups || "separators";', self.js)
        self.assertIn('const mo2 = state.pluginGroups === "mo2";', self.js)
        self.assertIn('group = last && last.mo2 === gname ? last : null;', self.js)
        self.assertIn('name: gname || "No group"', self.js)
        self.assertIn('give.addEventListener("click", () => groupPlugins(names(), ""));', self.js)
        self.assertIn('class: "ggive", text: "Create group…"', self.js)
        self.assertIn('id="plugins-groups"', self.html)
        self.assertIn('"Groups: MO2\'s own" : "Groups: by the mods\' separators"', self.js)
        # A group is given by name, with the groups there are to choose from, as a change of its own; never with MO2 open.
        self.assertIn('const got = await api("/api/list/plugins/group", { plugins: names, group });', self.js)
        self.assertIn('if (choices) input.setAttribute("list", "modal-list");', self.js)
        self.assertRegex(self.js, r'const NEEDS_MO2_FREE = new Set\(\[[^\]]*"/api/list/plugins/group"')
        self.assertRegex(self.js, r"const MO2_GATED = /\^\([^/]*Create group…")
        self.assertIn('"plugin grouped": "Plugin\'s group"', self.js)
        self.assertIn('"plugin group": "plugin\'s group"', self.js)

    def test_groups_are_created_from_picked_plugins_and_a_greyed_menu_says_why(self):
        """MT77."""
        # Picking as in MO2's list: a click, Ctrl-click, Shift-click; a right-click on a picked row is about all of them.
        self.assertIn('tr.addEventListener("click", (ev) => { if (pluginPick(p, ev)) { showPlugin(p.name, tr); linkMod(p.name, true); } });', self.js)
        self.assertIn('if (mo2) tr.addEventListener("contextmenu", (ev) => pluginMenu(ev, p));', self.js)
        self.assertIn('many ? "Create group of these " + names.length + "…" : "Create group…"', self.js)
        self.assertIn('{ text: "Dissolve the group", off,', self.js)
        # With MO2 open the entries stay greyed (MT71), and the menu itself says why and offers to close MO2.
        self.assertIn('if (r.info) { box.append(el("div", { class: "ctx-info", text: r.info })); continue; }', self.js)
        self.assertIn('{ text: "Close MO2…", note:', self.js)
        self.assertIn('menuAt(ev.clientX, ev.clientY, many ? plural(names.length, "plugin") + " picked" : p.name, [...pluginMenuHead(),', self.js)
        # A drag that cannot begin says why; a drop on a group's line puts the plugin in that group.
        self.assertIn('if (held && Math.abs(ev.clientX - held.x) + Math.abs(ev.clientY - held.y) >= 7) { state.pdragBlocked = null; toast(whyNot()); }', self.js)
        self.assertIn('under.closest("#plugins-table tbody tr.pgroup[data-pgroup]")', self.js)
        self.assertIn('{ plugin: d.name, before: d.at.before, group: d.at.group || "" }', self.js)

    def test_the_web_says_what_it_needs_means_and_tells_no_conflicts(self):
        """MT73, MT76."""
        self.assertIn('if (d.needs) said.push(', self.js)
        self.assertIn("every one of them is there and active. Nothing to do:", self.js)
        # MT76: which records two plugins both change is not told: six kinds, none of them a conflict.
        self.assertIn('const WEB_LEGEND = ["needs", "needed", "patch", "output", "overwritten", "overwrites"];', self.js)
        for gone in ('conflict: ["Conflict"', '"Conflict, settled"', '"Changes its records"', '"Records it changes"', 'class: "wkw wk-conflict"'):
            self.assertNotIn(gone, self.js)
        # ModTrap's own mod says what its copies stand for.
        self.assertIn('if (d.mod.modtrap) said.push(el("p", {}, el("b", { text: "ModTrap\'s own mod: " })', self.js)

    def test_a_tools_step_offers_the_check_through_xedit_and_the_owners_choice(self):
        """MT23, MT24."""
        self.assertIn('if (st.key.startsWith("tool:") && st.tool) body.append(...toolStepParts(st, d));', self.js)
        # The check: offered where bytes could not settle it, asked about first, shown while it goes, never started unasked.
        self.assertIn('await api("/api/toolcheck/start", { mods });', self.js)
        self.assertIn('const go = el("button", { type: "button", text: "Check through xEdit…" });', self.js)
        self.assertRegex(self.js, r"const GATED = /\^\([^/]*Check through xEdit")
        self.assertIn('if (!await modalBox("Check the tools\' plugins through xEdit', self.js)
        self.assertIn('!CHECK_GOING((state.stepsData || {}).toolcheck)) return;', self.js)
        self.assertEqual(self.js.count('"/api/toolcheck/start"'), 1)
        # The values, as xEdit reads them, and the choice: run it, or leave it until its next run, taken back at will.
        self.assertIn('["Plugin", "Record", "Field", "This plugin has", "The mod has", "Next in line has"]', self.js)
        self.assertIn('await api("/api/steps/tool/leave", { mods, tool, leave });', self.js)
        self.assertIn('st.left ? ["left by you until its next run", ""]', self.js)
        self.assertIn('if (st.manual && !st.left) {', self.js)

    def test_the_bulk_installer_has_its_tab_its_drop_zone_and_its_one_button(self):
        """MT78."""
        tabs = re.findall(r'<button data-group="add" data-tab="(\w+)"', self.html)
        self.assertEqual(tabs, ["add", "bulk", "installed", "transfer"])            # the second of the section's four
        for needle in ('id="bulk-drop" class="bulkdrop"', 'id="bulk-files"', 'id="bulk-folder"', 'id="bulk-pick-files" type="file" multiple', 'id="bulk-pick-folder" type="file" webkitdirectory',
                       'id="bulk-go" type="button" class="primary" disabled', 'id="bulk-warn"', 'id="bulk-clear"'):
            self.assertIn(needle, self.html)
        self.assertIn(".bulkdrop { border: 2px dashed var(--accent);", self.css)
        # Any number: no count stops a file; a duplicate is turned away, and a file that fails does not hold up the rest.
        bulk = self.js.split("// --- the bulk installer (MT78")[1].split("// --- the Install mods tab")[0]
        self.assertNotIn("Twenty", bulk)
        self.assertIn('if (b.items.some((x) => fold(x.fname) === fold(f.name))) { bulkNote(f.name, "A duplicate: this file is on the list already.', bulk)
        self.assertIn('if (hit.mods.length && hit.sure) return away("A duplicate: MO2 has this file installed already', bulk)
        self.assertIn('if (twin) it.reject = "A duplicate: it is in the modlist already as', bulk)
        self.assertIn('} catch (e) { it.state = "failed"; it.error = e.message; it.noted = true; bulkNote(it.fname, "Not taken in: " + e.message + ".", true); }', bulk)
        self.assertIn('const d = await api("/api/add/status", { staged: ids });', bulk)
        # Names are typed over in place; an installer's questions show as on the Installer tool.
        self.assertIn('name.addEventListener("change", () => bulkRename(it, name));', bulk)
        self.assertIn('if (shown) cells.push(el("div", { class: "wide" }, installerCard(info)));', bulk)
        # The button is greyed until every mod stands ready, then the place is chosen on the Mods tab, and the lots go in.
        self.assertIn(': c.busy ? plural(c.busy, "mod is", "mods are") + " still being taken in."', bulk)
        self.assertIn('startPlacement({ bulk: true, label: plural(c.ready, "mod") });', bulk)
        self.assertIn('if (p.bulk) { bulkPlaceChosen(before, words); return; }', self.js)
        self.assertIn("const BULK_LOT = 8;", bulk)
        self.assertIn('if (items.length === 1) failed.push([items[0], e.message]); else for (const x of items) await one(x);', bulk)
        self.assertIn('if (!state.bulk || state.bulkSession !== state.sessionApplied) {', self.js)

    def test_the_installer_tool_clears_one_mod_or_all(self):
        """MT78."""
        self.assertIn('id="add-clear"', self.html)
        self.assertIn('$("add-clear").addEventListener("click", addClearAll);', self.js)
        self.assertIn('c.addEventListener("click", () => addClear([x.name],', self.js)

    def test_several_mods_are_picked_with_ctrl_and_shift_on_the_mods_tab_and_the_updater_list(self):
        """MT78."""
        self.assertIn('if (m.kind === "mod" && !picking() && !state.placing && !modPick(m.name, ev, "mods")) return;', self.js)
        self.assertIn('if (tr && !ev.target.closest("input, button, a")) modPick(tr.dataset.mod, ev, "updates"); });', self.js)
        self.assertIn('if (state.msel.has(mod) && state.msel.size > 1) { const many = pickedMods(); if (many.length > 1) { modsMenu(ev, many); return; } }', self.js)
        self.assertIn('return many.length > 1 ? { names: many.map((x) => x.name), label: plural(many.length, "mod") + " (as one block, in their order)" }', self.js)
        self.assertIn("#mods-table tbody tr.msel td, #updates-table tbody tr.msel td {", self.css)

    def test_a_drag_aims_from_where_the_pointer_is_also_while_the_list_scrolls(self):
        """MT78: a place kept from before the list moved under a still pointer is not the one pointed at."""
        self.assertIn("if (d) { pane.scrollTop += d * 26; pdragAim(pdrag.px, pdrag.py); }", self.js)
        self.assertIn("if (d) { pane.scrollTop += d * 26; dragAim(drag.px, drag.py); }", self.js)
        self.assertIn("const under = document.elementFromPoint(x, y);", self.js)
        self.assertIn('&& lastRow.dataset.plugin === pdrag.listed[pdrag.listed.length - 1] && !stands("")) at = { tr: lastRow, below: true, before: "" };', self.js)

    def test_the_lists_have_arrows_to_their_top_and_bottom_and_begin_at_the_bottom(self):
        """MT79."""
        for which in ("mods", "plugins", "updates"):
            for to in ("top", "bottom"):
                self.assertIn('class="navbtn" data-list="%s" data-to="%s"' % (which, to), self.html)
        self.assertIn('for (const b of document.querySelectorAll(".navbtn")) b.addEventListener("click", () => listGo(b.dataset.list, b.dataset.to));', self.js)
        # The bottom at a start, for another session and after Rescan; a list read again after a change keeps its place.
        self.assertIn("const anew = fresh || !!state.toBottom;", self.js)
        self.assertIn("if (anew) listsToBottom();", self.js)
        self.assertIn('state.status = "reading"; state.toBottom = true; }', self.js)
        self.assertEqual(self.js.count("state.toBottom = true"), 1)                 # the Rescan button alone asks for it
        self.assertIn("  restoreScroll();\n  bottomIfDue();\n", self.js)             # a list first shown later goes there then

    def test_a_number_in_a_mods_name_that_nothing_calls_for_comes_off_with_one_press(self):
        """MT79."""
        self.assertIn("if (!hit || have.has(fold(hit[1])) || given.has(fold(hit[1])) || hit[1].startsWith(\"ModTrap - \")) continue;", self.js)
        self.assertIn('await api("/api/list/rename", { name: from, to }); return true;', self.js)
        self.assertIn("...[numbers, scan].filter(Boolean));", self.js)

    def test_a_mods_name_opens_its_web_with_its_page_and_its_picture(self):
        """MT62: the name is a button of its own and glows under the mouse; the web is drawn by the page from what
        the server read; the mod's page is a link that opens a new tab; the picture comes through the server."""
        self.assertIn('class: "modtitle", role: "button", tabIndex: 0', self.js)
        self.assertIn('title.addEventListener("click", (ev) => { if (state.placing) return; ev.stopPropagation(); webOpen(m.name); });', self.js)
        self.assertRegex(self.css, r"\.modtitle:hover, \.modtitle:focus-visible \{[^}]*text-shadow: 0 0 9px var\(--accent\)")
        from modtrap import modweb
        for kind in modweb.KINDS:                               # every kind the server names has its words and its colour
            self.assertRegex(self.js, r"\n  %s: \[\"" % kind)
            self.assertRegex(self.css, r"\.wk-%s \{ --k: (#|var\(--)" % kind)
        self.assertEqual(sorted(re.findall(r'"(\w+)"', re.search(r"const WEB_LEGEND = \[(.*?)\]", self.js).group(1))), sorted(modweb.KINDS))
        self.assertEqual(sorted(re.findall(r'"(\w+)"', re.search(r"const WEB_FIRST = \[(.*?)\]", self.js).group(1))), sorted(modweb.KINDS))
        self.assertIn('await api("/api/mod/web", { mod: name });', self.js)
        self.assertIn('kept.deep = await api("/api/mod/web", { mod: name, deep: true });', self.js)
        # The link: the address the server gave, a new tab, no tie to ModTrap's tab; blue, and it glows.
        self.assertIn('el("a", { class: "weblink", href: origin.page, target: "_blank", rel: "noopener noreferrer"', self.js)
        self.assertIn('if (origin && /^https?:\\/\\//i.test(origin.page || "")) {', self.js)
        self.assertRegex(self.css, r"\.weblink \{ color: var\(--link\);[^}]*text-shadow: 0 0 9px rgba\(var\(--link-rgb\), \.8\)")
        # The picture: only what the server hands over, as data; the page itself fetches nothing from outside.
        self.assertIn('got = await api("/api/mod/picture", { mod: name });', self.js)
        self.assertIn('src: "data:" + pic.type + ";base64," + pic.data', self.js)
        self.assertIn("/^image\\/(png|jpeg|webp|gif)$/.test(pic.type", self.js)
        self.assertIn("img-src 'self' data:", server.CSP)
        # Drawn without an address of the drawing's kind in the page's source, and without inline styles.
        self.assertIn('new DOMParser().parseFromString("<svg></svg>", "text/html").body.firstChild.namespaceURI', self.js)
        self.assertNotIn("innerHTML", self.js)

    def test_every_setting_has_its_words_on_the_settings_tab(self):
        from modtrap import api
        told = set(re.findall(r'\n  \["(\w+)", "', self.js[self.js.index("const SETTING_TEXT = ["):self.js.index("function renderSettings")]))
        self.assertTrue({"mod_pictures", "console_window"} <= told)
        self.assertEqual(sorted(told - set(api.SETTINGS)), [])

    def test_an_install_is_weighed_asks_about_a_double_and_its_lists_open(self):
        """MT65: the install box has two tabs; a mod that is in the list already is asked about before anything is
        installed; a list cut short opens on a press; a mod shown in the list stays in view."""
        self.assertIn('kids.push(el("div", { class: "minitabs" }, tab("over", "Overwrites"), tab("eval", "Evaluation", mark)));', self.js)
        self.assertIn('run.eval = await api("/api/mod/evaluate", { mod: name });', self.js)
        self.assertIn('const answer = await new Promise((resolve) => { run.ask = { rec, resolve }; renderDropBox(); });', self.js)
        for label in ('"Update “" + a.mod + "” with it", "update"', '"Install it as a second mod", "second"', '"Cancel", "cancel"'):
            self.assertIn("answer(" + label, self.js)
        self.assertIn('rec = await sendArchive(file, run.updates);', self.js)
        self.assertIn('b.addEventListener("click", () => { moreOpen.add(key); all(); });', self.js)
        self.assertNotIn('text: "and " + (list.length - 14) + " more"', self.js)
        self.assertRegex(self.css, r"\.modal\.dropbox \.dropdetails \{[^}]*max-height: max\(160px, calc\(100vh - 470px\)\)")
        self.assertRegex(self.css, r"\.dropdetails \{[^}]*overflow: auto")
        self.assertIn("function showInList(name) {\n  if (!findMod(name)) return;\n  focusMod(name, true);\n  gotoMod(name);\n}", self.js)
        self.assertNotIn("gotoMod(n); focusMod(n, true);", self.js)
        # The menu: evaluate, and uninstall for what ModTrap installed itself.
        self.assertIn('{ text: "Evaluate it at its place…"', self.js)
        self.assertIn('run: () => uninstallMod(mod) }] : []),', self.js)

    def test_the_scan_is_in_the_header_and_its_findings_on_the_health_tab(self):
        self.assertIn('id="scan-list"', self.html)
        self.assertIn('$("scan-list").addEventListener("click", () => { showTab("health"); listScan(true); });', self.js)
        self.assertIn('put($("health-count"), s.issue_count + sc.found + (state.status === "ready" ? wrongNumbers().length : 0));', self.js)
        for level in ("bad", "warn", "info", "good"):
            self.assertRegex(self.js, r"\b%s: \[\"" % level)

    def test_the_page_tells_modtrap_when_it_goes_and_keeps_a_worker_for_when_modtrap_is_gone(self):
        """MT64."""
        self.assertIn('window.addEventListener("pagehide", () => lastWord("bye"));', self.js)
        self.assertIn('document.addEventListener("freeze", () => lastWord("asleep"));', self.js)
        self.assertIn('navigator.sendBeacon("/bye", new URLSearchParams({ page: PAGE_MARK, token: TOKEN, what }))', self.js)
        self.assertIn('"X-ModTrap-Page": PAGE_MARK', self.js)
        self.assertIn('navigator.serviceWorker.register("/sw.js")', self.js)
        self.assertIn('sessionStorage.setItem("modtrap-quit", "1")', self.js)
        worker = (PAGE / "sw.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"https?://", worker), [])
        self.assertEqual(worker.count("respondWith"), 1)                           # one answer of its own: the kept page, for a page asked for
        offline = (PAGE / "offline.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"https?://|(?:src|href)\s*=|\son[a-z]+\s*=\s*\"", offline), [])
        self.assertIn('if (tries === 10 && !asked && !quit) begin();', offline)    # never by itself after a Quit, and not at once

    def test_any_mod_is_uninstalled_and_renamed_from_its_menu_and_every_list_change_is_in_the_history(self):
        """MT66: asked once, and a second time for a mod that came with the modlist; the History lists every change
        of the mod list with its Revert."""
        self.assertIn('{ text: "Uninstall…", off: !canChange() || !m.listed,', self.js)
        self.assertIn('{ text: "Rename…", off: !canChange() || !m.listed,', self.js)
        self.assertIn('const got = await api("/api/list/uninstall", { mods: [name] });', self.js)
        self.assertIn('if (got.original.length && !await modalBox("“" + name + "” is an original part of this modlist.', self.js)
        self.assertIn('Uninstall?", { yes: "Uninstall", no: "Keep it" })) return false;', self.js)
        self.assertIn('const done = await api("/api/list/uninstall", { mods: [name], sure: true });', self.js)
        self.assertIn('el("h2", { text: "Changes of the mod list" })', self.js)
        self.assertIn('const r = await api("/api/list/undo", { job: j.job });', self.js)
        # MT100: a settings file of a kind ModTrap does not read is judged once, by a button on its own line.
        self.assertIn('it.can_judge || it.judged ? judgedButton(it) : null,', self.js)
        self.assertIn('await api("/api/steps/judged", { file: it.file, on: !it.judged });', self.js)
        # MT99: the owner's standing word is a setting, and what it took out is said without a button.
        self.assertIn('["conditions_out", "Take conditions that test the mod out",', self.js)
        self.assertIn('if (choices.every((c) => c.standing)) return el("div", { class: "look fixbox" },', self.js)
        # MT96: a kind of condition left to the owner has one button where the plugin is named; after an install that
        # leaves a plugin to the owner the row of tools starts nothing and MO2 is not opened (MT95, WHY§165).
        self.assertIn('const got = await api("/api/dryrun/decide", { plugin, key: c.key, take: !c.taken });', self.js)
        self.assertIn('const box = choiceBox(it.plugin, it.choices);', self.js)
        self.assertIn('const box = f.reading === "patch only" ? null : choiceBox(f.name, f.choices);', self.js)
        self.assertIn('state.stepsText = ""; state.stepsKey = "";              // the steps are worked out anew before any tool is taken from them', self.js)
        self.assertIn('if (!queue && state.demaster && state.demaster.state === "installed" && ((state.demaster.check || {}).needs_you || []).length) {', self.js)
        self.assertIn('if ((state.settings || {}).open_mo2_after && !held) call("/api/mo2/open", {})', self.js)
        self.assertIn('if ((p.can_decide || []).length) {', self.js)
        # MT94: "Update all" for a separator of the Updater list and for the picked mods: the Updater's queue.
        self.assertIn('{ text: "Update all under it" + (out.length ? " (" + out.length + ")" : ""), off: !out.length || !canChange(),', self.js)
        self.assertIn('const got = await api("/api/updater/queue", { mods: names });', self.js)
        self.assertIn('if (g) upSepMenu(ev, g.sep.name, g.rows);', self.js)
        self.assertIn('run: () => updateAll(ups, "") } : undefined,', self.js)
        self.assertIn('await api("/api/updater/queue/clear", {});', self.js)
        self.assertIn('id="updater-queue"', self.html)
        # MT93: a separator has its own item, asked once, and goes the same way.
        self.assertIn('{ text: "Delete separator…", off: off || !g.sep.listed,', self.js)
        self.assertIn('if (!await modalBox(text, { yes: "Delete separator", no: "Keep it" })) return false;', self.js)
        for kind in ("mod renamed", "mod uninstalled", "mod put back", "mod moved", "separator renamed", "separator deleted", "separator put back"):
            self.assertIn('"%s": "' % kind, self.js)

    def test_a_name_is_asked_at_every_install_and_update_and_a_side_of_the_web_opens_whole(self):
        """MT67."""
        self.assertIn('if (!rec || !rec.id || (!always && (state.settings || {}).ask_name === false)) return rec;', self.js)
        self.assertEqual(self.js.count("askName("), 5)             # itself, the list's drop, the Installer tool's, the manual update, and the pen
        self.assertIn('const p = await api("/api/add/propose", { updates: mod });', self.js)
        self.assertIn('await api("/api/add/name", { updates: mod, name: to.trim() });', self.js)
        self.assertIn("w.open.add(it.side);", self.js)
        self.assertIn('b.addEventListener("click", () => { w.open.delete(it.side); w.more = null; webRender(); });', self.js)
        self.assertIn("const WEB_OPEN_CAP = 240;", self.js)
        self.assertIn('map.style.aspectRatio = g.w + " / " + g.h;', self.js)
        # MT69: a side whose mods fit the window is shown whole without being asked, and has nothing to fold.
        self.assertIn("const fit = webFits(sides, w, room);", self.js)
        self.assertIn("return g.w * WEB_SMALLEST <= room.w && g.h * WEB_SMALLEST <= room.h;", self.js)
        self.assertIn("else if (whole && all.length > WEB_CAP[side] && !(quiet && quiet.has(side))) items[side].push({ fewer: true, side });", self.js)
        self.assertIn('window.addEventListener("resize", () => { clearTimeout(state.webResize);', self.js)

    def test_the_mods_list_has_mo2s_columns_and_the_plugins_list_its_groups(self):
        """MT70."""
        heads = re.findall(r"<th[^>]*>([^<]*)</th>", self.html[self.html.index('id="mods-table"'):self.html.index('id="mods-table"') + 2500])
        self.assertEqual(heads[:8], ["", "Priority", "Mod", "Plugins", "Conflicts", "Installation", "Notes", "Dependants"])
        self.assertIn('sortHeads($("mods-table"), [null, "priority", "name", "plugins", "conflict", "made", "notes", "deps"], sort, setModSort);', self.js)
        for state in ("overwrite", "overwritten", "mixed", "redundant"):            # the four states MO2's Conflicts column has for loose files
            self.assertRegex(self.js, r"\n  %s: \[\"⚡" % state)
            self.assertIn(".confbtn.cf-%s { color:" % state, self.css)
        self.assertIn('if (!state.placing) webOpen(m.name, { conflicts: true });', self.js)
        self.assertIn('if (o.conflicts) w.hidden = new Set(["needs", "needed", "patch", "output"]);', self.js)
        self.assertIn('if (table.id) return table.id + (table.id === "mods-table" ? ":" + table.tHead.rows[0].cells.length : "");', self.js)
        for option in ("conflict", "conflict-asc", "made", "made-asc", "notes", "notes-desc"):
            self.assertIn('<option value="%s">' % option, self.html)
        # The plugins' list: groups by the mods' separators, folded and unfolded, and open while a search narrows it.
        self.assertIn('g.row = el("tr", { class: "sep pgroup" + (g.loose ? " loose" : "") }, el("td", { colSpan: 9 }, g.btn, g.info));', self.js)
        self.assertIn('const shut = !filtering && p.group && folded.has(p.group.key);', self.js)
        self.assertIn('ev.target.closest("#plugins-table tbody tr[data-plugin]")', self.js)
        self.assertIn('id="plugins-fold"', self.html)

    def test_nothing_that_changes_the_lists_is_begun_while_mo2_is_open_and_the_page_stays_while_it_reads(self):
        """MT71."""
        free = re.search(r"const NEEDS_MO2_FREE = new Set\(\[(.*?)\]\);", self.js, re.S).group(1)
        for path in ("/api/separator/add", "/api/list/set", "/api/list/move", "/api/list/rename", "/api/list/uninstall", "/api/list/undo",
                     "/api/list/plugins/set", "/api/list/plugins/move", "/api/add/run", "/api/add/revert"):
            self.assertIn('"%s"' % path, free)
        self.assertIn('if (mo2Open()) throw new Error("MO2 is open on this modlist: close it first. Nothing was changed.");', self.js)
        self.assertNotIn("if (!await mo2Closed()) { put(!on)", self.js)                 # a tick no longer closes MO2 by itself
        self.assertIn('ev.target.closest("button.mo2gate, #list-undo, #plugins-undo, #mods-table input.onbox, #plugins-table td.c-tick input")', self.js)
        for word in ("Install mod$", "Uninstall", "Revert$", "Enable$", "Disable$"):
            self.assertIn(word, re.search(r"const MO2_GATED = /\^\((.*?)\)/;", self.js).group(1))
        self.assertNotIn("off: !state.changes", self.js)
        self.assertIn("if (mo2Blocks()) return false;                 // nothing is taken in", self.js)
        self.assertIn('id="mo2-note"', self.html)
        # The same modlist read anew: nothing is hidden, a bar says so.
        self.assertIn('const refreshing = s.status === "reading" && !!state.everReady && state.everReady === s.folder;', self.js)
        self.assertIn('if (refreshing) { $("refresh-text").textContent = "Reading the modlist anew…"; return; }', self.js)
        self.assertIn('id="refresh-bar"', self.html)
        # MT71: each separator's name heads the plugins' list once.
        self.assertIn("group = byName.get(gname);", self.js)
        self.assertNotIn('" #" + n', self.js)

    def test_one_installer_for_both_places_and_the_tool_in_parts(self):
        """MT81."""
        # A drop on the Installer tool is the same run as a drop on the list, without a place of its own.
        self.assertIn("if (mine.length) { installRun(mine, null); pollAdd(true); return; }", self.js)
        self.assertIn("function dropAtPlace(ev, at) {", self.js)
        self.assertIn("  installRun(files, at);", self.js)
        self.assertIn('const byHand = !at && !!(state.settings || {}).manual_placement;', self.js)
        # An installer's questions are answered in the run's box, and the run goes on; so is a place chosen by hand.
        self.assertIn('kids.push(el("div", { class: "dropask" }, ...run.asking.map(', self.js)
        self.assertIn("const where = await runPlace(run);", self.js)
        self.assertIn("if (p.run) { const go = p.run.placed; p.run.placed = null; endPlacement(); if (go) { go({ before, words }); } return; }", self.js)
        self.assertIn("if (was && was.run && was.run.placed) was.run.placed(null);", self.js)
        # More archives than one run takes go to the bulk installer; what is installed leaves the list of what is in hand.
        self.assertIn("if (many.length > RUN_FILES) {", self.js)
        self.assertNotIn("state.adding.push(n)", self.js)
        self.assertNotIn("state.adding.push(rec.name)", self.js)
        self.assertNotIn("Twenty mods at a time is the most the Installer tool holds", self.js)
        self.assertIn("const LATELY = 50;", self.js)
        self.assertIn('el("h2", { text: "Installed lately" })', self.js)
        # The steps stand in the parts they belong to, in the order things happen.
        parts = re.search(r"const STEP_PARTS = \[(.*?)\n\];", self.js, re.S).group(1)
        self.assertEqual(re.findall(r'^  \["([^"]+)"', parts, re.M), ["What the mod needs first", "The install itself", "What it changes at its place", "Afterwards: the modlist's tools"])
        for key in ("needs", "install", "update", "enable", "activate", "health", "files", "differs", "records", "tools"):
            self.assertIn('"%s"' % key, parts)
        # An installer's option says whether what it goes with is in the load order.
        self.assertIn('text: "✅ in your modlist" })', self.js)
        # A drop zone glows while a file is over it, each of them.
        self.assertIn('const ZONES = ".drop, .bigdrop, .upzone, .selfdrop:not(.off), .bulkdrop";', self.js)
        self.assertIn("  zoneGlow(e.target);", self.js)
        self.assertRegex(self.css, r"\.glow, \.upzone\.over, \.bulkdrop\.over \{[^}]*box-shadow")

    def test_the_setting_for_removing_the_older_version_says_what_removed_means(self):
        """MT82."""
        text = re.search(r'\["update_removes_old", "Also remove the old version after an update", "([^\n]*)"\],', self.js).group(1)
        for said in ("its folder is moved, whole, into ModTrap's own folder", "Nothing is deleted", "puts the older version back", "another profile has enabled is left"):
            self.assertIn(said, text)
        self.assertIn("if (run.removed) kids.push(el(\"p\", {}, removedWords(run.removed)));", self.js)

    def test_an_installers_questions_are_drawn_inside_the_update_that_waits_for_them(self):
        """MT83."""
        self.assertIn('const asking = d.runs.filter((r) => r.asks && r.state === "yours" && r.staged);', self.js)
        self.assertIn('asking.includes(r) ? el("div", { class: "uprun-ask" }, r.asks_why ? el("p", { class: "askwhy", text: "Asked again: " + r.asks_why }) : null, installerCard(', self.js)
        self.assertIn('if (r.state === "yours" && r.handed && r.staged) act("Go to Install mods"', self.js)
        self.assertIn("Where the newer version has an installer, its questions are asked here", self.html)

    def test_what_the_older_version_was_installed_with_is_highlighted_in_the_installers_card(self):
        """MT84."""
        self.assertIn('(o.before ? " before" : "")', self.js)
        self.assertIn('text: o.before === "record" ? "chosen before" : "in the older version"', self.js)
        self.assertIn("Those options are chosen to begin with; change what you like.", self.js)
        self.assertIn("this is told by the files, and what is chosen to begin with is the installer's own suggestion", self.js)
        self.assertRegex(self.css, r"\.iopt\.before \{[^}]*box-shadow")

    def test_scan_for_updates_is_in_the_updater_lists_own_header(self):
        """MT85: the list opens at its bottom (MT79); a button at the list's top is then out of sight."""
        head = re.search(r'<section id="tab-updates".*?<div class="scroll">', self.html, re.S).group(0)
        for wanted in ('id="updates-scan"', ">Scan for updates</button>", 'id="updates-stop"', 'id="updates-scan-said"'):
            self.assertIn(wanted, head)
        self.assertIn('$("updates-scan").addEventListener("click", scanUpdates);', self.js)
        self.assertIn("  updatesBar();", self.js)
        self.assertIn(">Health scan</button>", self.html)                    # the top bar's two buttons say what each is
        self.assertIn("It does not look for updates", self.html)

    def test_a_list_that_is_not_looked_at_is_not_drawn_and_a_download_does_not_redraw_the_rows(self):
        """WHY§155, the owner's report: "Every few seconds the UI stutters (any page)"."""
        self.assertIn('if (state.tab !== "updater") return;', self.js)
        self.assertRegex(self.js, r'if \(state\.tab !== "updates"\) \{')
        self.assertIn('l = await api("/api/updates/live");', self.js)                # the two-second question has no rows in it
        self.assertIn("state.updatesTimer = setTimeout(pollUpdatesLive, 2000);", self.js)
        self.assertNotIn("setTimeout(loadUpdates, 2000)", self.js)
        self.assertIn("state.wrongNumbersMemo = { mods: state.mods, out };", self.js)

    def test_an_installers_pictures_are_shown_and_a_run_that_did_not_go_through_can_be_answered_again(self):
        """MT86."""
        self.assertIn('o.image ? fomodPic(info.id, g.key + "." + o.n, o.name) : null', self.js)
        self.assertIn('api("/api/add/installer/image", { id, option })', self.js)
        self.assertIn('img.setAttribute("src", "data:" + got.type + ";base64," + got.data);', self.js)
        self.assertIn('api("/api/updater/start", { mod: r.mod, staged: r.staged })', self.js)
        self.assertIn("Change the installer's answers", self.js)
        self.assertIn("g.none_before", self.js)
        self.assertRegex(self.css, r"\.ipic \{")

    def test_long_words_stay_inside_a_stages_box(self):
        """The owner: "Sometimes text ends up outside the step brackets." A file's name has no place to break."""
        self.assertRegex(self.css, r"\.tasks li \{[^}]*minmax\(0, 1fr\)[^}]*overflow-wrap: anywhere")
        self.assertRegex(self.css, r"\.stage \{[^}]*min-width: 0")
        self.assertRegex(self.css, r"\.stage-note \{[^}]*overflow-wrap: anywhere")

    def test_the_demaster_library_keeps_what_is_demastered_and_runs_the_tools_alone(self):
        """MT87."""
        self.assertIn('<span class="t">Library</span><span id="sel-count" class="count">0</span></button>', self.html)
        pane = re.search(r'<div class="scroll" id="library-pane">.*?</section>', self.html, re.S).group(0)
        self.assertLess(pane.index('id="library"'), pane.index('id="demaster-box"'))          # the library's card stands first
        self.assertIn("function libDone() { return new Set(libStanding().filter((x) => x.there && !x.enabled).map((x) => x.mod)); }", self.js)
        # The dry run and the demaster are for what was added; what is demastered cannot be unticked.
        self.assertEqual(self.js.count("sameMods(job.plan.trapped_mods, libWaiting())"), 2)
        self.assertEqual(self.js.count('api("/api/dryrun/start", { mods: libWaiting() })'), 2)
        self.assertNotIn("mods: [...state.picked] })", self.js.split("async function showPlan")[1].split("\n}\n")[0])
        self.assertIn("if (!on && libDone().has(name)) {", self.js)
        self.assertIn("stays in the library while its demaster is in place", self.js)
        # The tools alone: the owner's own choice of them, started as the row after a demaster starts them.
        self.assertIn('text: "Run the tools again…"', self.js)
        self.assertIn("Only the tools run: no dry run and no demaster is made, and the library stays as it is.", self.js)
        self.assertIn("startToolsRow(list);", self.js)
        self.assertIn('const queued = queue ? queue.find((x) => !state.toolsTried["again:" + x]) : "";', self.js)
        self.assertRegex(self.js, r"const GATED = /\^\(Run the tools again\|")

    def test_mods_are_transferred_from_another_modlist_by_a_pick_and_a_drag(self):
        """MT89."""
        self.assertIn('data-group="add" data-tab="transfer"', self.html)
        side = re.search(r'<section id="tab-transfer".*?</section>', self.html, re.S).group(0)
        for wanted in ('id="transfer-known"', 'id="transfer-browse"', 'id="transfer-left"', 'id="transfer-right"', 'id="transfer-go"', 'id="transfer-stop"'):
            self.assertIn(wanted, side)
        self.assertLess(side.index('id="transfer-left"'), side.index('id="transfer-right"'))          # from on the left, into on the right
        # A separator picks itself and the mods under it; a mod the open modlist has by that name is not picked.
        self.assertIn('for (let k = i + 1; k < xfer.rows.length && xfer.rows[k].kind !== "separator"; k++) out.push(k);', self.js)
        self.assertIn('function xferCan(r) { return r.kind === "separator" || !r.there; }', self.js)
        # The drag is the page's own: never a text (a text dropped on the page is taken for a modlist's folder),
        # and the page's file-drop zones stay out of it.
        self.assertIn('ev.dataTransfer.setData("application/x-modtrap-transfer"', self.js)
        self.assertNotIn('setData("text/plain"', self.js.split("function xferDragStart")[1].split("\n}\n")[0])
        self.assertEqual(self.js.count("if (xfer.dragging) return;"), 3)
        self.assertIn("if (xfer.dragging || xfer.dropped) { xfer.dropped = false; return; }", self.js)
        # The run: separators and disabled mods are placed, enabled ones installed in lots, the refused once more.
        self.assertIn('await settledApi("/api/transfer/place", { items: lot.map((x) => x.name), before });', self.js)
        # WHY§164: a round that finds nothing changed writes nothing: a text set to itself is left, a place built
        # from the server's word is built only for a new word; and the page tells its stalls in every browser.
        self.assertIn('Object.defineProperty(Node.prototype, "textContent", { configurable: true, enumerable: d.enumerable, get: d.get,', self.js)
        self.assertIn('if (kids.length === 0 ? text === "" : kids.length === 1 && kids[0].nodeType === 3 && kids[0].data === text) return;', self.js)
        self.assertIn('if (fresh(notes, s.notes.join("\\n"))) notes.replaceChildren(', self.js)
        self.assertIn('slow.how = kinds.includes("long-animation-frame") ? "frames" : "beats";', self.js)
        self.assertIn('if (late < 60 || document.hidden) return;', self.js)
        self.assertIn('if (!long) return;', self.js)                  # the long ones are the browser's own count where it has one
        # MT93, WHY§163: a refusal for ModTrap's own reading is waited out, in the transfer and in a row of installs.
        self.assertIn('catch (e) { if (i >= 120 || !BEING_READ.test(e.message)) throw e; await sleep(500); }', self.js)
        self.assertEqual(self.js.count('await settledApi("/api/add/run", body);'), 3)     # a transfer's lot, a row's lot, one install
        self.assertNotIn('await api("/api/add/run", body);', self.js)
        # What is there is asked anew: on the tab's Rescan, when the tab is shown, and when the open modlist was read again.
        self.assertIn('id="transfer-rescan"', self.html)
        self.assertIn('$("transfer-rescan").addEventListener("click", xferRescan);', self.js)
        self.assertIn('else if (xfer.data.state === "ready" && !xfer.run && xfer.leftFor !== state.loaded) { xfer.leftFor = state.loaded; xferLoad(true); }', self.js)
        self.assertIn('if (name === "transfer") { if (!xfer.run) xfer.leftFor = null; renderXfer(); }', self.js)
        self.assertIn('if (d.stale && !xfer.run && state.status === "ready" && xfer.staleFor !== state.loaded && (xfer.staleN || 0) < 3 && Date.now() - (xfer.staleAt || 0) > 60000) {', self.js)
        self.assertIn('const got = await api("/api/transfer/take", { mods: lot.map((x) => x.name) });', self.js)
        self.assertIn("await xferLot(ids.map((x) => x.id), at, (phase) => said(lot, phase));", self.js)
        self.assertIn('"/api/transfer/place"]);', self.js)                           # not begun while MO2 is open (MT71)
        self.assertIn("nothing of “\" + xfer.data.name + \"” is changed", self.js)

    def test_the_page_asks_nothing_by_the_clock_while_nothing_is_going_on(self):
        """MT101, the owner: "still getting micro stutters every 4-5 sec, what does modtrap needs to do every 4-5
        sec?" Nothing, now: one question waits at ModTrap until a round would be told something new."""
        self.assertIn('const r = await fetch("/api/wait", { method: "POST", signal: stop.signal,', self.js)
        self.assertIn('body: JSON.stringify({ mark: round.mark, also: also, page: PAGE_MARK }) });', self.js)
        self.assertIn('if (roundGoing()) { round.calm = 0; setTimeout(loop, 800); return; }', self.js)     # what goes is followed by the clock
        self.assertIn('if (!d) { setTimeout(loop, 2500); return; }', self.js)                     # no answer: by the clock, as before
        self.assertNotIn("tick().finally(", self.js)
        self.assertNotIn("4000);\n}\nfunction renderUpdater", self.js)
        self.assertIn('if (d.going) state.updaterTimer = setTimeout(pollUpdater, 800);', self.js)   # the Updater's own clock only while it goes
        self.assertIn('if (state.tab === "updater") also.push(["/api/updater", null]);', self.js)
        self.assertIn('if (state.tab === "steps") also.push(["/api/steps", { mods: [...state.picked] }]);', self.js)
        # What the page itself carries out from round to round is moved on by the clock; and after a change, one
        # more round by the clock before the page waits.
        self.assertIn('const roundOwn = () => !!(state.dmChain || state.dmGoing || state.dmWait || state.toolsBusy || state.toolsNow || state.autoInstall || state.autoAdd || state.addBusy', self.js)
        self.assertIn('if (roundOwn() || state.stepsLooking || CHECK_GOING((state.stepsData || {}).toolcheck) || b.run', self.js)
        self.assertIn('if (++round.calm < 2 && !round.nudged) { setTimeout(loop, 2500); return; }', self.js)
        # Something done on the page makes a round too: a write that is not the round's own, a press, a tick, Enter.
        self.assertIn('if (body !== undefined && !ROUND_OWN.has(path)) roundNudge();', self.js)
        self.assertIn('for (const what of ["click", "change", "drop"]) document.addEventListener(what, roundNudge, { capture: true, passive: true });', self.js)
        # Something that changes with every look falls back to the clock, no faster than before.
        self.assertIn('round.nudged ? Math.max(300, 1500 - (performance.now() - round.last)) : round.quick >= 2 ? 2500 : 0', self.js)
        # WHY§170: the short stalls, with when they came.
        self.assertIn('slow.when[slow.at || now - round.last < 300 ? "round" : now - slow.pressed < 700 ? "press" : now - slow.scrolled < 400 ? "scroll" : "idle"]++;', self.js)

    def test_the_places_in_the_load_order_are_listed_mod_by_mod_and_put_back_on_a_press(self):
        """MT104, the owner: "also show this on steps and process page of demaster, as a list of mods and their
        plugin files and the plugin files' priority on plugin order"."""
        self.assertIn('if (it.places) return el("li", {}, modLink(it.mod), el("span", { class: "dim", text: "  " + plural(it.places.length, "plugin") }), placesTable(it));', self.js)
        self.assertIn('...["Plugin", "What the demaster did", "Place then", "Place now", "Its place"].map((h) => el("th", { text: h }))', self.js)
        self.assertIn('if (st.action === "places") {', self.js)
        self.assertIn('const r = await api("/api/demaster/places", {});', self.js)
        self.assertIn('const NEEDS_MO2_FREE = new Set(["/api/demaster/places", ', self.js)          # never while MO2 is open (MT71)
        # By itself only while ModTrap is carrying the demaster out; afterwards on the owner's press.
        self.assertIn('if (st.moves && canChange() && !mo2Open() && !state.placesTried[sig]) { state.placesTried[sig] = true; placesBack(true); }', self.js)
        self.assertIn('if (state.dmChain !== "tools" && !st.moves) state.placesFor = "";', self.js)
        self.assertRegex(self.css, r"table\.places \{[^}]*table-layout: fixed")

    def test_search_boxes_clear_with_a_press_and_the_updates_bar_stays_in_sight(self):
        """MT108, the owner: "add clear button to modlist and update page search bar", and "make search bar and
        header to scroll with page on update page (like it does on modlist page)"."""
        self.assertIn('for (const id of ["mods-search", "plugins-search", "add-search", "transfer-find-from", "transfer-find-into"]) clearable($(id));', self.js)
        self.assertIn('el("div", { class: "chips" }, clearable(search),', self.js)
        self.assertIn('x.addEventListener("click", () => { input.value = ""; show(); input.dispatchEvent(new Event("input", { bubbles: true })); input.focus(); });', self.js)
        self.assertIn('box.replaceChildren(el("div", { class: "card" }, upbar, shown || seps.length ? table', self.js)
        self.assertRegex(self.css, r"#updates-list \.upbar \{ position: sticky; top: 0;")
        self.assertIn("#updates-list table.updates thead th { top: var(--upbar, 0px); }", self.css)

    def test_the_library_bar_purges_the_demasters_and_resets_the_probe_each_asking_first(self):
        """MT108, the owner: "add a button to purge demaster to the header (with confirmation pop up …) and also a
        remove demaster pack", "also add button to reset probe, so it can be done again"."""
        for id_ in ("dm-purge", "probe-reset"):
            self.assertIn('id="%s"' % id_, self.html)
        self.assertIn('const r = await settledApi("/api/demaster/purge", {});', self.js)
        self.assertIn('try { await api("/api/demaster/forget", { job: j.job });', self.js)
        self.assertIn('try { state.probe = await api("/api/probe/reset", {});', self.js)
        for fn in ("purgeDemasters", "forgetDemaster", "resetProbe"):
            body = self.js[self.js.index("async function %s(" % fn):]
            body = body[:body.index("\n}\n")]
            self.assertIn("await modalBox(", body)                       # each asks first
        self.assertIn('/api/demaster/purge', self.js[self.js.index("const NEEDS_MO2_CLOSED"):self.js.index("const NEEDS_MO2_FREE")])

    def test_the_games_version_disabled_mods_and_an_options_fit_are_shown(self):
        """MT105, MT106: the game chip names the game's version; a disabled mod has no update state and no button;
        an installer's option says whether it fits the game, and why."""
        self.assertIn('put($("s-game"), (s.game || "Game unknown") + (gv.version ? " " + gv.version : "") + " · profile " + s.profile);', self.js)
        self.assertIn('disabled: ["Disabled", ""] };', self.js)
        self.assertIn('if (!r.get || r.state === "disabled") return null;', self.js)
        self.assertIn('text: o.suggested ? "fits your game: suggested" : "fits your game" })', self.js)
        self.assertIn('["mo2_plugin_off", "Switch off the MO2 plugin that raises “Failed to run”, for ModTrap\'s runs only",', self.js)

    def test_a_transfer_is_shown_as_it_goes_one_line_for_each_mod(self):
        """MT89, the owner: "So the users can see how each mod gets transferred on that page?" """
        self.assertIn('id="transfer-show"', self.html)
        self.assertIn('const XFER_WORDS = { wait: ["to come", ""], going: ["now", "warn"], done: ["transferred", "good"], again: ["once more, at the end", "warn"], out: ["left out", "bad"] };', self.js)
        for phase in ("checking what they need, and where their plugins go", "copying into MO2's mods folder, and writing MO2's lists", "reading the modlist again"):
            self.assertIn('say("%s");' % phase, self.js)
        self.assertIn('text: pr.over ? "Close" : "Hide"', self.js)                     # it can be hidden while the transfer goes on
        self.assertIn('show.textContent = run ? "Show the progress" : "Show the last transfer";', self.js)
        self.assertIn('if (l.state === "wait" || l.state === "going") { l.state = "out"; l.note = "the transfer ended before its turn"; }', self.js)
        self.assertRegex(self.css, r"\.xbar-in\.w100 \{ width: 100%; \}")           # no inline style: the bar's width is a class

    def test_a_dry_runs_result_is_asked_for_once_and_its_records_when_they_are_looked_at(self):
        """WHY§159, the owner: "every few seconds there is a stutter". The last dry run's whole result came with
        every round and was drawn whole."""
        self.assertIn('if (job.has_result) jobResult(key, result);', self.js)
        self.assertIn('try { d = await api("/api/job/result"); }', self.js)
        self.assertIn('det.addEventListener("toggle", () => { if (det.open && !det.dataset.read) { det.dataset.read = "1"; jobFile(f.name, det, list); } });', self.js)
        self.assertIn('d = await api("/api/job/file?name=" + encodeURIComponent(name));', self.js)
        self.assertNotIn("job.result", self.js)
        self.assertIn("r.files.length <= JOB_OPEN_ALL ? all :", self.js)

    def test_tidying_mo2s_plugin_lists_is_a_setting_and_a_line_of_the_history(self):
        """MT90."""
        self.assertIn('["tidy_lists", "Before a tool is started, take plugins without a file off MO2\'s plugin lists",', self.js)
        self.assertIn('"plugin off the lists": "Plugin taken off the lists"', self.js)
        self.assertIn('"plugins tidy": "plugin lists tidied"', self.js)

    def test_what_modtrap_can_take_out_of_a_settings_file_is_offered_on_the_files_own_line(self):
        """MT91."""
        self.assertIn("it.fix ? settingsFixBox(it) : null,", self.js)
        self.assertIn('await api("/api/steps/settings/fix", { mods: [...state.picked], path: it.path, unsure: !!unsure });', self.js)
        self.assertIn("A copy of the file as it is now is kept with the demaster first; the demaster's Revert puts the file back", self.js)
        self.assertIn('["settings_tidy", "After a demaster, take out of other mods\' settings files what was only there for the mod",', self.js)
        # By itself only what ModTrap knows the meaning of, once for each file.
        self.assertIn("filter((it) => it.fix && it.fix.sure && it.path && !state.settingsTried[it.path])", self.js)
        self.assertIn('path: it.path, unsure: false })', self.js)
        self.assertIn('"settings file changed": "Settings file changed"', self.js)

    def test_a_mods_folder_is_opened_from_the_right_click_menus(self):
        """MT88."""
        self.assertEqual(self.js.count('{ text: "Open mod folder",'), 2)                # a mod's menu, and a plugin's for its mod
        self.assertIn('{ text: "Open separator\'s folder",', self.js)
        self.assertIn('await api("/api/mod/folder", { mod });', self.js)

    def test_what_says_modtrap_is_at_work_keeps_moving_where_the_pc_asks_for_less_motion(self):
        """MT72: a spinner that stands still reads as stuck. Only what is for show stands still."""
        still = " ".join(re.findall(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\}\s*\}", self.css, re.S))
        for moving in (".spinner", ".live-dot", ".t-going", "#refresh-bar"):
            self.assertNotIn(moving, still)
        self.assertIn("tbody tr.flash td", still)
        self.assertRegex(self.css, r"\.spinner \{[^}]*animation: spin \.9s linear infinite")
        self.assertIn("@keyframes spin { to { transform: rotate(360deg); } }", self.css)


class TheChatPage(unittest.TestCase):
    """The Chat tab (MT111, DESIGN§63)."""

    def setUp(self) -> None:
        self.js = (PAGE / "chat.js").read_text(encoding="utf-8")
        self.html = (PAGE / "index.html").read_text(encoding="utf-8")

    def test_what_claude_says_is_never_markup(self) -> None:
        for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "DOMParser", "createContextualFragment", "href", "srcdoc"):
            self.assertNotIn(word, self.js)

    def test_it_says_what_leaves_the_pc_before_it_is_switched_on(self) -> None:
        card = self.html[self.html.index('id="chat-welcome"'):self.html.index('id="chat-talk"')]
        for word in ("goes to Anthropic", "your own Claude account", "changes nothing by itself", "not every form there could be", 'id="chat-on"'):
            self.assertIn(word, card)
        self.assertNotIn("sends nothing anywhere", self.html)

    def test_antigravity_is_switched_on_with_its_own_words_only(self) -> None:
        """MT137. What goes to Google, and what Google may do with it, is said before, on the card and in the box alike."""
        card = self.html[self.html.index('id="what-antigravity"'):self.html.index('id="chat-talk"')]
        for word in ("goes to Google", "your own Google account", "stored, read by people who work for Google, and used for its products and models", "Enable Telemetry", "ModTrap cannot see or change that switch",
                     "a talk begun here with another agent", "changes nothing by itself", 'id="chat-on-agy"'):
            self.assertIn(word, card)
        allow = self.js[self.js.index("async function agentAllow"):self.js.index("async function agentConnect")]
        self.assertIn('$("what-" + a.id).cloneNode(true)', allow)                                 # the same words, not others
        self.assertLess(allow.index("if (!a.allowed)"), allow.index("return agentConnect("))
        # Where an agent is chosen, here or on AI jobs, one that is not allowed yet goes by that box.
        self.assertIn("if (a && (a.allowed || await agentAllow(a, take))) await choose({ agent: a.id });", self.js)
        jobs = (PAGE / "mission.js").read_text(encoding="utf-8")
        self.assertEqual((self.js + jobs).count("agentPicksWork(\""), 2)
        self.assertEqual((self.js + jobs).count("/api/chat/connect"), 1)

    def test_agent_model_and_thinking_are_chosen_on_both_pages(self) -> None:
        """MT138."""
        for at in ("chat", "ai"):
            for what in ("agent", "model", "effort"):
                self.assertIn('<select id="%s-%s">' % (at, what), self.html)
        self.assertIn("d.levels[e]", self.js)

    def test_the_owners_private_words_and_the_sweep(self) -> None:
        """MT136. The list is asked for when its box is opened, and never stands among what the round brings."""
        box = self.js[self.js.index("function chatPrivacy()"):]
        box = box[:box.index("\n}\n")]
        self.assertIn("if (!box.open || read) return;", box)
        self.assertIn('await api("/api/chat/private", {})', box)
        self.assertEqual(self.js.count("/api/chat/private"), 2)
        self.assertIn('api("/api/chat/sweep", { fix: !!fix })', box)
        self.assertIn('id="chat-privacy"', self.html)
        self.assertIn("chatSwept(r.swept)", self.js)
        self.assertIn("w.sends.length", self.js)

    def test_its_own_questions_do_not_start_a_round(self) -> None:
        app = (PAGE / "app.js").read_text(encoding="utf-8")
        own = app[app.index("const ROUND_OWN"):]
        own = own[:own.index("]);")]
        for path in ("/api/chat/send", "/api/chat/stop", "/api/chat/terminal", "/api/chat/work/diff"):
            self.assertIn('"%s"' % path, own)

    def test_the_two_scripts_share_no_top_level_name(self) -> None:
        def names(text: str) -> set[str]:
            return set(re.findall(r"^(?:async )?(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)", text, re.M))
        self.assertEqual(names(self.js) & names((PAGE / "app.js").read_text(encoding="utf-8")), set())


class TheShell(unittest.TestCase):
    """The page's look and layout (MT121, DESIGN§69)."""

    def setUp(self) -> None:
        self.html = (PAGE / "index.html").read_text(encoding="utf-8")
        self.js = "\n".join((PAGE / n).read_text(encoding="utf-8") for n in server.PAGE_JS)
        self.home = (PAGE / "home.js").read_text(encoding="utf-8")
        self.css = {n: (PAGE / n).read_text(encoding="utf-8") for n in server.PAGE_CSS}
        self.root = re.search(r":root \{(.*?)\n\}", self.css["app.css"], re.S).group(1)
        self.words = dict(re.findall(r"--([\w-]+): ([^;]+);", self.root))

    def test_a_colour_is_a_word_never_a_number(self) -> None:
        """So that the whole page takes another look by changing one block. The web's kinds have colours of their own."""
        for name, text in self.css.items():
            for line in text.replace(self.root, "").splitlines():
                if not line.startswith(".wk-"):
                    self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", line.replace("color: #fff;", "")), [], "%s: %s" % (name, line))
            for used in re.findall(r"var\(--([\w-]+)", text):
                self.assertTrue(used in self.words or used == "k" or re.search(r"--%s:" % used, self.js + text) or '"--%s"' % used in self.js, "%s: --%s" % (name, used))

    def test_the_colours_are_those_the_owner_named(self) -> None:
        for word, colour in (("bg", "#0d0e10"), ("text", "#ececf1"), ("accent", "#b5f320")):
            self.assertEqual(self.words[word], colour)
        self.assertIn(self.words["accent"], (PAGE / "offline.html").read_text(encoding="utf-8"))

    def test_words_can_be_read_on_what_they_stand_on(self) -> None:
        def light(colour: str) -> float:
            c = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = (x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c)
            return .2126 * r + .7152 * g + .0722 * b

        def contrast(a: str, b: str) -> float:
            x, y = sorted((light(self.words[a]), light(self.words[b])), reverse=True)
            return (x + .05) / (y + .05)
        for text in ("text", "dim", "faint", "accent", "good", "warn", "bad", "link"):
            for ground in ("bg", "panel", "panel2", "sep"):
                self.assertGreaterEqual(contrast(text, ground), 4.5, "%s on %s" % (text, ground))
        for ink in ("accent", "good", "warn", "bad"):
            self.assertGreaterEqual(contrast(ink + "-ink", ink), 4.5, ink)

    def test_every_page_is_one_press_away(self) -> None:
        nav = re.search(r'<nav id="tabs".*?</nav>', self.html, re.S).group(0)
        pages = re.findall(r'data-tab="([^"]+)"', nav)
        self.assertEqual(pages[:2], ["home", "chat"])
        self.assertEqual(len(pages), len(set(pages)))
        sections = set(re.findall(r'<section id="tab-([^"]+)"', self.html))
        self.assertEqual(sections, set(pages) - {"pick", "split"})                # those two show the mods' own table
        self.assertNotIn(" hidden", " ".join(re.findall(r"<button[^>]*data-tab=[^>]*>", nav)))
        self.assertNotIn("GROUP_FIRST", self.js)                                   # no section to be opened first
        for b in re.findall(r"<button[^>]*data-tab=[^>]*>", nav):                  # with the column narrow, its picture and its title are all there is
            self.assertIn("title=", b)
        self.assertEqual(nav.count('<svg class="ic"'), len(pages))

    def test_a_part_that_is_folded_keeps_the_page_in_view_and_says_what_waits(self) -> None:
        shell = self.css["shell.css"]
        self.assertIn(".sec.folded button[data-tab]:not(.on) { display: none !important; }", shell)
        self.assertIn("#tabs .sec.folded .cap .count.on, #tabs .sec.folded .cap .live-dot { display: inline-block;", shell)
        self.assertEqual(sorted(re.findall(r'data-sec="(\w+)"', self.html)), sorted(re.findall(r'data-fold="(\w+)"', self.html)))
        self.assertIn("side: { narrow: state.sideNarrow === undefined ? null : state.sideNarrow, folded: [...(state.sideFolded || [])] },", self.js)

    def test_a_page_has_one_row_above_it_of_one_height(self) -> None:
        """WHY§102: nothing moves as mods are ticked or as a page is changed."""
        row = re.search(r"\n\.pagehead \{([^}]*)\}", self.css["shell.css"]).group(1)
        self.assertIn("height: 44px", row)
        head = re.search(r'<div id="pagehead".*?</div>\s*\n<main', self.html, re.S).group(0)
        self.assertIn('id="tray"', head)
        lead = re.search(r"const PAGE_LEAD = \{(.*?)\n\};", self.home, re.S).group(1)
        told = set(re.findall(r'^  (\w+): "', lead, re.M))
        pages = {t for g, t in re.findall(r'data-group="([^"]+)" data-tab="([^"]+)"', self.html) if g != "demaster"}      # those have the four steps there
        self.assertEqual(told, pages)

    def test_the_round_writes_only_what_is_new(self) -> None:
        """MT101: a round that brings nothing new touches nothing on the page."""
        self.assertIn("function put(e, text) {", self.js)
        self.assertIn("if (!fresh(box, JSON.stringify([tiles, cards]))) return;", self.home)
        self.assertNotIn("setInterval", self.home)                                 # no clock of its own
        self.assertNotIn("setTimeout", self.home)
        self.assertIn('if (state.tab === "home") also.push(["/api/home", null]);', self.js)

    def test_a_modlist_opened_for_the_first_time_begins_on_home(self) -> None:
        self.assertIn('showTab(tabs.includes(went) ? went : tabs.includes(ui.tab) ? ui.tab : "home");', self.js)

    def test_a_page_opened_while_the_lists_come_stays_and_nothing_blank_is_saved(self) -> None:
        """WHY§195: until the lists have come the page has none of what the session remembers. It is not saved then, a tab
        the owner goes to meanwhile is kept, and a save says whose it is."""
        self.assertIn("const uiStands = () => state.sessionApplied === sessionId();", self.js)
        save = self.js[self.js.index("function saveUi() {"):self.js.index("function applyUi(ui, went) {")]
        self.assertLess(save.index("|| !uiStands()) return;"), save.index("setTimeout("))
        self.assertLess(save.index("if (state.sessionApplied !== of) return;"), save.index("currentUi()"))
        self.assertIn('api("/api/session/ui", { session: of, ui: ui })', save)
        show = self.js[self.js.index("function showTab(name) {"):]
        self.assertLess(show.index("if (!state.applying && !uiStands()) state.went = { tab: name, of: sessionId() };"), show.index("saveUi();"))
        lists = self.js[self.js.index("async function loadLists("):self.js.index("async function tick()")]
        self.assertIn('const went = fresh && state.went && state.went.of === sid ? state.went.tab : "";', lists)
        self.assertIn("state.went = null;", lists)
        self.assertIn("if (went) { state.uiSaved = \"\"; saveUi(); }", self.js)

    def test_home_shows_nothing_of_another_modlist(self) -> None:
        self.assertIn('if (home.of !== of) { home.d = null; home.of = of; }', self.home)

    def test_the_scripts_share_no_top_level_name(self) -> None:
        seen: dict[str, str] = {}
        for n in server.PAGE_JS:
            for name in set(re.findall(r"^(?:async )?(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)", (PAGE / n).read_text(encoding="utf-8"), re.M)):
                self.assertNotIn(name, seen, n)
                seen[name] = n

    def test_the_new_files_go_with_the_package(self) -> None:
        for n in (*server.PAGE_JS, *server.PAGE_CSS):
            self.assertTrue((PAGE / n).is_file(), n)


if __name__ == "__main__":
    unittest.main()
