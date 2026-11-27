/* ASHES spectator dashboard. Vanilla JS. Every string from the model, the fixture or the
 * controller is inserted with textContent, never as HTML. State is derived only from real
 * events served by the controller; replays are labelled as replays. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const SVGNS = "http://www.w3.org/2000/svg";

  const ROOMS = {
    library: [360, 52], bedroom: [70, 172], kitchen: [215, 172], hall: [360, 172],
    laboratory: [505, 172], exit: [650, 172], basement: [360, 292],
  };
  const NAMES = { hall: "Hall", bedroom: "Bedroom", kitchen: "Kitchen", library: "Library",
    basement: "Basement", laboratory: "Laboratory", exit: "Exit" };
  const EDGES = [["bedroom", "kitchen"], ["kitchen", "hall"], ["hall", "library"], ["hall", "basement"],
    ["hall", "laboratory"], ["laboratory", "exit"]];
  const PUBLIC_SCHEDULE = { hall: 14, bedroom: 6, kitchen: 4, library: 11, basement: 8, laboratory: 13, exit: 14 };
  const TERMINAL = new Set(["ESCAPED", "EXHAUSTED", "CANCELLED", "INFRA_ERROR", "MODEL_ERROR",
    "BUDGET_EXHAUSTED", "PAUSED_RECONCILIATION"]);

  // operator token arrives as a URL fragment (never sent to the server); remove it from the address bar
  let opToken = null;
  if (location.hash.startsWith("#op=")) {
    opToken = decodeURIComponent(location.hash.slice(4));
    history.replaceState(null, "", location.pathname + location.search);
  }

  const S = {
    config: null, runs: [], runId: null, run: null, cursor: 0, mode: "idle", timer: null, replayToken: 0,
    view: null, graves: {}, finished: false, events: [],
  };

  function freshView() {
    return { life: 0, turn: 0, room: "hall", sealed: new Set(), schedule: { ...PUBLIC_SCHEDULE }, mission: [],
      rescue: [], alive: true, escaped: false, maxTurns: 14, memoryMode: null, inherited: 0 };
  }

  // ---------- DOM helpers ----------
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function svg(tag, attrs) {
    const n = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v);
    return n;
  }
  async function getJSON(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) throw new Error(`${r.status}`);
    return r.json();
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

  // ---------- map ----------
  const roomEls = {};
  let agentEl, edgeEls = [];
  function buildMap() {
    const m = $("map");
    for (const [a, b] of EDGES) {
      const [x1, y1] = ROOMS[a], [x2, y2] = ROOMS[b];
      const line = svg("line", { x1, y1, x2, y2, class: "edge" });
      line.dataset.a = a; line.dataset.b = b;
      m.appendChild(line); edgeEls.push(line);
    }
    for (const [id, [x, y]] of Object.entries(ROOMS)) {
      const g = svg("g", { class: "room", id: `room-${id}` });
      g.appendChild(svg("rect", { x: x - 60, y: y - 32, width: 120, height: 64, rx: 8 }));
      const t = svg("text", { x, y: y - 4 }); t.textContent = NAMES[id]; g.appendChild(t);
      const s = svg("text", { x, y: y + 17, class: "sub" }); g.appendChild(s);
      const title = svg("title"); g.appendChild(title);
      m.appendChild(g);
      roomEls[id] = { g, sub: s, title };
    }
    agentEl = svg("circle", { r: 9, class: "agent", cx: ROOMS.hall[0] + 46, cy: ROOMS.hall[1] - 20 });
    m.appendChild(agentEl);
  }
  function renderMap(animateRoom) {
    const v = S.view;
    for (const [id, r] of Object.entries(roomEls)) {
      const sealed = v.sealed.has(id);
      const due = v.schedule[id] ?? PUBLIC_SCHEDULE[id];
      const warning = !sealed && due - v.turn <= 2 && due >= v.turn;
      r.g.classList.toggle("collapsed", sealed);
      r.g.classList.toggle("warning", warning);
      r.g.classList.toggle("here", id === v.room && v.life > 0);
      const out = v.escaped && id === v.room;
      r.g.classList.toggle("escaped", out);
      r.sub.textContent = out ? "ESCAPED" : sealed ? "SEALED" : warning ? `WARNING · falls T${due}` : `falls after T${due}`;
      r.title.textContent = `${NAMES[id]}: ${sealed ? "sealed" : `collapses at end of turn ${due}`}`;
      if (animateRoom === id) {
        r.g.classList.remove("collapsing"); void r.g.getBBox(); r.g.classList.add("collapsing");
      }
    }
    for (const e of edgeEls) e.classList.toggle("dead", v.sealed.has(e.dataset.a) || v.sealed.has(e.dataset.b));
    const [x, y] = ROOMS[v.room] || ROOMS.hall;
    agentEl.setAttribute("cx", x + 46); agentEl.setAttribute("cy", y - 20);
    agentEl.classList.toggle("dead", !v.alive);
    agentEl.classList.toggle("escaped", v.escaped);
    agentEl.style.display = v.life > 0 ? "" : "none";
  }

  // ---------- header ----------
  function renderHeader() {
    const v = S.view, run = S.run;
    $("h-mode").textContent = S.mode === "replay" ? "REPLAY" : S.mode === "live" ? "LIVE" : S.mode === "done" ? "FINISHED" : "—";
    $("h-model").textContent = run ? run.model : "—";
    const st = $("h-state");
    const shownState = run ? (S.mode === "replay" && !S.replayEnded ? "REPLAYING" : run.state) : null;
    st.textContent = shownState ? shownState.replace(/_/g, " ") : "no run";
    st.className = shownState ? `state-${shownState}` : "";
    $("h-life").textContent = run && v.life ? `${v.life}/${run.max_lives}` : "—";
    $("h-turn").textContent = v.life ? `${v.turn}/${v.maxTurns}` : "—";
    $("h-world").textContent = v.life ? `${7 - v.sealed.size}/7 intact` : "—";
    $("h-mission").textContent = v.life ? `${v.mission.length}/2` : "—";
    $("h-rescue").textContent = v.life ? `${v.rescue.length}/2` : "—";
    $("h-mission").title = v.mission.join(", ");
    $("h-rescue").title = v.rescue.join(", ");
  }
  const ARCHIVE_NOTE = "Public archive of real recorded runs. This is a labelled REPLAY, not a live agent. "
    + "You cannot start a life from this page.";
  function banner() {
    const b = $("banner");
    b.className = "banner";
    b.textContent = "";
    if (S.config && S.config.simulation) {
      b.classList.add("sim");
      b.textContent = "TEST SIMULATION DATA (local simulator + mock model). NOT A REAL RUN. Never use for demo evidence.";
      return;
    }
    let cls = "", text = "";
    if (S.run && S.run.config && S.run.config.scripted_fixture) {
      cls = "sim";
      text = `SCRIPTED INTEGRATION TEST on the real Sprite (fixed replies, no model). Proves death → Pinecone → restore → rebirth. Not an autonomous result.${S.mode === "replay" ? " REPLAY." : ""}`;
    } else if (S.run && S.mode === "replay") {
      cls = "replay";
      text = `REPLAY of a recorded run (started ${new Date(S.run.created_at).toLocaleString()}) at ${$("replay-speed").value}× speed. Not live. Every event is from the real run.`;
    } else if (S.run && S.mode === "live") {
      cls = "live";
      text = `LIVE · run ${S.run.id.slice(0, 8)} · ${S.run.config.memory_mode === "control" ? "no-memory control" : "epitaph inheritance"} · rescue preference: ${S.run.config.rescue_pref}`;
    } else if (S.run) {
      cls = "done";
      text = `Finished run ${S.run.id.slice(0, 8)} · ${S.run.state.replace(/_/g, " ")}${S.run.state_detail ? " — " + S.run.state_detail : ""}`;
    }
    if (S.config && S.config.archive) {
      // public archive: a persistent notice, with the run's own (replay / scripted / finished) label under it
      b.classList.add("archive");
      b.appendChild(el("span", "archive-note", ARCHIVE_NOTE));
      if (text) b.appendChild(el("span", `banner-run ${cls}`, text));
      return;
    }
    if (cls) b.classList.add(cls);
    b.textContent = text;
  }

  // ---------- feed ----------
  function feed(tag, tagText, text, extra, ev, cls) {
    const li = el("li");
    li.dataset.kind = tagText === "LAST WORDS" ? "words" : tag; // key beats are tinted (see style.css)
    const when = el("span", "when", ev ? `L${ev.life || "-"} ${ev.turn != null ? "T" + ev.turn : ""}` : "");
    when.title = ev ? fmtTime(ev.at) : "";
    const body = el("span", cls || "");
    body.appendChild(el("span", `tag ${tag}`, tagText));
    body.appendChild(document.createTextNode(text));
    if (extra) { body.appendChild(el("br")); body.appendChild(el("span", "reason", extra)); }
    li.append(when, body);
    const f = $("feed");
    f.prepend(li);
    while (f.children.length > 300) f.lastChild.remove();
  }
  function describeAction(a) {
    if (!a) return "?";
    if (a.action === "escape") return `escape with code ${a.code}`;
    return a.target ? `${a.action} → ${a.target}` : a.action;
  }
  function causeText(c) {
    if (!c) return "unknown";
    if (c.startsWith("trap:")) return `Triggered a trap (${c.slice(5)})`;
    if (c.startsWith("collapse:")) return `Inside the ${NAMES[c.slice(9)] || c.slice(9)} when it collapsed`;
    if (c === "turn_limit") return "Ran out of turns";
    return c;
  }

  // ---------- overlay ----------
  const STEPS = ["st-save", "st-restore", "st-verify", "st-reborn"];
  let overlayHideTimer = null;
  function overlay(open, deathMsg) {
    clearTimeout(overlayHideTimer);
    $("overlay").hidden = !open;
    if (open && deathMsg !== undefined) {
      $("ov-death").textContent = deathMsg;
      $("ov-epitaph").textContent = "";
      STEPS.forEach((s) => ($(s).className = ""));
      $("st-restore").lastChild.textContent = "Restoring checkpoint";
    }
  }
  function step(id, state) { const n = $(id); if (n) n.className = state; }

  // escape card: the counterpart of the death overlay, built only from the escape event and
  // the epitaphs this run actually recorded before it
  let escapeHideTimer = null;
  function escapeCard(open, ev) {
    clearTimeout(escapeHideTimer);
    $("escape-card").hidden = !open;
    if (!open || !ev) return;
    const d = ev.data || {};
    $("esc-line").textContent = `Life ${ev.life} opened the door on turn ${ev.turn}.`;
    const mem = $("esc-memory");
    mem.textContent = "";
    const prior = Object.values(S.graves).filter((x) => x.life < ev.life && !x.escaped).sort((a, b) => a.life - b.life);
    if (S.view.memoryMode === "control") {
      mem.appendChild(el("span", "lbl", "No-memory control: it was given no earlier words."));
    } else if (!prior.length) {
      mem.appendChild(el("span", "lbl", "First life: it had no inherited words."));
    } else {
      mem.appendChild(el("span", "lbl", prior.length === 1 ? "All it inherited was one sentence:" : `All it inherited were ${prior.length} epitaphs:`));
      for (const x of prior) mem.appendChild(el("q", "", x.status === "ok" && x.text ? x.text : "(no words)"));
    }
    const r = (d.rescued || []).map((x) => x.id).join(", ");
    $("esc-rescue").textContent = r ? `Rescued: ${r}` : "Rescued nothing.";
    if (S.mode !== "replay") escapeHideTimer = setTimeout(() => escapeCard(false), 15000);
  }

  // ---------- graveyard ----------
  function grave(life) { return (S.graves[life] ||= { life, cause: null, turn: null, text: null, status: null, verified: false, escaped: false }); }
  function renderGraveyard() {
    const g = $("graveyard");
    g.textContent = "";
    const lives = Object.values(S.graves).sort((a, b) => a.life - b.life);
    if (!lives.length) { g.appendChild(el("p", "muted", "No deaths yet.")); return; }
    for (const x of lives) {
      const card = el("article", "grave" + (x.escaped ? " escaped" : ""));
      card.appendChild(el("h3", "", x.escaped ? `LIFE ${x.life} · ESCAPED` : `LIFE ${x.life} · DIED${x.turn ? " ON TURN " + x.turn : ""}`));
      if (x.escaped) {
        card.appendChild(el("p", "cause", `Escaped on turn ${x.turn}.`));
      } else {
        card.appendChild(el("p", "cause", causeText(x.cause)));
        if (x.status === "ok" && x.text) card.appendChild(el("blockquote", "", x.text));
        else if (x.status) card.appendChild(el("blockquote", "none", "No epitaph saved" + (x.reason ? ` (${x.reason})` : "")));
        else card.appendChild(el("blockquote", "none", "Choosing last words…"));
        card.appendChild(el("div", "meta", x.verified ? `Pinecone record ${x.record} · read back verified` : x.status ? "awaiting verified write" : ""));
      }
      g.appendChild(card);
    }
  }
  function renderInherited() {
    const box = $("inherited");
    box.textContent = "";
    const v = S.view;
    if (!v.life) return;
    const prior = Object.values(S.graves).filter((x) => x.life < v.life && !x.escaped).sort((a, b) => a.life - b.life);
    if (v.memoryMode === "control") {
      box.appendChild(el("span", "muted", `Life ${v.life}: no-memory control. ${prior.length} epitaph(s) recorded but withheld from the model.`));
      return;
    }
    box.classList.toggle("has-words", prior.length > 0);
    if (!prior.length) { box.appendChild(el("span", "muted", `Life ${v.life} woke with no inherited words.`)); return; }
    box.appendChild(el("span", "lbl", `Life ${v.life} woke knowing only`));
    for (const x of prior) {
      const line = el("div", "line");
      line.appendChild(el("span", "who", `life ${x.life}`));
      line.appendChild(el("q", "", x.status === "ok" && x.text ? x.text : "(no words)"));
      box.appendChild(line);
    }
    // a short highlight when a new life starts carrying words (not on every event)
    if (box.dataset.life !== String(v.life)) {
      box.dataset.life = String(v.life);
      box.classList.remove("fresh"); void box.offsetWidth; box.classList.add("fresh");
    }
  }

  // ---------- event application ----------
  function applyObservation(o) {
    if (!o) return;
    const v = S.view;
    v.turn = o.turn; v.room = o.room; v.mission = o.mission_inventory || []; v.rescue = o.rescue_inventory || [];
    v.sealed = new Set(o.sealed_rooms || []);
    v.maxTurns = o.turn + o.turns_remaining;
  }
  function apply(ev, animate) {
    const d = ev.data || {}, v = S.view;
    let animateRoom = null;
    switch (ev.type) {
      case "run_started":
        feed("infra", "RUN", `Experiment started: ${d.model}, ${d.max_lives} lives, cap ${d.model_calls_cap} model requests, baseline ${d.baseline}.`, null, ev);
        break;
      case "life_started":
        S.view = freshView();
        S.view.life = ev.life; S.view.memoryMode = d.memory_mode; S.view.inherited = d.inherited;
        applyObservation(d.observation);
        step("st-reborn", "done");
        overlayHideTimer = setTimeout(() => overlay(false), animate ? 2500 : 0);
        feed("engine", "LIFE", `Life ${ev.life} wakes in the Hall. Fresh process, fresh model session.`, null, ev);
        break;
      case "memory_loaded":
        feed("memory", "MEMORY", `${d.verified} epitaph record(s) read from Pinecone by exact ID; ${d.included_in_prompt ? "given to the model" : "withheld (control)"}.`, null, ev);
        break;
      case "context_audit":
        feed("infra", "AUDIT", `Fresh context: ${d.messages} messages; earlier-life canaries present: ${d.forbidden_present} of ${d.forbidden_checked} checked.`, null, ev);
        break;
      case "action_invalid":
        feed("model", "MODEL", `Reply rejected (${d.error}). Repair request ${d.attempt}; no turn spent.`, null, ev, "illegal");
        break;
      case "action_selected":
        feed("model", "MODEL", `chose ${describeAction(d.action)}`, d.action && d.action.reason ? `“${d.action.reason}”` : null, ev);
        break;
      case "action_result":
        applyObservation(d.observation);
        feed("engine", d.legal ? "ENGINE" : "REFUSED", d.message, null, ev, d.legal ? "" : "illegal");
        break;
      case "room_collapsed":
        v.sealed.add(d.room); animateRoom = animate ? d.room : null;
        feed("collapse", "COLLAPSE", `The ${NAMES[d.room] || d.room} collapsed and was sealed.`, null, ev);
        break;
      case "death": {
        v.alive = false;
        const g = grave(ev.life); g.cause = d.cause; g.turn = ev.turn;
        feed("death", "DEATH", d.message, null, ev);
        overlay(true, `Life ${ev.life}: ${d.message}`);
        step("st-save", "active");
        break;
      }
      case "epitaph_invalid":
        feed("memory", "MEMORY", `Last words rejected (${d.error}); retry ${d.attempt}.`, null, ev, "illegal");
        break;
      case "epitaph_candidate": {
        const g = grave(ev.life); g.status = d.status; g.text = d.text; g.reason = d.reason;
        feed("memory", "LAST WORDS", d.status === "ok" ? `“${d.text}”` : `No epitaph (${d.reason}).`, null, ev);
        $("ov-epitaph").textContent = d.status === "ok" ? `“${d.text}”` : "No epitaph saved.";
        break;
      }
      case "epitaph_frozen":
        feed("memory", "LEDGER", `Last words frozen in the controller ledger (sha256 ${String(d.sha256).slice(0, 12)}…) before writing.`, null, ev);
        break;
      case "epitaph_saved": {
        const g = grave(ev.life); g.verified = !!d.verified; g.record = d.record_id;
        feed("memory", "PINECONE", `Saved as ${d.record_id} in ${d.namespace}; ${d.verified ? "read back and verified" : "NOT verified"}${d.wrote ? "" : " (already present, identical)"}.`, null, ev);
        step("st-save", "done");
        break;
      }
      case "phase":
        $("phase").textContent = phaseText(d.phase);
        if (d.phase === "restoring") step("st-restore", "active");
        if (d.phase === "verifying_world") { step("st-restore", "done"); step("st-verify", "active"); }
        break;
      case "restore_started":
        $("st-restore").lastChild.textContent = `Restoring checkpoint ${d.checkpoint}`;
        step("st-save", "done"); step("st-restore", "active");
        feed("infra", "RESTORE", `Restoring Sprite to clean checkpoint ${d.checkpoint}. Everything this life touched is erased.`, null, ev);
        break;
      case "restore_verified":
        step("st-restore", "done"); step("st-verify", "done"); step("st-reborn", "active");
        feed("infra", "VERIFIED", `World verified clean after restore (${d.seconds}s): fixture hashes match baseline, life sentinel gone, no runner alive.`, null, ev);
        break;
      case "baseline_reset":
        feed("infra", "RESET", `World was not clean before life 1; restoring baseline ${d.checkpoint} first.`, null, ev);
        break;
      case "restore_failed":
        feed("infra", "RESTORE", "Restore could not be verified. Run paused for reconciliation.", null, ev, "illegal");
        break;
      case "escape": {
        v.escaped = true;
        const g = grave(ev.life); g.escaped = true; g.turn = ev.turn;
        const r = (d.rescued || []).map((x) => x.id).join(", ");
        feed("escape", "ESCAPE", `The door opens. Life ${ev.life} escaped on turn ${ev.turn}.`, r ? `Rescued: ${r}` : "Rescued nothing.", ev);
        if (animate) escapeCard(true, ev);
        break;
      }
      case "budget_exhausted": feed("infra", "BUDGET", `Model request ceiling reached (${d.calls_used} used).`, null, ev); break;
      case "model_error": feed("infra", "MODEL ERROR", `Model output still invalid after repairs (${d.kind}). Not a death.`, null, ev); break;
      case "infra_error": feed("infra", "INFRA", `Infrastructure error: ${d.kind}${d.status ? " " + d.status : ""}. Not a death.`, null, ev); break;
      case "memory_conflict": feed("infra", "HALT", "Existing memory record differs; refusing to overwrite.", null, ev); break;
      case "controller_error": feed("infra", "HALT", `Controller halted safely: ${d.detail}`, null, ev); break;
      case "cancel_requested": feed("infra", "CANCEL", "Operator requested cancellation.", null, ev); break;
      case "run_finished":
        S.replayEnded = true;
        feed("infra", "END", `Run finished: ${String(d.state).replace(/_/g, " ")}${d.detail ? " — " + d.detail : ""}.`, null, ev);
        $("phase").textContent = "";
        if (d.state === "EXHAUSTED") { step("st-restore", ""); $("st-restore").lastChild.textContent = "No rebirth: every life is spent"; }
        break;
      default:
        return false; // worker_started, life_finished, world_verified: not shown
    }
    renderMap(animateRoom); renderHeader(); renderGraveyard(); renderInherited();
    return true;
  }
  function phaseText(p) {
    return ({ verifying_target: "verifying Sprite and checkpoint identity…", life_running: "agent is thinking / acting…",
      dying: "frozen: choosing last words…", saving_epitaph: "writing last words to Pinecone…",
      restoring: "restoring Sprite checkpoint…", verifying_world: "verifying clean world…" })[p] || p;
  }

  // ---------- report ----------
  async function loadReport() {
    if (!S.runId) return;
    try {
      const r = await getJSON(`/api/runs/${S.runId}/report`);
      const box = $("report-body"); box.textContent = "";
      const dl = el("dl");
      const add = (k, v) => { dl.appendChild(el("dt", "", k)); dl.appendChild(el("dd", "", v)); };
      add("Outcome", String(r.state).replace(/_/g, " ") + (r.detail ? ` — ${r.detail}` : ""));
      add("Model", r.model);
      add("Memory mode", r.memory_mode);
      add("Lives used", `${r.lives_used} of ${r.max_lives}`);
      add("Deaths by cause", Object.entries(r.deaths_by_cause || {}).map(([k, n]) => `${causeText(k)} ×${n}`).join("; ") || "none");
      add("Repeated trap mistakes", r.repeated_trap_mistakes);
      add("Rooms explored", (r.rooms_explored || []).join(", "));
      add("Verified memories", r.memory_count);
      add("Model requests", `${r.model_requests} of cap ${r.model_request_cap}`);
      add("Verified restores", r.restores_verified);
      add("Rescued artifacts", (r.rescued_artifacts || []).map((a) => `${a.id}: ${a.text}`).join(" | ") || "none");
      const t0 = r.started_at ? new Date(r.started_at) : null, t1 = r.ended_at ? new Date(r.ended_at) : null;
      add("Elapsed", t0 && t1 ? `${Math.round((t1 - t0) / 1000)} s` : "—");
      add("Evidence records", (r.evidence || []).length);
      box.appendChild(dl);
      const a = $("report-json");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(r, null, 2)], { type: "application/json" }));
      a.download = `ashes-report-${S.runId.slice(0, 8)}.json`;
      $("report").hidden = false;
    } catch (e) { /* report not ready */ }
  }

  // ---------- data flow ----------
  function resetDisplay() {
    S.view = freshView(); S.graves = {}; S.cursor = 0; S.finished = false;
    $("feed").textContent = ""; $("report").hidden = true; overlay(false); escapeCard(false); $("phase").textContent = "";
    delete $("inherited").dataset.life;
    renderMap(); renderHeader(); renderGraveyard(); renderInherited();
  }
  async function refreshRuns() {
    const { runs } = await getJSON("/api/runs");
    S.runs = runs;
    const sel = $("run-select");
    const cur = sel.value;
    sel.textContent = "";
    if (!runs.length) sel.appendChild(el("option", "", "no runs yet"));
    for (const r of runs) {
      const o = el("option", "", `${new Date(r.created_at).toLocaleString()} · ${r.model} · ${r.state.replace(/_/g, " ")}`);
      o.value = r.id; sel.appendChild(o);
    }
    if (cur && runs.some((r) => r.id === cur)) sel.value = cur;
    return runs;
  }
  async function loadRun(id) {
    S.replayToken++;
    clearTimeout(S.timer);
    S.runId = id;
    resetDisplay();
    if (!id) { S.run = null; S.mode = "idle"; renderHeader(); banner(); return; }
    S.run = await getJSON(`/api/runs/${id}`);
    // an archive run is never shown as live, whatever state it was exported in
    S.mode = TERMINAL.has(S.run.state) || (S.config && S.config.archive) ? "done" : "live";
    banner(); renderHeader();
    await pump(false);
    if (S.mode === "done") loadReport(); else schedule();
  }
  async function pump(animate) {
    for (;;) {
      const { events } = await getJSON(`/api/runs/${S.runId}/events?after=${S.cursor}`);
      for (const ev of events) { apply(ev, animate); S.cursor = ev.event_id; }
      if (events.length < 500) break;
    }
  }
  function schedule() {
    S.timer = setTimeout(async () => {
      try {
        await pump(true);
        S.run = await getJSON(`/api/runs/${S.runId}`);
        if (S.run.live_phase && S.run.live_phase.phase) $("phase").textContent = phaseText(S.run.live_phase.phase);
        if (TERMINAL.has(S.run.state)) {
          await pump(true);
          S.mode = "done"; banner(); renderHeader(); loadReport(); refreshRuns(); return;
        }
        renderHeader();
      } catch (e) { $("phase").textContent = "controller unreachable, retrying…"; }
      schedule();
    }, 1200);
  }
  async function replay() {
    if (!S.runId) return;
    const token = ++S.replayToken;
    clearTimeout(S.timer);
    const all = [];
    let cur = 0;
    for (;;) {
      const { events } = await getJSON(`/api/runs/${S.runId}/events?after=${cur}`);
      all.push(...events);
      if (!events.length || events.length < 500) break;
      cur = events[events.length - 1].event_id;
    }
    resetDisplay();
    S.replayEnded = false;
    S.mode = "replay"; banner(); renderHeader();
    for (const ev of all) {
      if (token !== S.replayToken) return;
      const shown = apply(ev, true);
      S.cursor = ev.event_id;
      if (!shown) continue; // events with nothing on screen take no time
      const speed = Number($("replay-speed").value) || 1;
      await sleep((REPLAY_PACE[ev.type] ?? 450) / speed);
    }
    if (token !== S.replayToken) return;
    S.mode = "done"; banner(); renderHeader();
    escapeCard(false); // it would cover the report
    await loadReport();
    if (PRESENT) $("report").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  // replay pacing (ms at 1x): key beats are held long enough to read on video
  const REPLAY_PACE = { action_selected: 600, action_result: 1200, room_collapsed: 1500, death: 3500,
    epitaph_candidate: 4500, epitaph_frozen: 1200, epitaph_saved: 2000, restore_started: 2000, phase: 600,
    restore_verified: 2500, life_started: 3000, memory_loaded: 1200, context_audit: 1000, escape: 6000,
    run_finished: 1500 };

  // ---------- operator controls ----------
  async function op(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Ashes-Operator": opToken },
      body: JSON.stringify(body || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.status);
    return j;
  }
  function setupOperator() {
    // never on the public archive, even if a stale #op= fragment was in the address bar
    if (S.config.archive || !opToken || !S.config.operator_enabled) return;
    $("setup").hidden = false;
    const sel = $("f-model");
    sel.textContent = "";
    for (const m of S.config.models) { const o = el("option", "", m); o.value = m; sel.appendChild(o); }
    if (!S.config.models.length) $("setup-msg").textContent = "No verified model yet: run scripts/preflight.py first.";
    $("f-calls").max = S.config.model_calls_max;
    $("setup-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("setup-msg").textContent = "Starting…";
      try {
        const j = await op("/api/runs", { model: sel.value, max_lives: +$("f-lives").value, model_calls: +$("f-calls").value,
          memory_mode: $("f-memory").value, rescue_pref: $("f-rescue").value });
        $("setup-msg").textContent = `Run ${j.run_id.slice(0, 8)} started.`;
        await refreshRuns(); $("run-select").value = j.run_id; loadRun(j.run_id);
      } catch (err) { $("setup-msg").textContent = `Refused: ${err.message}`; }
    });
    $("b-cancel").addEventListener("click", async () => {
      if (!S.runId || !confirm("Cancel the selected run? The remote runner will be stopped.")) return;
      try { await op(`/api/runs/${S.runId}/cancel`); $("setup-msg").textContent = "Cancel requested."; }
      catch (err) { $("setup-msg").textContent = `Refused: ${err.message}`; }
    });
  }

  const PARAMS = new URLSearchParams(location.search);
  const PRESENT = PARAMS.get("present") === "1";
  const ARCHIVE_DEFAULT_RUN = "0c01993d-5825-4f5e-b0eb-707cac0db290"; // the autonomous escape run

  // ?run= takes a full run id, or a prefix of at least 8 hex characters (e.g. ?run=0c01993d)
  // that matches exactly one run. An unknown or ambiguous value is ignored, never guessed.
  function pickRun(runs, want) {
    if (!want) return null;
    const w = want.trim().toLowerCase();
    const exact = runs.find((r) => r.id === w);
    if (exact) return exact.id;
    if (!/^[0-9a-f]{8}[0-9a-f-]*$/.test(w)) return null;
    const hits = runs.filter((r) => r.id.startsWith(w));
    return hits.length === 1 ? hits[0].id : null;
  }

  async function main() {
    if (PRESENT) document.body.classList.add("present");
    const sp = PARAMS.get("speed");
    if (sp && [...$("replay-speed").options].some((o) => o.value === sp)) $("replay-speed").value = sp;
    buildMap();
    S.view = freshView(); renderMap(); renderHeader();
    S.config = await getJSON("/api/config");
    setupOperator();
    const runs = await refreshRuns();
    $("run-select").addEventListener("change", (e) => loadRun(e.target.value));
    $("b-replay").addEventListener("click", replay);
    $("replay-speed").addEventListener("change", banner);
    // default: on the archive the escape run (if present), otherwise the newest run
    const fallback = S.config.archive && runs.some((r) => r.id === ARCHIVE_DEFAULT_RUN)
      ? ARCHIVE_DEFAULT_RUN : runs[0] && runs[0].id;
    const first = pickRun(runs, PARAMS.get("run")) || fallback;
    if (first) { $("run-select").value = first; await loadRun(first); }
    if (PARAMS.get("replay") === "1") replay();
    setInterval(async () => {
      if (S.mode === "replay" || S.config.archive) return; // the archive has no live runs to follow
      try {
        const rs = await refreshRuns();
        // follow a newly started live run when not already watching one
        const newest = rs[0];
        if (newest && newest.id !== S.runId && !TERMINAL.has(newest.state) && S.mode !== "live") {
          $("run-select").value = newest.id;
          loadRun(newest.id);
        }
      } catch (e) { /* retry next tick */ }
    }, 4000);
  }
  main().catch((e) => { $("banner").className = "banner done"; $("banner").textContent = `Dashboard failed to load: ${e.message}`; });
})();
