// --- the Crashes page (MT122, DESIGN§70) -----------------------------------------------------------------------------------
// This modlist's crash logs told apart: which crash came how often, whether it came again after it was called fixed, and
// what is known of it. Asked for when the page is shown and when a round says that something is new, by no clock (MT101).

const crash = { d: null, of: "", busy: false, again: false, sel: "", known: "", filter: "", list: false, opened: new Set(), trouble: "" };
const CRASH_STATE = {
  back: ["came back", "bad", "It was called fixed, and it happened again."],
  again: ["keeps coming", "warn", "It happened more than once."],
  found: ["a fix is known", "yours", "What it was and what fixes it is on your list of known crashes."],
  once: ["once", "", "It happened once."],
  quiet: ["not lately", "", "It happened more than once, but not in the last 30 days."],
  fixed: ["fixed", "good", "It has not come again since it was called fixed."],
};
// What the exception says, in plain words. It says how the program fell, not why.
const CRASH_WORDS = {
  EXCEPTION_ACCESS_VIOLATION: "The program reached for memory that was not there. Most crashes are of this kind.", "0xC0000005": "The program reached for memory that was not there. Most crashes are of this kind.",
  EXCEPTION_STACK_OVERFLOW: "Something called itself over and over until there was no room left.", "0xC00000FD": "Something called itself over and over until there was no room left.",
  EXCEPTION_ILLEGAL_INSTRUCTION: "The processor was given something that is no instruction: a wrong or damaged file, or one made for another processor.",
  EXCEPTION_PRIV_INSTRUCTION: "The program ran on in a place that is no code.", EXCEPTION_INT_DIVIDE_BY_ZERO: "Something was divided by nought.",
  EXCEPTION_BREAKPOINT: "The game or a plugin stopped on purpose, as programs do when they find something wrong.",
};
async function crashTick(shown) {
  if (state.tab !== "crashes" || state.status !== "ready") return;
  const of = state.brief ? state.brief.folder + "\n" + state.brief.profile : "";
  if (crash.of !== of) { Object.assign(crash, { d: null, of, sel: "", known: "", filter: "" }); $("crash-search").value = ""; $("crash-search").dispatchEvent(new Event("input")); }
  if (shown) renderCrashes();
  if (crash.busy) { crash.again = true; return; }
  crash.busy = true;
  try {
    const d = await api("/api/crashes?have=" + encodeURIComponent(crash.d ? crash.d.mark : ""));
    crash.trouble = "";
    if (!d.same && crash.of === of) crash.d = d;
    if (d.more) crash.again = true;                        // many logs are read in steps, the newest first
  } catch (e) { crash.trouble = e.message; }
  crash.busy = false;
  if (state.tab === "crashes" && state.status === "ready") renderCrashes();
  if (crash.again) { crash.again = false; crashTick(false); }
}
// Which mod's file it is, as a press that opens the mod's web.
function crashMod(name) {
  const b = el("button", { type: "button", class: "linkish modtitle", text: name, title: "Show what this mod has to do with" });
  b.addEventListener("click", () => webOpen(name));
  return b;
}
const crashKnown = (id) => crash.d.known.find((e) => e.id === id);
function crashTitle(c) {
  const k = c.known.find((x) => x.level === "the same crash" && x.logs === c.times);      // every one of its logs, or it goes by its place
  if (k) return crashKnown(k.id).title;
  if (c.where === "file") return "Inside " + c.file + (c.mod ? ", of “" + c.mod + "”" : "");
  return c.where === "game" ? "Inside the game itself" : c.where === "windows" ? "Inside Windows or the graphics driver" : "At no place its log names";
}
const crashTag = (s) => el("span", { class: "gtag l-" + (CRASH_STATE[s][1] || "none"), text: CRASH_STATE[s][0], title: CRASH_STATE[s][2] });
const crashWhen = (c) => plural(c.times, "time") + (c.times > 1 ? ", the last " : ", ") + dayAndTime(c.last) + (c.week && c.times > 1 ? " · " + c.week + " in the last 7 days" : "");
// What is in a box, drawn anew only where it says something else: a day later "today" is another word. The place in it stays,
// and so does the keyboard, as long as it is about the same thing.
function crashDraw(box, about, key, kids) {
  if (!fresh(box, JSON.stringify([new Date().toDateString(), about, key]))) return;
  const top = box.shownFor === about ? box.scrollTop : 0, on = box.contains(document.activeElement) ? document.activeElement.dataset.id : "";
  box.shownFor = about;
  box.replaceChildren(...kids().filter(Boolean));
  box.scrollTop = top;
  const again = on && box.querySelector('[data-id="' + on + '"]');
  if (again) again.focus({ preventScroll: true });
}
function crashFits(c, text) {
  return !text || [crashTitle(c), c.crash, c.at, c.fault, c.exception, c.mod, c.note, ...c.way.flatMap((w) => [w.file, w.mod]), ...c.plugins.flatMap((p) => [p.plugin, p.mod]), ...c.logs.map((l) => l.id)].some((x) => (x || "").toLowerCase().includes(text));
}
function crashChip(on, label, count, title, run) {
  const b = el("button", { type: "button", class: "chip link" + (on ? " on" : ""), "aria-pressed": on ? "true" : "false", text: label + " " + count, title });
  b.addEventListener("click", run);
  return b;
}
function renderCrashes() {
  const d = crash.d, list = $("crash-list"), side = $("crash-detail"), chips = $("crash-chips");
  if (!d) {
    crashDraw(list, "", crash.trouble, () => [el("p", { class: "empty", text: crash.trouble || "Reading your crash logs. The first time takes longest." })]);
    if (fresh(chips, "")) chips.replaceChildren();
    side.hidden = true;
    return;
  }
  const text = $("crash-search").value.trim().toLowerCase(), by = {};
  for (const c of d.crashes) by[c.state] = (by[c.state] || 0) + 1;
  const chosen = d.crashes.find((c) => c.crash === crash.sel);
  if (crash.filter && (!by[crash.filter] || (chosen && chosen.state !== crash.filter))) crash.filter = "";      // the crash that is looked at stays in view when it is marked
  if (fresh(chips, JSON.stringify([by, crash.filter, crash.list, d.known.length]))) chips.replaceChildren(
    crashChip(!crash.list && !crash.filter, "All", d.crashes.length, "Every different crash in this modlist's logs, the latest first", () => { crash.list = false; crash.filter = ""; renderCrashes(); }),
    ...Object.keys(CRASH_STATE).filter((k) => by[k]).map((k) => crashChip(!crash.list && crash.filter === k, CRASH_STATE[k][0][0].toUpperCase() + CRASH_STATE[k][0].slice(1), by[k], CRASH_STATE[k][2], () => { crash.list = false; crash.filter = k; crash.sel = ""; renderCrashes(); })),
    el("span", { class: "crash-bar", "aria-hidden": "true" }),
    crashChip(crash.list, "Known crashes", d.known.length, "What crashes were and what fixed them, as you and an agent found out: one list for every modlist on this PC", () => { crash.list = true; renderCrashes(); }));
  if (crash.list) crashKnownList(d, text, list, side); else crashHere(d, text, list, side);
}
function crashRow(id, on, tag, title, more, pick) {
  const b = el("button", { type: "button", class: "crash-row" + (on ? " on" : ""), "aria-current": on ? "true" : null, "data-id": id }, el("span", { class: "crash-line" }, el("b", { text: title }), tag), ...more.filter(Boolean).map((t) => el("span", { class: "dim", text: t })));
  b.addEventListener("click", () => { pick(id); renderCrashes(); const again = $("crash-list").querySelector('[data-id="' + id + '"]'); if (again) again.focus(); });
  return b;
}
function crashHere(d, text, list, side) {
  const rows = d.crashes.filter((c) => (!crash.filter || c.state === crash.filter) && crashFits(c, text));
  const c = rows.find((x) => x.crash === crash.sel) || rows[0] || null;
  crash.sel = c ? c.crash : crash.sel;
  put($("crash-shown"), d.more ? "Reading the logs, the newest first: " + d.read + " of " + (d.read + d.more) : !d.crashes.length ? "" : plural(d.crashes.length, "different crash", "different crashes") + " in " + (d.read < d.logs ? "the newest " + d.read + " of " + d.logs + " logs" : plural(d.logs, "log")));
  crashDraw(list, "crashes " + crash.filter + "\n" + text, [rows, d.unread, d.logs, d.known, crash.sel, crash.trouble], () => [
    crash.trouble ? el("p", { class: "would-needs pad", text: crash.trouble }) : "",
    ...(!d.logs ? crashNone(d) : rows.length ? rows.map((x) => crashRow(x.crash, x === c, crashTag(x.state), crashTitle(x), [crashWhen(x), x.at + (x.causes.length > 1 ? " · perhaps more than one crash" : "")], (id) => { crash.sel = id; }))
      : d.crashes.length ? [el("p", { class: "empty", text: "No crash fits the search." })] : []),
    d.unread.length ? el("div", { class: "pad" }, el("p", { class: "dim", text: "ModTrap finds no fault in " + (d.unread.length === 1 ? "this log" : "these logs") + ": a kind it does not know, or one that was cut short." }), crashLogs(d.unread.map((id) => ({ id })), "unread")) : ""]);
  if (c) crashDraw(side, c.crash, [c, d.known, d.seen, d.trouble], () => crashDetail(d, c));
  side.hidden = !c;
}
function crashNone(d) {
  return [el("div", { class: "pad crash-none" }, el("h2", { text: "No crash log is there" }),
    el("p", { text: "Skyrim writes none by itself: a crash logger does, a plugin of the script extender." }),
    el("p", { text: d.logger ? "“" + d.logger + "” is one and is enabled, so it seems that the game has not crashed since its logs were last cleared." : "ModTrap finds none that it knows by its name in the enabled mods. Without one a crash leaves no trace, and nothing can be said about it." }),
    d.looked.length ? el("p", { class: "dim small" }, "Looked in: ", el("span", { class: "mono", text: d.looked.join(", ") })) : el("p", { class: "dim small", text: "ModTrap does not find the folder where the script extender keeps its logs. It is made when the game is first started with it." }))];
}
// Logs by their names, each to be read as it stands.
function crashLogs(logs, key) {
  return moreList(logs.map((l) => {
    const b = el("button", { type: "button", class: "linkish mono", text: l.id.replace(/^crash\//, ""), title: "Read this log" });
    b.addEventListener("click", () => crashRead(l.id));
    return el("li", {}, b, l.when ? el("span", { class: "dim", text: "  " + dayAndTime(l.when) }) : null);
  }), 6, 0, "crash" + key);
}
async function crashRead(id) {
  let d;
  try { d = await api("/api/crashes/log?log=" + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  const pre = el("pre", { class: "terminal crash-log", tabIndex: 0, text: d.text });
  if (!await modalBox(d.name + ", written " + dayAndTime(d.when) + (d.cut ? ". Its first part: it is a very long one" : ""), { wide: true, nodes: [pre], yes: "Copy it, cleaned", no: "Close" })) return;
  try {
    await navigator.clipboard.writeText((await api("/api/crashes/log?clean=1&log=" + encodeURIComponent(id))).text);
    toast("Copied to be shown to others: your folders, your Windows name, addresses, keys and the description of your PC are left out. Rules do this, so look it over before you send it.");
  } catch (e) { toast(e.message); }
}
async function crashFixed(c, fixed, note) {
  try { crash.d = await api("/api/crashes/fixed", { crash: c.crash, fixed, note: note || "" }); } catch (e) { toast(e.message); }
  renderCrashes();
  const on = $("crash-list").querySelector(".crash-row.on");
  if (on) on.scrollIntoView({ block: "nearest" });
}
function crashStands(c) {
  const e = crashKnown(c.by), who = (e ? "You confirmed " + (e.title === crashTitle(c) ? "its fix " : "the fix of “" + e.title + "” ") : "It was marked as fixed ") + (c.fixed ? dayOf(c.fixed, "on ") : "");
  if (c.state === "back") return who + ", and it came again " + plural(c.since, "time") + " since. So that was not all of it.";
  if (c.state === "fixed") return who + ", and it has not come again since.";
  if (c.state === "found") return "What it was is on your list, below. Whether its fix holds here is yours to say.";
  return "";
}
function crashDetail(d, c) {
  const ask = el("button", { type: "button", class: "primary", text: "Ask the agent about it", title: "Writes the question on the Chat page. It is sent when you press Send" });
  ask.addEventListener("click", () => chatAsk("Look at the crash " + c.crash + (c.at ? " (" + c.at + ")" : "") + ": what is behind it, and what can I do about it?"));
  const word = el("button", { type: "button", text: c.marked ? "Take “fixed” back" : "Mark as fixed…", title: c.marked ? "Calls this crash open again" : "ModTrap then tells you if it comes again" });
  word.addEventListener("click", async () => {
    if (c.marked) { crashFixed(c, false); return; }
    const note = await modalBox("Mark this crash as fixed?\n\nModTrap tells you if it comes again. What fixed it? You can leave this empty.", { input: "", yes: "It is fixed", no: "Not now" });
    if (note !== null) crashFixed(c, true, note);
  });
  const read = el("button", { type: "button", text: "Read its last log" });
  read.addEventListener("click", () => crashRead(c.logs[0].id));
  const stands = crashStands(c), part = (title, ...kids) => el("section", { class: "crash-part" }, el("h3", { text: title }), ...kids);
  const place = [el("p", { text: CRASH_WORDS[c.exception] || (c.exception ? "The game stopped with " + c.exception + "." : "Its log names no kind of fault.") })];
  if (c.where === "file") place.push(el("p", {}, "It fell inside ", el("span", { class: "mono", text: c.at }), c.mod ? ", of " : "", c.mod ? crashMod(c.mod) : ", which is in no enabled mod", ". That is the first to look at, though what it was handed may have come from elsewhere."));
  else if (c.where === "game") place.push(el("p", {}, "It fell inside the game's own program, at ", el("span", { class: "mono", text: c.at }), c.function ? ", in its function " + c.function.split("+")[0] : "", ". Many different faults end there, so the place alone tells little."));
  else if (c.where === "windows") place.push(el("p", {}, "It fell inside Windows or the graphics driver, at ", el("span", { class: "mono", text: c.at }), ", and its log names nothing of the game or of a mod before it."));
  else place.push(el("p", { text: "Its log names no place where it fell." }));
  if (c.fault) place.push(el("p", { class: "dim" }, "The fault itself was in ", el("span", { class: "mono", text: c.fault }), ", which is Windows' own; the place above is the first before it that is not."));
  const more = (key, title, ...kids) => {
    const box = el("details", { class: "chat-more" }, el("summary", { text: title }), ...kids);
    box.open = crash.opened.has(key);
    box.addEventListener("toggle", () => { if (box.open) crash.opened.add(key); else crash.opened.delete(key); });
    return box;
  };
  const known = (title, which) => {
    const cards = c.known.filter(which).map((k) => {
      const e = crashKnown(k.id), some = k.level === "the same crash" && k.logs < c.times ? " That holds for " + k.logs + " of its " + c.times + " logs." : "";
      return el("div", { class: "card" }, e.title === crashTitle(c) ? null : el("h4", { text: e.title }), el("p", { class: "dim", text: k.words[0].toUpperCase() + k.words.slice(1) + "." + some }), ...knownBody(e, d, () => crashTick(false), e.id === c.by));
    });
    return cards.length ? part(title, ...cards) : null;
  };
  const facts = [c.game ? "Game " + c.game : "", c.logger, "ModTrap's mark for it: " + c.crash].filter(Boolean).join(" · ");
  return [
    el("div", { class: "crash-head" }, crashTag(c.state), el("h2", { text: crashTitle(c) }), el("p", { class: "dim", text: crashWhen(c) + (c.times > 1 ? " · first " + dayAndTime(c.first) : "") }),
      stands ? el("p", { class: c.state === "back" ? "would-needs" : c.state === "fixed" ? "good" : "", text: stands }) : null, c.note ? el("p", {}, el("span", { class: "dim", text: "What fixed it: " }), c.note) : null),
    el("div", { class: "actions chat-wrap" }, ask, word, read),
    ...(d.trouble ? [el("p", { class: "would-needs", text: d.trouble + "." })] : []),
    c.causes.length > 1 ? part("Perhaps more than one crash", el("p", { text: "What ends at this place did not come there in one way only, so these need not be the same crash. ModTrap tells them apart by the steps before it." }),
      el("ul", {}, ...c.causes.map((x) => { const e = crashKnown(x.id); return el("li", {}, crashTag(x.state), " " + (e ? "“" + e.title + "”" : "Like no known crash") + ": " + plural(x.times, "time") + ", the last " + dayAndTime(x.last)); }))) : null,
    known("What is known of it", (k) => k.level !== "perhaps"), known("Perhaps the same", (k) => k.level === "perhaps"),
    part("Where it fell", ...place),
    part("SKSE plugins on the way there", c.way.length ? el("ul", {}, ...c.way.map((w) => el("li", {}, el("span", { class: "mono", text: w.file }), w.mod ? " of " : "", w.mod ? crashMod(w.mod) : el("span", { class: "dim", text: " in no enabled mod" }))))
      : el("p", { class: "dim", text: "None: its call stack names only the game and Windows." }), c.way.length ? el("p", { class: "dim", text: "The nearest to the fault first. They were in use at that moment, which does not make them the cause." }) : null),
    ...(c.plugins.length ? [part("Plugins its last log names", moreList(c.plugins.map((p) => el("li", {}, el("span", { class: "mono", text: p.plugin }), p.mod ? " of " : "", p.mod ? crashMod(p.mod) : "", p.active ? null : el("span", { class: "dim", text: " not active now" }))), 8, 0, "crashplugs" + c.crash),
      el("p", { class: "dim", text: "The most often named first. What the game was busy with came from them; look here when no SKSE plugin stands out." }))] : []),
    more("logs", plural(c.logs.length, "log") + " of this crash", crashLogs(c.logs, c.crash)),
    ...(c.calls.length ? [more("calls", "The call stack", el("ol", { class: "crash-calls mono" }, ...c.calls.map(([at, f]) => el("li", { text: at + (f ? "  (" + f + ")" : "") }))))] : []),
    el("p", { class: "dim small", text: facts }),
  ].filter(Boolean);
}
// The known crashes, for every modlist on this PC (MT119): the same list as beside the chat.
function crashKnownList(d, text, list, side) {
  const rows = d.known.filter((e) => !text || [e.title, e.cause, e.fix, ...e.mods, ...e.places].some((x) => x.toLowerCase().includes(text)));
  const e = rows.find((x) => x.id === crash.known) || rows[0] || null;
  crash.known = e ? e.id : crash.known;
  put($("crash-shown"), "For every modlist on this PC");
  crashDraw(list, "known", [rows, d.seen, d.trouble, crash.known], () => [d.trouble ? el("p", { class: "would-needs pad", text: d.trouble + "." }) : "",
    ...(rows.length ? rows.map((x) => {
      const s = d.seen[x.id], back = x.confirmed && s && s.since;
      return crashRow(x.id, x === e, el("span", { class: "gtag l-" + (back ? "bad" : x.confirmed ? "good" : "yours"), text: back ? "came back" : x.confirmed ? "you confirmed it" : "not confirmed yet" }), x.title, [s && s.times ? "In this modlist " + plural(s.times, "time") + ", the last " + dayAndTime(s.last) : "Not in this modlist's crash logs"], (id) => { crash.known = id; });
    }) : d.trouble ? [] : [el("p", { class: "empty", text: d.known.length ? "No known crash fits the search." : KNOWN_NONE })])]);
  if (e) crashDraw(side, e.id, ["known", e, d.seen[e.id]], () => [el("div", { class: "crash-head" }, el("h2", { text: e.title })), ...knownBody(e, d, () => crashTick(false))]);
  side.hidden = !e;
}
$("crash-search").addEventListener("input", () => { if (state.tab === "crashes" && crash.d) renderCrashes(); });
clearable($("crash-search"));
$("crash-list").addEventListener("keydown", (ev) => {      // up and down from the crash that is chosen
  const on = ev.target.closest(".crash-row"), to = on && (ev.key === "ArrowDown" ? on.nextElementSibling : ev.key === "ArrowUp" ? on.previousElementSibling : null);
  if (to && to.classList.contains("crash-row")) { ev.preventDefault(); to.click(); }
});
