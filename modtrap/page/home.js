// --- the page's shell and its Home page (MT121, DESIGN§69) ------------------------------------------------------------------
// The column of pages at the left, the row above a page with its name, the box that opens another modlist, and Home:
// the modlist at a glance, told from what the round brings anyway and one small question of its own.

// Each page's own line. Where a page begins with a line of its own, or the demaster's four steps stand there, none is said.
const PAGE_LEAD = {
  home: "Your modlist at a glance. What needs you comes first.",
  chat: "Ask your own Claude Code or Antigravity about this modlist, its crashes, or ModTrap.",
  mission: "Longer work an agent carries out with you: a plan you approve, its progress, and a report.",
  guide: "Every function in pictures and steps. What you press here goes there and shows it.",
  mods: "Tick to enable or disable · drag a row to move it · right-click for more",
  plugins: "Tick to activate or deactivate · drag a row to move it, onto a group's line to put it in that group · Ctrl- or Shift-click picks several · right-click for groups · ⚠ on a row: press for what it stands for",
  split: "The mods and the plugins side by side. A press on one shows the other.",
  health: "Missing masters, and what the Health scan found.",
  crashes: "Which crash came how often, whether it came back, and what is known of it.",
  tools: "The programs set up in MO2, and what they made for this modlist.",
  add: "One mod at a time: what it needs, where it goes, and what it replaces.",
  bulk: "Many mods at once, installed from one place of the list onwards.",
  installed: "What ModTrap installed, each with its update and its uninstall.",
  transfer: "",
  updates: "Where each mod came from, and whether a newer file of it is out.",
  updater: "Each update from start to finish.",
  downloads: "The mod files ModTrap has downloaded or taken over.",
  history: "Everything ModTrap changed in this session's modlist, newest first: what, when, and where each mod and plugin stood.",
  log: "",
  settings: "How ModTrap goes about its work.",
};
const tabButton = (name) => document.querySelector('#tabs button[data-tab="' + name + '"]');
function pageHead(name) {
  const b = tabButton(name), sec = b ? b.closest(".sec") : null;
  $("pagehead").dataset.sec = b ? b.dataset.group : "";
  $("page-title").replaceChildren(...(sec ? [el("span", { text: sec.querySelector(".cap .t").textContent + " / " })] : []), b ? b.querySelector(".t").textContent : "");
  const lead = (name === "mods" || name === "plugins") && !state.changes ? "" : PAGE_LEAD[name] || "";
  put($("page-lead"), lead);
  $("page-lead").title = lead;                             // where the row is too short for all of it
  if (b && b.scrollIntoView && !$("tabs").hidden) b.scrollIntoView({ block: "nearest" });
}

// The column: narrow or wide, and which of its parts are folded. Until the owner chooses, a small window has it narrow,
// and so has the split view in a window with too little room for two lists beside it.
const smallWindow = window.matchMedia("(max-width: 1100px)"), splitWindow = window.matchMedia("(max-width: 1500px)");
function sideDraw() {
  const narrow = state.sideNarrow === undefined ? smallWindow.matches || state.tab === "split" && splitWindow.matches : state.sideNarrow;
  document.body.classList.toggle("narrow", narrow);
  const b = $("side-rail");
  b.setAttribute("aria-pressed", narrow ? "true" : "false");
  b.setAttribute("aria-label", narrow ? "Make this column wide" : "Make this column narrow");
  for (const sec of document.querySelectorAll("#tabs .sec")) {
    const folded = (state.sideFolded || new Set()).has(sec.dataset.sec);
    sec.classList.toggle("folded", folded);
    sec.querySelector(".cap").setAttribute("aria-expanded", folded ? "false" : "true");
  }
}
function sideSet(side) {
  side = side && typeof side === "object" ? side : {};
  state.sideNarrow = typeof side.narrow === "boolean" ? side.narrow : undefined;
  state.sideFolded = new Set((Array.isArray(side.folded) ? side.folded : []).filter((x) => typeof x === "string"));
  sideDraw();
}
$("side-rail").addEventListener("click", () => { state.sideNarrow = !document.body.classList.contains("narrow"); sideDraw(); saveUi(); });
for (const w of [smallWindow, splitWindow]) w.addEventListener("change", sideDraw);
for (const cap of document.querySelectorAll("#tabs .cap")) cap.addEventListener("click", () => {
  const folded = state.sideFolded = state.sideFolded || new Set(), sec = cap.dataset.fold;
  if (folded.has(sec)) folded.delete(sec); else folded.add(sec);
  sideDraw(); saveUi();
});
sideDraw();

// The box that opens another modlist hangs from the modlist's own button.
function listBox(open) {
  $("drop").classList.toggle("open", open);
  $("list-btn").setAttribute("aria-expanded", open ? "true" : "false");
  if (open) { $("folder").focus(); $("folder").select(); }
}
$("list-btn").addEventListener("click", () => listBox(!$("drop").classList.contains("open")));
document.addEventListener("click", (ev) => { if ($("drop").classList.contains("open") && !ev.target.closest("#drop, #list-btn, #picker")) listBox(false); });
$("drop").addEventListener("keydown", (ev) => { if (ev.key === "Escape" && $("drop").classList.contains("compact")) { ev.stopPropagation(); listBox(false); $("list-btn").focus(); } });
$("open-form").addEventListener("submit", () => { if ($("folder").value.trim()) listBox(false); });

// Home. What it tells beside the round's own answer (the crash logs, the newer versions, the last change) is asked for
// when it is shown and when a round brings something new, never by a clock of its own (MT101).
const home = { d: null, of: "", busy: false, at: 0 };
async function homeTick(shown) {
  if (state.tab !== "home" || state.status !== "ready") return;
  const of = state.brief ? state.brief.folder + "\n" + state.brief.profile : "";
  if (home.of !== of) { home.d = null; home.of = of; }          // another modlist: nothing of the one before is told of it
  renderHome();
  if (home.busy || !shown && performance.now() - home.at < 3000) return;
  home.busy = true;
  try { const d = await api("/api/home"); if (home.of === of) home.d = d; } catch (e) { /* the next round asks again */ }
  home.busy = false; home.at = performance.now();
  if (state.tab === "home" && state.status === "ready") renderHome();
}
function dayOf(seconds, on) {
  const t = new Date(seconds * 1000), day = (d) => d.toDateString(), was = new Date();
  was.setDate(was.getDate() - 1);
  return day(t) === day(new Date()) ? "today" : day(t) === day(was) ? "yesterday" : (on || "") + t.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: t.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
}
const dayAndTime = (seconds) => dayOf(seconds) + ", " + new Date(seconds * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const HOME_ORDER = ["bad", "yours", "going", "warn", "info", "good"];
const HOME_TAG = { bad: "needs you", yours: "waits for you", going: "going on now", warn: "worth a look", info: "to know", good: "in order" };
function homeCards() {
  const s = state.brief || {}, d = home.d || {}, out = [];
  const go = (tab, label) => ({ label: label, tab: tab });
  const card = (level, title, text, ...acts) => out.push({ level, title, text: [].concat(text).filter(Boolean), acts });
  const capital = (t) => t.charAt(0).toUpperCase() + t.slice(1);

  // The modlist itself: its masters, what MO2's files say, and the scan.
  if (s.issue_count) card("bad", plural(s.issue_count, "master problem"), ["A plugin whose master is missing or inactive can keep the game from starting.",
    (s.issues || []).slice(0, 2).map((i) => i.plugin + " needs " + i.master + " (" + i.what + ")").join("; ") + (s.issue_count > 2 ? "; and " + (s.issue_count - 2).toLocaleString("en-GB") + " more" : "") + "."], go("health", "Open Health"));
  else card("good", "No missing or inactive masters", "Every active plugin finds what it needs in the load order.", go("health", "Open Health"));
  const notes = s.notes || [];
  notes.forEach((n, i) => {
    const cut = /^(.{12,100}?): (.+)$/.exec(n);
    card(i >= notes.length - (s.over_limit || 0) ? "bad" : "warn", cut ? cut[1] : "About this modlist", cut ? capital(cut[2]) : n, go("plugins", "Open Plugins"));
  });
  const sc = s.scan || {}, scan = { label: "Health scan", run: () => $("scan-list").click() };
  if (sc.going) card("going", "Scanning the modlist", "The same mod twice, mods that do nothing where they stand, files this game does not load.", go("health", "Watch it"));
  else if (sc.found) card(sc.bad ? "bad" : "warn", plural(sc.found, "finding") + " of the Health scan", sc.deep ? "" : "These came with the reading of the modlist. The Health scan itself looks further.", go("health", "See them"), ...(sc.deep ? [] : [scan]));
  else if (sc.deep) card("good", "The Health scan found nothing", "", go("health", "Open Health"));
  else card("info", "No Health scan yet", "It looks for the same mod twice, mods that do nothing where they stand, and files this game does not load. It only reads.", scan);

  // What is going on, and what waits for the owner.
  const stages = (state.process || []).slice(), after = afterStage();
  if (after) stages.push(after);
  const at = (what) => stages.find((x) => x.state === what);
  if (at("going")) card("going", "Demaster: " + at("going").title, "", go("process", "Watch it"));
  else if (at("failed")) card("bad", "The demaster stopped at: " + at("failed").title, "", go("process", "See why"));
  else if (at("yours")) card("yours", "Demaster: " + at("yours").title, at("yours").tasks.filter((t) => t.state === "yours").slice(0, 3).map((t) => t.text).join("; "), go("process", "Go on"));
  else if (libWaiting().length) card("yours", plural(libWaiting().length, "mod") + " ticked to be demastered", libWaiting().slice(0, 4).join(", ") + (libWaiting().length > 4 ? " and " + (libWaiting().length - 4) + " more" : ""), go("selection", "See what depends on " + (libWaiting().length === 1 ? "it" : "them")));
  const jobs = ((state.demaster || {}).jobs || []).filter((j) => j.state === "installed"), anew = jobs.flatMap((j) => (j.remade || []).filter((x) => x.ok)), held = jobs.flatMap((j) => (j.remade || []).filter((x) => !x.ok));
  if (anew.length) card("yours", plural(anew.length, "plugin") + " made anew by a tool " + (anew.length === 1 ? "is" : "are") + " hidden", anew.slice(0, 3).map((x) => x.plugin).join(", ") + ". ModTrap's older copy from the demaster still wins, and is no longer needed.", go("selection", "Retire the copy"));
  if (held.length) card("warn", plural(held.length, "plugin") + " changed since the demaster", held.slice(0, 3).map((x) => x.plugin).join(", ") + ". ModTrap's copy has to stay for now, so the change is not in the game.", go("selection", "See why"));
  const adding = (state.adding || []).length + (state.staged || []).length + (state.uploads || []).length;
  if (adding) card("yours", plural(adding, "mod") + " on the Installer tool", "Not in the modlist yet, or not taken off the page.", go("add", "Open it"));
  const many = bulk().items.filter((x) => x.state !== "installed").length;
  if (bulk().run) card("going", "A bulk install is going on", "", go("bulk", "Watch it"));
  else if (many) card("yours", plural(many, "mod") + " on Bulk install", "Taken in, and not installed yet.", go("bulk", "Open it"));
  const runs = ((state.updater || {}).runs || []).filter((r) => !r.ended);
  const upYours = runs.filter((r) => r.state === "yours" && !r.handed), upGoing = runs.filter((r) => r.state === "going");
  if (upYours.length) card("yours", plural(upYours.length, "update") + (upYours.length === 1 ? " waits" : " wait") + " for you", upYours.slice(0, 3).map((r) => r.mod).join(", "), go("updater", "Open the Updater tool"));
  else if (upGoing.length) card("going", plural(upGoing.length, "update") + " going on", upGoing.slice(0, 3).map((r) => r.mod).join(", "), go("updater", "Watch it"));
  const mi = s.mission || {};
  if (mi.state === "working") card("going", mi.speaker + " is at work: " + mi.title, mi.stage, go("mission", "Watch it"));
  else if (mi.state === "yours") card("yours", mi.speaker + " waits for you: " + mi.title, mi.press ? plural(mi.press, "download") + " for you to press." : "A question, or its plan.", go("mission", "Answer it"));
  else if (mi.state === "paused") card("yours", "The job stands still: " + mi.title, mi.stage, go("mission", "Go on with it"));
  if ((s.chat || {}).waiting) card("yours", s.chat.speaker + " asks for your Allow", "Nothing is done before you answer.", go("chat", "See what it asks"));

  // Crashes, updates, the last change.
  const c = d.crashes;
  if (c && c.logs) card(Date.now() / 1000 - c.when < 7 * 86400 ? "warn" : "info", "The last crash was " + dayAndTime(c.when), [c.at ? "At " + c.at + "." : "Its log names no place.", plural(c.logs, "crash log") + " in all."], go("crashes", "Open Crashes"),
    { label: "Ask why it crashed", run: () => chatAsk("Why did my game crash the last time?") });
  else if (c) card("info", "No crash log is there", "Either the game has not crashed, or no crash logger is installed: without one, a crash leaves no trace.");
  const u = d.updates;
  if (u && (u.wrong || []).length) card("bad", plural(u.wrong.length, "mod") + (u.wrong.length === 1 ? " was" : " were") + " made from the wrong file", [u.wrong.slice(0, 3).join(", ") + (u.wrong.length > 3 ? " and " + (u.wrong.length - 3) + " more" : "") + ".",
    "An earlier ModTrap took another file of the same size for the update. Uninstall it on Installed mods, which brings the older version back, and update again."], go("installed", "Open Installed mods"), go("updates", "See why"));
  if (u) {
    // Counted by the Updater list itself once it has been read: what was pressed there since is in it.
    const newer = state.updates && state.updatesFor === state.loaded ? state.updates.counts.update || 0 : u.newer, asked = u.asked ? "Last asked " + dayAndTime(u.asked) + "." : "";
    const ask = { label: "Scan for updates", run: () => { showTab("updates"); scanUpdates(); } };
    if (u.going) card("going", "Asking Nexus and GitHub for newer versions", "", go("updates", "Watch it"));
    else if (newer) card("warn", plural(newer, "mod") + (newer === 1 ? " has" : " have") + " a newer version", asked, go("updates", "See them"));
    else if (u.asked) card("good", "No newer versions known", asked, go("updates", "Open the list"), ask);
    else card("info", "Not asked for newer versions yet", "ModTrap asks Nexus and GitHub, and changes nothing.", ask);
  }
  if (d.last) card("info", "Last change: " + (HISTORY_WORDS[d.last.kind] || d.last.kind), [historyLine(d.last), String(d.last.when || "").replace("T", " ")], go("history", "Open History"));
  const m = state.mo2;
  if (m && m.other) card("warn", "Another modlist's MO2 is open", "ModTrap starts nothing through MO2 until that one is closed.");
  else if (m && m.state === "open") card("info", "MO2 is open", "ModTrap reads, and changes nothing in MO2's lists until MO2 is closed.", { label: "Close MO2…", run: toggleMo2 });
  return out.sort((a, b) => HOME_ORDER.indexOf(a.level) - HOME_ORDER.indexOf(b.level));
}
const HOME_BEGIN = [["guide", "Read the User guide", "Every function in pictures and steps"], ["pick", "Take a mod out", "Its dependants are demastered"], ["add", "Install a mod", "Or drop its archive on this page"], ["updates", "Update mods", "What Nexus and GitHub have newer"], ["mission", "Make it a modlist for AI gameplay", "An agent plans it with you, in a copy"], ["chat", "Ask an agent", "About a crash, a mod, or ModTrap"]];
function renderHome() {
  const s = state.brief;
  if (!s || s.mods === undefined) return;
  const cards = homeCards(), count = (...levels) => cards.filter((c) => levels.includes(c.level)).length;
  const need = count("bad", "yours"), look = count("warn"), num = (n) => (n || 0).toLocaleString("en-GB"), read = (home.d || {}).read;
  const tiles = [[need, need === 1 ? "thing needs you" : "things need you", need ? "The first cards below" : "Nothing waits for you", count("bad") ? "bad" : need ? "warn" : "good"],
    [look, look === 1 ? "is worth a look" : "are worth a look", look ? "When you have the time" : "Nothing stands out", look ? "warn" : "good"],
    [num(s.mods_enabled), "of " + num(s.mods) + " mods enabled", read ? "Read " + dayAndTime(read) : "", ""],
    [num(s.plugins_active), "of " + num(s.plugins) + " plugins active", s.unreadable ? s.unreadable + " could not be read" : "All of them could be read", ""]];
  const box = $("home");
  if (!fresh(box, JSON.stringify([tiles, cards]))) return;                    // nothing new: nothing on the page is touched
  box.replaceChildren(
    el("div", { class: "tiles" }, ...tiles.map(([n, what, more, level]) => el("div", { class: "tile" + (level ? " l-" + level : "") }, el("b", { text: n }), el("span", { text: what }), el("span", { class: "dim", text: more })))),
    el("h2", { text: "How it stands" }),
    el("div", { class: "glance" }, ...cards.map((c) => el("article", { class: "gcard l-" + c.level }, el("span", { class: "gtag", text: HOME_TAG[c.level] }), el("h3", { text: c.title }), ...c.text.map((t) => el("p", { text: t })),
      c.acts.length ? el("div", { class: "acts" }, ...c.acts.map((a) => { const b = el("button", { type: "button", text: a.label }); b.addEventListener("click", a.run || (() => showTab(a.tab))); return b; })) : null))),
    el("h2", { text: "What would you like to do?" }),
    el("div", { class: "begin" }, ...HOME_BEGIN.map(([tab, words, more]) => { const b = el("button", { type: "button" }, tabButton(tab).querySelector(".ic").cloneNode(true), el("b", { text: words }), el("span", { text: more })); b.addEventListener("click", () => showTab(tab)); return b; })));
}
