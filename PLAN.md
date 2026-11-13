# Resilience Room — build plan (ACS challenge, NOI Hackathon 2026)

**Scenario A, urban resilience in Bolzano.** A heat wave hits on the same day as a mass event
(e.g. a concert or market in Piazza Walther / Talvera meadows). The agents must converge on an
operational recommendation that trades off travel time, emissions, cost, accessibility and safety.

**Pitch line:** a sovereign crisis room. Live South Tyrol open data, agents that argue, a critic
that can veto, a human who decides. It runs on a Mac mini on the table and no data leaves the room.

## Architecture (revised 13 Nov: ministry model)

Diagram: `docs/architecture.html`.

```
Question / event
  -> Orchestrator step 1: intake + route. Fixed checklist (place, start time, crowd size); a missing or
     ambiguous field gets ONE clarifying question, else a safe default marked UNCONFIRMED.
     Rule table picks the ministries, reason logged.
  -> Ministry heads (Mobility, Health, Operations), one model call each
       -> staff = data tools (code): live reading + 7-day series -> Evidence Ledger
       -> head checks its OWN facts: accept / reject with reason (stale, offline, off 7-day pattern);
          rejected facts stay in the ledger, marked
       -> head proposes measures citing accepted facts only
  -> Orchestrator step 2: merge into plan options P1, P2 (costs, trade-offs)
  -> Critic (court): constitution.yaml + ledger only. pass / block (revise, max 2) / needs the human
  -> Human (mayor): one question. Final plan: Why? on every line.
  Event button -> orchestrator re-routes, only affected ministries re-run, diff shown.
  Everything -> append-only event log -> SSE -> operator screen. ~5 model calls per run.
```

Considered and rejected: ministry-level blocking of plans (judge in its own case, hides
data, second veto), orchestrator-critic negotiation (a court you can argue with is not a veto), and
clarifying questions triggered by the model's own doubt (unreliable; a fixed checklist decides instead).

**LLM:** one OpenAI-compatible client. Primary = Ollama on the Mac mini (`http://<mac-ip>:11434/v1`),
fallback = free Gemini key (OpenAI-compatible endpoint). Agents return strict JSON (schema per role),
so small local models stay reliable. Spend is zero.

**How we hit the six mandatory points:**

| Requirement | How we meet it |
|---|---|
| 1. Three distinct mandates | Mobility / Health / Operations each get different tools, data and goals; they will disagree. |
| 2. Critic that can say no | Deterministic check (does the cited ledger id exist, does the value support the claim) plus LLM judgement. It can block. Overruled objections stay visible. |
| 3. Human escalation | Fires when critical evidence is missing, the critic blocks twice, or a decision crosses a safety threshold. The system pauses and asks ONE question. |
| 4. Transparent dialogue | The timeline shows who called whom, on what grounds, a source chip per claim (click → raw value, URL, timestamp), and how disagreements were resolved. |
| 5. External data by design | Tools hit live ODH, Open-Meteo, GTFS and Overpass. A snapshot cache is used only if the network dies (`SNAPSHOT=1`). |
| 6. Re-plan on a new event | An "Inject event" button (bridge closed, +4 °C forecast, garage full, bus line down). Only the affected agents re-run, and the UI shows a before/after diff. |

**Judging fit:** criteria 1, 2 and 4 are 40% of the score (agent-org design + transparency), so
the debate timeline and the evidence chips are the product. The map is secondary.

## Constitution (decided 13 Nov, group discussion 2)

`constitution.yaml`: city rules no agent can change. Each article is a CODE check, not LLM judgement.

1. Public safety: no plan may expose people to a dangerous heat index without mitigation.
2. Transparency: every claim cites a ledger id. No source, no claim.
3. Equality / accessibility: every measure must stay reachable for elderly and disabled people.
4. Environment: no plan may add car traffic into the centre without a public-transport alternative.
5. Budget: spending above the limit is a reserved power. Only the human can approve it.

Critic = the court: separate call, sees only plan + ledger + articles, blocks with a yes/no verdict
citing the broken article. Human escalation fires when two articles clash (deterministic, not a score).
NO hierarchy (no ministers/secretaries as LLMs: data tools play that role in the UI), NO scores out of 50,
NO memory tiers / RAG.

## Demo script (2 minutes)

1. Heat wave + concert at Piazza Walther. Agents pull live data and propose.
2. Critic blocks: Health claims "hospitals have capacity" with no source. Red on screen.
3. Articles clash: safety vs budget. Human asked ONE question: "Move the concert to 20:00 (extra
   buses and staff, over budget) or keep 16:00 with cooling stations and a heat warning?"
4. Judge presses an event button (bridge closed / bus line down / +4 °C). Only affected agents
   re-run; before/after diff shown. Old plan and overruled objections stay visible.
5. Click any line of the final plan → "Why?": agent, data, URL, timestamp.

Safety net: replay mode (re-run a recorded JSONL log) if Wi-Fi or the model fails. Test the Mac mini
latency tonight: if one call > ~10 s, demo on Gemini free tier and keep local as the sovereignty line.

## Team split (4 people)

- **Jayesh + Claude:** orchestrator (routing table, merge, escalation, re-plan) and ministry-head prompts/schemas.
- **Atul:** staff = data tools. One module per source: live reading + 7-day series, cache and snapshot (samples in `data/samples/`).
- **Hamed:** critic (wraps `backend/constitution.py`, adds model soft objections) + the heads' fact check against 7-day series.
- **Joweria:** frontend: debate timeline, red blocks, "Why?" clicks, human question box, event buttons, map last.

## Repo layout

```
backend/  app.py (FastAPI + SSE)  orchestrator.py  agents/  critic.py  ledger.py  llm.py  tools/
frontend/ index.html (+ Leaflet, vanilla JS or small React via CDN)
data/     API_MAP.md  samples/  snapshot/
```

## Milestones

1. Skeleton end to end with fake tools: agents → critic → decision streamed to a bare UI.
2. Real tools wired in, ledger chips clickable.
3. Escalation + event injection + re-plan diff.
4. UI polish, snapshot mode, scripted 2-minute demo, pitch.
