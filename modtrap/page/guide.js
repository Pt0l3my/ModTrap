// --- the User guide (MT123, DESIGN§71) -------------------------------------------------------------------------------------
// Guides in pictures and steps: what to press, where it is, and what happens then. Every page and button a step names is a
// press that goes there and lights it up. The words of the guides are data, below; what draws them comes first. A step's
// mark is told from what the page knows anyway; no question is asked by a clock (MT101).

const guide = { on: "start", tops: {}, words: {}, d: null, setup: null, busy: false, alone: false, hit: 0 };

// Where the guides point: the page, the thing on it, and what is said where that thing is not there now.
// "" is no page: what is pressed on every page, at the top or in the column.
const GUIDE_PLACES = {
  open: ["", "#list-btn, #drop"], mo2: ["", "#s-mo2"], scan: ["", "#scan-list"], rescan: ["", "#rescan"], sessions: ["", "#session-btn"], version: ["", "#version"],
  chatOn: ["chat", "#chat-on, #chat-model-box"], chatOnAgy: ["chat", "#chat-on-agy, #chat-model-box"], chatPrivate: ["chat", "#chat-privacy"],
  chatAsk: ["chat", "#chat-first-list, #chat-input", "Switch an agent on first: step 5."],
  chatAdd: ["chat", "#chat-add, #chat-input", "Switch an agent on first: step 5."],
  chatAsks: ["chat", ".chat-ask", "Nothing waits for your answer now. What the agent asks for shows above the box you write in."], chatSide: ["chat", "#chat-side"],
  chatFiles: ["chat", ".chat-files, #chat-side details:has(.chat-file)", "No file was made for this modlist yet: ask for one."],
  chatPick: ["chat", "#chat-model-box", "Switch an agent on first: step 5."],
  jobs: ["mission", "#ai-start, #ai-now"], jobPlan: ["mission", "#ai-plan, #ai-start", "No plan is there yet: begin a job first."], jobStop: ["mission", "#ai-pause, #ai-on, #ai-new, #ai-start"], jobPick: ["mission", "#ai-agent"], withAgent: ["selection", "#demaster-ai"],
  mods: ["mods", "#mods-table"], modsSearch: ["mods", "#mods-search"], modsUndo: ["mods", "#list-undo", "There is nothing to undo now. The button comes with your first change."], modsOrder: ["mods", "#mods-order"],
  plugins: ["plugins", "#plugins-table"], split: ["split", "#split-bar"], healthPage: ["health", "#health"],
  crashes: ["crashes", "#crash-list"], crash: ["crashes", "#crash-detail .actions", "No crash is chosen: either none is there, or no crash logger is installed."],
  tools: ["tools", "#tools-list"], probe: ["tools", "#probe-box"], made: ["tools", "#tools-made"], files: ["tools", "#tools-scan"],
  pick: ["pick", "#mods-table"], tray: ["pick", "#tray", "Tick a mod first: the bar comes with the first tick."], library: ["selection", "#selection"], dry: ["selection", "#dry-run"], demaster: ["selection", "#demaster"],
  purge: ["selection", "#dm-purge"], result: ["job", "#job-result"], steps: ["steps", "#steps-list"], process: ["process", "#process-flow"],
  add: ["add", "#add-report"], bulk: ["bulk", "#bulk-drop"], bulkGo: ["bulk", "#bulk-go"], installed: ["installed", "#installed-list"],
  from: ["transfer", "#transfer-known"], transferLeft: ["transfer", "#transfer-left"],
  updates: ["updates", "#updates-list"], updatesScan: ["updates", "#updates-scan"], updatesKey: ["updates", "#updates-head"], updater: ["updater", "#updater-runs"], downloads: ["downloads", "#downloads-head"],
  history: ["history", "#history"], log: ["log", "#save-session"], settings: ["settings", "#settings-box"], setDrop: ["settings", "#set-install_on_drop"], setPlace: ["settings", "#set-manual_placement"],
  setGo: ["settings", "#set-auto_go"], setAgents: ["settings", "#set-agent_google"], setTools: ["settings", "#set-auto_tools"], setOld: ["settings", "#set-update_removes_old"],
};

// --- the words of a guide, made into elements -------------------------------------------------------------------------------
// In a guide's text: {Label} is a button by its own words, [words](place) goes there, (guide:x) opens another guide,
// `x` is something to type, **x** is bold. An address of the web stands nowhere in the page (its own rule): those the
// guides name come from ModTrap (/api/guide), by their names: [words](about).
function guideText(text) {
  const out = [], rx = /\{([^{}]+)\}|\[([^\]]+)\]\(([^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*/g;
  let at = 0;
  for (const m of text.matchAll(rx)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    if (m[1]) out.push(el("b", { class: "guide-key", text: m[1] }));
    else if (m[2]) out.push(guideLink(m[2], m[3]));
    else if (m[4]) out.push(el("code", { text: m[4] }));
    else out.push(el("strong", { text: m[5] }));
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}
const GUIDE_WEB = ["about", "agy_about", "agy_terms"];
function guideLink(words, to) {
  if (GUIDE_WEB.includes(to)) return el("a", { class: "guide-link", text: words + " ↗", href: guide.words[to] || "#", target: "_blank", rel: "noopener noreferrer" });
  const other = to.startsWith("guide:") ? to.slice(6) : "";
  const b = el("button", { type: "button", class: "linkish guide-link", text: words, title: other ? "Opens that guide" : "Goes there, and shows it" });
  b.addEventListener("click", () => { if (other) guideOpen(other); else guideGo(to); });
  return b;
}

// To the place a step names: its page is opened, and the thing itself is lit up for a moment.
function guideGo(key) {
  const [tab, at, none] = GUIDE_PLACES[key];
  if (state.status !== "ready" && (tab || key !== "open" && key !== "version")) {
    guideAlone(false);
    toast("Open your modlist first: that page comes with it.");
    guideHit("#drop", "");
    return;
  }
  if (!tab && key === "open" && guide.alone) guideAlone(false);
  if (tab) showTab(tab);
  guideHit(at, none || "");
}
function guideHit(at, none) {
  const until = performance.now() + 2500, mine = ++guide.hit;
  const look = () => {
    if (mine !== guide.hit) return;                              // another press came meanwhile
    const e = at.split(", ").flatMap((q) => [...document.querySelectorAll(q)]).find((x) => x.offsetParent !== null && x.getBoundingClientRect().height > 0);
    if (!e) {
      // A page that is still being read may draw it in a moment; what is not there for a reason is said at once.
      if (!none && performance.now() < until) requestAnimationFrame(look); else toast(none || "It is not on this page just now.");
      return;
    }
    // A long list is lit up as the pane it stands in, and stays where it was scrolled to.
    const tall = e.offsetHeight > window.innerHeight * .6, box = tall ? e.closest(".scroll") || e : e.closest(".setting") || e;
    if (!tall) box.scrollIntoView({ block: "center" });
    box.classList.toggle("guide-pane-hit", tall);
    box.classList.remove("guide-hit");
    void box.offsetWidth;                                         // so that a second press lights it again
    box.classList.add("guide-hit");
  };
  requestAnimationFrame(look);
}
// It goes out at its end, or when another page is opened before that: else it would light up anew with its page.
document.addEventListener("animationend", (ev) => { if (ev.animationName === "guidehit") ev.target.classList.remove("guide-hit"); });
document.addEventListener("animationcancel", (ev) => { if (ev.animationName === "guidehit" && ev.target.offsetParent === null) ev.target.classList.remove("guide-hit"); });

// --- the pictures -----------------------------------------------------------------------------------------------------------
const gpText = (cls, x, y, text, at) => { const t = svgEl("text", { class: cls, x, y, "text-anchor": at || "middle" }); t.textContent = text; return t; };
const gpNum = (x, y, n) => { const g = svgEl("g", {}); g.append(svgEl("circle", { class: "gp-dot", cx: x, cy: y, r: 9.5 }), gpText("gp-n", x, y + 4, n)); return g; };
function gpBox([x, y, w, h, kind, title, subs, n]) {
  const g = svgEl("g", {}), k = (subs || []).length, top = y + h / 2 - k * 7 + 4;
  g.append(svgEl("rect", { class: "gp-box " + kind, x, y, width: w, height: h, rx: 9 }), gpText("gp-t", x + w / 2, top, title), ...(subs || []).map((s, i) => gpText("gp-s", x + w / 2, top + 16 + i * 14, s)));
  (n || []).forEach((v, i) => g.append(gpNum(x + w - i * 23, y, v)));
  return g;
}
function gpLine([pts, kind, label]) {
  const g = svgEl("g", {}), a = pts[pts.length - 2], b = pts[pts.length - 1], dx = Math.sign(b[0] - a[0]), dy = Math.sign(b[1] - a[1]), s = 5.5;
  g.append(svgEl("polyline", { class: "gp-line " + kind, points: pts.map((p) => p.join(",")).join(" ") }),
    svgEl("polygon", { class: "gp-head " + kind, points: [b, [b[0] - dx * s * 1.6 - dy * s, b[1] - dy * s * 1.6 - dx * s], [b[0] - dx * s * 1.6 + dy * s, b[1] - dy * s * 1.6 + dx * s]].map((p) => p.join(",")).join(" ") }));
  if (label) g.append(gpText("gp-l", label[0], label[1], label[2], label[3]));
  return g;
}
// A guide's picture: the frames (this PC, the web), what is in them, and who calls whom. The numbers are the steps'.
function guidePicture(p) {
  const svg = svgEl("svg", { class: "guide-pic", viewBox: "0 " + (p.top || 0) + " 960 " + (p.high - (p.top || 0)), role: "img", "aria-label": p.says });
  for (const [x, y, w, h, title, sub, kind] of p.frames || []) {
    svg.append(svgEl("rect", { class: "gp-frame " + (kind || ""), x, y, width: w, height: h, rx: 14 }), gpText("gp-ft", x + 16, y + 24, title, "start"));
    if (sub) svg.append(gpText("gp-s", x + 16, y + 40, sub, "start"));
  }
  svg.append(...(p.lines || []).map(gpLine), ...p.boxes.map(gpBox));
  return el("div", { class: "guide-picbox" }, svg, el("p", { class: "guide-legend dim" }, ...(p.legend || []).map(([kind, words]) => {
    const s = svgEl("svg", { width: 32, height: 10, "aria-hidden": "true" });
    s.append(svgEl("line", { class: "gp-line " + kind, x1: 1, y1: 5, x2: 31, y2: 5 }));
    return el("span", {}, s, words);
  }), el("span", {}, (() => { const s = svgEl("svg", { width: 20, height: 20, "aria-hidden": "true" }); s.append(gpNum(10, 10, "1")); return s; })(), "the step below that acts there")));
}

// A step's own small picture: ModTrap's window, drawn, with the page in the column and the thing to press marked. It is
// drawn from the page's own column, so a page that moves there moves here too.
const GM = { w: 292, h: 158, left: 46 };
const gmWide = (text) => Math.round(text.length * 4.9 + 15);
function guideMini(tab, parts, n) {
  const svg = svgEl("svg", { class: "guide-mini", viewBox: "0 0 " + GM.w + " " + GM.h, "aria-hidden": "true" }), hot = [];
  const rect = (cls, x, y, w, h, r) => { const e = svgEl("rect", { class: cls, x, y, width: w, height: h, rx: r === undefined ? 3 : r }); svg.append(e); return e; };
  const text = (cls, x, y, t, at) => svg.append(gpText(cls, x, y, t, at || "start"));
  const fit = (t, w) => t.length * 4.6 > w ? t.slice(0, Math.max(1, Math.floor(w / 4.6) - 1)) + "…" : t;
  rect("gm-win", .75, .75, GM.w - 1.5, GM.h - 1.5, 8);
  if (tab === "terminal" || tab === "browser") {
    rect("gm-bar", 1.5, 1.5, GM.w - 3, 17, 7);
    text("gm-dim", 9, 13, tab === "terminal" ? "Windows PowerShell" : "Your browser");
    for (const x of [GM.w - 34, GM.w - 22, GM.w - 10]) svg.append(svgEl("circle", { class: "gm-light", cx: x, cy: 10, r: 2.6 }));
  } else {
    rect("gm-side", 1.5, 1.5, GM.left - 2, GM.h - 3, 7);
    rect("gm-logo", 6, 6, 8, 8, 2.4);
    const pages = [...document.querySelectorAll("#tabs button[data-tab]")], step = (GM.h - 26) / pages.length;
    pages.forEach((b, i) => { if (b.dataset.tab === tab) rect("gm-on", 4, 20 + i * step - 1.4, GM.left - 7, 6, 2.5); else rect("gm-page", 8, 20 + i * step, 14 + (b.textContent.length * 7) % 15, 3, 1.5); });
    svg.append(svgEl("line", { class: "gm-rule", x1: GM.left, y1: 21, x2: GM.w - 1.5, y2: 21 }));
    if (!parts.some((p) => p[0] === "top")) { rect("gm-chip", GM.left + 7, 6, 58, 10, 5); rect("gm-chip", GM.w - 62, 6, 25, 10, 5); rect("gm-chip", GM.w - 33, 6, 25, 10, 5); }
    const b = tab ? tabButton(tab) : null;
    if (b) text("gm-title", GM.left + 8, 35, b.querySelector(".t").textContent);
  }
  const mark = (on, x, y, w, h, r) => { if (on) hot.push([x, y, w, h, r === undefined ? 4 : r]); };
  for (const p of parts) {
    if (p[0] === "btn") { const [, x, y, t, on, main] = p, w = gmWide(t); rect(main ? "gm-main" : "gm-btn", x, y, w, 14, 5); text(main ? "gm-ink" : "gm-text", x + w / 2, y + 10, t, "middle"); mark(on, x, y, w, 14, 5); }
    else if (p[0] === "top") { const [, x, t, on] = p, w = gmWide(t); rect("gm-chip", x, 4.5, w, 13, 6.5); text("gm-text", x + w / 2, 14, t, "middle"); mark(on, x, 4.5, w, 13, 6.5); }
    else if (p[0] === "row") {
      const [, y, t, o] = p, k = o || {}, x = k.x || GM.left + 8, w = (k.to || GM.w - 9) - x;
      if (k.sel) rect("gm-sel", x, y, w, 13);
      if (k.tick !== undefined) { rect(k.tick ? "gm-main" : "gm-tick", x + 3, y + 3, 7, 7, 2); if (k.tick) svg.append(svgEl("polyline", { class: "gm-check", points: [[x + 4.7, y + 6.6], [x + 6.2, y + 8.2], [x + 8.6, y + 4.9]].map((q) => q.join(",")).join(" ") })); mark(k.on === "tick", x + 1, y + 1, 11, 11, 3); }
      text(k.sep ? "gm-sep" : k.dim ? "gm-dim" : "gm-text", x + (k.tick === undefined ? 4 : 15), y + 9.5, fit(t, w - (k.tag ? gmWide(k.tag) : 0) - (k.tick === undefined ? 8 : 19)));
      if (k.tag) { const g = gmWide(k.tag) - 5; rect("gm-tag " + (k.level || ""), x + w - g - 2, y + 1.5, g, 10, 5); text("gm-tagt " + (k.level || ""), x + w - g / 2 - 2, y + 9, k.tag, "middle"); mark(k.on === "tag", x + w - g - 2, y + 1.5, g, 10, 5); }
      mark(k.on === true, x, y, w, 13);
    } else if (p[0] === "card") {
      const [, x, y, w, h, t, lines, level, on] = p;
      rect("gm-card " + (level || ""), x, y, w, h, 5);
      if (t) text("gm-bold", x + 7, y + 12, fit(t, w - 10));
      (lines || []).forEach((l, i) => text("gm-dim", x + 7, y + 12 + (i + (t ? 1 : 0)) * 11, fit(l, w - 10)));
      mark(on, x, y, w, h, 5);
    } else if (p[0] === "box") { const [, x, y, w, t, on] = p; rect("gm-in", x, y, w, 14, 4); text("gm-dim", x + 6, y + 10, fit(t, w - 8)); mark(on, x, y, w, 14, 4); }
    else if (p[0] === "drop") { const [, x, y, w, h, t, on] = p; rect("gm-drop", x, y, w, h, 6); text("gm-bold", x + w / 2, y + h / 2 + 3, t, "middle"); mark(on, x, y, w, h, 6); }
    else if (p[0] === "say") text(p[4] || "gm-dim", p[1], p[2], p[3]);
    else if (p[0] === "type") { const t = guide.words[p[3]] || p[3]; text("gm-dim", p[1], p[2], p[5] || "PS C:\\>"); text("gm-mono", p[1] + 43, p[2], t); mark(p[4], p[1] + 38, p[2] - 10, t.length * 5.15 + 9, 14); }
    else if (p[0] === "drag") svg.append(gpLine([[[p[1], p[2]], [p[3], p[4]]], "gm-drag"]));
  }
  hot.forEach(([x, y, w, h, r], i) => {
    svg.append(svgEl("rect", { class: "gm-ring", x: x - 2, y: y - 2, width: w + 4, height: h + 4, rx: r + 2 }));
    if (!i) { const cx = w < 14 ? x - 3 : Math.min(GM.w - 8, x + w + 2), cy = Math.max(8, y - 1); svg.append(svgEl("circle", { class: "gp-dot", cx, cy, r: 6.5 }), gpText("gm-n", cx, cy + 3, n)); }
  });
  return svg;
}

// --- what is done already, for the guides whose steps can be told ----------------------------------------------------------
const GUIDE_DONE = {
  open: () => state.status === "ready",
  scan: () => !!((state.brief || {}).scan || {}).deep,
  probe: () => state.status === "ready" && !!state.changes && !!state.probe && state.probe.state !== "working" && !probeReason(),
  asked: () => !!((guide.d || {}).updates || {}).asked,
  found: () => guideThere("claude"), signed: () => guideSigned("claude"), on: () => guideOn("agent_claude"),
  agyFound: () => guideThere("antigravity"), agySigned: () => guideSigned("antigravity"), agyOn: () => guideOn("agent_google"),
  talked: () => !!(chat.d && chat.d.talking),
  agent: () => GUIDE_DONE.on() && GUIDE_DONE.found() || GUIDE_DONE.agyOn() && GUIDE_DONE.agyFound(),
};
const guideLooked = (id) => (guide.setup || {})[id] || null;                // what the check found, at a press
const guideThere = (id) => !!((guideLooked(id) || {}).found || ((chat.d || {}).agents || []).some((a) => a.id === id && a.ready));
const guideSigned = (id) => !!((guideLooked(id) || {}).signed || chat.d && chat.d.talking && chat.d.who === id);
const guideOn = (which) => !!((state.settings || {}).agent_on && state.settings[which]);

// --- the guides ---------------------------------------------------------------------------------------------------------------
const GUIDE_WHAT = [
  ["chat", "chat", "Chat with an agent", "Connect Claude Code, and ask"],
  ["agy", "chat", "Google Antigravity", "Connect it beside Claude Code, or in its place"],
  ["ai", "mission", "AI gameplay with an agent", "Make the modlist one for SkyrimNet, step by step"],
  ["demaster", "pick", "Take a mod out", "And have nothing miss it as a master"],
  ["install", "add", "Install mods", "One, many at once, or from another modlist"],
  ["update", "updates", "Update mods", "Find what is newer, and put it in place"],
  ["lists", "split", "Sort your lists", "Mods, plugins, separators and groups"],
  ["crash", "crashes", "Crashes and health", "What crashed, how often, and what is wrong"],
  ["tools", "tools", "Tools and the probe", "Start MO2's programs, prove ModTrap here"],
  ["undo", "history", "Undo and get help", "Reverts, sessions, updates of ModTrap"],
];
const GUIDES = [
  { id: "start", name: "Start here", title: "Start here",
    text: "ModTrap runs on this PC and works on one modlist of Mod Organizer 2 (MO2) at a time. The picture shows what it has to do with; the numbers are the five steps that get it ready. A box goes green once ModTrap sees its step done.",
    picture: { high: 300, says: "ModTrap on this PC, between your modlist, MO2 and xEdit, with Nexus, GitHub and your agent's maker outside",
      frames: [[20, 12, 640, 276, "This PC", "nothing here is reachable from outside"], [690, 12, 250, 276, "Out on the web", "asked only for what each line says", "web"]],
      boxes: [[44, 78, 180, 70, "game", "Your modlist", ["MO2's folder: mods, plugins,", "profiles, load order"], ["1"]], [44, 194, 180, 70, "game", "MO2, xEdit and tools", ["yours; ModTrap starts them", "when a step needs them"], ["3"]],
        [300, 78, 150, 186, "main", "ModTrap", ["this page in your browser", "", "reads first,", "asks before it changes,", "can put it back"], ["2"]], [500, 194, 140, 70, "", "Your AI agent", ["yours, and only", "if you switch it on"], ["5"]],
        [710, 78, 210, 70, "", "Nexus and GitHub", ["is there a newer version", "of a mod?"], ["4"]], [710, 194, 210, 70, "", "Anthropic or Google", ["what the agent reads,", "cleaned first"]]],
      lines: [[[[224, 104], [300, 104]], "game", [262, 97, "reads"]], [[[300, 126], [224, 126]], "main", [262, 141, "changes"]], [[[300, 229], [224, 229]], "main", [262, 222, "starts"]], [[[450, 113], [710, 113]], "web", [560, 106, "which mods to look up"]],
        [[[450, 229], [500, 229]], "main"], [[[640, 229], [710, 229]], "web"]],
      legend: [["game", "read by ModTrap"], ["main", "done by ModTrap"], ["web", "over the web"]] },
    flow: [
      { done: "open", go: "open", name: "Open your modlist", text: "Drag its folder, the one with ModOrganizer.exe in it, from Explorer onto this page. Or paste its path, or look for it with {Browse…}." },
      { done: "scan", go: "scan", name: "Run a Health scan", text: "{Health scan}, at the top, looks for the same mod twice, mods that do nothing where they stand, and files this game does not load. It only reads." },
      { done: "probe", go: "probe", name: "Run the probe", text: "Nothing in the modlist can be changed before it has passed. ModTrap proves itself on tiny test plugins of its own, in your MO2 and xEdit. A few minutes, with MO2 closed." },
      { done: "asked", go: "updatesScan", name: "Look for updates", text: "{Scan for updates} asks Nexus and GitHub which mods have a newer file. No account is needed, and nothing is changed." },
      { done: "agent", go: "guide:chat", name: "Connect an AI agent", text: "If you like: ask about crashes, mods and ModTrap in plain words, with Claude Code or Google's Antigravity. The guide has every step.", choice: true },
    ],
    what: true,
    parts: [{ title: "Good to know", rows: [
      ["Reading is free", "Looking, scanning and dry runs change nothing. Whatever changes the modlist says so first."],
      ["MO2 closed", "ModTrap changes MO2's lists only while MO2 is closed. While it is open, those buttons are grey, and a chip at the top closes it: [show me](mo2)."],
      ["Everything has a way back", "Each change is on [History](history), with its Revert. Mods are never deleted: they are disabled, or moved aside whole."],
      ["Every button explains itself", "Rest the mouse on it for a moment."],
      ["Leaving", "{Quit} at the top, or just close the page. Your place is kept, and ModTrap comes back to it."]] }] },

  { id: "chat", name: "Chat with an agent", title: "Chat with an agent",
    text: "An AI agent is a program of its maker's on your PC: Claude Code by Anthropic, or [Antigravity by Google](guide:agy). ModTrap gives it its tools, so that you can ask about your modlist, your crashes, or ModTrap itself in plain words. It is your own account and your own plan: ModTrap holds no key and no password. This guide sets Claude Code up, once; [the next one](guide:agy) does it for Antigravity. From step 6 on, both are used alike.",
    picture: { high: 262, says: "You write on the Chat page, ModTrap hands it to your agent, which asks ModTrap's tools and its maker",
      frames: [[20, 12, 690, 238, "This PC", ""], [740, 12, 200, 238, "Out on the web", "", "web"]],
      boxes: [[44, 60, 170, 64, "game", "You, on the Chat page", ["write, read, allow", "or refuse"], ["7", "6"]], [290, 60, 170, 64, "main", "ModTrap", ["takes private parts out,", "asks you before it acts"], ["5", "4"]], [530, 60, 160, 64, "", "Claude Code", ["installed and signed", "in to by you"], ["3", "2"]],
        [290, 166, 170, 64, "game", "Your modlist and logs", ["read through ModTrap,", "never by the agent itself"]], [760, 60, 160, 64, "", "Anthropic", ["your own account,", "your plan's limits"], ["1"]]],
      lines: [[[[214, 92], [290, 92]], "game", [252, 85, "asks"]], [[[460, 80], [530, 80]], "main", [495, 73, "cleaned"]], [[[530, 106], [460, 106]], "main", [495, 121, "its tools"]], [[[375, 166], [375, 124]], "game", [382, 150, "reads", "start"]], [[[690, 92], [760, 92]], "web"]],
      legend: [["game", "yours"], ["main", "ModTrap's part"], ["web", "over the web"]] },
    check: ["claude", "Claude Code", "found", "signed", "on", 2, 3, 5],
    parts: [
      { title: "Set it up, once", steps: [
        { name: "Have an account that includes Claude Code", text: "A paid Claude plan (Pro, Max, Ultra, Team or Enterprise) or a Claude Console account. The free plan does not include Claude Code. [What Anthropic says about it](about). Would you rather use a Google account? [Connect Antigravity](guide:agy) instead: it has a free plan too.",
          mini: ["browser", [["card", 40, 36, 212, 76, "Your Claude account", ["Pro, Max, Ultra, Team, Enterprise", "or a Claude Console account"], "good", true], ["say", 40, 130, "The free plan has no Claude Code"]]] },
        { done: "found", name: "Install Claude Code", text: "Open PowerShell: press the Windows key, type PowerShell, press Enter. Copy this line, paste it there with a right-click, and press Enter:", code: "install",
          more: ["It is Anthropic's own installer. It shows nothing while it downloads, so give it a few minutes. You do not need to run it as administrator, and it needs nothing else installed.", "ModTrap does not run this for you: what is installed on your PC is your doing."],
          mini: ["terminal", [["type", 10, 40, "install", true], ["say", 10, 62, "(nothing shows while it downloads)"], ["say", 10, 84, "Claude Code successfully installed!", "gm-good"]]] },
        { done: "signed", name: "Sign in", text: "Close that PowerShell window and open a new one, so that Windows knows the new program. Then type this and press Enter:", code: "login",
          more: ["Your browser opens on Claude's own page. Sign in there and allow it; then the window says that you are signed in, and you can close it.", "If PowerShell says it does not know claude, use a window opened after the install, or start the PC anew once."],
          mini: ["browser", [["card", 56, 34, 180, 92, "Claude Code would like to connect", ["to your Claude account"]], ["btn", 116, 98, "Authorise", true, true]]] },
        { go: "chatPrivate", name: "Name what must stay private", text: "Your folders, your Windows name, addresses, keys and passwords are taken out by themselves. Is there more: your real name, a friend's, a street, a name you use online? On Chat, open [Your privacy](chatPrivate), write one on each line, and press {Keep these words}.",
          more: ["No agent can see that list. It stays on this PC, and each word in it is taken out of whatever an agent reads and writes."],
          mini: ["chat", [["card", 54, 42, 228, 104, "Your privacy", ["one on each line"]], ["box", 62, 82, 130, "a name, a street…"], ["btn", 62, 120, "Keep these words", true, true]]] },
        { done: "on", go: "chatOn", name: "Switch it on in ModTrap", text: "On [Chat](chatOn), read what leaves your PC, then press {Switch Claude Code on}. It is off until you do, and {Switch off} at the top of that page ends it at any time.",
          mini: ["chat", [["card", 54, 42, 228, 104, "Claude Code, by Anthropic", ["What Claude reads goes to Anthropic.", "It changes nothing by itself.", "It can be switched off."]], ["btn", 62, 124, "Switch Claude Code on", true, true]]] }] },
      { title: "Use it", from: 6, steps: [
        { done: "talked", go: "chatAsk", name: "Ask your first question", text: "Press one of the questions on [Chat](chatAsk), or write your own below and press Enter. Shift and Enter begin a new line. Small lines show what the agent looks at while it works; {Stop} ends an answer.",
          mini: ["chat", [["row", 44, "What is ModTrap doing right now?", { on: true, sel: true }], ["row", 61, "Read my crash logs: what is behind…", { sel: true }], ["row", 78, "Which SKSE plugins did not load?", { sel: true }], ["box", 54, 134, 186, "Write here…"], ["btn", 246, 134, "Send", false, true]]] },
        { go: "chatAdd", name: "Give it a file of your own", text: "Drop a file anywhere on [Chat](chatAdd), or press {Add files}: a crash log someone sent you, a settings file, any text, or a .zip or .7z of them. It stands above the box until you send your message. A crash log is held against your own modlist and your known crashes.",
          more: ["What the agent reads of it goes to its maker, cleaned first as everything else is. Press the file's name to see just what the agent gets to read. The rules know your name and folders; in a log from someone else, their name can stay.", "A picture works too, also a screenshot pasted with Ctrl and V. It is shown to you first, because no rule can take private parts out of a picture: drag over what the agent should not see to black it out, then press {Give this picture}.", "Plugins and saves are not taken: ask about them by name. To install a mod, drop it on the Installer tool instead."],
          mini: ["chat", [["row", 110, "crash-2026-12-26.log", { x: 54, to: 170, on: true, sel: true }], ["btn", 54, 134, "Add files"], ["box", 114, 134, 126, "What is behind this crash?"], ["btn", 246, 134, "Send", false, true]]] },
        { go: "chatAsks", name: "Allow or refuse what it wants to do", text: "Reading needs no word from you. Before anything is changed, started or asked of a site, a card shows exactly what would happen, with {Allow} and {Refuse}. Nothing is done until you press.",
          mini: ["chat", [["say", 56, 50, "Agent: “I can disable it for you.”", "gm-text"], ["card", 54, 60, 228, 62, "Disable “Example Mod”?", ["Its plugin is needed by 2 others."], "warn"], ["btn", 62, 102, "Allow", true, true], ["btn", 110, 102, "Refuse", true], ["box", 54, 134, 228, "Write here…"]]] },
        { go: "chatFiles", name: "Have files made, and save them", text: "Ask for a report, a list, or logs packed for a mod's author. The agent writes text files (.md, .txt, .log and the like), copies logs, packs them into a .zip or .7z, and puts them in the talk: {Look inside} shows what is in them, {Save} puts one in your browser's downloads.",
          more: ["Your folders, your Windows name, addresses and keys are taken out of them, and out of a crash log the part that describes your PC. Every file is swept once more before it is shown to you, and the card says what came of it. Rules do this, so look through a file before you send it to anyone.", "Nothing of them is sent anywhere. They stay with this modlist under “Files the agent made” beside the talk, until you delete them there."],
          mini: ["chat", [["say", 56, 50, "Agent: “Here is the report.”", "gm-text"], ["card", 54, 58, 228, 66, "The report, and the crash logs with it", []], ["row", 78, "Report and logs.7z", { x: 58, to: 170, sel: true }], ["btn", 174, 77, "Look inside"], ["btn", 246, 77, "Save", true, true], ["row", 100, "Report.md", { x: 58, to: 170, sel: true }], ["btn", 174, 99, "Look inside"], ["btn", 246, 99, "Save", false, true], ["box", 54, 134, 228, "Write here…"]]] },
        { go: "chatPick", name: "Choose who answers, and how hard it thinks", text: "At the top of [Chat](chatPick): the agent, its model, and its thinking. Each holds from your next message on. You can change the agent in the middle of a talk: the talk goes on, and the new one is given what was said so far. {New chat} begins afresh.",
          more: ["More thinking finds more, takes longer and uses more of your plan. {Usual} leaves it to the agent. A hard crash is worth High; a quick question is not.", "An agent you have not switched on yet shows “(off)”. Choose it, and ModTrap first says where its words go, then asks you.", "The same three stand on [AI jobs](jobPick), for the work done there."],
          mini: ["chat", [["row", 46, "Antigravity", { x: 54, to: 122, on: true, sel: true }], ["row", 46, "Gemini Helium", { x: 128, to: 204, sel: true }], ["row", 46, "High", { x: 210, to: 284, sel: true }], ["say", 56, 78, "You: “Look at my last crash.”", "gm-dim"], ["say", 56, 94, "Claude: “It is inside Lantern.dll.”", "gm-text"], ["say", 56, 110, "Antigravity: “Then let us see…”", "gm-text"], ["box", 54, 134, 228, "Write here…"]]] },
        { go: "chatPrivate", name: "See what it keeps, and sweep it", text: "[Beside the talk](chatSide): the files it made, what it can see, the known crashes you built up together, and what it keeps in mind about this modlist, which you can clear. Under [Your privacy](chatPrivate), {Sweep now} goes through all of that for anything private, and {Take them out} removes what it finds.",
          more: ["The agents are told to keep nothing private about you, to run this sweep themselves before they show you a file, and never to send anything out of this PC. What does go out is what they read, to their maker, and what they look up or search, once you allowed that."],
          mini: ["chat", [["say", 56, 56, "You and the agent", "gm-dim"], ["row", 62, "…", { to: 186, sel: true }], ["row", 80, "…", { to: 186, sel: true }], ["card", 194, 42, 90, 104, "", ["What it can see", "", "Known crashes", "", "Your privacy", "Sweep now"], "", true]]] },
        { go: "chatSide", name: "If you like: the same tools in your own Claude Code", text: "Under “Use the same tools in your own Claude Code window”, press {Copy the command} and paste it once into PowerShell. Your own Claude Code then has ModTrap's tools too, while ModTrap runs. What it wants to change still waits here for your Allow. Antigravity is used on this page only.",
          mini: ["terminal", [["type", 10, 40, "claude mcp add modtrap …", true], ["say", 10, 62, "Once is enough. ModTrap must be running."]]] }] },
      { title: "Good things to ask", rows: [
        ["After a crash", "“Why did my game crash the last time, and what can I do about it?”"],
        ["To send to someone", "“Write a report on that crash and pack it with the log into a .7z for the mod's author.”"],
        ["Before a change", "“What depends on this mod, and what happens if I take it out?”"],
        ["When something is odd", "“These two mods both change the same people. Which one wins?”"],
        ["About ModTrap", "“Look through ModTrap's log. Did anything go wrong today?”"]] },
      { title: "What leaves your PC", rows: [
        ["Goes to the agent's maker", "What you write and what the agent reads for it: names of mods and plugins, what plugins hold, lines of logs and settings files. With Claude Code that is Anthropic, with Antigravity Google. If you change agents in the middle of a talk, the new one is given the talk so far."],
        ["Is taken out first", "Your folders' paths, your Windows name, this PC's name, e-mail and internet addresses, keys and passwords, and the words you named under [Your privacy](chatPrivate). Rules do this, and they catch the usual forms, not every form there could be."],
        ["What it cannot do", "Open files by itself, run commands, or send anything to anyone. On the web it can look mods up through ModTrap once you allowed it, and search if you tick it. Here it has ModTrap's tools and no other."],
        ["Switch one off", "{Switch off} on Chat ends it for both. [Settings](setAgents) has a switch for each."]] },
      { title: "If something stops", stops: [
        ["“Claude Code was not found”", "Do step 2, then press {Look again} on Chat. If you installed it in another way than above, quit ModTrap and start it again, so that it sees the new program."],
        ["“Claude Code is not signed in on this PC”", "Do step 3 again. A sign-in runs out after some time."],
        ["“Anthropic did not answer”", "It tries again by itself. Is the PC online? If your plan's limit is reached, the answer says so: wait until it is given anew."],
        ["Allow is grey", "MO2 is open on this modlist. Close it first: [show me](mo2)."],
        ["The agent “could not reach ModTrap's tools”", "Send the message again. If it stays so, quit ModTrap, start it again, and try once more."]] }] },

  { id: "agy", name: "Antigravity", title: "Google Antigravity",
    text: "Antigravity is Google's own agent. ModTrap can use it beside Claude Code or in its place, on [Chat](chatPick) and on [AI jobs](jobPick). ModTrap starts Google's own program as you installed it, signed in by you: it holds no key and no password. You set it up once.",
    picture: { high: 262, says: "You write on the Chat page, ModTrap hands it to Antigravity on your PC, which asks ModTrap's tools and Google",
      frames: [[20, 12, 690, 238, "This PC", ""], [740, 12, 200, 238, "Out on the web", "", "web"]],
      boxes: [[44, 60, 170, 64, "game", "You, on the Chat page", ["write, read, allow", "or refuse"]], [290, 60, 170, 64, "main", "ModTrap", ["takes private parts out,", "asks you before it acts"], ["5"]], [530, 60, 160, 64, "", "Antigravity (agy)", ["installed and signed", "in to by you"], ["3", "2"]],
        [290, 166, 170, 64, "game", "Your modlist and logs", ["read through ModTrap,", "never by the agent itself"]], [760, 60, 160, 64, "", "Google", ["your own account,", "its telemetry switch"], ["4", "1"]]],
      lines: [[[[214, 92], [290, 92]], "game", [252, 85, "asks"]], [[[460, 80], [530, 80]], "main", [495, 73, "cleaned"]], [[[530, 106], [460, 106]], "main", [495, 121, "its tools"]], [[[375, 166], [375, 124]], "game", [382, 150, "reads", "start"]], [[[690, 92], [760, 92]], "web"]],
      legend: [["game", "yours"], ["main", "ModTrap's part"], ["web", "over the web"]] },
    check: ["antigravity", "Antigravity", "agyFound", "agySigned", "agyOn", 2, 3, 5],
    parts: [
      { title: "Set it up, once", steps: [
        { name: "Have a Google account", text: "Any will do: the free plan works, with Google's smaller models and limits. Google AI Pro and Ultra have more of both. [What Google says about it](agy_about).",
          mini: ["browser", [["card", 40, 36, 212, 76, "Your Google account", ["Free, or Google AI Pro or Ultra", "with more models and limits"], "good", true]]] },
        { done: "agyFound", name: "Install its command line program", text: "ModTrap needs the program agy; the Antigravity app alone is not enough. Open PowerShell: press the Windows key, type PowerShell, press Enter. Copy this line, paste it there with a right-click, and press Enter:", code: "agy_install",
          more: ["It is Google's own installer. ModTrap does not run it for you: what is installed on your PC is your doing."],
          mini: ["terminal", [["type", 10, 40, "irm …/install.ps1 | iex", true], ["say", 10, 62, "(a moment while it downloads)"]]] },
        { done: "agySigned", name: "Sign in", text: "Close that PowerShell window and open a new one, so that Windows knows the new program. Then type this and press Enter:", code: "agy_login",
          more: ["Your browser opens on Google's own page. Choose your account there and allow it, then go back to ModTrap."],
          mini: ["browser", [["card", 56, 34, 180, 92, "Antigravity would like to connect", ["to your Google account"]], ["btn", 116, 98, "Authorise", true, true]]] },
        { name: "Say whether Google may keep what it reads", text: "While its telemetry is on, Google may keep what goes to Antigravity, have people read it, and use it for its products and models. To switch that off, type `agy` in PowerShell and press Enter, then type the line below, press Enter, and turn **Enable Telemetry** off:", code: "agy_config",
          more: ["In the Antigravity app the same switch is under Settings, Account. It belongs to your account; ModTrap can neither see nor change it. Some models of other makers need it on.", "Even with it off, what it reads goes to Google so that it can answer. [Google's terms](agy_terms) have the whole of it."],
          mini: ["terminal", [["type", 10, 40, "/config", true, "agy  >"], ["say", 10, 66, "Account"], ["say", 10, 84, "Enable Telemetry        off", "gm-good"]]] },
        { done: "agyOn", go: "chatOnAgy", name: "Switch it on in ModTrap", text: "On [Chat](chatOnAgy), press {Switch Antigravity on}. If Claude Code is on already, choose Antigravity under Agent at the top instead: ModTrap says where its words go and asks you once. From there on, [use it as the Chat guide says](guide:chat), from step 6.",
          mini: ["chat", [["card", 54, 42, 228, 104, "Antigravity, by Google", ["What Antigravity reads goes to Google.", "It changes nothing by itself.", "It can be switched off."]], ["btn", 62, 124, "Switch Antigravity on", true, true]]] }] },
      { title: "Good to know", rows: [
        ["Which model", "Under Model on [Chat](chatPick) stands what your account may use, as Antigravity itself names it. The models called Orchestrator are left out: they bring in agents and tools of Antigravity's own, which ModTrap could not hold back."],
        ["What it can do", "The same as Claude Code: ModTrap's tools, with your Allow before anything is changed. Its own tools for files and commands are shut here, and its web search too unless you tick it. Should one of them be used all the same, ModTrap ends that answer and says so."],
        ["What it keeps by itself", "Antigravity keeps its talks in a folder of its own on this PC. `agy conversations clean` in PowerShell deletes them; they are not ModTrap's to delete."],
        ["Changing between the two", "Choose the other agent at the top at any time. It is given the talk so far, so you need not say anything twice. Only a picture is not handed on: you gave it to go to one maker, so give it again if the other agent should see it."]] },
      { title: "If something stops", stops: [
        ["“(agy) was not found on this PC”", "Do step 2, then press {Look again} on Chat. If you installed it in another way, quit ModTrap and start it again, so that it sees the new program."],
        ["“Antigravity is not signed in on this PC”", "Do step 3 again."],
        ["Its limit is reached", "The answer says so. Wait until Google gives it anew, or choose the other agent: the talk goes on."]] }] },

  { id: "ai", name: "AI gameplay", title: "AI gameplay with an agent (AI jobs)",
    text: "With SkyrimNet and its plugins, the people of Skyrim talk, feel, remember and act by an AI. Most modlists are made for scripted play instead, and mods that script what people say and do get in the AI's way. On AI jobs, an agent turns your modlist into one for AI gameplay: it plans with you, and ModTrap carries out what you ticked. The demaster can be given to it there too.",
    picture: { top: 36, high: 176, says: "The agent looks through the modlist, you approve its plan, mods go and come, tools run, and a report ends it",
      boxes: [[20, 52, 150, 70, "main", "The agent looks", ["what scripts", "the people?"], ["2"]], [205, 52, 150, 70, "game", "You tick", ["the plan: what", "goes, what comes"], ["4", "3"]], [390, 52, 150, 70, "main", "Mods go and come", ["demastered out,", "installed in"], ["5"]], [575, 52, 170, 70, "main", "Tools and a check", ["what has to be", "built again"], ["6"]], [780, 52, 160, 70, "game", "The report", ["and what is", "yours to do"], ["7"]]],
      lines: [[[[170, 87], [205, 87]], "main"], [[[355, 87], [390, 87]], "main"], [[[540, 87], [575, 87]], "main"], [[[745, 87], [780, 87]], "main"], [[[465, 122], [465, 160], [95, 160], [95, 122]], "web", [280, 154, "a copy of your profile: your own stays as it is"]]],
      legend: [["main", "the agent and ModTrap"], ["game", "yours"], ["web", "where it works"]] },
    parts: [{ title: "Step by step", steps: [
      { done: "agent", go: "guide:chat", name: "Connect an agent once", text: "The jobs are carried out by your own Claude Code or Antigravity, on your own account: [the guide for Claude Code](guide:chat), [the one for Antigravity](guide:agy). Which of them works here, with which model and how much thinking, you choose at the top of [AI jobs](jobPick)." },
      { go: "jobs", name: "Say how far it should go, and begin", text: "On [AI jobs](jobs), choose {Light}, {Balanced} or {Full}, write what matters to you, and press {Let the agent begin}. Leave “In a copy of this profile” ticked: MO2 then has a second profile for the AI modlist, and your own is not touched.",
        mini: ["mission", [["card", 54, 42, 228, 62, "Turn this modlist into one for AI gameplay", ["Light · Balanced · Full", "In a copy of this profile"]], ["box", 54, 112, 228, "Keep my follower as she is"], ["btn", 54, 134, "Let the agent begin", true, true]]] },
      { go: "jobs", name: "Answer when it asks", text: "It asks what only you can say: a follower you may love, a big quest mod. A box with the question comes up on whatever page is open. Press an answer or write your own. {Later} folds it away; it waits for as long as you need.",
        mini: ["mods", [["row", 48, "Quiet Roads", { sel: true }], ["card", 120, 62, 162, 84, "Your agent asks you something", ["May the AI play her?"], "warn"], ["row", 104, "Let the AI play her", { x: 128, to: 274, on: true, sel: true }], ["row", 124, "Keep her as she is", { x: 128, to: 274, sel: true }], ["btn", 242, 66, "Later"]]] },
      { go: "jobPlan", name: "Tick the plan", text: "The plan lists what goes, what comes, which tools run and what is yours to do, each with its reason. Untick what you do not want, then press {Do what is ticked}. {Not yet: change it first} sends it back with your words. Before this nothing is changed; after it, what you ticked is done without asking again.",
        mini: ["mission", [["row", 46, "Scripted Small Talk", { tick: true, sel: true, tag: "take out" }], ["row", 62, "Old Lanterns Romance", { tick: false, tag: "take out" }], ["row", 78, "SkyrimNet", { tick: true, sel: true, tag: "add" }], ["row", 94, "Run Synthesis", { tick: true, sel: true, tag: "tool" }], ["btn", 54, 118, "Do what is ticked", true, true], ["btn", 156, 118, "Not yet: change it first"]]] },
      { go: "jobs", name: "Press the downloads that need you", text: "GitHub's files ModTrap gets by itself. Nexus gives its files only to your browser, unless you have Premium there and its key in ModTrap: then the page lists them, each with {Open its page}. Press the download button there; ModTrap takes the file when it is whole, and the agent goes on.",
        mini: ["mission", [["card", 54, 44, 228, 78, "Downloads", []], ["row", 64, "SkyrimNet", { x: 60, to: 180, sel: true }], ["btn", 188, 63, "Open its page", true, true], ["row", 84, "Address Library", { x: 60, to: 180, sel: true }], ["btn", 188, 83, "Open its page"], ["row", 104, "An AI plugin", { x: 60, to: 276, tag: "here", level: "good" }]]] },
      { go: "jobStop", name: "Let it work, or stop it", text: "The stages at the top say where it is, and beside the plan you see what the agent says and does. Write to it at any time. {Pause} holds it, {Go on} lets it go on: also after you closed ModTrap, on another day. Tools that need a hand say what to press in their window.",
        mini: ["mission", [["card", 54, 44, 52, 30, "Plan", ["done"], "good"], ["card", 112, 44, 52, 30, "Take out", ["done"], "good"], ["card", 170, 44, 52, 30, "Install", ["going on"], "warn", true], ["card", 228, 44, 54, 30, "Tools", ["to come"]], ["btn", 180, 90, "Pause"], ["btn", 226, 90, "Stop…"]]] },
      { go: "jobs", name: "Read the report, and start a new game", text: "It says what was changed, what was not, and what is left to you: usually choosing the new profile in MO2, starting a new game, and entering a key and a voice on SkyrimNet's own page. {Save the report} keeps it as a file. A save made with the old modlist does not fit the new one.",
        mini: ["mission", [["card", 54, 44, 228, 72, "Done", ["Nine mods went, eleven came.", "Yours: choose “Default - AI” in MO2", "and start a new game."], "good"], ["btn", 62, 120, "Save the report"], ["btn", 170, 120, "Another job"]]] }] },
      { title: "The demaster with an agent", rows: [
        ["Switch it on", "Tick {With an agent} beside {Demaster Selected}: [show me](withAgent). From then on that button gives the demaster to the agent chosen on AI jobs."],
        ["What it does", "It makes the dry run, looks at each plugin that needs a judgement, settles what the evidence settles, and asks you the rest. Then it shows the whole plan once, and your Allow covers everything up to the tools."],
        ["Without it", "Everything is as before: ModTrap does the demaster by its rules, and leaves what needs a judgement to you."]] },
      { title: "Good to know", rows: [
        ["Your own profile", "Stays as it was, with its saves. Mods are shared by both profiles, so the copy is small. A tool that runs for the new one gets an output of its own, so that it does not write over yours."],
        ["Going back", "When the job is over, the button beside {Another job} leads back to your own profile. In the new one, each change has its Revert on [History](history)."],
        ["New programs", "If the agent proposes a tool you do not have, ModTrap always asks before it is set up in MO2, whatever the plan says. A program can do what you can: allow it only if you trust its page."],
        ["What it costs", "Your own plan's limits count, with Anthropic or Google. If they are reached, the job stands still and says so; press {Go on} later, or choose the other agent first. SkyrimNet's own AI and voices are paid to whom you choose there."]] },
      { title: "If something stops", stops: [
        ["It stands still", "The yellow card on the page says why. Press {Go on}, or write to the agent what it should do."],
        ["“The plan is ready” is gone", "ModTrap was closed meanwhile. Press {Go on}: the agent shows the plan again."],
        ["A download does not come", "Open its page again, or press {Leave it out}: the agent goes on without it."]] }] },

  { id: "demaster", name: "Take a mod out", title: "Take a mod out (demaster)",
    text: "Other plugins can list a mod's plugin as a master. Disable the mod, and they miss it: the game may not start. ModTrap takes the mod out of those plugins first, in copies of its own, so that the mod can go.",
    picture: { top: 36, high: 168, says: "From ticking a mod to the dry run, your go, the demaster and the tools to run again",
      boxes: [[20, 52, 150, 70, "game", "Pick mods", ["tick what is", "to go"], ["1"]], [205, 52, 150, 70, "main", "Library", ["what depends", "on it"], ["2"]], [390, 52, 150, 70, "main", "Dry run", ["xEdit looks;", "nothing changes"], ["3"]], [575, 52, 170, 70, "main", "Demaster", ["the plan, your go,", "then all in one"], ["5", "4"]], [780, 52, 160, 70, "game", "Your tools", ["the ones to", "run again"], ["6"]]],
      lines: [[[[170, 87], [205, 87]], "main"], [[[355, 87], [390, 87]], "main"], [[[540, 87], [575, 87]], "main"], [[[745, 87], [780, 87]], "main"], [[[660, 122], [660, 156], [280, 156], [280, 122]], "web", [470, 150, "Revert: everything as it was"]]],
      legend: [["main", "the way through"], ["web", "the way back"]] },
    parts: [{ title: "Step by step", steps: [
      { go: "pick", name: "Tick the mods to take out", text: "On [Pick mods](pick). These ticks only choose; they do not disable anything. “Has dependants” above the list shows the mods that others need.",
        mini: ["pick", [["row", 48, "Quiet Roads", { tick: false }], ["row", 64, "Old Lanterns", { tick: true, sel: true, on: "tick", tag: "4 need it" }], ["row", 80, "Mossy Bridges", { tick: false }], ["row", 96, "Winter Cloaks", { tick: false }]]] },
      { go: "library", name: "See what depends on them", text: "{See what depends on them} in [the bar](tray) beside the page's name leads to the [Library](library). It lists every plugin that needs the mod: patches made only for it, and mods of their own that merely use it.",
        mini: ["selection", [["card", 54, 44, 228, 96, "Old Lanterns", []], ["row", 62, "Old Lanterns Patch.esp", { x: 60, to: 276, tag: "patch only" }], ["row", 80, "Mossy Bridges.esp", { x: 60, to: 276, on: true }], ["row", 98, "Winter Cloaks.esp", { x: 60, to: 276 }]]] },
      { go: "dry", name: "Look first: the dry run", text: "{Dry run through xEdit} starts your own xEdit through MO2, lists what would be taken out of each plugin, and closes it again. Leave xEdit alone meanwhile. It only reads; the lines are on [Dry run](result).",
        mini: ["selection", [["btn", 54, 44, "Dry run through xEdit", true, true], ["btn", 180, 44, "Demaster Selected"], ["card", 54, 70, 228, 62, "Old Lanterns", ["4 plugins need it"]]]] },
      { go: "demaster", name: "Give your go", text: "{Demaster Selected} shows the plan: what is demastered, what is switched off, what is left to you. Read it, then press {Go ahead}. If no dry run was made, it is made first; the first time, the probe runs too.",
        mini: ["selection", [["btn", 54, 44, "Dry run through xEdit"], ["btn", 180, 44, "Demaster Selected", true, true], ["card", 54, 72, 228, 72, "What the demaster is about to do", ["3 plugins: demastered copies", "1 patch: switched off"], "warn"], ["btn", 62, 122, "Go ahead", true, true], ["btn", 126, 122, "Not now"]]] },
      { go: "process", name: "Watch it", text: "[Process](process) shows each stage as a box: green is done, yellow is going on, and a box that waits for you says what it wants. For its last part MO2 must be closed; ModTrap closes it by itself.",
        mini: ["process", [["card", 54, 46, 68, 40, "Dry run", ["done"], "good"], ["card", 134, 46, 68, 40, "xEdit writes", ["going on"], "warn", true], ["card", 214, 46, 68, 40, "In place", ["to come"]]]] },
      { go: "steps", name: "Run the tools again that need it", text: "[Steps](steps) names the tools whose output still holds something of the mod, with a button that starts each. ModTrap can start them one after another by itself: [the setting for it](setTools).",
        mini: ["steps", [["row", 46, "ModTrap's mod is in place", { tag: "done", level: "good" }], ["row", 63, "The mod is disabled", { tag: "done", level: "good" }], ["row", 80, "Run Synthesis again", { sel: true, tag: "you", level: "accent" }], ["btn", 62, 98, "Start it through MO2", true]]] }] },
      { title: "Good to know", rows: [
        ["Your originals", "Stay untouched. The demastered copies are in a mod of ModTrap's own, at the end of the list."],
        ["More than one", "The library grows: tick another mod later, and it is taken out on top of what is in place."],
        ["Back again", "{Revert} on [History](history) undoes one demaster. {Purge demasters…} on the [Library](purge) undoes all of them, newest first."]] },
      { title: "If something stops", stops: [
        ["A box waits for you", "Something in a plugin is yours to judge. The box says what; until it is settled the mod stays enabled."],
        ["Demaster Selected is grey", "Rest the mouse on it: it says why. Usually nothing is ticked, or a dry run is going on."],
        ["It failed", "What had been put in place was put back. {Save this session} on the [Log](log) packs what is needed to find out why; or [ask an agent](guide:chat)."]] }] },

  { id: "install", name: "Install mods", title: "Install mods",
    text: "ModTrap unpacks a mod in its own work folder, asks its installer's questions, tells what it needs and what it overwrites, and puts it in its place. MO2 stays closed meanwhile.",
    picture: { top: 4, high: 184, says: "An archive, a list of archives or another modlist, taken in by ModTrap and put in place in your modlist",
      boxes: [[20, 18, 190, 44, "game", "One archive", ["drop it"], ["1"]], [20, 74, 190, 44, "game", "Many archives", ["drop them all"], ["5"]], [20, 130, 190, 44, "game", "Another modlist", ["pick from it"], ["8"]], [330, 58, 270, 76, "main", "ModTrap", ["the installer's questions, the name,", "what it needs, what it overwrites"], ["2"]], [710, 58, 230, 76, "main", "Your modlist", ["in its place, enabled,", "plugins in the load order"], ["4", "3"]]],
      lines: [[[[210, 40], [265, 40], [265, 84], [330, 84]], "game"], [[[210, 96], [330, 96]], "game"], [[[210, 152], [265, 152], [265, 108], [330, 108]], "game"], [[[600, 96], [710, 96]], "main"]],
      legend: [["game", "yours"], ["main", "ModTrap's part"]] },
    parts: [
      { title: "One mod", steps: [
        { go: "add", name: "Drop its archive on the page", text: "Drag the .zip, .7z or .rar from Explorer onto the [Installer tool](add). Dropped on a place in the [Mods](mods) list instead, it goes to that place.",
          mini: ["add", [["drop", 62, 52, 212, 70, "Drop a mod's archive here", true], ["say", 112, 140, "Example Mod-1234-1-2.7z"]]] },
        { go: "add", name: "Answer what is asked", text: "The name it gets, and its own installer's questions if it has any. Options for mods you have are marked. ModTrap then reads it against the whole modlist.",
          mini: ["add", [["card", 62, 44, 212, 100, "Which textures?", []], ["row", 62, "2K, for most PCs", { x: 68, to: 268, tick: true, on: "tick" }], ["row", 78, "4K", { x: 68, to: 268, tick: false }], ["row", 94, "Patch for Quiet Roads", { x: 68, to: 268, tick: true, tag: "you have it", level: "good" }], ["btn", 68, 122, "Use these answers", true, true]]] },
        { go: "add", name: "Let it install", text: "ModTrap goes on by itself and stops only for what is yours to say. If you would rather see everything first and press {Install mod} yourself, switch [this setting](setDrop) off. {Manual placement…} lets you click its place in the list.",
          mini: ["add", [["card", 54, 44, 228, 60, "Example Mod 1.2", ["Needs: everything is there", "Overwrites: 12 files of 2 mods"], "good"], ["btn", 54, 114, "Install mod", true, true], ["btn", 132, 114, "Manual placement…"]]] },
        { go: "installed", name: "Check it, or take it out again", text: "[Installed mods](installed) lists what ModTrap installed, each with {Uninstall}, which puts the lists back as they were. The installer's report names the tools to run again.",
          mini: ["installed", [["row", 48, "Example Mod 1.2", { sel: true }], ["btn", 226, 48, "Uninstall", true], ["row", 66, "Winter Cloaks 3.0", {}], ["row", 82, "Mossy Bridges 1.1", {}]]] }] },
      { title: "Many mods at once", from: 5, steps: [
        { go: "bulk", name: "Drop them on Bulk install", text: "Any number of archives, or folders of them, on [Bulk install](bulk). Or {Add files…} and {Add a folder…}. Duplicates are turned away, and it says which.",
          mini: ["bulk", [["drop", 62, 46, 212, 56, "Drop mods here", true], ["btn", 92, 110, "Add files…"], ["btn", 164, 110, "Add a folder…"]]] },
        { go: "bulk", name: "Look through the list", text: "Change a name where you like. A mod with an installer shows its questions there: answer them, or clear the mod.",
          mini: ["bulk", [["row", 48, "Example Mod 1.2", { tag: "ready", level: "good" }], ["row", 65, "Quiet Roads 2.0", { sel: true, tag: "asks you", level: "accent", on: true }], ["row", 82, "Winter Cloaks 3.0", { tag: "ready", level: "good" }]]] },
        { go: "bulkGo", name: "Choose the place", text: "{Bulk install} takes you to the Mods list. Click between two mods: the first goes there, the others right after it. Keep MO2 closed and the page open until it has ended.",
          mini: ["mods", [["row", 46, "Roads and bridges", { sep: true }], ["row", 62, "Mossy Bridges", { tick: true }], ["row", 92, "Winter Cloaks", { tick: true }], ["card", 54, 82, 228, 2, "", [], "accent", true], ["say", 58, 124, "Click between two: 3 mods go in here", "gm-accent"]]] }] },
      { title: "From another modlist", from: 8, steps: [
        { go: "from", name: "Choose the other modlist", text: "On [Transfer mods](from): pick it under From, or find its folder with {Browse…}. It is only ever read.",
          mini: ["transfer", [["box", 54, 44, 70, "Other list", true], ["btn", 128, 44, "Browse…"], ["row", 66, "Quiet Roads", { to: 164 }], ["row", 82, "Old Lanterns", { to: 164 }], ["row", 66, "Winter Cloaks", { x: 174 }], ["row", 82, "Mossy Bridges", { x: 174 }]]] },
        { go: "transferLeft", name: "Pick mods and drag them over", text: "Click them on the left (Ctrl or Shift for several; a separator picks what is under it) and drag them to their place on the right. {Transfer the picked mods…} does the same without dragging.",
          mini: ["transfer", [["row", 48, "Quiet Roads", { to: 160, sel: true, on: true }], ["row", 64, "Old Lanterns", { to: 160, sel: true }], ["row", 80, "Loud Taverns", { to: 160, dim: true }], ["row", 48, "Winter Cloaks", { x: 176 }], ["row", 80, "Mossy Bridges", { x: 176 }], ["drag", 140, 71, 226, 71]]] }] },
      { title: "If something stops", stops: [
        ["“Get what the mod needs”", "A mod it needs is not there. The step names it: install that one first."],
        ["The buttons are grey", "MO2 is open, or the probe has not passed yet: [run the probe](probe)."],
        ["It cannot be unpacked", "Some .rar and .7z files need 7-Zip, or the unpacker Windows 11 comes with. Install 7-Zip and try again."],
        ["It is there already", "ModTrap says so, with both versions, before it installs anything."]] }] },

  { id: "update", name: "Update mods", title: "Update mods",
    text: "ModTrap knows from MO2's records where a mod came from. It asks Nexus and GitHub what is newer, fetches the file or watches for your download, and puts the newer version right after the older one.",
    picture: { top: 36, high: 130, says: "A scan asks Nexus and GitHub, the arrow starts an update, the file comes in, and the newer version takes its place",
      boxes: [[20, 50, 190, 72, "main", "Scan for updates", ["asks Nexus and GitHub", "for all mods"], ["1"]], [265, 50, 190, 72, "game", "Press the arrow", ["beside the mod", "you want newer"], ["2"]], [510, 50, 190, 72, "", "The file", ["by itself with a Premium", "key, or by your press"], ["3"]], [755, 50, 185, 72, "main", "In its place", ["the newer one enabled,", "the older one disabled"], ["4"]]],
      lines: [[[[210, 86], [265, 86]], "main"], [[[455, 86], [510, 86]], "main"], [[[700, 86], [755, 86]], "main"]],
      legend: [["main", "the way through"]] },
    parts: [{ title: "Step by step", steps: [
      { go: "updatesScan", name: "Ask what is newer", text: "{Scan for updates} on the [Updater list](updatesScan). The first time takes a few minutes on a large modlist. ModTrap also asks at each start.",
        mini: ["updates", [["btn", 54, 44, "Scan for updates", true], ["row", 68, "Example Mod", { tag: "newer: 1.3", level: "accent" }], ["row", 85, "Quiet Roads", { dim: true, tag: "up to date" }], ["row", 102, "Winter Cloaks", { tag: "newer: 3.1", level: "accent" }]]] },
      { go: "updates", name: "Press the arrow beside a mod", text: "In the [list](updates). For many: right-click a separator and choose {Update all under it}, or pick several mods and right-click them. They go one after another.",
        mini: ["updates", [["row", 48, "Example Mod", { sel: true, tag: "1.2 → 1.3" }], ["btn", 196, 47.5, "↑", true, true], ["row", 65, "Quiet Roads", { dim: true }], ["row", 82, "Winter Cloaks", { tag: "3.0 → 3.1" }]]] },
      { go: "updatesKey", name: "Get the file", text: "Without a key, the mod's page opens: press the site's own download button, and ModTrap takes the file up when it is there. With the key of a Premium account it fetches the file itself; paste the key at the [top of the list](updatesKey) and press {Keep the key}.",
        mini: ["browser", [["card", 40, 32, 212, 66, "Example Mod, on its own page", ["Main file 1.3"]], ["btn", 48, 74, "Slow download", true, true], ["say", 40, 118, "ModTrap watches your Downloads folder", "gm-accent"], ["say", 40, 130, "and MO2's, for 45 minutes."]]] },
      { go: "updater", name: "Watch it go in", text: "The [Updater tool](updater) shows each stage. If the mod has an installer, its questions are asked there, with your last answers chosen.",
        mini: ["updater", [["card", 54, 44, 228, 88, "Example Mod 1.2 → 1.3", []], ["row", 62, "The file is here", { x: 60, to: 276, tag: "done", level: "good" }], ["row", 78, "Its installer asks", { x: 60, to: 276, tag: "you", level: "accent", on: true }], ["row", 94, "Into its place", { x: 60, to: 276, dim: true }]]] }] },
      { title: "Good to know", rows: [
        ["The older version", "Stays in the list, disabled, right before the newer one. Would you rather have it gone: [this setting](setOld)."],
        ["Back again", "{Uninstall} on the update enables the older version again."],
        ["No source known", "Right-click the mod and choose {Add a source link…}: the address of its page at Nexus, GitHub or LoversLab."],
        ["The files", "What ModTrap fetched or took over is kept on [Downloads](downloads)."],
        ["A file you have already", "Right-click the mod, {Manual update…}, and drop the archive there."]] },
      { title: "If something stops", stops: [
        ["Nothing comes in", "The download begins only with your press on the site's button. If your browser saves elsewhere, name that folder at the [top of the list](updatesKey)."],
        ["Nexus answers no more", "It lets a program ask only so often in an hour and a day. What was asked is kept; go on later."]] }] },

  { id: "lists", name: "Sort your lists", title: "Sort your lists",
    text: "Mods and Plugins work as MO2's own lists do, with MO2 closed. What is not safe is asked first, and every change can be undone.",
    picture: { high: 190, says: "In the mods' list a mod further down wins a file conflict; in the plugins' list the plugin further down wins a record",
      frames: [[20, 12, 440, 166, "Mods: whose files are used", "further down, higher priority: that one wins"], [500, 12, 440, 166, "Plugins: whose records are used", "further down, loaded later: that one wins", ""]],
      boxes: [[44, 70, 180, 40, "", "Quiet Roads", ["road.dds"]], [44, 124, 180, 40, "main", "Quiet Roads 2K", ["road.dds"], ["2"]], [270, 97, 170, 40, "game", "The game", ["shows the 2K road"]], [524, 70, 180, 40, "", "Inns.esp", ["the inn is small"]], [524, 124, 180, 40, "main", "Bigger Inns.esp", ["the inn is large"], ["4"]], [750, 97, 170, 40, "game", "The game", ["has the large inn"]]],
      lines: [[[[224, 144], [247, 144], [247, 117], [270, 117]], "main"], [[[704, 144], [727, 144], [727, 117], [750, 117]], "main"]],
      legend: [["main", "the one that wins"]] },
    parts: [
      { title: "Mods", steps: [
        { go: "mods", name: "Tick to enable or disable", text: "On [Mods](mods). A mod's plugins go with it: they are placed when it is enabled, each after its masters. If others need the mod, ModTrap says so first.",
          mini: ["mods", [["row", 46, "Roads and bridges", { sep: true }], ["row", 62, "Mossy Bridges", { tick: true, on: "tick" }], ["row", 78, "Quiet Roads", { tick: true }], ["row", 94, "Old Lanterns", { tick: false, dim: true }]]] },
        { go: "mods", name: "Drag a row to move it", text: "A line shows where it goes. Ctrl- or Shift-click picks several to move together. A folded separator takes what is under it along.",
          mini: ["mods", [["row", 46, "Roads and bridges", { sep: true }], ["row", 62, "Mossy Bridges", { tick: true }], ["row", 78, "Quiet Roads", { tick: true }], ["row", 100, "Old Lanterns", { tick: true, sel: true, on: true }], ["drag", 190, 106, 190, 78]]] },
        { go: "mods", name: "Right-click for the rest", text: "Its web of what it has to do with, evaluate it at its place, rename, uninstall, separators, favourites. A click on a mod's name opens its web at once.",
          mini: ["mods", [["row", 46, "Mossy Bridges", { tick: true }], ["row", 62, "Old Lanterns", { tick: true, sel: true }], ["card", 126, 60, 140, 66, "Old Lanterns", ["Show its web…", "Evaluate it at its place…", "Rename…", "Uninstall…"], "accent", true]]] }] },
      { title: "Plugins", from: 4, steps: [
        { go: "plugins", name: "The same, for the load order", text: "On [Plugins](plugins): tick, drag, right-click. ModTrap keeps to the limits MO2 itself keeps: masters stay above what needs them. A symbol on a row says that something is wrong; press it to read what.",
          mini: ["plugins", [["row", 46, "Example.esm", { tick: true }], ["row", 62, "Bigger Inns.esp", { tick: true, tag: "⚠ master", level: "bad", on: "tag" }], ["row", 78, "Quiet Roads.esp", { tick: true }], ["row", 94, "Old Lanterns.esp", { tick: false, dim: true }]]] },
        { go: "split", name: "Both side by side", text: "[Split view](split): drag the line between them sideways. A click on a mod lights up its plugins on the other side, and the other way round.",
          mini: ["split", [["row", 46, "Mossy Bridges", { to: 164 }], ["row", 62, "Quiet Roads", { to: 164, sel: true }], ["row", 78, "Old Lanterns", { to: 164 }], ["row", 46, "Inns.esp", { x: 176 }], ["row", 62, "Bigger Inns.esp", { x: 176 }], ["row", 78, "Quiet Roads.esp", { x: 176, sel: true }], ["card", 168, 42, 3, 104, "", [], "accent", true]]] }] },
      { title: "Handy", rows: [
        ["Find", "Press / and type. A star and a number, `*138`, goes to that priority: [the search box](modsSearch)."],
        ["Undo", "Ctrl+Z on either list, or [the button](modsUndo) that shows what it takes back."],
        ["Conflicts", "⚡ in the Conflicts column: + wins over other mods, − loses to them. Press it to see whose files. It is no warning: that is how mods work together."],
        ["Order", "The list can stand in [another order](modsOrder), by dependants or conflicts. Dragging works in MO2's own."]] },
      { title: "If something stops", stops: [
        ["“The probe has not been run on this modlist yet”", "ModTrap changes nothing in a modlist until it has proved itself there, ticks and moves among it. It is needed once: [run the probe](probe)."],
        ["Ticks and rows are grey", "MO2 is open. Close it first: [show me](mo2)."],
        ["The list is not as it is in MO2", "MO2 was changed meanwhile: press {Rescan} at the [top](rescan)."]] }] },

  { id: "crash", name: "Crashes and health", title: "Crashes and health",
    text: "Health tells what is wrong with the modlist as it stands. Crashes tells what happened in the game: Skyrim writes no crash logs by itself, but a crash logger, an SKSE plugin, does, and ModTrap tells its logs apart.",
    picture: { top: 46, high: 182, says: "The game crashes, the crash logger writes a log, ModTrap tells which crash it is, you fix it and mark it, and ModTrap says if it comes back",
      boxes: [[20, 62, 150, 70, "game", "The game crashes", ["a crash logger", "writes a log"]], [215, 62, 160, 70, "main", "Crashes", ["which one it is,", "how often, where"], ["2"]], [420, 62, 160, 70, "", "Find the cause", ["by yourself, or", "with an agent"], ["4", "3"]], [625, 62, 140, 70, "game", "Fix it", ["and mark it", "as fixed"], ["5"]], [810, 62, 130, 70, "main", "If it comes back", ["ModTrap", "tells you"]]],
      lines: [[[[170, 97], [215, 97]], "main"], [[[375, 97], [420, 97]], "main"], [[[580, 97], [625, 97]], "main"], [[[765, 97], [810, 97]], "main"], [[[875, 132], [875, 172], [295, 172], [295, 132]], "web", [585, 165, "“came back”"]]],
      legend: [["main", "the way through"], ["web", "when it was not all of it"]] },
    parts: [
      { title: "Is the modlist sound?", steps: [
        { go: "healthPage", name: "Read the Health page", text: "[Health](healthPage) names every missing or inactive master, which can keep the game from starting, and what the scan found. {Health scan} at the top looks through every mod's files.",
          mini: ["health", [["top", 206, "Health scan", true], ["card", 54, 44, 228, 42, "1 master problem", ["Bigger Inns.esp needs Inns.esm"], "bad"], ["card", 54, 94, 228, 42, "2 findings of the scan", ["The same mod twice; an old file"], "warn"]]] }] },
      { title: "The game crashed", from: 2, steps: [
        { go: "crashes", name: "Open Crashes", text: "Each [crash](crashes) is one row, however often it came: “keeps coming”, “once”, “came back”. The newest stand first.",
          mini: ["crashes", [["row", 46, "Inside Lantern.dll", { to: 160, sel: true, on: true }], ["row", 63, "Inside the game", { to: 160 }], ["row", 80, "Inside Windows", { to: 160 }], ["card", 168, 44, 116, 98, "Inside Lantern.dll", ["6 times, last today", "of “Old Lanterns”"], "warn"]]] },
        { go: "crash", name: "See where it fell", text: "At the [right](crash): in which mod's file, what was in use on the way there, and what each word means. That mod is the first to look at, though it need not be the cause. {Read its last log} shows the log itself.",
          mini: ["crashes", [["row", 46, "Inside Lantern.dll", { to: 146, sel: true }], ["row", 63, "Inside the game", { to: 146 }], ["card", 154, 44, 130, 98, "Where it fell", ["Lantern.dll,", "of “Old Lanterns”", "", "On the way there:", "Quill.dll"], "", true]]] },
        { go: "crash", name: "Ask an agent, if you like", text: "{Ask the agent about it} writes the question on Chat for you to send. What you find out together goes on your list of known crashes, and a later crash like it is recognised. [Set up Chat](guide:chat).",
          mini: ["crashes", [["row", 46, "Inside Lantern.dll", { to: 146, sel: true }], ["row", 63, "Inside the game", { to: 146 }], ["card", 154, 44, 130, 98, "Inside Lantern.dll", ["6 times"], "warn"], ["btn", 160, 76, "Ask the agent about it", true, true]]] },
        { go: "crash", name: "Mark it as fixed", text: "When you think it is mended, press {Mark as fixed…} and note what you did. If the crash comes again, ModTrap says so, here and on Home.",
          mini: ["crashes", [["row", 46, "Inside Lantern.dll", { to: 146, sel: true, tag: "fixed", level: "good" }], ["row", 63, "Inside the game", { to: 146 }], ["card", 154, 44, 130, 98, "Inside Lantern.dll", ["not again since"], "good"], ["btn", 160, 76, "Mark as fixed…", true]]] }] },
      { title: "Good to know", rows: [
        ["Showing a log to others", "{Read its last log}, then {Copy it, cleaned}: your folders, your Windows name and your PC's description are left out. Look it over before you send it."],
        ["No log is ever deleted", "ModTrap only reads them."]] },
      { title: "If something stops", stops: [
        ["No crash is listed", "Either the game has not crashed, or no crash logger is installed. Install one from Nexus, as you would any mod."],
        ["It stops while starting, with no log", "Look at Health first: a missing master is the usual cause."]] }] },

  { id: "tools", name: "Tools and the probe", title: "Tools and the probe",
    text: "The Tools page starts the programs you set up in MO2, with the modlist's files in place, and tells what they made. It also holds the probe, which proves ModTrap on this PC before it may change anything.",
    picture: { top: 36, high: 130, says: "ModTrap starts a tool through MO2, the tool writes its output into a mod, and ModTrap says what changed",
      boxes: [[20, 50, 190, 72, "main", "The probe", ["once for each modlist,", "undoes itself"], ["1"]], [265, 50, 190, 72, "main", "Start a tool", ["through MO2, as its", "own Run button does"], ["2"]], [510, 50, 190, 72, "game", "You work it", ["press its Run,", "then close it"]], [755, 50, 185, 72, "main", "What it made", ["which files changed,", "and what is in them"], ["3"]]],
      lines: [[[[210, 86], [265, 86]], "main"], [[[455, 86], [510, 86]], "main"], [[[700, 86], [755, 86]], "main"]],
      legend: [["main", "the way through"]] },
    parts: [{ title: "Step by step", steps: [
      { done: "probe", go: "probe", name: "Run the probe, once", text: "On [Tools](probe), with MO2 closed: {Run the probe}. ModTrap puts two test mods of its own into MO2, does its whole work on them, and removes them again. No mod of yours is touched. Until it has passed, nothing in the modlist can be changed: no tick, no move, no install and no demaster.",
        mini: ["tools", [["card", 54, 44, 228, 76, "Prove ModTrap on this PC", ["A few minutes. xEdit opens and", "closes twice by itself."]], ["btn", 62, 96, "Run the probe", true, true]]] },
      { go: "tools", name: "Start a tool", text: "{Start it through MO2} beside its name in the [list](tools). Work it as you always do, then close it. ModTrap says which of its output files changed.",
        mini: ["tools", [["row", 48, "BodySlide", { to: 166 }], ["btn", 170, 47, "Start it through MO2"], ["row", 67, "Synthesis", { to: 166, sel: true }], ["btn", 170, 66, "Start it through MO2", true], ["row", 86, "Pandora", { to: 166 }], ["btn", 170, 85, "Start it through MO2"]]] },
      { go: "made", name: "See what the tools made", text: "{Look at what the tools made} lists each [plugin a tool made](made): by which tool, and what is in it. Below it, the scanner reads the [settings files](files) in force.",
        mini: ["tools", [["card", 54, 44, 228, 98, "What the tools made for this modlist", []], ["row", 64, "Synthesis.esp", { x: 60, to: 276, tag: "Synthesis" }], ["row", 81, "DynDOLOD.esp", { x: 60, to: 276, tag: "DynDOLOD" }], ["btn", 62, 120, "Look at what the tools made", true]]] }] },
      { title: "If something stops", stops: [
        ["The probe did not pass", "The step that failed says why. Nothing of yours was changed. {Remove the test mods} clears what it left, if anything."],
        ["“Another modlist's MO2 is open”", "MO2 hands every program to the MO2 that is already open. Close that one first."],
        ["There is no button for the probe", "This ModTrap was started to read only. ModTrap.exe starts it so that it may change things, once the probe has passed."],
        ["A tool ends at once", "Start it once from MO2 itself: if it fails there too, it is the tool. ModTrap's [Log](log) has what MO2 said."]] }] },

  { id: "undo", name: "Undo and get help", title: "Undo and get help",
    text: "Nothing ModTrap changes is for good. Every change is on History with its way back, your work is kept in a session, and ModTrap updates itself from a file you drop on it.",
    picture: { top: 36, high: 164, says: "Every change is written to History, Revert puts it back, and Save this session packs what is needed for help",
      boxes: [[20, 50, 190, 72, "main", "A change", ["a move, an install,", "a demaster"]], [265, 50, 190, 72, "main", "History", ["what, when, and", "where all stood"], ["1"]], [510, 50, 190, 72, "game", "Revert", ["that change goes back,", "the others stay"]], [755, 50, 185, 72, "", "Help", ["one file with all that", "is needed, cleaned"], ["2"]]],
      lines: [[[[210, 86], [265, 86]], "main"], [[[455, 86], [510, 86]], "main"], [[[605, 122], [605, 154], [115, 154], [115, 122]], "web", [360, 148, "as it was"]]],
      legend: [["main", "written down by itself"], ["web", "the way back"]] },
    parts: [{ title: "Step by step", steps: [
      { go: "history", name: "Take a change back", text: "On [History](history), newest first: {Revert} beside it. Where MO2 has to be closed for it, ModTrap says so. An uninstalled mod comes back whole, with its place in the list.",
        mini: ["history", [["row", 48, "Installed Example Mod 1.2", { to: 226 }], ["btn", 236, 47, "Revert", true], ["row", 67, "Moved Quiet Roads", { to: 226 }], ["btn", 236, 66, "Revert"], ["row", 86, "Disabled Old Lanterns", { to: 226 }], ["btn", 236, 85, "Revert"]]] },
      { go: "log", name: "Get help", text: "{Save this session} on the [Log](log) packs the log and the records of the jobs into one file to send. Your folders, your Windows name, addresses and keys are taken out, and no mod's files are in it, only the names of mods and plugins. Or [ask an agent](guide:chat) to look through the log.",
        mini: ["log", [["btn", 104, 42, "Save this session", true], ["btn", 208, 42, "Copy the log"], ["say", 56, 74, "10:02 the modlist was read", "gm-mono"], ["say", 56, 86, "10:03 the dry run is done", "gm-mono"], ["say", 56, 98, "10:04 3 plugins written", "gm-mono"]]] },
      { go: "version", name: "Update ModTrap", text: "Press the [version](version) beside ModTrap's name and drop the new release file there. The version in use is kept aside, the new one is tried, and ModTrap starts again. Your sessions and settings stay.",
        mini: ["home", [["card", 54, 42, 228, 104, "Update ModTrap", []], ["drop", 66, 62, 204, 52, "Drop a ModTrap release file here", true], ["btn", 228, 122, "Close"]]] },
      { go: "sessions", name: "Keep pieces of work apart", text: "A [session](sessions) is one piece of work on one modlist: its ticks, its log, its place on each page. It is saved as you go. Another modlist opens a session of its own.",
        mini: ["home", [["top", 206, "My session ▾", true], ["card", 168, 26, 116, 92, "Sessions", ["Example List", "Autumn clean-up", "Test profile"], "accent"]]] },
      { go: "settings", name: "Set ModTrap to your taste", text: "[Settings](settings): each switch says what it does, on and off. Those that people look for most: go ahead [without asking](setGo), run the [tools by itself](setTools), place new mods [by hand](setPlace).",
        mini: ["settings", [["row", 48, "Go ahead without asking", { tick: false }], ["row", 65, "Install a dropped mod by itself", { tick: true, on: "tick" }], ["row", 82, "Look for updates at each start", { tick: true }], ["row", 99, "Let agents use the tools", { tick: true }]]] }] },
      { title: "If something stops", stops: [
        ["“ModTrap is not answering”", "It has been closed. Start ModTrap.exe again; the page finds it by itself."],
        ["Revert is grey", "Rest the mouse on it: it says why. Usually MO2 is open: [close it](mo2) first."],
        ["The lists are not as they are in MO2", "MO2 was changed meanwhile: press {Rescan} at the [top](rescan)."]] }] },
];

// --- a guide on the page --------------------------------------------------------------------------------------------------------
function guideStep(s, n) {
  const done = s.done ? GUIDE_DONE[s.done]() : null, side = s.mini ? guideMini(s.mini[0], s.mini[1], n) : null;
  const words = [el("div", { class: "guide-step-head" }, el("span", { class: "guide-n", text: done ? "✓" : n }), el("h3", { text: s.name }), done ? el("span", { class: "gtag l-good", text: "done" }) : null),
    el("p", {}, ...guideText(s.text))];
  const code = s.code ? guide.words[s.code] : "";                          // a moment later than the rest, the first time
  if (code) words.push(el("div", { class: "chat-code guide-code" }, copyButton(code, "The line is"), el("pre", { text: code })));
  for (const t of s.more || []) words.push(el("p", { class: "dim" }, ...guideText(t)));
  if (s.go) { const b = el("button", { type: "button", class: "guide-go", text: "Show me ›", title: "Goes there, and shows it" }); b.addEventListener("click", () => guideGo(s.go)); words.push(b); }
  return el("article", { class: "card guide-step" + (done ? " done" : "") }, el("div", { class: "guide-words" }, ...words), side);
}
function guidePart(p) {
  const kids = [el("h2", { text: p.title })];
  if (p.steps) p.steps.forEach((s, i) => kids.push(guideStep(s, (p.from || 1) + i)));
  if (p.rows) kids.push(el("div", { class: "card guide-rows" }, ...p.rows.flatMap(([a, b]) => [el("b", { text: a }), el("p", {}, ...guideText(b))])));
  if (p.stops) kids.push(el("div", { class: "card guide-rows stops" }, ...p.stops.flatMap(([a, b]) => [el("b", { text: a }), el("p", {}, ...guideText(b))])));
  return el("section", { class: "guide-part" }, ...kids);
}
function guideFlow(flow) {
  const next = flow.findIndex((s) => !GUIDE_DONE[s.done]() && !s.choice);
  return el("div", { class: "guide-flow" }, ...flow.map((s, i) => {
    const done = GUIDE_DONE[s.done](), b = el("button", { type: "button", class: "guide-go", text: "Go there ›" });
    b.addEventListener("click", () => { if (s.go.startsWith("guide:")) guideOpen(s.go.slice(6)); else guideGo(s.go); });
    return el("article", { class: "guide-box" + (done ? " done" : i === next ? " next" : "") }, el("div", { class: "guide-step-head" }, el("span", { class: "guide-n", text: done ? "✓" : i + 1 }), el("span", { class: "guide-state", text: done ? "done" : i === next ? "next" : s.choice ? "if you like" : "to do" })),
      el("h3", { text: s.name }), el("p", {}, ...guideText(s.text)), b);
  }));
}
// The agent's own check: is it there, and signed in? Asked at a press only.
function guideCheck([id, name, isFound, isSigned, isOn, atInstall, atSign, atOn]) {
  const s = guideLooked(id), b = el("button", { type: "button", class: "primary", text: guide.busy ? "Looking…" : s ? "Look again now" : "Check what is done", disabled: guide.busy, title: "Looks whether " + name + " is on this PC, and asks it whether it is signed in. Nothing of your modlist is involved" });
  b.addEventListener("click", async () => {
    guide.busy = true; guideTick(false);
    try { const got = await api("/api/chat/setup", { agent: id }); guide.setup = { ...guide.setup, [id]: got }; } catch (e) { guide.setup = null; toast(e.message); }
    guide.busy = false; guideTick(false);
  });
  const line = (ok, yes, no) => el("li", { class: ok ? "good" : ok === false ? "would-needs" : "dim", text: (ok ? "✓ " : ok === false ? "✗ " : "· ") + (ok ? yes : no) });
  const on = GUIDE_DONE[isOn](), found = GUIDE_DONE[isFound](), signed = GUIDE_DONE[isSigned]();
  return el("div", { class: "card guide-check" }, el("div", { class: "card-head" }, el("h2", { text: "How far are you?" }), b),
    el("ul", {}, line(found || (s ? false : null), name + " is on this PC", s ? name + " was not found on this PC: step " + atInstall : "Is " + name + " on this PC? Press the button to look"),
      line(signed || (s && s.found ? s.signed : null), "It is signed in", s && s.found ? s.signed === false ? "It is not signed in: step " + atSign : "It did not say whether it is signed in: ask it something on Chat, and it shows" : "Is it signed in?"),
      line(on || (found && signed ? false : null), "It is switched on in ModTrap", "It is not switched on in ModTrap: step " + atOn)),
    on && found && signed ? el("p", { class: "good", text: "All set: ask away." }) : null);
}
function guideDraw() {
  const g = GUIDES.find((x) => x.id === guide.on) || GUIDES[0], box = $("guide");
  for (const b of $("guide-tabs").children) b.setAttribute("aria-pressed", b.dataset.guide === g.id ? "true" : "false");
  const marks = Object.keys(GUIDE_DONE).map((k) => GUIDE_DONE[k]());
  if (!fresh(box, JSON.stringify([g.id, marks, guide.setup, guide.busy, guide.alone, guide.words]))) return;
  const top = box.shownFor === g.id ? $("guide-pane").scrollTop : guide.tops[g.id] || 0;
  box.shownFor = g.id;
  box.replaceChildren(...[el("section", { class: "card guide-intro" }, el("h2", { text: g.title }), el("p", {}, ...guideText(g.text)), guidePicture(g.picture)),
    g.flow ? guideFlow(g.flow) : null, g.check ? guideCheck(g.check) : null,
    g.what ? el("section", { class: "guide-part" }, el("h2", { text: "What would you like to do?" }), el("div", { class: "begin" }, ...GUIDE_WHAT.map(([id, tab, words, more]) => {
      const b = el("button", { type: "button" }, tabButton(tab).querySelector(".ic").cloneNode(true), el("b", { text: words }), el("span", { text: more }));
      b.addEventListener("click", () => guideOpen(id));
      return b;
    }))) : null, ...g.parts.map(guidePart)].filter(Boolean));
  $("guide-pane").scrollTop = top;
}
async function guideWords() {
  if (guide.words.install) return;
  try { guide.words = await api("/api/guide"); guideDraw(); } catch (e) { /* asked again when the guide is next shown */ }
}
function guideOpen(id) {
  guide.on = GUIDES.some((g) => g.id === id) ? id : "start";
  if (state.tab !== "guide" && !guide.alone) showTab("guide");
  guideDraw();
  $("guide-pane").focus({ preventScroll: true });
  saveUi();
}
// The page's round, and the guide's own opening: what is done may have changed. Two things are asked for when it is shown.
async function guideTick(shown) {
  if (guide.alone ? state.status === "ready" : state.tab !== "guide" || state.status !== "ready") return;
  guideDraw();
  if (!shown || state.status !== "ready") return;
  guideWords();
  $("guide-pane").scrollTop = guide.tops[guide.on] || 0;                    // a page that was hidden forgets its place
  try { guide.d = await api("/api/home"); if ((state.settings || {}).agent_on && !chat.d) await chatPoll(); } catch (e) { return; }
  if (state.tab === "guide") guideDraw();
}
// Before a modlist is open there is no column of pages: the guide then stands in the place of the welcome.
function guideAlone(on) {
  guide.alone = !!on && state.status !== "ready";
  $("tab-guide").hidden = !(guide.alone || state.tab === "guide" && state.status === "ready");
  $("guide-back").hidden = !guide.alone;
  if (state.status !== "ready") $("welcome").hidden = guide.alone || state.status === "reading";
  if (guide.alone) { guideWords(); guideDraw(); $("guide-pane").scrollTop = guide.tops[guide.on] || 0; }
}
$("guide-tabs").append(...GUIDES.map((g) => { const b = el("button", { type: "button", text: g.name, "data-guide": g.id }); b.addEventListener("click", () => guideOpen(g.id)); return b; }));
$("guide-pane").addEventListener("scroll", () => { if ($("guide-pane").offsetParent !== null) guide.tops[guide.on] = $("guide-pane").scrollTop; }, { passive: true });
$("guide-read").addEventListener("click", () => guideAlone(true));
$("guide-back").addEventListener("click", () => guideAlone(false));
