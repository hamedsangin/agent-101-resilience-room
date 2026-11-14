import { ARTICLES, colorOf, nameOf, seat } from "../agents.js";
import { eur } from "../useRoom.js";

const list = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);
const factTone = (f) => (!f ? "" : f.rejected ? "rejected" : f.live ? "live" : "notlive");
const factTag = (f) => (f.rejected ? "thrown out" : f.live ? "live" : "what-if");
const article = (id) => `Article ${String(id || "").replace("A", "")} · ${ARTICLES[id] || "Constitution"}`;

// A ledger id as a chip: hover to read the fact it stands for.
function Cite({ id, room }) {
  const f = room.facts[id];
  const title = f ? `${f.summary}\nSource: ${f.source}${f.url ? `\n${f.url}` : ""}` : id;
  const body = <>{id}{f ? ` · ${f.label}` : ""}</>;
  return f?.url
    ? <a className={`cite ${factTone(f)}`} title={title} href={f.url} target="_blank" rel="noreferrer">{body}</a>
    : <span className={`cite ${factTone(f)}`} title={title}>{body}</span>;
}

function Who({ item, onAgent }) {
  const a = seat(item.from);
  const tos = list(item.to);
  return (
    <header>
      <b className="who" style={{ color: colorOf(item.from) }} onClick={a && onAgent ? () => onAgent(a) : undefined} role={a && onAgent ? "link" : undefined}>{nameOf(item.from)}</b>
      {tos.length > 0 && <><span className="to">to</span><b className="whom">{tos.map(nameOf).join(", ")}</b></>}
    </header>
  );
}

function Finding({ f }) {
  const kind = f.severity === "block" ? "blocks" : f.severity === "reserved" ? "needs the mayor" : "soft advice";
  const done = f.status === "overruled" ? "overruled by the orchestrator" : f.status === "approved" ? "approved by the mayor" : f.status === "resolved" ? "resolved" : "";
  return (
    <li className={`finding ${f.severity} ${f.status}`}>
      <span className="f-art">{article(f.article)}</span>
      <span className="f-msg">{f.message}{f.target && f.target !== "plan" ? ` (${f.target})` : ""}</span>
      <span className="f-tag">{done || kind}</span>
      {f.resolution && <span className="f-res">{f.resolution}</span>}
    </li>
  );
}

function Measures({ measures, label }) {
  const ms = list(measures);
  if (!ms.length) return null;
  return (
    <details className="more">
      <summary>{label || `${ms.length} measure${ms.length === 1 ? "" : "s"}`}</summary>
      <ul className="measures">
        {ms.map((m) => (
          <li key={m.id}><span className="m-id">{m.id}</span><span>{m.summary}</span><b>{m.cost_eur != null ? eur(m.cost_eur) : ""}</b></li>
        ))}
      </ul>
    </details>
  );
}

// One line of the conversation. `me` is the agent whose own screen this is shown on (its lines sit on the right).
export function Msg({ item, room, me, onAgent }) {
  if (item.quiet) {
    const f = item.fact ? room.facts[item.fact] : null;
    if (f) {
      return (
        <div className={`quiet fact-row ${factTone(f)}`}>
          <span className="q-id">{f.id}</span>
          <span className="q-text">{f.summary}{f.why && <small>{f.rejected ? "Thrown out: " : "Kept: "}{f.why}</small>}
            <small className="q-src">Source: {f.url ? <a href={f.url} target="_blank" rel="noreferrer">{f.source}</a> : f.source}{f.live ? ", fetched live" : ", saved copy or assumption"}</small></span>
          <span className="q-tag">{factTag(f)}</span>
        </div>
      );
    }
    return (
      <div className={`quiet ${item.type === "run.end" ? "end" : ""}`}>
        <span className="q-id" style={{ color: colorOf(item.from) }}>{nameOf(item.from)}</span>
        <span className="q-text">{item.text}</span>
      </div>
    );
  }
  const mine = me && seat(item.from) === me;
  return (
    <article className={`msg ${item.tone || ""} ${mine ? "mine" : ""}`} style={{ "--c": colorOf(item.from) }}>
      <Who item={item} onAgent={onAgent} />
      <p className="said">{item.text}</p>
      {item.grounds && <p className="why"><span>Why</span>{item.grounds}</p>}
      {item.rule && <p className="why"><span>Rule</span>{item.rule}</p>}
      {item.note && item.note !== item.text && <p className="why"><span>In its words</span>{item.note}</p>}
      {list(item.skipped).length > 0 && <p className="why"><span>Not called</span>{item.skipped.map((x) => `${nameOf(x.actor)}: ${x.reason}`).join(" · ")}</p>}
      {item.checks && (
        <ul className="checks">
          {item.checks.map((c) => (
            <li key={c.field} className={c.status}>
              <b>{c.field.replace(/_/g, " ")}</b>
              <span>{c.value == null ? "missing" : String(c.value)}</span>
              <em>{c.status === "ok" ? "known" : c.status === "default" ? "assumed, not confirmed" : c.status}</em>
            </li>
          ))}
        </ul>
      )}
      {item.plans && (
        <ul className="options">
          {item.plans.map((p) => <li key={p.id}><b>{p.label}</b><span>{p.measures.length} measures</span><em>{eur(p.total)}</em></li>)}
        </ul>
      )}
      {item.tradeoffs && typeof item.tradeoffs === "string" && <p className="why"><span>Trade-off</span>{item.tradeoffs}</p>}
      {item.options && (
        <ul className="options">
          {item.options.map((o) => <li key={o.plan_id}><b>{o.label}</b><span>{o.over_budget_by > 0 ? `${eur(o.over_budget_by)} over budget` : "inside the budget"}</span><em>{eur(o.total_cost_eur)}</em></li>)}
          {list(item.extra).map((o) => <li key={o.id}><b>{o.label}</b><span /><em /></li>)}
        </ul>
      )}
      {item.findings && item.findings.length > 0 && <ul className="findings">{item.findings.map((f) => <Finding key={f.key} f={f} />)}</ul>}
      {item.verdict && item.verdict.total != null && (
        <p className="why"><span>Checked</span>{eur(item.verdict.total)} in total{item.verdict.heat_c != null ? ` · feels like ${item.verdict.heat_c}°C (${item.verdict.heat_level})` : ""}{item.verdict.hash ? ` · constitution ${String(item.verdict.hash).slice(0, 8)}` : ""}</p>
      )}
      {item.diff && (
        <ul className="diff">
          {item.diff.added.map((m) => <li key={`a${m.id}`} className="added"><i>added</i>{m.summary}</li>)}
          {item.diff.removed.map((m) => <li key={`r${m.id}`} className="removed"><i>removed</i>{m.summary}</li>)}
        </ul>
      )}
      {item.type !== "plan.merged" && <Measures measures={item.measures} />}
      {item.cites.length > 0 && <p className="cites"><span className="lbl">Sources</span>{item.cites.map((id) => <Cite key={id} id={id} room={room} />)}</p>}
      {item.llm && (
        <details className="more raw">
          <summary>Exact prompt and reply · {item.llm.model} · {item.llm.latency_s} s</summary>
          <h5>System</h5><pre>{item.llm.system}</pre>
          <h5>Prompt</h5><pre>{item.llm.user}</pre>
          <h5>Reply</h5><pre>{item.llm.response}</pre>
        </details>
      )}
    </article>
  );
}

export const CHAPTERS = { 1: "The people ask", 2: "The government gathers facts and proposes", 3: "The court checks the constitution", 4: "The mayor decides" };

// Split the conversation where the power changes hands.
export function chapters(items) {
  const out = [];
  let cur = null;
  for (const it of items) {
    const news = it.type === "inject";
    if (!cur || news || it.stage !== cur.stage) {
      cur = { key: it.seq, stage: it.stage, news, title: news ? "News arrives, the room re-plans" : CHAPTERS[it.stage] || "The room", items: [] };
      out.push(cur);
    }
    cur.items.push(it);
  }
  return out;
}

export function stats(room) {
  const fs = Object.values(room.facts);
  return {
    messages: room.items.filter((i) => !i.quiet).length,
    facts: fs.length,
    live: fs.filter((f) => f.live && !f.rejected).length,
    whatif: fs.filter((f) => !f.live && !f.rejected).length,
    thrown: fs.filter((f) => f.rejected).length,
    calls: room.llm.length,
  };
}
