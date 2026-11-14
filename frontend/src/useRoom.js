import { useCallback, useEffect, useRef, useState } from "react";
import { factLabel } from "./facts.js";
import { ARTICLES, MINISTRIES, deskOf, nameOf, seat } from "./agents.js";

// The room's state is a pure reduction of the backend's event stream (docs/events.md).
// Nothing is shown that was not on the bus.
const fresh = () => ({
  run: null, question: null, ended: null, stage: 0,
  departments: [], skipped: [], status: {}, tone: {},
  facts: {},            // ledger id -> fact
  desks: {},            // desk id -> a ministry's secretary: what it fetched and how the ministry vetted it
  items: [],            // the conversation, in order
  llm: [],              // every model call, exact prompt and reply
  plans: {},            // plan id -> latest version
  verdicts: {},         // plan id -> latest verdict
  intake: {},
  ask: null,            // a question waiting for the mayor or the operator
  final: null, news: null, diff: null,
  place: null,          // where it happened: {name, lat, lon, radius_m, threat, found}
  speaker: null, line: "", lineSeq: 0, pulse: null, count: 0,
});

const DEPTS = new Set(MINISTRIES);
const list = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);
const eur = (n) => `€${Math.round(Number(n) || 0).toLocaleString("en-GB")}`;
const andList = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const cost = (measures) => list(measures).reduce((s, m) => s + (Number(m.cost_eur) || 0), 0);
export { eur };

function reduce(s, e) {
  const n = { ...s, status: { ...s.status }, tone: { ...s.tone }, count: s.count + 1 };
  const from = e.from || e.agent || null;
  const to = list(e.to);
  const plan = (id) => n.plans[id]?.label || `option ${String(id).replace(/^P/, "")}`;
  let item = null;      // what is added to the conversation
  let quiet = false;    // small row: a fact, a fetch, a check
  const say = (text, extra = {}) => { item = { text, ...extra }; };
  // a desk wakes up (pops out on the map) whenever it is sent out, delivers, or is vetted
  const touch = (d, patch) => {
    if (!d) return;
    const old = n.desks[d.id] || { id: d.id, name: d.name, ministry: d.ministry, facts: [], kept: 0, thrown: 0 };
    n.desks = { ...n.desks, [d.id]: { ...old, ...patch(old), first: old.first ?? e.seq, at: Date.now(), ts: e.ts, seq: e.seq } };
  };

  switch (e.type) {
    case "run.start": {
      const r = fresh();
      Object.assign(n, r, { count: 1, run: { id: e.run_id, llm: e.llm, mode: e.mode, constitution: e.constitution }, question: e.question, stage: 1 });
      n.status = { operator: "asked the room", orchestrator: "reading the question", critic: "waiting for a plan" };
      say(e.question);
      break;
    }
    case "intake.check": {
      n.intake = { ...n.intake, [e.field]: e };
      n.status.orchestrator = "checks what it knows";
      const last = n.items.at(-1);
      const check = { field: e.field, value: e.value, status: e.status, why: e.why };
      if (last && last.type === "intake") {
        n.items = [...n.items.slice(0, -1), { ...last, checks: [...last.checks, check] }];
      } else {
        say("Checks what it knows before calling anyone.", { type: "intake", checks: [check] });
      }
      break;
    }
    case "intake.question":
      n.status.orchestrator = "asks the people";
      n.ask = { kind: "intake", id: `intake:${e.field}`, field: e.field, text: e.ask, seq: e.seq };
      say(e.ask);
      break;
    case "intake.answer":
      n.ask = null;
      n.status.operator = "answered";
      say(e.text || String(e.value));
      break;
    case "route":
      n.departments = to.filter((d) => DEPTS.has(d));
      n.skipped = e.skipped || [];
      if (e.site && typeof e.site.lat === "number") n.place = e.site;
      n.stage = 2;
      n.status.orchestrator = `calls ${n.departments.length} ministr${n.departments.length === 1 ? "y" : "ies"}`;
      n.departments.forEach((d) => { n.status[d] = "called"; n.tone[d] = ""; });
      say(`Calls ${andList(n.departments.map(nameOf))}.${e.site?.found ? ` Incident at ${e.site.name}.` : ""}`, { rule: e.rule, skipped: n.skipped, model: e.model });
      break;
    case "task":
      n.stage = 2;
      to.forEach((d) => { n.status[d] = "got its task"; });
      say(e.text);
      break;
    case "tool.call":
      if (DEPTS.has(from)) n.status[from] = "fetching open data";
      to.forEach((t) => touch(deskOf(t, from), () => ({ state: "fetching", job: e.text })));
      quiet = true;
      say(`Sends its staff to fetch: ${e.text}.`, { url: e.url });
      break;
    case "evidence.add": {
      const ev = e.evidence;
      const v = ev.value || {};
      const owner = ev.owner || to[0];
      const desk = deskOf(from, owner);
      touch(desk, (d) => ({ state: "delivered", facts: [...d.facts.filter((x) => x !== ev.id), ev.id] }));
      n.facts = { ...n.facts, [ev.id]: {
        id: ev.id, owner, staff: from, desk: desk?.id || null, kind: v.kind, label: factLabel(ev), summary: ev.summary, source: ev.source, url: ev.url,
        live: !!ev.live, lat: typeof v.lat === "number" ? v.lat : null, lon: typeof v.lon === "number" ? v.lon : null,
        value: v, rejected: false, why: "", seq: e.seq,
      } };
      quiet = true;
      say(ev.summary, { fact: ev.id });
      break;
    }
    case "evidence.review": {
      const f = n.facts[e.evidence_id];
      if (f) n.facts = { ...n.facts, [f.id]: { ...f, rejected: e.decision === "reject", why: e.grounds, reviewed: true } };
      // the ministry is the desk's critic: it keeps or throws out what its own staff brought in
      if (f?.desk && n.desks[f.desk]) {
        const ids = n.desks[f.desk].facts;
        const kept = ids.filter((id) => n.facts[id]?.reviewed && !n.facts[id].rejected).length;
        const thrown = ids.filter((id) => n.facts[id]?.rejected).length;
        touch({ id: f.desk }, () => ({ state: "vetted", kept, thrown, verdict: e.decision === "reject" ? "reject" : "accept" }));
      }
      if (DEPTS.has(from)) n.status[from] = e.decision === "reject" ? "threw out a desk's fact" : "vetting its desks' facts";
      if (e.decision === "reject") {
        n.tone[from] = "bad";
        say(`Throws out ${e.evidence_id}: ${e.grounds}`, { tone: "bad", cites: [e.evidence_id], grounds: null });
      }
      break;
    }
    case "llm.call":
      n.llm = [...n.llm, { seq: e.seq, agent: e.agent, model: e.model, system: e.system, user: e.user, response: e.response, latency_s: e.latency_s, used: false }];
      if (DEPTS.has(e.agent)) n.status[e.agent] = "drafting a proposal";
      break;
    case "proposal": {
      const ms = list(e.measures);
      n.stage = 2;
      n.status[from] = `${e.revision > 1 ? "revised" : "proposed"} ${ms.length} measures`;
      n.tone[from] = "good";
      say(`${e.revision > 1 ? "Revised proposal" : "Proposes"}: ${ms.length} measure${ms.length === 1 ? "" : "s"}, ${eur(cost(ms))}.`, { measures: ms, note: e.text, model: from });
      break;
    }
    case "plan.merged": {
      const ps = list(e.plans);
      n.plans = { ...n.plans, ...Object.fromEntries(ps.map((p) => [p.id, p])) };
      n.stage = 3;
      n.status.orchestrator = `sent ${ps.length} option${ps.length === 1 ? "" : "s"} to the court`;
      n.status.critic = "checking the constitution";
      n.tone.critic = "";
      say(`Sends ${ps.length} option${ps.length === 1 ? "" : "s"} to the court: ${ps.map((p) => p.label).join(" / ")}.`,
        { plans: ps.map((p) => ({ id: p.id, label: p.label, total: cost(p.measures), measures: list(p.measures) })), tradeoffs: e.tradeoffs, model: "orchestrator" });
      break;
    }
    case "verdict": {
      const v = e.verdict || {};
      n.verdicts = { ...n.verdicts, [e.plan_id]: v };
      n.stage = 3;
      const blocker = list(v.findings).find((f) => f.status === "open" && f.severity === "block");
      const text = v.status === "block"
        ? `Blocks "${plan(e.plan_id)}": it breaks Article ${String(blocker?.article || "").replace("A", "")}, ${ARTICLES[blocker?.article] || "the constitution"}.`
        : v.status === "pass" ? `"${plan(e.plan_id)}" follows every article.`
        : `"${plan(e.plan_id)}" is legal but over budget. Only the mayor may approve it.`;
      n.status.critic = v.status === "block" ? "blocked a plan" : v.status === "pass" ? "plan is legal" : "the mayor must approve";
      n.tone.critic = v.status === "block" ? "bad" : v.status === "pass" ? "good" : "ask";
      say(text, { model: "critic", tone: n.tone.critic, findings: list(v.findings), verdict: { status: v.status, total: v.total_cost_eur, heat_c: v.heat_c, heat_level: v.heat_level, hash: v.constitution_hash || v.hash } });
      break;
    }
    case "objection":
      n.status.critic = e.binding ? "raised a binding objection" : "gave soft advice";
      say(e.binding ? `Binding objection. ${e.text}` : `Advice, not a block. ${e.text}`, { model: "critic", tone: e.binding ? "bad" : "" });
      break;
    case "audit":
      quiet = true;
      say(e.text, { model: "critic" });
      break;
    case "overrule":
      n.status.orchestrator = "overruled soft advice";
      say("Overrules that soft advice. The reason stays on record.");
      break;
    case "revise":
      n.stage = 2;
      to.forEach((d) => { n.status[d] = "sent back to revise"; n.tone[d] = "bad"; });
      say(e.text, { tone: "bad" });
      break;
    case "escalation":
      n.stage = 4;
      n.status.critic = "asks the mayor";
      n.tone.critic = "ask";
      n.status.human = "must decide";
      n.tone.human = "ask";
      n.ask = {
        kind: "mayor",
        id: e.id,
        text: e.text || e.ask,
        why: e.why || null,
        blockers: list(e.blockers),
        options: list(e.options),
        extra: list(e.extra_options),
        allow_custom: e.allow_custom_directive ?? true,
        seq: e.seq,
      };
      say(e.text || e.ask, { tone: "ask", grounds: e.why, options: list(e.options), extra: list(e.extra_options) });
      break;
    case "escalation.withdrawn":
      n.ask = null;
      say(e.text);
      break;
    case "human.decision":
      n.stage = 4;
      n.ask = null;
      if (e.choice === "cancel" || e.choice === "reject") {
        n.status.human = "cancelled the event";
        n.tone.human = "bad";
        say("I cancel the event.", { tone: "bad" });
      } else if (e.choice === "custom_directive" || String(e.choice).includes("custom")) {
        n.status.human = "issued executive directive";
        n.tone.human = "good";
        say(`Executive directive: ${e.reason ? e.reason.replace(/^Mayor Executive Directive:\s*/i, "") : "Direct municipal intervention applied."}`, { tone: "good" });
      } else {
        n.status.human = `chose ${plan(e.choice)}`;
        n.tone.human = "good";
        say(`I choose: ${plan(e.choice)}.`, { tone: "good" });
      }
      break;
    case "inject":
      n.news = { text: e.text, seq: e.seq };
      n.ended = null;
      n.final = null;
      n.stage = 2;
      n.status.orchestrator = "news arrived, re-planning";
      n.tone.orchestrator = "";
      say(e.text, { tone: "ask", affects: list(e.affects), skipped: e.skipped || [] });
      break;
    case "replan.diff":
      n.diff = { before: e.before, after: e.after, added: list(e.added), removed: list(e.removed), kept: list(e.kept) };
      say(e.text || "What changed after the news.", { diff: n.diff });
      break;
    case "plan.final": {
      const p = e.plan || {};
      n.stage = 4;
      n.final = { id: p.id, label: p.label, total: e.verdict?.total_cost_eur ?? cost(p.measures), measures: list(p.measures), start: p.event?.start };
      n.ask = null;
      n.status.orchestrator = "decided";
      n.tone.orchestrator = "good";
      say(`Decided: ${p.label}.`, { tone: "good", measures: list(p.measures) });
      break;
    }
    case "run.end":
      n.ended = { status: e.status, text: e.text, llm_calls: e.llm_calls, duration_s: e.duration_s };
      quiet = e.status === "decided" || e.status === "done";      // a normal end adds nothing new; an error must be heard
      if (e.text) say(e.text, quiet ? {} : { tone: "bad" });
      break;
    default:
      break;
  }

  if (item) {
    const full = {
      seq: e.seq, type: e.type, from, to, stage: n.stage, quiet, ts: e.ts,
      grounds: e.grounds || null, cites: list(e.cites), ...item,
    };
    // the exact prompt and reply behind a model-written message
    if (full.model) {
      const i = n.llm.findLastIndex((c) => c.agent === full.model && !c.used);
      if (i >= 0) { full.llm = n.llm[i]; n.llm = n.llm.map((c, j) => (j === i ? { ...c, used: true } : c)); }
    }
    n.items = [...n.items, full];
    if (!quiet) {
      n.speaker = seat(from);
      n.line = full.text;
      n.lineSeq = e.seq;
    }
  }
  // a message between two places on the map: it will travel the streets
  const a = seat(from);
  const targets = to.map(seat).filter((x) => x && x !== a);
  if (a && targets.length) n.pulse = { seq: e.seq, from: a, to: targets, raw: from, ts: e.ts, news: e.type === "inject", tone: item?.tone || "" };
  return n;
}

const SLOW = { route: 1500, proposal: 1300, verdict: 1700, "plan.merged": 1700, escalation: 3000, "human.decision": 1900, "plan.final": 2400, inject: 2600, task: 700, "run.start": 1800, "intake.question": 1800, "intake.answer": 1300, revise: 1300, objection: 1300, overrule: 1100, "replan.diff": 1200 };

// The frontend stands on its own until the real backend is ready: it plays the recorded run in
// public/demo-heatwave.jsonl and makes no network call to any backend.
// To connect a backend that speaks the event contract (docs/events.md), start vite with VITE_BACKEND=1.
export const BACKEND = import.meta.env.VITE_BACKEND === "1";

export function useRoom() {
  const [mode, setMode] = useState(BACKEND ? "live" : "replay");
  const [room, setRoom] = useState(fresh);
  const [online, setOnline] = useState(null);
  const [paused, setPaused] = useState(false);
  const [liveKey, setLiveKey] = useState(0);    // bump to force EventSource reconnect
  const timer = useRef(null);
  const play = useRef({ events: [], i: 0, paused: false });

  // live: follow the backend's event stream (a late joiner gets the whole run so far)
  useEffect(() => {
    if (!BACKEND || mode !== "live") return undefined;
    setRoom(fresh());
    const es = new EventSource("/api/stream");
    es.onopen = () => setOnline(true);
    es.onerror = () => setOnline(false);
    es.onmessage = (m) => { try { const e = JSON.parse(m.data); setRoom((s) => reduce(s, e)); } catch { /* keep the stream alive */ } };
    return () => es.close();
  }, [mode, liveKey]);

  const step = useCallback(() => {
    const p = play.current;
    if (p.paused || p.i >= p.events.length) return;
    const e = p.events[p.i++];
    setRoom((s) => reduce(s, e));
    timer.current = setTimeout(step, SLOW[e.type] ?? 240);
  }, []);

  // replay: play the recorded run at a readable pace, from the copy bundled with the frontend
  const replay = useCallback(async () => {
    clearTimeout(timer.current);
    setMode("replay");
    setPaused(false);
    setRoom(fresh());
    let text = null;
    const bundled = `${import.meta.env.BASE_URL}demo-heatwave.jsonl`;
    for (const url of BACKEND ? ["/api/logs/demo/demo-heatwave.jsonl", bundled] : [bundled]) {
      const r = await fetch(url).catch(() => null);
      if (r && r.ok) { text = await r.text(); if (text.trim().startsWith("{")) break; text = null; }
    }
    if (!text) return;
    play.current = { events: text.split(/\r?\n/).filter(Boolean).map((l) => JSON.parse(l)), i: 0, paused: false };
    step();
  }, [step]);

  const togglePause = useCallback(() => {
    if (mode !== "replay") return;
    const p = play.current;
    p.paused = !p.paused;
    setPaused(p.paused);
    clearTimeout(timer.current);
    if (!p.paused) step();
  }, [mode, step]);

  const post = (url, body) => fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);

  const ask = useCallback(async (question) => {
    if (!BACKEND) return replay();          // no backend yet: the question on screen is the recorded one
    clearTimeout(timer.current);
    const r = await post("/api/run", { question });
    if (!r || !r.ok) { setOnline(false); return undefined; }
    // Force EventSource to reconnect so it picks up the new run's events
    setRoom(fresh());
    setLiveKey((k) => k + 1);
    setMode("live");
    return undefined;
  }, [replay]);

  const inject = useCallback((event) => { if (mode === "live") post("/api/inject", { event }); }, [mode]);
  const answer = useCallback((id, choice, reason = "") => { if (mode === "live") post("/api/answer", { escalation_id: id, choice, reason }); }, [mode]);

  useEffect(() => () => clearTimeout(timer.current), []);
  return { room, mode, online, paused, ask, replay, togglePause, inject, answer };
}
