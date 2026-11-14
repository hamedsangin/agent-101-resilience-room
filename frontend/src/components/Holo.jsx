import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { AGENTS, ORDER, colorOf, nameOf } from "../agents.js";
import { Msg, chapters, stats } from "./Transcript.jsx";

const list = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);

// The conversation as a small hologram in the corner. Click it and the same screen grows to fill the room:
// every message, the reason behind it, its sources, and the exact prompts.
export default function Holo({ room, open, onOpen, onClose, onAgent }) {
  const [shown, setShown] = useState(false);   // the detailed view stays mounted while it animates out
  const body = useRef(null);
  const stick = useRef(true);

  useEffect(() => {
    if (open) { setShown(true); stick.current = true; return undefined; }
    const t = setTimeout(() => setShown(false), 650);
    return () => clearTimeout(t);
  }, [open]);

  // keep the newest line in view, unless the reader scrolled up to read
  useLayoutEffect(() => {
    const el = body.current;
    if (el && open && stick.current) el.scrollTop = el.scrollHeight;
  }, [room.items.length, open, shown]);

  const spoken = room.items.filter((i) => !i.quiet);
  const recent = spoken.slice(-4);
  const st = stats(room);
  const parts = shown ? chapters(room.items) : [];
  const jump = (key) => body.current?.querySelector(`[data-ch="${key}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <section className={`holo ${open ? "full" : "mini"}`} aria-label="The conversation between the agents">
      <span className="holo-scan" aria-hidden="true" />
      <i className="hc tl" /><i className="hc tr" /><i className="hc bl" /><i className="hc br" />

      <div
        className="holo-mini"
        role="button"
        tabIndex={open ? -1 : 0}
        onClick={onOpen}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(); } }}
        aria-label="Open the whole conversation"
      >
        <header>
          <span className="live-dot" />
          <span className="holo-title">Conversation</span>
          <span className="holo-count">{st.messages} messages</span>
          <svg className="expand" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5" /></svg>
        </header>
        <div className="holo-feed">
          {recent.length === 0 && <p className="holo-empty">Nobody has spoken yet. Ask the room a question.</p>}
          {recent.map((it) => (
            <p key={it.seq} className={`line ${it.tone || ""}`}>
              <b style={{ color: colorOf(it.from) }}>{nameOf(it.from)}</b>
              {list(it.to).length > 0 && <span className="to"> to {list(it.to).map(nameOf).join(", ")}</span>}
              <span className="t">{it.text}</span>
            </p>
          ))}
        </div>
        <footer>Click to read everything they said</footer>
      </div>

      {shown && (
        <div className="holo-full">
          <header className="hf-head">
            <div>
              <p className="eyebrow">Transparent by design</p>
              <h2>Everything the room said</h2>
              <p className="hf-stats">
                {st.messages} messages · {st.facts} facts: <i className="live">{st.live} live</i>, <i className="notlive">{st.whatif} what-if</i>, <i className="rejected">{st.thrown} thrown out</i> · {st.calls} model calls
              </p>
            </div>
            <nav className="hf-agents" aria-label="Open one agent's own conversation">
              {ORDER.map((id) => (
                <button key={id} type="button" style={{ "--c": AGENTS[id].color }} onClick={(e) => onAgent(id, e.currentTarget.getBoundingClientRect())}>
                  <i />{AGENTS[id].name}
                </button>
              ))}
            </nav>
            <button type="button" className="close" onClick={onClose} aria-label="Back to the map">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
            </button>
          </header>
          <div className="hf-cols">
            <nav className="hf-chapters" aria-label="Chapters">
              {parts.map((c, i) => (
                <button key={c.key} type="button" className={c.news ? "news" : `s${c.stage}`} onClick={() => jump(c.key)}>
                  <span>{i + 1}</span>{c.title}
                </button>
              ))}
            </nav>
            <div className="hf-body" ref={body} onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
              {parts.length === 0 && <p className="holo-empty">Nobody has spoken yet. Ask the room a question.</p>}
              {parts.map((c) => (
                <section key={c.key} data-ch={c.key} className={`chapter ${c.news ? "news" : `s${c.stage}`}`}>
                  <h3>{c.title}</h3>
                  {c.items.map((it) => <Msg key={`${it.seq}-${it.type}`} item={it} room={room} onAgent={(id) => onAgent(id, null)} />)}
                </section>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
