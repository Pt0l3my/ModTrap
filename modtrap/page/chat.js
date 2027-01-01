// The Chat tab (MT111, DESIGN§63): the owner's own agent, Claude Code or Antigravity (MT137), with ModTrap's tools. Shares
// app.js's helpers. Everything an agent, a mod or a log says is put on the page as text, never as markup.
const chat = { rev: 0, epoch: null, rows: new Map(), d: null, timer: 0, busy: false, asksText: "", sideText: "", waited: 0, sending: false, opened: new Set(), files: new Map(), filesText: "", give: [], known: null, seen: null, knownMark: null, shots: [], showing: false };
const CHAT_WARNINGS = 12, CHAT_LINES = 40;                         // of an ask, what is shown at once
const CHAT_FIRST = [
  "What is ModTrap doing right now, and is anything wrong with this modlist?",
  "Read my crash logs: how many different crashes are there, and what is behind the latest one?",
  "Which SKSE plugins did not load at the last start, and why?",
  "Go through the health findings and tell me which three matter most.",
  "Write a short report on my latest crash for someone who helps me, and pack it with the crash log into a .7z.",
  "Look through ModTrap's own log for errors. Is there something in ModTrap itself to fix?",
];

// --- an agent's text, its simple markdown made into elements ---------------------------------------------------------------
function chatInline(text) {
  const out = [], rx = /(`[^`\n]+`)|(\*\*[^*\n]+(?:\*[^*\n]+)*\*\*)|(?<![\w*])(\*[^*\s][^*\n]*\*)(?![\w*])/g;
  let at = 0;
  for (const m of text.matchAll(rx)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    if (m[1]) out.push(el("code", { text: m[1].slice(1, -1) }));
    else if (m[2]) out.push(el("strong", {}, ...chatInline(m[2].slice(2, -2))));
    else out.push(el("em", {}, ...chatInline(m[3].slice(1, -1))));
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}
function chatMarkdown(text) {
  const out = [], lines = String(text).replace(/\r/g, "").split("\n");
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
  const item = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const code = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      const words = code.join("\n");
      out.push(el("div", { class: "chat-code" }, copyButton(words, "The lines are"), el("pre", { text: words })));
      continue;
    }
    if (!l.trim()) { i++; continue; }
    const h = /^(#{1,6})\s+(.*)$/.exec(l);
    if (h) { out.push(el("h3", {}, ...chatInline(h[2]))); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { out.push(el("hr")); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = cells(l), rows = [];
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) rows.push(cells(lines[i]));
      out.push(el("div", { class: "chat-table" }, el("table", { class: "plain" }, el("thead", {}, el("tr", {}, ...head.map((c) => el("th", {}, ...chatInline(c))))),
        el("tbody", {}, ...rows.map((r) => el("tr", {}, ...head.map((_c, k) => el("td", {}, ...chatInline(r[k] || "")))))))));
      continue;
    }
    if (item.test(l)) {
      const stack = [];
      while (i < lines.length && lines[i].trim()) {
        const m = item.exec(lines[i]);
        if (!m) {                                                   // a line that goes on with the entry above
          if (/^\s*```/.test(lines[i]) || !stack.length) break;
          stack[stack.length - 1].last.append(" ", ...chatInline(lines[i].trim()));
          i++;
          continue;
        }
        const deep = m[1].length;
        while (stack.length > 1 && stack[stack.length - 1].deep > deep) stack.pop();
        const li = el("li", {}, ...chatInline(m[3]));
        const now = stack[stack.length - 1];
        if (!now || deep > now.deep + 1) {
          const list = el(/\d/.test(m[2]) ? "ol" : "ul", {}, li);
          if (now) now.last.append(list); else out.push(list);
          stack.push({ deep, list, last: li });
        } else { now.list.append(li); now.last = li; }
        i++;
      }
      continue;
    }
    if (/^\s*>/.test(l)) {
      const said = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) said.push(lines[i].replace(/^\s*>\s?/, ""));
      out.push(el("blockquote", {}, ...chatInline(said.join(" "))));
      continue;
    }
    const para = [];
    for (; i < lines.length && lines[i].trim() && !/^\s*(```|#{1,6}\s|>|\|.*\|\s*$)/.test(lines[i]) && !(para.length && item.test(lines[i])); i++) para.push(lines[i].trim());
    if (!para.length) { para.push(l.trim()); i++; }
    out.push(el("p", {}, ...chatInline(para.join(" "))));
  }
  return out;
}

// --- which agent, which model, how hard it thinks (MT137, MT138): here and on AI jobs ------------------------------------------
const agentOf = (d) => d.agents.find((a) => a.id === d.who) || d.agents[0];
const chatSpeaker = (r) => (chat.speakers || {})[r.by] || "The agent";
function pickFill(pick, rows, now) {
  const key = JSON.stringify(rows), anew = pick.dataset.rows !== key;
  if (anew) { pick.dataset.rows = key; pick.replaceChildren(...rows.map(([value, text]) => el("option", { value, text }))); }
  if (anew || document.activeElement !== pick) pick.value = now;
}
// `at`: "chat" or "ai", as the three are named there.
function agentPicks(at, d) {
  chat.speakers = Object.fromEntries(d.agents.map((a) => [a.id, a.speaker]));
  const a = agentOf(d), m = a.models.find((x) => x.id === a.model) || a.models[0], usual = m.usual ? "Usual (" + d.levels[m.usual].toLowerCase() + ")" : "Usual";
  pickFill($(at + "-agent"), d.agents.map((x) => [x.id, x.name + (x.allowed ? "" : " (off)")]), d.who);
  pickFill($(at + "-model"), a.models.map((x) => [x.id, x.name + (x.note ? " (" + x.note + ")" : "")]), m.id);
  pickFill($(at + "-effort"), [["", usual], ...m.efforts.map((e) => [e, d.levels[e]])], m.efforts.includes(a.effort) ? a.effort : "");
  $(at + "-effort").disabled = !m.efforts.length;
  chat.terms = (d.agents.find((x) => x.terms) || {}).terms || "";
}
// What an agent reads goes to its maker: each is switched on for itself, with that said first, in the words of the card on
// the Chat page. `take`: it answers in the Chat from now on. True, if it may read here now.
async function agentAllow(a, take) {
  if (!a.allowed) {
    const said = $("what-" + a.id).cloneNode(true);
    said.removeAttribute("id");
    if (!await modalBox("Switch " + a.name + " on?", { yes: "Switch it on", no: "Not now", careful: true, wide: true, nodes: [said] })) return false;
  }
  return agentConnect(a.id, take);
}
async function agentConnect(id, take) {
  try { state.settings = (await api("/api/chat/connect", { agent: id, take })).settings; renderSettings(); return true; } catch (e) { toast(e.message); return false; }
}
// Google's own terms, from the card and from the box alike. The page holds no address: it comes from ModTrap.
document.addEventListener("click", (ev) => { if (chat.terms && ev.target.closest && ev.target.closest(".agy-terms")) openTab(chat.terms); });
// The three picks at one place. `now`: what they were drawn from; `choose`: hands on what was chosen; `look`: draws it anew.
function agentPicksWork(at, take, now, choose, look) {
  $(at + "-agent").addEventListener("change", async (ev) => {
    const d = now(), a = d && d.agents.find((x) => x.id === ev.target.value);
    if (a && (a.allowed || await agentAllow(a, take))) await choose({ agent: a.id });
    if (d) ev.target.value = now().who;
    ev.target.blur();
    look();
  });
  $(at + "-model").addEventListener("change", async (ev) => { await choose({ model: ev.target.value }); ev.target.blur(); look(); });
  $(at + "-effort").addEventListener("change", async (ev) => { await choose({ effort: ev.target.value }); ev.target.blur(); look(); });
}

// --- the conversation ------------------------------------------------------------------------------------------------------
function chatRow(r) {
  if (r.who === "tool")
    return el("div", { class: "chat-tool" + (r.bad ? " bad" : "") + (r.going ? " going" : ""), title: r.text || "" }, el("span", { class: r.going ? "spinner small" : "chat-mark", "aria-hidden": "true", text: r.going ? "" : r.bad ? "×" : "✓" }),
      el("span", { text: chatSpeaker(r) + " " + r.tool }), r.given ? el("span", { class: "dim mono", text: r.given }) : null, r.bad && r.text ? el("span", { class: "chat-why", text: r.text }) : null);
  if (r.who === "file") return el("div", { class: "chat-files" }, r.text ? el("p", { text: r.text }) : null, ...r.files.map((f) => chatFile(f)), chatSwept(r.swept));
  if (r.who === "note" || r.who === "asked") return el("div", { class: "chat-note" + (r.bad ? " bad" : ""), text: r.text });
  const mine = r.who === "you";
  return el("div", { class: "chat-said " + (mine ? "you" : "agent") }, el("div", { class: "chat-who", text: (mine ? "You" : chatSpeaker(r)) + (r.t ? " · " + r.t : "") }),
    r.text ? el("div", { class: "chat-text" }, ...(mine ? [el("p", { class: "chat-plain", text: r.text })] : chatMarkdown(r.text))) : null,
    mine && r.files ? el("div", { class: "chat-with" }, ...r.files.map((f) => chatFile(f, false, true))) : null,
    mine && r.sent ? el("details", { class: "chat-sent" }, el("summary", { text: "Private parts were taken out before it was sent" }), el("p", { class: "chat-plain", text: r.sent })) : null);
}

// What the sweep of the files came to before they were shown (MT136).
function chatSwept(s) {
  if (!s) return null;
  const words = s.taken ? plural(s.taken, "private part") + (s.taken === 1 ? " was" : " were") + " taken out of them." : "Swept for private parts: none found.";
  return s.maybe.length ? el("details", { class: "chat-sent" }, el("summary", { text: words + " " + plural(s.maybe.length, "spot") + (s.maybe.length === 1 ? " is" : " are") + " for you to look at before you pass them on" }), el("ul", {}, ...s.maybe.map((x) => el("li", { text: x }))))
    : el("p", { class: "dim small", text: words });
}

// --- the files the agent made (MT125) -------------------------------------------------------------------------------------------
const fileSize = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const fileKind = (name) => { const e = name.includes(".") ? name.split(".").pop() : ""; return e && e.length <= 6 ? e : "text"; };
// One file as it is now, on the card in the talk (as it was when it was shared: f) and in the list beside it. `given`: it
// is one the owner gave the agent (MT127), which they have themselves; so there is nothing to save.
function chatFile(f, listed, given) {
  const now = ((chat.d || {})[given ? "given" : "files"] || []).find((x) => x.name === f.name), kind = fileKind(f.name);
  const row = el("div", { class: "chat-file" + (now ? "" : " gone") }, el("span", { class: "chat-kind", "aria-hidden": "true", text: kind }),
    el("span", { class: "chat-name" }, el("span", { text: f.name }), el("span", { class: "dim small", text: !now ? "deleted since" : fileSize(now.size) + (!listed && now.when !== f.when ? ", written again since it was shared" : "") })));
  if (!now) return row;
  const save = el("button", { type: "button", class: listed ? "" : "primary", text: "Save", "aria-label": "Save " + f.name }), look = el("button", { type: "button", text: "Look inside", "aria-label": "Look inside " + f.name });
  save.addEventListener("click", async () => {
    save.disabled = true;
    try { await fetchFile("/api/chat/file?name=" + encodeURIComponent(f.name), f.name); toast(f.name + " is in your browser's downloads."); } catch (e) { toast(e.message); }
    save.disabled = false;
  });
  look.addEventListener("click", () => chatFileLook(f.name, given));
  row.append(...(given ? [look] : [look, save]));
  if (listed) {
    const drop = el("button", { type: "button", text: "Delete", "aria-label": "Delete " + f.name });
    drop.addEventListener("click", async () => {
      if (!await confirmBox(given ? "Delete ModTrap's copy of “" + f.name + "”, which you gave the agent? Your own file stays where it is. The agent can no longer open it; what it has read stays in the talk." : "Delete “" + f.name + "”, which the agent made? A copy you saved stays.", "Delete it", "Keep it")) return;
      try { await api("/api/chat/files/delete", { name: f.name, given: !!given }); } catch (e) { toast(e.message); }
      chatPoll();
    });
    row.append(drop);
  }
  return row;
}
const chatFileText = (name, d) => [/\.md$/i.test(name) ? el("div", { class: "chat-text chat-look" }, ...chatMarkdown(d.text)) : el("pre", { class: "terminal chat-look", text: d.text || "(empty)" }),
  d.cut ? el("p", { class: "dim", text: "This is its beginning: save it to have all of it." }) : el("div", { class: "actions" }, copyButton(d.text, "The text is"))];
// One file of an archive, unpacked for the page when it is opened.
function chatFileInside(name, x, given) {
  const box = el("details", {}, el("summary", {}, el("span", { class: "mono", text: x.name }), " ", el("span", { class: "dim small", text: fileSize(x.size) })));
  let asked = false;
  box.addEventListener("toggle", async () => {
    if (!box.open || asked) return;
    asked = true;
    try { box.append(...chatFileText(x.name, await api("/api/chat/files/look", { name, inside: x.name, given: !!given }))); } catch (e) { box.append(el("p", { class: "would-needs", text: e.message })); }
  });
  return box;
}
async function chatFileLook(name, given) {
  try {
    const d = await api("/api/chat/files/look", { name, given: !!given });
    if (d.picture) {
      await modalBox(d.name, { yes: "Close", only: true, wide: true, nodes: [el("p", { class: "dim", text: "This is what the agent gets to see: the picture as you gave it." }), el("div", { class: "chat-shotbox" }, el("img", { class: "chat-shot still", src: d.picture, alt: d.name }))] });
      return;
    }
    const nodes = d.holds
      ? [el("p", { class: "dim", text: plural(d.in_all, "file") + " in it, " + fileSize(d.size) + " packed. Press one to read it." }), el("div", { class: "chat-holds" }, ...d.holds.map((x) => chatFileInside(d.name, x, given))),
        d.in_all > d.holds.length ? el("p", { class: "dim", text: "And " + (d.in_all - d.holds.length) + " more." }) : null]
      : chatFileText(d.name, d);
    if (given) nodes.unshift(el("p", { class: "dim", text: "This is what the agent gets to read: private parts are taken out by rules, and of a crash log the part that describes your PC." }));
    await modalBox(d.name, { yes: "Close", only: true, inner: true, nodes: nodes.filter(Boolean), wide: true });
  } catch (e) { toast(e.message); }
}
function chatFilesSide(files, given) {
  if (!files.length) return null;
  const what = given ? "given" : "files";
  const box = el("details", { class: "chat-more" }, el("summary", { text: (given ? "Files you gave the agent: " : "Files the agent made: ") + files.length }), ...files.map((f) => chatFile(f, true, given)),
    el("p", { class: "dim small", text: given ? "These are ModTrap's copies, kept with this modlist until you delete them. An agent can read them in a new chat too." : "They stay in ModTrap's own folder, with this modlist, until you delete them. Your folders, your Windows name, addresses and keys were taken out by rules, and rules can miss one: look through a file before you send it to anyone." }));
  if (files.length > 1) {
    const all = el("button", { type: "button", text: "Delete all of them" });
    all.addEventListener("click", async () => {
      if (!await confirmBox(given ? "Delete ModTrap's copies of all " + files.length + " files you gave the agent for this modlist? Your own files stay where they are." : "Delete all " + files.length + " files the agent made for this modlist? Copies you saved stay.", "Delete them", "Keep them")) return;
      try { await api("/api/chat/files/delete", { all: true, given: !!given }); } catch (e) { toast(e.message); }
      chatPoll();
    });
    box.append(el("div", { class: "actions chat-wrap" }, all));
  }
  box.open = chat.opened.has(what);
  box.addEventListener("toggle", () => { if (box.open) chat.opened.add(what); else chat.opened.delete(what); });
  return box;
}

// --- the files the owner gives (MT127): dropped anywhere on this page, pasted, or picked ---------------------------------------
const GIVE_MOST = 200 * 1024 * 1024, GIVE_WITH = 20;               // as shelf.py and chat.py have them
function chatGive(files) {
  if (!(state.settings || {}).agent_on) { toast("Switch an agent on here first, then give it the file again. To install a mod, drop it on the Installer tool."); return; }
  if (chat.give.length + files.length > GIVE_WITH) toast("At most " + GIVE_WITH + " files go with one message. Pack many into a .zip or .7z: the agent can read inside it.");
  for (const f of files.slice(0, Math.max(0, GIVE_WITH - chat.give.length))) {
    if (isPicture(f)) chat.shots.push(f); else chatGiveOne(f, f.name, "");
  }
  $("chat-input").focus();
  chatShots();
}
function chatGiveOne(f, called, wrong) {
  const g = { name: called, size: f.size, state: "sending", pct: 0, why: "", fresh: false, x: null };
  chat.give.push(g);
  const failed = (why) => { g.state = "failed"; g.why = why.replace("“" + g.name.slice(0, 80) + "” ", "it "); chatGiven(); };
  if (wrong) return failed(wrong);
  if (!f.size) return failed("it is empty");
  if (f.size > GIVE_MOST) return failed("it is larger than " + fileSize(GIVE_MOST) + ", the most an agent can be given in one file");
  const x = g.x = new XMLHttpRequest();
  x.open("POST", "/api/chat/give?name=" + encodeURIComponent(called) + (f.shown ? "&shown=1&agent=" + encodeURIComponent(f.shown) : ""));
  x.setRequestHeader("X-ModTrap-Token", TOKEN);
  x.setRequestHeader("Content-Type", "application/octet-stream");
  x.upload.onprogress = (ev) => { const pct = ev.lengthComputable ? Math.floor(100 * ev.loaded / ev.total) : 0; if (pct !== g.pct) { g.pct = pct; chatGiven(); } };
  x.onload = () => {
    let d = {};
    try { d = JSON.parse(x.responseText); } catch (e) { /* no answer to read */ }
    if (x.status !== 200) return failed(d.error || "it was not accepted (" + x.status + ")");
    if (chat.give.some((o) => o !== g && o.state === "ready" && o.name === d.name)) { chat.give = chat.give.filter((o) => o !== g); toast("“" + d.name + "” is with this message already."); }
    Object.assign(g, { state: "ready", name: d.name, size: d.size, fresh: d.fresh });
    chatGiven();
    chatPoll();
  };
  x.onerror = () => failed("it did not reach ModTrap");
  x.send(f);
  chatGiven();
}

// --- pictures (MT128): nothing in one can be taken out by a rule, so each is shown first, and goes only as it was shown --------
const isPicture = (f) => /^image\/(?!svg)/.test(f.type) || /\.(png|jpe?g|webp|gif|bmp|avif|tiff?|tga|dds|heic)$/i.test(f.name);
const SHOT_SIDE = 2576, SHOT_PNG = 2 * 1024 * 1024, SHOT_MOST = 4 * 1024 * 1024;      // the side: the most any of the models looks at. The last: as shelf.py has it
// Some browsers can be set to give a page noise in place of what it drew: then nothing drawn here could be given.
function canDraw() {
  const c = el("canvas", { width: "4", height: "4" }), g = c.getContext("2d");
  g.fillStyle = "#336699";
  g.fillRect(0, 0, 4, 4);
  const d = g.getImageData(0, 0, 4, 4).data;
  return [0x33, 0x66, 0x99].every((v, i) => [0, 20, 40, 60].every((at) => Math.abs(d[at + i] - v) < 9));
}
async function chatShots() {
  if (chat.showing) return;
  chat.showing = true;
  while (chat.shots.length) {
    const f = chat.shots.shift();
    try { await chatShot(f); } catch (e) { chatGiveOne(f, f.name, "it is a picture that could not be drawn here (" + e.message + ")"); }
  }
  chat.showing = false;
}
async function chatShot(f) {
  let pic = null;
  try { pic = await createImageBitmap(f); } catch (e) { return chatGiveOne(f, f.name, "it is a picture your browser cannot open. Save it as .png or .jpg first"); }
  if (!canDraw()) return chatGiveOne(f, f.name, "your browser is set to hide drawn pictures from pages (in Firefox: privacy.resistFingerprinting), so ModTrap cannot prepare it");
  const small = Math.min(1, SHOT_SIDE / Math.max(pic.width, pic.height)), size = [pic.width, pic.height].map((n) => String(Math.max(1, Math.round(n * small))));
  const c = el("canvas", { class: "chat-shot", width: size[0], height: size[1], role: "img", "aria-label": "The picture " + f.name }), g = c.getContext("2d"), hidden = [];
  const draw = (more) => {
    g.fillStyle = "#fff";
    g.fillRect(0, 0, c.width, c.height);
    g.imageSmoothingQuality = "high";
    g.drawImage(pic, 0, 0, c.width, c.height);
    g.fillStyle = "#000";
    for (const r of [...hidden, more].filter(Boolean)) g.fillRect(...r);
  };
  draw();
  // Dragged over, a part is painted black in the picture itself.
  let from = null;
  const at = (ev) => { const b = c.getBoundingClientRect(); return [Math.min(c.width, Math.max(0, (ev.clientX - b.left) * c.width / b.width)), Math.min(c.height, Math.max(0, (ev.clientY - b.top) * c.height / b.height))]; };
  const part = (ev) => { const to = at(ev); return [Math.floor(Math.min(from[0], to[0])), Math.floor(Math.min(from[1], to[1])), Math.ceil(Math.abs(to[0] - from[0])) + 1, Math.ceil(Math.abs(to[1] - from[1])) + 1]; };
  const undo = el("button", { type: "button", text: "Take the last black part back", disabled: true });
  c.addEventListener("pointerdown", (ev) => { if (ev.button) return; ev.preventDefault(); from = at(ev); c.setPointerCapture(ev.pointerId); });
  c.addEventListener("pointermove", (ev) => { if (from) draw(part(ev)); });
  c.addEventListener("pointerup", (ev) => { if (!from) return; const r = part(ev); from = null; if (r[2] > 4 && r[3] > 4) hidden.push(r); undo.disabled = !hidden.length; draw(); });
  c.addEventListener("pointercancel", () => { from = null; draw(); });
  undo.addEventListener("click", () => { hidden.pop(); undo.disabled = !hidden.length; draw(); });
  const who = agentOf(chat.d);                            // it goes to this one alone, whoever is chosen later
  const yes = await modalBox("Give " + who.speaker + " this picture?", { yes: "Give this picture", no: "Don't give it", careful: true, inner: true, wide: true, nodes: [
    el("p", { text: "It goes to " + who.maker + " just as you see it, with your next message, and no other agent gets to see it. ModTrap cannot take private parts out of a picture as it does out of a text: look for your name, folders, addresses and other windows. Drag over a part to black it out." }),
    el("div", { class: "chat-shotbox" }, c), el("p", { class: "dim small", text: f.name + ", " + size.join(" × ") + ". What a picture file holds besides, such as when, where and with what it was made, is left out." }), el("div", { class: "actions" }, undo)] });
  if (!yes) { pic.close(); return; }
  from = null;
  draw();
  const made = (kind, q) => new Promise((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error("the browser gave no picture"))), kind, q));
  let out = await made("image/png");
  for (const q of [0.92, 0.8, 0.6]) { if (out.size <= (out.type === "image/png" ? SHOT_PNG : SHOT_MOST)) break; out = await made("image/jpeg", q); }
  pic.close();
  out.shown = who.id;
  chatGiveOne(out, (f.name.replace(/\.[^.]*$/, "") || "picture") + (out.type === "image/png" ? ".png" : ".jpg"), "");
}

// The files that go with the next message, above the box it is written in.
function chatGiven() {
  const box = $("chat-give");
  box.hidden = !chat.give.length;
  box.replaceChildren(...chat.give.map((g) => {
    const off = el("button", { type: "button", class: "chat-off", text: "×", "aria-label": "Take " + g.name + " off this message", title: "Take it off this message" });
    off.addEventListener("click", async () => {
      chat.give = chat.give.filter((o) => o !== g);
      if (g.state === "sending" && g.x) g.x.abort();
      chatGiven();
      if (g.state === "ready" && g.fresh) { try { await api("/api/chat/files/delete", { name: g.name, given: true }); } catch (e) { /* it stays in the list beside the talk */ } chatPoll(); }
    });
    const name = g.state === "ready" ? el("button", { type: "button", class: "link", text: g.name, title: "See what the agent gets to read" }) : el("span", { text: g.name });
    if (g.state === "ready") name.addEventListener("click", () => chatFileLook(g.name, true));
    return el("div", { class: "chat-chip" + (g.state === "failed" ? " bad" : "") }, el("span", { class: "chat-kind", "aria-hidden": "true", text: fileKind(g.name) }),
      el("span", { class: "chat-name" }, name, el("span", { class: g.state === "failed" ? "chat-why small" : "dim small", text: g.state === "failed" ? "Not given: " + g.why + "." : g.state === "sending" ? "arriving, " + g.pct + "%" : fileSize(g.size) })), off);
  }));
  chatCanSend();
}
const chatCanSend = () => { $("chat-send").disabled = !(chat.d && chat.d.ready) || chat.sending || chat.give.some((g) => g.state === "sending"); };
// What is dropped while this tab is open is for the agent. The modlist's own folder still opens the modlist, as everywhere.
function chatDropped(ev) {
  const dt = ev.dataTransfer, items = dt && dt.items ? Array.from(dt.items).filter((i) => i.kind === "file") : [];
  const entries = items.map((i) => (i.webkitGetAsEntry ? i.webkitGetAsEntry() : null)), files = Array.from((dt && dt.files) || []);
  const dirs = entries.filter((e) => e && e.isDirectory);
  const singles = entries.some(Boolean) ? files.filter((f, i) => !(entries[i] && entries[i].isDirectory)) : files;
  const folder = () => toast("A folder cannot be given to an agent: drop the files themselves, or pack the folder into a .zip or .7z.");
  if (dirs.length === 1 && !singles.length) dirs[0].getFile("ModOrganizer.ini", {}, (fe) => fe.file((f) => giveIni(dirs[0].name, f), folder), folder);
  else if (dirs.length) folder();
  if (singles.length) chatGive(singles);
}
async function chatPoll() {
  if (chat.busy || state.quit) return;
  chat.busy = true;
  clearTimeout(chat.timer);
  try {
    let d = await call("/api/chat?after=" + chat.rev);
    if (d.epoch !== chat.epoch) {                                   // another session's chat, or a new one: from its beginning
      if (chat.rev) d = await call("/api/chat?after=0");
      chat.epoch = d.epoch;
      chat.rows.clear();
      chat.files.clear();
      if (chat.give.length) { chat.give = chat.give.filter((g) => g.state !== "ready" || d.given.some((x) => x.name === g.name)); chatGiven(); }
      $("chat-rows").replaceChildren();
    }
    chat.rev = d.rev;
    chat.d = d;
    chatShow(d);
  } catch (e) { $("chat-state").textContent = e.message; }
  chat.busy = false;
  // While the agent writes, the tab asks for itself; else ModTrap's own round says when there is something new.
  if (chat.d && (chat.d.going || chat.d.waiting) && state.tab === "chat" && !state.quit) chat.timer = setTimeout(chatPoll, 450);
}
function chatShow(d) {
  const box = $("chat-rows"), low = box.scrollHeight - box.scrollTop - box.clientHeight < 60, a = agentOf(d);
  agentPicks("chat", d);                                            // first: the rows name who spoke
  $("chat-name").textContent = d.on ? a.name : "Chat";
  $("chat-welcome").hidden = d.on;
  $("chat-talk").hidden = !d.on;
  for (const id of ["chat-model-box", "chat-web-box", "chat-new", "chat-off"]) $(id).hidden = !d.on;
  for (const r of d.rows) {
    const e = chatRow(r), was = chat.rows.get(r.id);
    if (was) was.replaceWith(e); else box.append(e);
    chat.rows.set(r.id, e);
    if (r.files) chat.files.set(r.id, r);
  }
  const files = JSON.stringify([d.files, d.given]);
  if (files !== chat.filesText) {                                   // a card tells what the file is now
    chat.filesText = files;
    for (const [id, r] of chat.files) { const e = chatRow(r); chat.rows.get(id).replaceWith(e); chat.rows.set(id, e); }
  }
  const empty = d.on && !chat.rows.size;
  $("chat-first").hidden = !empty;
  $("chat-state").textContent = !d.on ? "off" : !a.allowed ? "is not switched on" : !d.ready ? "was not found" : d.going ? (d.waiting ? "waits for your answer below" : "is at work…") : "ready";
  $("chat-missing").hidden = !d.on || d.ready;
  $("chat-missing-why").textContent = d.why || "";
  $("chat-look").hidden = !a.allowed;
  $("chat-allow").hidden = a.allowed;
  $("chat-allow").textContent = "Switch " + a.name + " on…";
  $("chat-send").hidden = d.going;
  chatCanSend();
  $("chat-stop").hidden = !d.going;
  $("chat-web").checked = d.web;
  chatAsks(d);
  chatSide(d);
  if (low) box.scrollTop = box.scrollHeight;
}

// --- what waits for the owner ------------------------------------------------------------------------------------------------
const ASK_WORDS = { answered: "you answered", allowed: "you allowed it: it is being done", refused: "you refused", late: "nobody answered: nothing was done", left: "the agent gave up waiting: nothing was done", stopped: "stopped: nothing was done", done: "done", failed: "allowed, but it did not work" };
// An Allow, here and in the box that comes up on any page (mission.js). `after`: what to do once it is answered.
function askAllow(a, after) {
  const blocked = a.lists && mo2Open();
  const yes = el("button", { type: "button", class: "primary", text: a.button, disabled: blocked }), no = el("button", { type: "button", text: "Refuse" });
  const say = async (allow) => {
    yes.disabled = no.disabled = true;
    try { await api("/api/asks/allow", { id: a.id, allow }); } catch (e) { toast(e.message); }
    after();
  };
  yes.addEventListener("click", () => say(true));
  no.addEventListener("click", () => say(false));
  // An Allow covers all of it: what does not fit is behind a line that says how much it is, and opens.
  const bad = a.warnings.filter((w) => w.level === "bad").length, warning = (w) => el("p", { class: w.level === "bad" ? "badnum" : "would-needs", text: w.text });
  const later = a.warnings.slice(CHAT_WARNINGS), laterBad = later.filter((w) => w.level === "bad").length;
  const rest = (id, words, nodes) => {
    const d = el("details", { class: "chat-rest" }, el("summary", { text: words }), ...nodes);
    d.open = chat.opened.has(a.id + id);
    d.addEventListener("toggle", () => { if (d.open) chat.opened.add(a.id + id); else chat.opened.delete(a.id + id); });
    return d;
  };
  return el("div", { class: "card warn chat-ask", role: "alert" }, el("h2", { text: a.title + "?" }),
    later.length ? el("p", { class: bad ? "badnum" : "would-needs", text: plural(a.warnings.length, "warning") + (bad ? ", " + bad + " of them serious" : "") + ":" }) : null,
    ...a.warnings.slice(0, CHAT_WARNINGS).map(warning),
    later.length ? rest("w", "Show the other " + plural(later.length, "warning") + (laterBad ? " (" + laterBad + " serious)" : ""), later.map(warning)) : null,
    el("ul", {}, ...a.lines.slice(0, CHAT_LINES).map((x) => el("li", { text: x }))),
    a.lines.length > CHAT_LINES ? rest("l", "Show the other " + plural(a.lines.length - CHAT_LINES, "line") + ": the whole list is what you allow", [el("ul", {}, ...a.lines.slice(CHAT_LINES).map((x) => el("li", { text: x })))]) : null,
    a.why ? el("p", { class: "dim" }, "The agent's reason: ", el("em", { text: a.why })) : null,
    blocked ? el("p", { class: "would-needs", text: "MO2 is open on this modlist: close it first (the chip above does that)." }) : null,
    el("div", { class: "actions" }, yes, no));
}
function chatAsks(d) {
  const now = d.asks.filter((a) => a.state === "waiting"), last = d.asks.filter((a) => a.state !== "waiting" && a.kind === "allow").slice(-1);       // a question and its answer stand in the conversation
  const text = JSON.stringify([now, last, mo2Open()]), box = $("chat-asks");
  if (state.tab !== "chat" || text === chat.asksText && box.querySelectorAll(".chat-ask").length === now.length) return;      // the box on another page has them then
  chat.asksText = text;
  askPut(box, [...now.map((a) => askNode(a, asksAgain)), ...(now.length ? [] : last.map((a) => el("p", { class: "dim small", text: a.title + ": " + ASK_WORDS[a.state] + (a.result ? ". " + a.result : "") })))]);
}

// --- beside the conversation: a change to ModTrap, what the agents keep in mind, the owner's own window -----------------------------------
function chatSide(d) {
  const text = JSON.stringify([d.on, d.workshop, d.notes, d.package, d.going, d.known, d.files, d.given]);
  if (text === chat.sideText) return;
  chat.sideText = text;
  const parts = [], w = d.workshop;
  if (w) {
    const see = el("button", { type: "button", text: "See the change" }), copy = el("button", { type: "button", text: "Copy the change" }), drop = el("button", { type: "button", text: "Discard it" });
    const put = el("button", { type: "button", class: "primary", text: "Put it in place…", disabled: !!w.faults.length || w.stale || d.going });
    see.addEventListener("click", async () => {
      try { await modalBox("What the agent changed in its copy of ModTrap", { yes: "Close", only: true, nodes: [chatDiff((await api("/api/chat/work/diff", {})).diff)], wide: true }); } catch (e) { toast(e.message); }
    });
    copy.addEventListener("click", async () => { try { await copyText((await api("/api/chat/work/diff", {})).diff, "The change is"); } catch (e) { toast(e.message); } });
    drop.addEventListener("click", async () => {
      if (!await confirmBox("Discard the agent's change to ModTrap? The ModTrap you use is not touched by this.", "Discard it", "Keep it")) return;
      try { await api("/api/chat/work/discard", {}); } catch (e) { toast(e.message); }
      chatPoll();
    });
    put.addEventListener("click", async () => {
      if (!await confirmBox("Put this change into the ModTrap you use?\n\nIt is code an agent wrote, and it runs with everything ModTrap may do on this PC. Look at the change first; if anything in it is not clear to you, ask the agent, or hand the change to whoever looks after ModTrap instead.\n\nModTrap keeps the version you have aside, checks that the new one starts, puts the old one back if it does not, and starts again.", "Put it in place", "Not now")) return;
      try { await api("/api/chat/work/apply", {}); toast("ModTrap starts again with the change in it."); } catch (e) { toast(e.message); }
    });
    parts.push(el("div", { class: "card warn" }, el("h2", { text: "A change to ModTrap itself" }),
      el("p", { class: "dim", text: "The agent wrote it in a copy, made from version " + w.from + ". The ModTrap you use is as it was." }),
      el("ul", {}, ...w.files.map((f) => el("li", {}, el("span", { class: "mono", text: f.file }), " " + f.what))),
      w.guards.length ? el("p", { class: "would-needs", text: "It touches parts that keep your modlist and your privacy safe: " + w.guards.join(", ") + "." }) : null,
      w.sends.length ? el("div", {}, el("p", { class: "badnum", text: "It holds lines that could send something out of this PC. Look at them before you put it in place:" }), el("ul", {}, ...w.sends.map((x) => el("li", { class: "mono", text: x })))) : null,
      w.faults.length ? el("p", { class: "badnum", text: "It does not compile yet: " + w.faults[0] }) : null,
      w.stale ? el("p", { class: "would-needs", text: "ModTrap was updated since: this change is to be made anew." }) : null,
      el("div", { class: "actions chat-wrap" }, see, copy, d.package ? put : null, drop),
      d.package ? null : el("p", { class: "dim small", text: "This ModTrap runs from its source folder, so the change is copied and applied there." })));
  }
  parts.push(chatFilesSide(d.given, true), chatFilesSide(d.files, false));
  parts.push(el("details", { class: "chat-more" }, el("summary", { text: "What an agent can see and do here" }),
    el("ul", {}, el("li", { text: "It reads, through ModTrap: the modlist, its plugins and records, settings files of mods, ModTrap's log and history, Skyrim's crash, SKSE and Papyrus logs, MO2's logs, and which plugins your saves need. And the files you give it: drop them on this page." }),
      el("li", { text: "Your folders' paths, your Windows name, this PC's name, e-mail and internet addresses, keys, passwords and the words you name under “Your privacy” are taken out before anything is given to it, and out of what you write. Names of mods and plugins stay, but for your own name in them. Rules do this: they catch the usual forms, not every one there could be." }),
      el("li", { text: "It changes nothing by itself. Enabling, moving, installing, a demaster, a tool's start, a look at a site: all of it is shown to you first and waits for your Allow." }),
      el("li", { text: "It writes three things of ModTrap's own, all shown here: files it makes for you (reports, copies of logs, .zip and .7z archives of them), what it keeps in mind about this modlist, and the known crashes. It is told to keep nothing private about you in them, and to sweep them before it shows them to you. None of them is sent anywhere." }),
      el("li", { text: "It has no other tools: it cannot open other files on this PC, run commands, or send anything anywhere. What it reads goes to its maker, and nowhere else. On the web it can look mods up through ModTrap, once you allowed that, and search if you tick it above." }))));
  parts.push(chatKnown(d));
  if (d.notes) {
    const clear = el("button", { type: "button", text: "Clear these" });
    clear.addEventListener("click", async () => {
      if (!await confirmBox("Clear what the agents keep in mind about this modlist?", "Clear", "Keep")) return;
      try { await api("/api/chat/notes/clear", {}); } catch (e) { toast(e.message); }
      chatPoll();
    });
    parts.push(el("details", { class: "chat-more" }, el("summary", { text: "What the agents keep in mind about this modlist" }), el("div", { class: "chat-text small" }, ...chatMarkdown(d.notes)), clear));
  }
  const line = el("button", { type: "button", text: "Copy the command" });
  line.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText((await api("/api/chat/terminal", {})).command); toast("Copied. It holds this PC's folders: paste it in your own terminal only."); } catch (e) { toast(e.message); }
  });
  parts.push(el("details", { class: "chat-more" }, el("summary", { text: "Use the same tools in your own Claude Code window" }),
    el("p", { class: "dim", text: "One command, pasted once into a terminal, gives the Claude Code you use there ModTrap's tools too, while ModTrap is running. What acts still waits here for your Allow. A Claude Code with its own leave to run commands can do more on this PC than this chat can; that leave is yours to give there. There is no such command for Antigravity: here on this page it gets ModTrap's tools alone, in its own window it would keep its others." }), line));
  $("chat-beside").replaceChildren(...parts.filter(Boolean));
}

// --- the owner's privacy (MT136): words that are never handed on, and the sweep ------------------------------------------------
// Drawn once and left standing, so that nothing that goes on beside it takes away what is being typed here.
function sweepShown(got, again) {
  const spot = (x) => el("li", {}, el("span", { class: "dim", text: x.where + (x.line ? ", line " + x.line : "") + ": " }), x.kind + ", ", el("span", { class: "mono", text: x.shown }), x.taken_out ? el("span", { class: "good", text: " taken out" }) : null);
  const more = (shown, all) => (all > shown ? el("p", { class: "dim small", text: "And " + (all - shown) + " more." }) : null), still = got.still_there;
  const fix = el("button", { type: "button", class: "primary", text: "Take them out" });
  fix.addEventListener("click", () => again(true));
  return [el("p", { class: still ? "badnum" : "good", text: still ? plural(still, "private part") + (still === 1 ? " stands" : " stand") + " in what the agents keep:" : got.taken_out ? plural(got.taken_out, "private part") + (got.taken_out === 1 ? " was" : " were") + " taken out." : "Nothing private was found in " + plural(got.looked_at, "place") + "." }),
    got.private.length ? el("ul", { class: "sweep-list" }, ...got.private.map(spot)) : null, more(got.private.length, got.private_in_all),
    got.trouble ? el("p", { class: "would-needs", text: "Could not be taken out: " + got.trouble.join("; ") + "." }) : null,
    got.maybe.length ? el("details", { class: "chat-rest" }, el("summary", { text: plural(got.maybe_in_all, "spot") + " that could be private: only you can say" }), el("ul", { class: "sweep-list" }, ...got.maybe.map(spot)), more(got.maybe.length, got.maybe_in_all)) : null,
    still && !got.trouble ? el("div", { class: "actions" }, fix) : null];
}
function chatPrivacy() {
  const words = el("textarea", { id: "private-words", rows: "4", maxlength: "20000", spellcheck: "false", autocomplete: "off", placeholder: "One on each line", "aria-label": "Words no agent may ever read, one on each line" }), name = el("p", { class: "dim small" }), got = el("div", { "aria-live": "polite" });
  const keep = el("button", { type: "button", class: "primary", text: "Keep these words" }), now = el("button", { type: "button", id: "sweep-now", text: "Sweep now" });
  const show = (d) => { words.value = d.words.join("\n"); name.textContent = d.name ? "Your full name, as Windows has it, is taken out without being named here." : "Windows has no full name of yours: name it here, if it must never be read."; };
  keep.addEventListener("click", async () => {
    keep.disabled = true;
    try { show(await api("/api/chat/private/keep", { words: words.value.split("\n").map((w) => w.trim()).filter(Boolean) })); toast("Kept. They are taken out of whatever an agent reads from now on. Press “Sweep now” for what was written before."); } catch (e) { toast(e.message); }
    keep.disabled = false;
  });
  const look = async (fix) => {
    now.disabled = true;
    now.textContent = "Looking…";
    try { got.replaceChildren(...sweepShown(await api("/api/chat/sweep", { fix: !!fix }), look).filter(Boolean)); } catch (e) { got.replaceChildren(el("p", { class: "would-needs", text: e.message })); }
    now.disabled = false;
    now.textContent = "Sweep now";
    chatPoll();
  };
  now.addEventListener("click", () => look(false));
  const box = el("details", { id: "privacy-box", class: "chat-more" }, el("summary", { text: "Your privacy" }),
    el("p", { class: "dim", text: "Is there something no agent may ever read or write down: a name, a street, a friend, a name you use online? Write it here. ModTrap takes these words out of whatever an agent gets to read, and out of what it writes. The list stays on this PC, and no agent can see it." }),
    words, name, el("div", { class: "actions" }, keep),
    el("p", { class: "dim", text: "The sweep goes through everything the agents keep here: the files they made, also inside archives, their notes, the known crashes, the job in hand, and a change to ModTrap. The agents are told to run it themselves, and no file is shown to you before it ran." }),
    el("div", { class: "actions" }, now), got);
  let read = false;
  box.addEventListener("toggle", async () => {
    if (!box.open || read) return;
    read = true;
    try { show(await api("/api/chat/private", {})); } catch (e) { read = false; name.textContent = e.message; }
  });
  $("chat-privacy").replaceChildren(box);
}
const KNOWN_NONE = "None yet. When you and the agent find out what a crash was, the agent puts it here with what fixed it. The list holds for every modlist on this PC and stays on it; a later crash of the same kind is then recognised.";
// The known crashes (MT119): what a crash was and what fixed it, for every modlist on this PC. The entries are asked for
// when the list is opened, and how often each is in this modlist's crash logs after that: many logs take a while.
function chatKnown(d) {
  const k = d.known, body = el("div", { class: "chat-known" });
  const box = el("details", { class: "chat-more" }, el("summary", { text: "Known crashes" + (k.count ? ": " + k.count + (k.open ? ", " + k.open + " not confirmed yet" : "") : "") }), body);
  box.open = chat.opened.has("known");
  if (box.open) chatKnownFill(body, k);
  box.addEventListener("toggle", () => {
    if (box.open === chat.opened.has("known")) return;
    if (box.open) { chat.opened.add("known"); chat.seen = null; chatKnownFill(body, k); } else chat.opened.delete("known");
  });
  return box;
}
async function chatKnownFill(body, k) {
  if (k.trouble) { body.replaceChildren(el("p", { class: "would-needs", text: k.trouble + "." })); return; }
  if (!k.count) {
    body.replaceChildren(el("p", { class: "dim", text: KNOWN_NONE }));
    return;
  }
  const show = () => body.replaceChildren(el("p", { class: "dim", text: "For every modlist on this PC." }), ...chat.known.map((e) => chatKnownOne(e)));
  if (chat.known && chat.knownMark === k.mark) show(); else body.replaceChildren(el("p", { class: "dim", text: "Looking…" }));
  try {
    if (!chat.known || chat.knownMark !== k.mark) {
      chat.known = (await api("/api/chat/known", {})).known;
      chat.knownMark = k.mark;
      chat.seen = null;
      show();
    }
    if (!chat.seen) {
      const mark = k.mark, got = chat.d && chat.d.modlist ? await api("/api/chat/known/seen", {}) : { seen: {}, logs: -1 };
      if (mark !== chat.knownMark) return;                         // the list has changed meanwhile: that look tells it
      chat.seen = got;
      show();
    }
  } catch (e) { body.append(el("p", { class: "would-needs", text: e.message })); }
}
// One entry, here and on the Crashes page. `looked` has how often each entry is in this modlist's crash logs ({ seen, logs }),
// or is null while that is looked for; `after` is called when a press has changed the list; `counted` says that this stands
// beside it already.
function knownBody(e, looked, after, counted) {
  const s = looked && looked.seen[e.id], back = s && e.confirmed && s.since;
  const press = (what, given) => async (ev) => {
    ev.target.disabled = true;
    try { await api("/api/chat/known/" + what, { id: e.id, ...given }); } catch (err) { toast(err.message); ev.target.disabled = false; }
    after();
  };
  const word = e.confirmed ? el("button", { type: "button", text: "Take that back" }) : el("button", { type: "button", class: "primary", text: "This fixed it" });
  word.addEventListener("click", press("confirm", { yes: !e.confirmed }));
  const drop = el("button", { type: "button", text: "Forget it" });
  drop.addEventListener("click", async (ev) => {
    if (await confirmBox("Forget the known crash “" + e.title + "”? It goes from the list of every modlist on this PC. Nothing in a modlist changes.", "Forget it", "Keep it")) await press("forget", {})(ev);
  });
  const alike = s && s.alike ? " " + plural(s.alike, "crash", "crashes") + (s.alike === 1 ? " is" : " are") + " only alike, and not counted." : "";
  const here = counted ? "" : !looked ? "Looking through this modlist's crash logs…" : looked.logs < 0 ? "" : !s || !s.times ? "Not in this modlist's crash logs." + alike
    : "In this modlist " + plural(s.times, "time") + ", the last " + dayAndTime(s.last) + ". " + (s.since ? plural(s.since, "time") : "Not once") + " since " + (e.confirmed ? "you confirmed it." : "it was written down.") + alike;
  return [el("p", { class: e.confirmed ? "good" : "dim", text: e.confirmed ? "You confirmed " + dayOf(e.confirmed, "on ") + " that this was the fix." : "An agent wrote this down " + dayOf(e.when, "on ") + ". You have not confirmed it yet." }),
    here ? el("p", { class: back ? "would-needs" : "dim", text: here + (back ? " So this was not all of it." : "") }) : null,
    el("div", { class: "chat-text small" }, el("p", {}, el("strong", { text: "What it was" })), ...chatMarkdown(e.cause), el("p", {}, el("strong", { text: "What fixes it" })), ...chatMarkdown(e.fix || "Not known yet.")),
    e.mods.length ? el("p", { class: "dim small", text: "About: " + e.mods.join(", ") }) : null,
    e.places.length ? el("p", { class: "dim small mono", text: e.places.join(", ") }) : null,
    el("div", { class: "actions chat-wrap" }, word, drop)].filter(Boolean);
}
function chatKnownOne(e) {
  const box = el("details", { class: "chat-rest" }, el("summary", { text: e.title }), ...knownBody(e, chat.seen, chatPoll));
  box.open = chat.opened.has("k" + e.id);
  box.addEventListener("toggle", () => { if (box.open) chat.opened.add("k" + e.id); else chat.opened.delete("k" + e.id); });
  return box;
}
function chatDiff(text) {
  return el("pre", { class: "terminal chat-diff" }, ...String(text).split("\n").map((l) =>
    el("span", { class: /^(\+\+\+|---)/.test(l) ? "file" : l[0] === "+" ? "add" : l[0] === "-" ? "del" : l[0] === "@" ? "at" : "", text: l + "\n" })));
}

// --- the round's word, and the presses ---------------------------------------------------------------------------------------
function chatTick(c) {
  if (!c) return;
  const dot = $("chat-dot");
  dot.hidden = !(c.going || c.waiting);
  dot.className = "live-dot" + (c.waiting ? " yours" : "");
  dot.title = c.speaker + (c.waiting ? " asks for your Allow" : " is at work");
  chat.waited = c.waiting;
  if (state.tab === "chat") chatPoll();
}
// A question written on the Chat page from another one, to be sent by the owner. What they wrote there themselves stays.
function chatAsk(text) {
  const box = $("chat-input");
  showTab("chat");
  if (!box.value.trim() || box.value === chat.asked) box.value = chat.asked = text;
  if ((state.settings || {}).agent_on) box.focus(); else toast("Switch an agent on here first. Your question is written already, for you to send.");
}
async function chatSend(text) {
  const with_ = chat.give.filter((g) => g.state === "ready").map((g) => g.name);
  if (chat.sending || !text.trim() && !with_.length) return;
  if (chat.give.some((g) => g.state === "sending")) { toast("A file is still arriving: send it in a moment."); return; }
  chat.sending = true;
  chatCanSend();
  try { await api("/api/chat/send", { text, files: with_ }); $("chat-input").value = ""; chat.give = []; $("chat-rows").scrollTop = $("chat-rows").scrollHeight; } catch (e) { toast(e.message); }
  chat.sending = false;
  chatGiven();
  chatPoll();
}
async function chatSwitch(on) {
  try { state.settings = await api("/api/settings", { name: "agent_on", value: on }); renderSettings(); } catch (e) { toast(e.message); }
  chatPoll();
}
$("chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); if (!(chat.d && chat.d.going)) chatSend($("chat-input").value); });
$("chat-input").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("chat-form").requestSubmit(); } });
document.addEventListener("paste", (ev) => { if (state.tab !== "chat" || document.querySelector(".modal-back")) return; const files = Array.from((ev.clipboardData && ev.clipboardData.files) || []); if (files.length) { ev.preventDefault(); chatGive(files); } });
$("chat-add").addEventListener("click", () => $("chat-pick").click());
$("chat-pick").addEventListener("change", (ev) => { const files = Array.from(ev.target.files || []); ev.target.value = ""; if (files.length) chatGive(files); });
$("chat-stop").addEventListener("click", async () => { try { await api("/api/chat/stop", {}); } catch (e) { toast(e.message); } chatPoll(); });
$("chat-new").addEventListener("click", async () => {
  if (chat.rows.size && !await confirmBox("Begin a new chat? This one is no longer shown. What the agents keep in mind about the modlist stays.", "New chat", "Go on with this one")) return;
  try { await api("/api/chat/new", {}); } catch (e) { toast(e.message); }
  chatPoll();
});
for (const [b, id] of [["chat-on", "claude"], ["chat-on-agy", "antigravity"]]) $(b).addEventListener("click", async () => { await agentConnect(id, true); chatPoll(); });
$("chat-allow").addEventListener("click", async () => { await agentAllow(agentOf(chat.d), true); chatPoll(); });
$("chat-off").addEventListener("click", () => chatSwitch(false));
$("chat-look").addEventListener("click", async () => { try { await api("/api/chat/look", {}); } catch (e) { toast(e.message); } chatPoll(); });
agentPicksWork("chat", true, () => chat.d, async (what) => { try { await api("/api/chat/model", what); } catch (e) { toast(e.message); } }, chatPoll);
chatPrivacy();
$("chat-web").addEventListener("change", async () => { try { state.settings = await api("/api/settings", { name: "agent_web", value: $("chat-web").checked }); renderSettings(); } catch (e) { toast(e.message); } chatPoll(); });
$("chat-first-list").append(...CHAT_FIRST.map((q) => { const b = el("button", { type: "button", text: q }); b.addEventListener("click", () => chatSend(q)); return b; }));
