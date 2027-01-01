// AI jobs (MT129 to MT135, DESIGN§82): the longer work an agent carries out with the owner, its plan, its progress and its
// questions. The questions come as a box on whatever page is open. Shares app.js's and chat.js's helpers; everything that
// an agent or a site says is put on the page as text.
const job = { rev: 0, epoch: null, d: null, timer: 0, busy: false, rows: new Map(), ticks: new Map(), of: "", seenRev: -1, error: "", starting: "", form: null, note: "", pressed: new Map(), all: false };
const asked = { rows: [], text: "", later: "", nodes: new Map(), told: new Set(), met: new Set(), busy: false };
const JOB_STATE = { working: "is at work", yours: "waits for you", paused: "stands still", done: "done", stopped: "stopped" };
const ROW_STATE = { planned: "", going: "going on", done: "done", failed: "did not work", skipped: "left out", yours: "yours to do" };
const ROW_KINDS = [["remove", "Take out"], ["add", "Add"], ["tool", "Tools to run"], ["setting", "Settings"], ["todo", "For you to do"]];
const DEPTHS = [["light", "Light", "Only what scripts how characters who are there already talk and behave: dialogue add-ons, scripted romance, comments and banter."],
  ["balanced", "Balanced", "That, and the systems an AI plugin does better: scripted follower menus, staged scenes, simulated reactions. Usually the right one."],
  ["full", "Full", "That, and the agent also asks you about quest mods whose story is told by scripted talk, one by one."]];

// --- one thing that waits for the owner: an Allow, a question, or the plan --------------------------------------------------
function askQuestion(a, after) {
  const words = el("textarea", { rows: "2", maxlength: "4000", placeholder: "Or write your own answer", "aria-label": "Your own answer" }), many = !!a.many;
  const send = async (picked) => {
    for (const b of box.querySelectorAll("button, input")) b.disabled = true;
    try { await api("/api/asks/answer", { id: a.id, picked, words: words.value }); } catch (e) { toast(e.message); for (const b of box.querySelectorAll("button, input")) b.disabled = false; }
    after();
  };
  const ticks = [];
  const opts = (a.options || []).map((o) => {
    const inner = [el("b", { text: o.label }), o.note ? el("span", { class: "dim", text: o.note }) : null];
    if (many) { const t = el("input", { type: "checkbox", value: o.label }); ticks.push(t); return el("label", { class: "ask-opt" }, t, el("span", {}, ...inner)); }
    const b = el("button", { type: "button", class: "ask-opt" }, el("span", {}, ...inner));
    b.addEventListener("click", () => send([o.label]));
    return b;
  });
  const ok = el("button", { type: "button", class: "primary", text: many ? "Answer" : "Send my own answer" });
  ok.addEventListener("click", () => { const p = ticks.filter((t) => t.checked).map((t) => t.value); if (!p.length && !words.value.trim()) { toast("Choose an answer, or write one."); return; } send(p); });
  const box = el("div", { class: "card warn chat-ask", role: "group", "aria-label": "The agent asks" }, el("h2", { text: a.title }), a.why ? el("p", { class: "dim chat-plain", text: a.why }) : null, el("div", { class: "ask-opts" }, ...opts), el("div", { class: "ask-own" }, words, ok));
  return box;
}
function askPlan(a) {
  const go = el("button", { type: "button", class: "primary", text: "Look at the plan" });
  go.addEventListener("click", () => { showTab("mission"); const p = $("ai-plan"); if (p) p.scrollIntoView({ block: "start" }); });
  return el("div", { class: "card warn chat-ask" }, el("h2", { text: a.title }), a.lines.length ? el("p", { text: a.lines.join(", ") + "." }) : null, el("div", { class: "actions" }, go));
}
// One ask can follow another in the same place: for a moment a new one takes no press, so that a double press on the first
// does not answer the second unread (WHY§204).
const ASK_STILL = 700;
function askCard(a, after) {
  const box = a.kind === "question" ? askQuestion(a, after) : a.kind === "plan" ? askPlan(a) : askAllow(a, after);
  if (!asked.met.has(a.id)) { asked.met.add(a.id); askStill(box); }
  return box;
}
function askStill(box) { clearTimeout(box.__still); box.inert = true; box.__still = setTimeout(() => { box.inert = false; }, ASK_STILL); }
// Puts what waits into its place. Where one has gone and the next moves up, all of it holds still for that moment; where one
// has only been added, whoever is writing an answer goes on writing.
function askPut(box, nodes) {
  const was = [...box.querySelectorAll(".chat-ask")], at = document.activeElement;
  const writing = at && at !== box && box.contains(at);
  box.replaceChildren(...nodes);
  if (was.some((x) => !box.contains(x))) askStill(box);
  else if (writing && box.contains(at)) at.focus();
}
// The same element for the same ask, so that what is being written in it stays when something else on the page changes.
function askNode(a, after) {
  const key = a.id + "|" + (a.lists && mo2Open() ? "m" : ""), had = asked.nodes.get(key);
  if (had) return had;
  const made = askCard(a, after);
  asked.nodes.set(key, made);
  return made;
}

// --- the box on any page -----------------------------------------------------------------------------------------------------
const askTab = (a) => ((a.talk || "chat") === "mission" ? "mission" : "chat");
async function asksTick(s) {
  const now = JSON.stringify([s.asks || [], (s.mission || {}).press || 0]);
  if (now !== asked.text && !asked.busy) {
    asked.busy = true;
    try {
      asked.rows = (s.asks || []).length ? (await api("/api/asks")).asks.filter((a) => a.state === "waiting") : [];
      asked.text = now;
      asked.press = (s.mission || {}).press || 0;
      const fresh_ = asked.rows.filter((a) => !asked.told.has(a.id));
      for (const a of fresh_) { asked.told.add(a.id); asked.later = ""; askNotify(a); }
      for (const k of [...asked.nodes.keys()]) if (!asked.rows.some((a) => k.startsWith(a.id + "|"))) asked.nodes.delete(k);
    } catch (e) { /* the next round asks again */ }
    asked.busy = false;
  }
  asksShow();
}
function askNotify(a) {
  try {
    if (!document.hidden || !("Notification" in window) || Notification.permission !== "granted") return;
    const n = new Notification("ModTrap: your agent needs you", { body: a.title, tag: a.id });
    n.onclick = () => { window.focus(); n.close(); };
  } catch (e) { /* the box on the page is there either way */ }
}
function asksShow() {
  const pop = $("asks-pop"), away = asked.rows.filter((a) => askTab(a) !== state.tab), press = state.tab !== "mission" ? asked.press || 0 : 0;
  document.title = (asked.rows.length || asked.press ? "(" + (asked.rows.length || asked.press) + ") " : "") + "ModTrap";
  const key = JSON.stringify([away.map((a) => a.id), press, asked.later, mo2Open()]);
  pop.hidden = !away.length && !press;
  if (!fresh(pop, key)) return;
  if (pop.hidden) { pop.replaceChildren(); return; }
  const many = away.length + (press ? 1 : 0), words = many > 1 ? "Your agent needs you: " + many + " things" : away.length ? "Your agent asks you something" : "Downloads wait for you";
  if (asked.later) {
    const open = el("button", { type: "button", class: "ask-pill", text: words });
    open.addEventListener("click", () => { asked.later = ""; asksShow(); });
    pop.className = "asks-pop small";
    pop.replaceChildren(open);
    return;
  }
  const later = el("button", { type: "button", text: "Later", title: "Folds this away. It goes on waiting: press the button at the corner to have it back" });
  later.addEventListener("click", () => { asked.later = "1"; asksShow(); });
  const list = el("button", { type: "button", class: "primary", text: "Open the list" });
  list.addEventListener("click", () => showTab("mission"));
  pop.className = "asks-pop";
  askPut(pop, [el("div", { class: "asks-head" }, el("strong", { text: words }), later), ...away.slice(0, 1).map((a) => askNode(a, asksAgain)),
    away.length > 1 ? el("p", { class: "dim", text: "And " + (away.length - 1) + " more after it." }) : null,
    !away.length && press ? el("div", { class: "card warn chat-ask" }, el("p", { text: plural(press, "download") + (press === 1 ? " waits" : " wait") + " for you to press the button on its page. ModTrap takes each file when it is whole." }), el("div", { class: "actions" }, list)) : null].filter(Boolean));
}
function asksAgain() { asked.text = ""; tick(); if (state.tab === "mission") jobPoll(); if (state.tab === "chat") chatPoll(); }

// --- the job ------------------------------------------------------------------------------------------------------------------
function jobTick(m) {
  m = m || { state: "" };
  const dot = $("mission-dot");
  dot.hidden = !(m.state === "working" || m.state === "yours" || m.press);
  dot.className = "live-dot" + (m.state === "yours" || m.press ? " yours" : "");
  dot.title = (m.speaker || "The agent") + (m.state === "yours" ? " waits for you" : " is at work");
  state.mission = m;
  if (state.tab === "mission" && m.rev !== job.seenRev) { job.seenRev = m.rev; jobPoll(); }
}
async function jobPoll() {
  if (job.busy || state.quit) { job.again = true; return; }
  job.busy = true; job.again = false;
  clearTimeout(job.timer);
  try {
    let d = await call("/api/mission?after=" + job.rev);
    if (d.talk.epoch !== job.epoch) {
      if (job.rev) d = await call("/api/mission?after=0");
      job.epoch = d.talk.epoch;
      job.rows.clear();
      $("ai-rows").replaceChildren();
    }
    job.rev = d.talk.rev; job.d = d; job.seenRev = d.rev;
    jobShow(d);
  } catch (e) { $("ai-state").textContent = e.message; }
  job.busy = false;
  const d = job.d, busy = d && (d.talk.going || d.work && ["going", "stopping"].includes(d.work.state) || d.fetches.some((f) => ["asking", "fetching", "coming", "unpacking"].includes(f.state)));
  if (state.tab === "mission" && !state.quit && (job.again || busy)) job.timer = setTimeout(jobPoll, job.again ? 50 : 900);
}
async function jobDo(what, body) {
  job.error = "";
  try { await api("/api/mission/" + what, body || {}); } catch (e) { job.error = e.message; toast(e.message); }
  await jobPoll();
  tick();
}
function outLink(url, text) { const b = el("button", { type: "button", class: "linkish", text, title: "Opens its page in a new tab: " + url }); b.addEventListener("click", () => openTab(url)); return b; }

function jobShow(d) {
  const n = d.now, over = n && (n.state === "done" || n.state === "stopped"), going = n && !over;
  $("ai-name").textContent = n ? n.title : "AI jobs";
  $("ai-state").textContent = n ? JOB_STATE[d.state] || "" : "";
  $("ai-state").className = "jstate j-" + (n ? d.state : "");
  $("ai-pause").hidden = !(going && n.state !== "paused");
  $("ai-on").hidden = !(going && n.state === "paused");
  $("ai-stop").hidden = !going;
  $("ai-new").hidden = !over;
  $("ai-back").hidden = !(over && n.profile_was && d.profile === n.profile);
  $("ai-back").textContent = n && n.profile_was ? "Back to “" + n.profile_was + "”" : "";
  agentPicks("ai", d.talk);
  $("ai-start").hidden = !!n;
  $("ai-now").hidden = !n;
  $("ai-side").hidden = !n;
  jobFetches(d);                                          // what the Chat asked for stands here too, without a job
  if (!n) { jobStart(d); return; }
  if (job.of !== n.id) { job.of = n.id; job.ticks.clear(); job.all = false; job.note = ""; }
  jobStages(n); jobNote(d); jobAsks(d); jobPlan(d); jobReport(n);
  const box = $("ai-rows"), low = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  for (const r of d.talk.rows) {
    const e = chatRow(r), was = job.rows.get(r.id);
    if (was) was.replaceWith(e); else box.append(e);
    job.rows.set(r.id, e);
  }
  if (low) box.scrollTop = box.scrollHeight;
  $("ai-form").hidden = !going;
}
function jobStages(n) {
  const box = $("ai-stages");
  if (!fresh(box, JSON.stringify(n.stages))) return;
  box.replaceChildren(...n.stages.map((s) => el("li", { class: "js-" + s.state, title: s.note || "" }, el("span", { class: "jdot", "aria-hidden": "true" }), el("b", { text: s.title }), s.note ? el("span", { class: "dim", text: s.note }) : null)));
}
// What goes on at this moment, or why it stands still.
function jobNote(d) {
  const n = d.now, w = d.work, box = $("ai-note"), live = w && ["going", "stopping"].includes(w.state);
  const mins = live ? Math.floor((Date.now() / 1000 - w.since) / 60) : 0;
  if (!fresh(box, JSON.stringify([n.state, n.note, live && [w.name, w.text, mins], n.summary, n.file, n.profile, n.profile_was, d.state]))) return;
  const parts = [];
  if (live) parts.push(el("div", { class: "jwork" }, el("span", { class: "spinner small", "aria-hidden": "true" }), el("span", {}, el("b", { text: w.name }), mins ? " (" + mins + " min)" : "", w.text ? ": " + w.text : "")));
  if (n.state === "paused") parts.push(el("div", { class: "card warn" }, el("p", { text: n.note || "It stands still." })));
  else if (n.state === "yours" && n.note) parts.push(el("p", { class: "would-needs", text: n.note }));
  if (n.state === "done" || n.state === "stopped") {
    parts.push(el("div", { class: "card" }, el("h2", { text: n.state === "done" ? "Done" : "Stopped" }), n.note ? el("p", { text: n.note }) : null, n.summary ? el("div", { class: "chat-text" }, ...chatMarkdown(n.summary)) : null,
      n.profile_was ? el("p", { class: "dim", text: "All of it is in the profile “" + n.profile + "”. In MO2, choose that profile at the top before you start the game. “" + n.profile_was + "” is as it was." }) : null,
      n.file ? el("div", { class: "actions" }, jobSave(n.file)) : null));
  } else if (n.profile_was) parts.push(el("p", { class: "dim small", text: "It works in the profile “" + n.profile + "”. Your own, “" + n.profile_was + "”, stays as it is." }));
  box.replaceChildren(...parts);
}
function jobSave(name) {
  const b = el("button", { type: "button", text: "Save the report" });
  b.addEventListener("click", async () => { try { await fetchFile("/api/chat/file?name=" + encodeURIComponent(name), name); toast(name + " is in your browser's downloads."); } catch (e) { toast(e.message); } });
  return b;
}
function jobAsks(d) {
  if (state.tab !== "mission") return;                   // the box on any page shows them then
  const now = d.asks.filter((a) => a.state === "waiting" && a.talk === "mission" && a.kind !== "plan"), box = $("ai-asks");
  // The box on another page may have taken an element meanwhile: it is put back here.
  if (fresh(box, JSON.stringify([now.map((a) => a.id), mo2Open()])) || box.childElementCount !== now.length) askPut(box, now.map((a) => askNode(a, asksAgain)));
}
// The downloads a site gives only to the owner's own browser: one press for each page, and its own button there.
function jobFetches(d) {
  // What is here and waits for its install is told by the plan: only what is under way, or went wrong, stands here.
  const rows = d.fetches.filter((f) => ["asking", "fetching", "press", "coming", "unpacking"].includes(f.state) || f.state === "failed" && !!d.now && aiAtIt()), box = $("ai-fetches");
  for (const [id, was] of job.pressed) { const f = d.fetches.find((x) => x.id === id); if (!f || f.state !== "coming") { closeSiteWindow(was); job.pressed.delete(id); } }
  if (!fresh(box, JSON.stringify(rows))) return;
  const wait = rows.filter((f) => f.state === "press").length;
  const words = { asking: "asking its site", fetching: "being fetched", press: "waits for your press", coming: "coming in", unpacking: "being unpacked", failed: "not got" };
  box.replaceChildren(...(rows.length ? [el("h2", { text: "Downloads" }), wait ? el("p", { text: "The site gives " + (wait === 1 ? "this file" : "these files") + " only to your own browser. Press the button, then the download button on the page that opens; ModTrap takes the file when it is whole." }) : null,
    el("div", { class: "jfetches" }, ...rows.map((f) => {
      const acts = [];
      if (f.state === "press" || f.state === "coming") {
        const open = el("button", { type: "button", class: f.state === "press" ? "primary" : "", text: f.state === "press" ? "Open its page" : "Open it again" }), skip = el("button", { type: "button", text: "Leave it out" });
        open.addEventListener("click", async () => {
          const win = siteWindow(), key = "job " + f.id;
          try { const got = await api("/api/mission/fetch", { id: f.id }); openSite(got.open, key, win); job.pressed.set(f.id, key); } catch (e) { if (win) win.close(); toast(e.message); }
          jobPoll();
        });
        skip.addEventListener("click", async () => { if (await confirmBox("Leave out “" + f.name + "”? The agent goes on without it.", "Leave it out", "Keep waiting")) jobDo("skip", { id: f.id }); });
        acts.push(open, skip);
      }
      return el("div", { class: "jfetch f-" + f.state }, el("span", { class: "jf-name" }, el("b", { text: f.name }), el("span", { class: f.state === "failed" ? "would-needs" : "dim", text: (words[f.state] || f.state) + (f.text && f.state !== "press" ? ": " + f.text : "") + (f.size && f.state === "press" ? " · " + fileSize(f.size) : "") })), ...acts);
    }))] : []).filter(Boolean));
}

// --- the plan --------------------------------------------------------------------------------------------------------------------
const planTicked = (r) => (job.ticks.has(r.id) ? job.ticks.get(r.id) : r.sure !== "low");
function jobPlan(d) {
  const n = d.now, box = $("ai-plan"), ask = d.asks.find((a) => a.state === "waiting" && a.kind === "plan"), waits = !!ask;
  const fresh_ = n.rows.filter((r) => r.approved === null);
  const show = waits ? n.rows : n.rows.filter((r) => r.approved !== null || n.state !== "working" || fresh_.length);
  if (!fresh(box, JSON.stringify([show, ask && ask.id, waits && n.summary]))) return;
  if (!show.length) { box.replaceChildren(); return; }
  const parts = [el("h2", { text: waits ? "The plan: tick what should be done" : n.rows.some((r) => r.approved) ? "The plan" : "The plan, as the agent is making it" })];
  if (waits && n.summary) parts.push(el("div", { class: "card chat-text" }, ...chatMarkdown(n.summary)));
  const count = el("span"), yes = el("button", { type: "button", class: "primary" }), note = el("textarea", { rows: "2", maxlength: "4000", placeholder: "Anything the agent should know or change (optional)", "aria-label": "A note for the agent with your answer" }), again = el("button", { type: "button", text: "Not yet: change it first" });
  note.value = job.note;
  note.addEventListener("input", () => { job.note = note.value; });
  const drawn = () => { const k = fresh_.filter(planTicked).length; yes.textContent = k ? "Do what is ticked (" + k + ")" : "Do none of it"; count.textContent = k + " of " + fresh_.length + " ticked."; };
  for (const [kind, title] of ROW_KINDS) {
    const rows = show.filter((r) => r.do === kind);
    if (!rows.length) continue;
    const open = rows.filter((r) => r.approved === null), ticks = [];
    const all = waits && open.length > 1 ? el("button", { type: "button", class: "linkish", text: "all / none" }) : null;
    if (all) all.addEventListener("click", () => { const on = !open.every(planTicked); for (const r of open) job.ticks.set(r.id, on); for (const t of ticks) t.checked = on; drawn(); });
    parts.push(el("h3", {}, title + " (" + rows.length + ") ", all), el("div", { class: "jplan" }, ...rows.map((r) => {
      const t = waits && r.approved === null ? el("input", { type: "checkbox", "aria-label": r.name }) : null;
      if (t) { t.checked = planTicked(r); ticks.push(t); t.addEventListener("change", () => { job.ticks.set(r.id, t.checked); drawn(); }); }
      const link = r.page || "";                                    // an address stands nowhere in the page itself: it comes with the row
      return el("div", { class: "jrow r-" + r.state + (r.approved === false ? " off" : "") }, t || el("span", { class: "jmark", "aria-hidden": "true", text: { done: "✓", failed: "×", skipped: "–", going: "…", yours: "•" }[r.state] || "" }),
        el("div", {}, el("div", { class: "jname" }, el("b", { text: r.name }), link ? outLink(link, "its page") : null, r.adult ? el("span", { class: "tag", text: "adult" }) : null, r.sure === "low" && r.state === "planned" ? el("span", { class: "tag", title: "The agent is not sure of this one: read why, and tick it if you agree", text: "not sure" }) : null,
          ROW_STATE[r.state] ? el("span", { class: "tag s-" + r.state, text: ROW_STATE[r.state] }) : null),
          el("p", { text: r.why }), r.facts ? el("p", { class: "dim small", text: r.facts }) : null, r.note && r.state !== "planned" ? el("p", { class: r.state === "failed" ? "would-needs" : r.state === "yours" ? "chat-plain" : "dim", text: r.note }) : null));
    })));
  }
  if (waits) {
    yes.addEventListener("click", () => { const ticks = fresh_.filter(planTicked).map((r) => r.id); job.note = ""; jobDo("approve", { ask: ask.id, ticks, words: note.value }); });
    again.addEventListener("click", () => { if (!note.value.trim()) { toast("Write what should be different first."); note.focus(); return; } job.note = ""; jobDo("approve", { ask: ask.id, ticks: [], words: note.value, again: true }); });
    drawn();
    parts.push(el("div", { class: "jgo" }, note, el("div", { class: "actions" }, yes, again, count)));
  }
  box.replaceChildren(...parts);
}
function jobReport(n) {
  const box = $("ai-report"), rows = job.all ? n.report : n.report.slice(-25);
  if (!fresh(box, JSON.stringify([rows.length, rows[rows.length - 1], n.report.length, job.all]))) return;
  const more = n.report.length > rows.length ? el("button", { type: "button", class: "linkish", text: "Show all " + n.report.length }) : null;
  if (more) more.addEventListener("click", () => { job.all = true; jobReport(n); });
  box.replaceChildren(...(rows.length ? [el("h2", {}, "How it goes ", more), el("ol", { class: "jreport" }, ...rows.slice().reverse().map((x) => el("li", { class: "k-" + x.kind }, el("span", { class: "dim", text: x.t.slice(5) }), el("span", { text: x.text }))))] : []));
}

// --- beginning one ------------------------------------------------------------------------------------------------------------------
function jobStart(d) {
  const box = $("ai-start"), waits = libWaiting();
  const key = JSON.stringify([d.on, d.ready, d.why, d.talk.who, !!(state.settings || {}).agent_on, d.changes, d.modlist, d.profile, d.past, waits, job.starting, job.error, mo2Open(), !!(state.settings || {}).agent_web, !!(state.settings || {}).agent_demaster]);
  if (!fresh(box, key)) return;
  const kept = job.form || { depth: "balanced", copy: true, renew: true, adult: false, wishes: "", profile: "" };
  job.form = kept;
  const parts = [], stand = !d.on ? "off" : !d.changes ? "changes" : !d.ready ? "claude" : !d.modlist ? "modlist" : "";
  if (stand === "off" && (state.settings || {}).agent_on) {
    const a = agentOf(d.talk), on = el("button", { type: "button", class: "primary", text: "Switch " + a.name + " on…" });
    on.addEventListener("click", async () => { await agentAllow(a, false); jobPoll(); });
    parts.push(el("div", { class: "card warn" }, el("p", { text: a.name + " is chosen for these jobs, and is not switched on here. Switch it on, or choose the other agent at the top." }), el("div", { class: "actions" }, on)));
  } else if (stand === "off") {
    const on = el("button", { type: "button", class: "primary", text: "Look at what that means" });
    on.addEventListener("click", () => showTab("chat"));
    parts.push(el("div", { class: "card warn" }, el("h2", { text: "First, switch an agent on" }), el("p", { text: "These jobs are carried out by your own Claude Code or Antigravity, with ModTrap's tools. The Chat page tells what it may read and do, and switches it on." }), el("div", { class: "actions" }, on)));
  } else if (stand) parts.push(el("div", { class: "card warn" }, el("p", { text: stand === "changes" ? "This ModTrap was started without the leave to change a modlist, so an agent could not carry anything out." : stand === "claude" ? d.why : "Open your modlist first." })));
  const field = (name, label, more, off) => { const t = el("input", { type: "checkbox", disabled: !!off }); t.checked = !!kept[name]; t.addEventListener("change", () => { kept[name] = t.checked; }); return el("label", { class: "jtick" }, t, el("span", {}, el("b", { text: label }), el("span", { class: "dim", text: more }))); };
  const depth = el("div", { class: "jdepths", role: "radiogroup", "aria-label": "How far it should go" }, ...DEPTHS.map(([v, name, more]) => { const r = el("input", { type: "radio", name: "job-depth", value: v }); r.checked = kept.depth === v; r.addEventListener("change", () => { kept.depth = v; }); return el("label", { class: "jtick" }, r, el("span", {}, el("b", { text: name }), el("span", { class: "dim", text: more }))); }));
  const wishes = el("textarea", { rows: "3", maxlength: "4000", placeholder: "For instance: keep my follower as she is, no survival changes, English voices only", "aria-label": "Your own wishes" });
  wishes.value = kept.wishes;
  wishes.addEventListener("input", () => { kept.wishes = wishes.value; });
  const web = el("input", { type: "checkbox" });
  web.checked = !!(state.settings || {}).agent_web;
  web.addEventListener("change", async () => { try { state.settings = await api("/api/settings", { name: "agent_web", value: web.checked }); renderSettings(); } catch (e) { toast(e.message); } });
  const go = el("button", { type: "button", class: "primary big", text: job.starting || "Let the agent begin", disabled: !!stand || !!job.starting });
  go.addEventListener("click", () => jobBegin("convert", { options: { ...kept } }));
  parts.push(el("div", { class: "card" }, el("h2", { text: "Turn this modlist into one for AI gameplay" }),
    el("p", { text: "For SkyrimNet and its plugins: characters that talk, feel, remember and act by an AI. Most modlists are made for scripted play, and mods that script what characters say and do get in the AI's way. The agent finds them, takes them out cleanly, installs the AI mods with what they need, and runs the tools again." }),
    el("ol", { class: "jhow" }, el("li", { text: "The agent looks through the modlist and the mods' pages, and asks what only you can say." }), el("li", { text: "It shows you a plan: what goes, what comes, and why. You tick what should be done. Nothing is changed before that." }), el("li", { text: "It carries the plan out. You press the downloads Nexus gives only to your browser, and work the tools that need a hand; ModTrap tells you when." }), el("li", { text: "You get a report, and each change can be undone." })),
    el("h3", { text: "How far should it go?" }), depth,
    el("h3", { text: "How should it work?" }), field("copy", "In a copy of this profile", "MO2 then has two: “" + d.profile + "” stays exactly as it is, and the AI modlist is one of its own. Mods are shared by both, so it takes little space."),
    field("renew", "Look for better tools and technical mods too", "Newer ones are proposed where they are worth it, such as for distant landscapes or animations."), field("adult", "Adult plugins may be proposed", "Each is marked as such on the plan."),
    el("label", { class: "jtick" }, web, el("span", {}, el("b", { text: "May search the web" }), el("span", { class: "dim", text: "For news of mods and tools beyond Nexus, GitHub and SkyrimNet's plugin hub, which ModTrap asks for it. What it searches for leaves this PC." }))),
    el("h3", { text: "Your own wishes" }), wishes,
    job.error ? el("p", { class: "badnum", role: "alert", text: job.error }) : null, el("div", { class: "actions" }, go), el("p", { class: "dim small", text: "It takes hours on a large modlist, most of them without you, and uses your own plan with Anthropic or Google. You can pause it, close ModTrap, and go on another day. A save made with the old modlist does not fit the new one: it is for a new game." })));
  const dem = el("button", { type: "button", class: waits.length ? "primary" : "", text: waits.length ? "Let the agent demaster " + plural(waits.length, "mod") : "Pick the mods", disabled: !!stand && !!waits.length || !!job.starting });
  dem.addEventListener("click", () => (waits.length ? jobBegin("demaster", { mods: waits }) : showTab("pick")));
  parts.push(el("div", { class: "card" }, el("h2", { text: "Demaster with an agent" }), el("p", { text: "The demaster of the mods you ticked, with an agent at the wheel: it reads what the dry run leaves open, settles what the evidence settles, asks you the rest, shows you the whole plan once, and runs the tools again afterwards." }),
    waits.length ? el("p", { class: "dim", text: waits.slice(0, 8).join(", ") + (waits.length > 8 ? " and " + (waits.length - 8) + " more" : "") }) : null, el("div", { class: "actions" }, dem)));
  if ("Notification" in window && Notification.permission === "default") {
    const tell = el("button", { type: "button", text: "Also tell me by a notification of Windows" });
    tell.addEventListener("click", async () => { try { await Notification.requestPermission(); } catch (e) { /* the browser has none */ } box.__shown = ""; jobStart(job.d); });
    parts.push(el("div", { class: "card" }, el("p", { text: "When the agent needs you, a box comes up on whatever page of ModTrap is open. While you are in another window, your browser can tell you too." }), el("div", { class: "actions" }, tell)));
  }
  if (d.past.length) parts.push(el("details", { class: "card" }, el("summary", { text: "Jobs before: " + d.past.length }), ...d.past.map((p) => el("div", { class: "jpast" }, el("b", { text: p.title }), el("span", { class: "dim", text: " " + String(p.when).replace("T", " ") + ", " + (JOB_STATE[p.state] || p.state) }), p.summary ? el("div", { class: "chat-text small" }, ...chatMarkdown(p.summary)) : null))));
  box.replaceChildren(...parts);
}
async function jobBegin(kind, body) {
  if (job.starting) return;
  const copies = kind === "convert" && body.options.copy;
  if (copies && mo2Open()) {
    if (!await confirmBox("MO2 is open. A profile is copied only while it is closed. Close MO2 and begin?", "Close MO2 and begin", "Not now")) return;
    try { await api("/api/mo2/close", {}); } catch (e) { toast(e.message); return; }
    for (let i = 0; i < 60 && mo2Open(); i++) { await new Promise((r) => setTimeout(r, 500)); await tick(); }
    if (mo2Open()) { toast("MO2 is still open: perhaps it shows a message. Close it, then press again."); return; }
  }
  job.starting = copies ? "Making the copy…" : "Beginning…"; job.error = "";
  if (job.d) jobStart(job.d);
  try { await api("/api/mission/start", { kind, ...body }); state.gen = (state.gen || 0) + 1; } catch (e) { job.error = e.message; }
  job.starting = "";
  if (job.error) toast(job.error);
  await jobPoll();
  tick();
}

// --- the demaster's own switch (MT133) ---------------------------------------------------------------------------------------------------
const aiAtIt = () => ["working", "yours", "paused"].includes((state.mission || {}).state);
const aiDemaster = () => !!(state.settings || {}).agent_demaster && !!(state.settings || {}).agent_on;
function aiSwitchDraw() {
  const s = state.settings || {};
  for (const id of ["demaster-ai", "process-ai"]) { $(id).checked = aiDemaster(); $(id).parentNode.title = s.agent_on ? "On: “Demaster Selected” gives the demaster to the agent chosen on AI jobs. It settles what the dry run leaves open, asks you what only you can say, shows the plan once, and runs the tools again. Off: ModTrap does it alone, and leaves what needs a judgement to you" : "Needs an agent, which is switched on on the Chat page"; }
}
for (const id of ["demaster-ai", "process-ai"]) $(id).addEventListener("change", async (ev) => {
  const on = ev.target.checked;
  if (on && !(state.settings || {}).agent_on) { ev.target.checked = false; toast("Switch an agent on here first. Then tick “With an agent” again."); showTab("chat"); return; }
  try { state.settings = await api("/api/settings", { name: "agent_demaster", value: on }); renderSettings(); } catch (e) { toast(e.message); }
  aiSwitchDraw();
});
async function demasterWithAgent() {
  const going = (state.mission || {}).state;
  showTab("mission");
  if (going && !["done", "stopped", ""].includes(going)) { toast("An agent has a job in hand already: let it end, or stop it, first."); return; }
  await jobBegin("demaster", { mods: libWaiting() });
}

$("ai-pause").addEventListener("click", () => jobDo("pause"));
$("ai-on").addEventListener("click", () => jobDo("on"));
$("ai-stop").addEventListener("click", async () => { if (await confirmBox("Stop this job for good? What was done stays, and each change can be undone on the History page. To go on with it later, pause it instead.", "Stop it", "Keep it")) jobDo("stop"); });
$("ai-new").addEventListener("click", () => jobDo("clear"));
$("ai-back").addEventListener("click", () => jobDo("back"));
agentPicksWork("ai", false, () => job.d && job.d.talk, (what) => jobDo("model", what), jobPoll);
$("ai-form").addEventListener("submit", async (ev) => { ev.preventDefault(); const box = $("ai-input"); if (!box.value.trim()) return; const text = box.value; box.value = ""; await jobDo("say", { text }); if (job.error) box.value = text; });
$("ai-input").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("ai-form").requestSubmit(); } });
