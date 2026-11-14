import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import MapView from "./components/MapView.jsx";
import Holo from "./components/Holo.jsx";
import AgentScreen from "./components/AgentScreen.jsx";
import { ARTICLES, STAGES, resolveLocationFromText } from "./agents.js";
import { BACKEND, eur, useRoom } from "./useRoom.js";
import LAW from "./constitution.json";

const EXAMPLE = "A heat wave hits Bolzano tomorrow and an open-air concert for 8,000 people is planned in Piazza Walther at 16:00. What should the city do?";
const NEWS = [
  { id: "temp_plus_4", label: "Forecast is 4°C hotter" },
  { id: "bridge_closed", label: "Talvera bridge closed" },
  { id: "bus_line_down", label: "Bus line 5 is down" },
  { id: "garage_full", label: "Centre garage is full" },
];

export default function App() {
  const { room, mode, online, paused, ask, replay, togglePause, inject, answer } = useRoom();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);          // the whole conversation, full screen
  const [agent, setAgent] = useState(null);         // one agent's own screen
  const [law, setLaw] = useState(LAW);          // bundled copy of constitution.yaml: articles and powers
  const [lawOpen, setLawOpen] = useState(false);
  const [newsOpen, setNewsOpen] = useState(false);
  const [reply, setReply] = useState("");
  const closeTimer = useRef(null);

  useEffect(() => {
    if (BACKEND) fetch("/api/constitution").then((r) => (r.ok ? r.json() : null)).then((c) => c && setLaw(c)).catch(() => {});
  }, []);

  // what the map needs to know about the event site
  const view = useMemo(() => {
    const fs = Object.values(room.facts);
    const heatOf = (v) => (typeof v?.apparent_max_c === "number" ? v.apparent_max_c : typeof v?.window_max_apparent_temperature_c === "number" ? v.window_max_apparent_temperature_c : null);
    const heatFact = fs.filter((f) => !f.rejected && heatOf(f.value) != null).at(-1);
    const heat = heatFact ? heatOf(heatFact.value) : null;
    const crowd = room.intake.attendance?.value ?? fs.find((f) => f.value?.attendance)?.value.attendance ?? null;
    const locMatch = resolveLocationFromText(room.question);
    const placeName = locMatch ? locMatch.name : (room.intake.place?.value || null);
    const sitePrefix = placeName || (crowd ? `${Number(crowd).toLocaleString("en-GB")} people` : null);
    const site = [sitePrefix, heat != null ? `feels like ${heat}°C` : null].filter(Boolean).join(" · ") || (room.question ? (placeName || "the event site") : "");
    const siteLocation = locMatch ? locMatch.at : null;
    return { ...room, heat, site, siteLocation, sitePlace: placeName };
  }, [room]);

  const openAgent = useCallback((id, rect) => {
    clearTimeout(closeTimer.current);
    const origin = rect ? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 } : null;
    setAgent({ id, origin, closing: false });
  }, []);
  const closeAgent = useCallback(() => {
    setAgent((a) => (a ? { ...a, closing: true } : a));
    clearTimeout(closeTimer.current);
    closeTimer.current = setTimeout(() => setAgent(null), 420);
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      const typing = /^(INPUT|TEXTAREA)$/.test(e.target.tagName);
      if (e.key === "Escape") { if (agent) closeAgent(); else if (open) setOpen(false); else { setLawOpen(false); setNewsOpen(false); } }
      if (e.key === " " && !typing && e.target.tagName !== "BUTTON" && !e.target.closest("[role=button]")) { e.preventDefault(); togglePause(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [agent, open, closeAgent, togglePause]);

  // drop the focus after a click, so the Space key pauses the run instead of pressing the button again
  const submit = (e) => { e.preventDefault(); document.activeElement?.blur(); ask(q.trim() || EXAMPLE); };
  const live = mode === "live";
  const canNews = live && Object.keys(room.plans).length > 0;
  const stageTone = room.stage === 3 ? room.tone.critic : room.stage === 4 ? (room.final ? "good" : "ask") : "";
  const articles = law?.articles || Object.entries(ARTICLES).map(([id, title]) => ({ id, title }));
  const version = room.run?.constitution?.version || law?.version;
  const hash = room.run?.constitution?.hash;

  return (
    <div className={`app ${open || agent ? "covered" : ""}`}>
      <MapView room={view} mode={mode} onAgent={openAgent} />

      <header className="top">
        <div className="brand"><span className="logo" />Resilience Room<span className="city">Bolzano · Bozen</span></div>
        <form className="askbar" onSubmit={submit}>
          <input value={BACKEND ? q : EXAMPLE} readOnly={!BACKEND} onChange={(e) => setQ(e.target.value)} placeholder={`Ask the room. For example: ${EXAMPLE}`} aria-label="Question for the room" />
          <button className="btn primary">Ask</button>
        </form>
        <div className="tools">
          <button type="button" className="btn" onClick={(e) => { e.currentTarget.blur(); replay(); }}>{BACKEND ? "Replay rehearsal" : "Play again"}</button>
          <div className="menu">
            <button type="button" className="btn" onClick={() => setNewsOpen((v) => !v)} aria-expanded={newsOpen}>Send news</button>
            {newsOpen && (
              <div className="pop news-pop">
                <p>{canNews ? "News reaches the city. The room must re-plan." : live ? "News needs a plan on the table first." : "In the recorded run the news arrives on its own, after the first decision."}</p>
                {NEWS.map((n) => <button key={n.id} type="button" disabled={!canNews} onClick={() => { inject(n.id); setNewsOpen(false); }}>{n.label}</button>)}
              </div>
            )}
          </div>
          <span className={`conn ${mode === "replay" ? "rec" : online === false ? "off" : online ? "on" : ""}`}>
            {mode === "replay" ? (paused ? "recorded run · paused" : "recorded run") : online === false ? "backend offline" : online ? "live" : "connecting"}
          </span>
        </div>
      </header>

      {/* the passage of a bill: power moves left to right, nobody sits in the middle */}
      <ol className={`passage ${stageTone || ""}`} aria-label="Who holds the question now">
        {STAGES.map((s) => (
          <li key={s.id} className={`${s.branch} ${room.stage === s.id ? "now" : room.stage > s.id ? "done" : ""}`}>
            <i />{s.label}
          </li>
        ))}
      </ol>

      {room.question && (
        <div className="question">
          <p className="eyebrow">The people ask</p>
          <p>{room.question}</p>
        </div>
      )}

      {room.news && <p className="newsflash" key={room.news.seq}><b>News</b>{room.news.text}</p>}

      <div className="foundation">
        <button type="button" className="law-chip" onClick={() => setLawOpen((v) => !v)} aria-expanded={lawOpen}>
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M4 20h16M6 20V10M10 20V10M14 20V10M18 20V10M3 10h18L12 4z" /></svg>
          <span><b>Constitution</b>{version ? ` v${version}` : ""} · {articles.length} articles · no agent can change it</span>
        </button>
        {lawOpen && (
          <div className="pop law-pop">
            <p>The foundation under every branch. Checked by code, not by a model's opinion.{hash ? ` Hash ${hash}.` : ""}</p>
            <ol>{articles.map((a) => <li key={a.id}><b>{a.title}</b>{a.why && <span>{a.why}</span>}</li>)}</ol>
          </div>
        )}
      </div>

      {room.ask && (
        <div className={`decide ${room.ask.kind}`} key={room.ask.seq}>
          <p className="eyebrow">{room.ask.kind === "mayor" ? "Reserved for the mayor" : "The room needs an answer"}</p>
          <p className="decide-q">{room.ask.text}</p>

          {(room.ask.why || (room.ask.blockers && room.ask.blockers.length > 0)) && (
            <div className="decide-why">
              <span className="decide-why-title">Reason for escalation (Court Findings):</span>
              {room.ask.blockers && room.ask.blockers.length > 1 ? (
                <ul className="decide-why-list">
                  {room.ask.blockers.map((b, idx) => (
                    <li key={idx}>{b}</li>
                  ))}
                </ul>
              ) : (
                <p className="decide-why-body">{room.ask.why || room.ask.blockers?.[0]}</p>
              )}
            </div>
          )}

          {room.ask.kind === "mayor" ? (
            <div className="mayor-decision-box">
              <div className="choices">
                {room.ask.options.map((o) => (
                  <button key={o.plan_id} type="button" disabled={!live} onClick={() => answer(room.ask.id, o.plan_id, `Chosen by the mayor on the operator screen: ${o.label}.`)}>
                    <b>{o.label}</b>
                    <span>{eur(o.total_cost_eur)}{o.over_budget_by > 0 ? ` · ${eur(o.over_budget_by)} over budget` : " · inside the budget"}</span>
                  </button>
                ))}
                {room.ask.extra.map((o) => (
                  <button key={o.id} type="button" className="ghost" disabled={!live} onClick={() => answer(room.ask.id, o.id, `Chosen by the mayor on the operator screen: ${o.label}.`)}><b>{o.label}</b></button>
                ))}
              </div>

              {room.ask.allow_custom !== false && (
                <>
                  <div className="custom-override-divider">
                    <span>or enter human executive directive</span>
                  </div>
                  <form className="reply custom-override" onSubmit={(e) => {
                    e.preventDefault();
                    if (reply.trim()) {
                      answer(room.ask.id, "custom_directive", reply.trim());
                      setReply("");
                    }
                  }}>
                    <input
                      value={reply}
                      onChange={(e) => setReply(e.target.value)}
                      placeholder="e.g. Authorize €15,000 emergency fund and deploy Civil Protection to Via Druso..."
                      disabled={!live}
                      aria-label="Human prompt directive"
                    />
                    <button className="btn primary" disabled={!live || !reply.trim()}>Issue Directive</button>
                  </form>
                </>
              )}
            </div>
          ) : (
            <form className="reply" onSubmit={(e) => { e.preventDefault(); if (reply.trim()) { answer(room.ask.id, reply.trim(), "Answered on the operator screen"); setReply(""); } }}>
              <input value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Type the answer" disabled={!live} aria-label="Answer for the room" />
              <button className="btn primary" disabled={!live}>Answer</button>
            </form>
          )}
          {!live && <p className="decide-note">Recorded run: the answer follows.</p>}
        </div>
      )}

      {room.final && !room.ask && (
        <button type="button" className="outcome" key={room.final.id + room.final.total} onClick={() => setOpen(true)}>
          <p className="eyebrow">Decided, and every step is on record</p>
          <p className="outcome-plan">{room.final.label}</p>
          <p className="outcome-meta">{room.final.measures.length} measures · {eur(room.final.total)}{room.tone.human === "good" ? " · chosen by the mayor" : ""}</p>
        </button>
      )}

      <Holo room={room} open={open} onOpen={() => setOpen(true)} onClose={() => setOpen(false)} onAgent={openAgent} />
      {agent && <AgentScreen id={agent.id} origin={agent.origin} closing={agent.closing} room={room} constitution={law} onClose={closeAgent} onAgent={openAgent} />}
    </div>
  );
}
