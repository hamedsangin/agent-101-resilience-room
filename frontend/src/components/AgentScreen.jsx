import { useLayoutEffect, useRef } from "react";
import { AGENTS, MINISTRIES, seat } from "../agents.js";
import { Msg } from "./Transcript.jsx";

const list = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);
const POWER_KEY = { orchestrator: "orchestrator", mobility: "ministry_heads", health: "ministry_heads", operations: "ministry_heads", critic: "critic", human: "human" };
const PEOPLE = { is: "the operator who asks on behalf of the city", can: ["ask the room a question", "answer what the room needs to know"], cannot: ["change a fact", "change the constitution"] };
const text = (x) => (typeof x === "string" ? x : Object.entries(x || {}).map(([k, v]) => `${k}: ${v}`).join(", "));

// One agent's own screen: who it is, what the constitution lets it do, the facts it holds, and only its conversation.
export default function AgentScreen({ id, origin, closing, room, constitution, onClose, onAgent }) {
  const a = AGENTS[id];
  const thread = useRef(null);
  const power = id === "operator" ? PEOPLE : constitution?.powers?.[POWER_KEY[id]];
  const facts = Object.values(room.facts).filter((f) => f.owner === id);
  const items = room.items.filter((it) =>
    seat(it.from) === id || list(it.to).some((t) => seat(t) === id) || (it.fact && room.facts[it.fact]?.owner === id));
  const calls = room.llm.filter((c) => c.agent === id).length;
  const ministry = MINISTRIES.includes(id);
  const notCalled = ministry && room.departments.length > 0 && !room.departments.includes(id);
  const skipped = room.skipped.find((x) => x.actor === id);

  useLayoutEffect(() => { const el = thread.current; if (el) el.scrollTop = el.scrollHeight; }, [items.length, id]);

  return (
    <section
      className={`agent-screen ${closing ? "closing" : ""}`}
      style={{ "--c": a.color, "--ox": `${origin?.x ?? window.innerWidth / 2}px`, "--oy": `${origin?.y ?? window.innerHeight / 2}px` }}
      aria-label={`${a.name}'s own conversation`}
    >
      <aside className="as-side">
        <div className="as-id">
          <span className={`as-gem ${a.branch}`}><i /></span>
          <div>
            <p className="eyebrow">{a.role}</p>
            <h2>{a.name}</h2>
            <p className="as-place">{a.place}, Bolzano/Bozen</p>
          </div>
        </div>
        <p className={`as-status ${room.tone[id] || ""}`}>{notCalled ? `Not called${skipped ? `: ${skipped.reason}` : ""}` : room.status[id] || "Waiting"}</p>

        {power && (
          <div className="as-powers">
            {power.is && <p className="as-is">{text(power.is)}</p>}
            <div>
              <h4>May</h4>
              <ul>{list(power.can).map((x, i) => <li key={i}>{text(x)}</li>)}</ul>
            </div>
            <div className="cannot">
              <h4>May not</h4>
              <ul>{list(power.cannot).map((x, i) => <li key={i}>{text(x)}</li>)}</ul>
            </div>
            <p className="as-law">Set by the constitution. No agent can change it.</p>
          </div>
        )}

        {facts.length > 0 && (
          <div className="as-facts">
            <h4>Facts it holds <span>{facts.filter((f) => !f.rejected).length} kept, {facts.filter((f) => f.rejected).length} thrown out</span></h4>
            <ul>
              {facts.map((f) => (
                <li key={f.id} className={f.rejected ? "rejected" : f.live ? "live" : "notlive"} title={f.why || f.summary}>
                  <span>{f.id}</span><b>{f.label}{f.source && <small className="as-src">{f.url ? <a href={f.url} target="_blank" rel="noreferrer">{f.source}</a> : f.source}</small>}</b><em>{f.rejected ? "thrown out" : f.live ? "live" : "what-if"}</em>
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>

      <div className="as-main">
        <header>
          <div>
            <p className="eyebrow">Only this agent</p>
            <h3>What {a.name === "The people" ? "the people" : `the ${a.name.toLowerCase()}`} heard and said</h3>
          </div>
          <p className="as-count">{items.filter((i) => !i.quiet).length} messages{calls ? ` · ${calls} model call${calls === 1 ? "" : "s"}` : ""}</p>
          <button type="button" className="close" onClick={onClose} aria-label="Back to the map">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </header>
        <div className="as-thread" ref={thread}>
          {items.length === 0 && <p className="holo-empty">{notCalled ? "The orchestrator did not call this ministry for this question." : "Nothing yet. This agent has not been part of the conversation."}</p>}
          {items.map((it) => <Msg key={`${it.seq}-${it.type}`} item={it} room={room} me={id} onAgent={(other) => other !== id && onAgent(other, null)} />)}
        </div>
      </div>
    </section>
  );
}
