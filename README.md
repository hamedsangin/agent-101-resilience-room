# Resilience Room

**Team 12, NOI Hackathon SFSCON 2026, ACS challenge "Resilience Room".**

A crisis room for Bolzano/Bozen where AI agents argue over live open data, a critic can veto them,
and a human decides. Scenario: a heat wave on the day of a concert at Piazza Walther.

## How it works

1. **Intake.** The orchestrator checks the question against a fixed checklist (place, start time,
   crowd size). If a field the rules need is missing, it asks one clarifying question.
2. **Route.** It picks the ministries it needs (Mobility, Health, Operations) and shows why.
3. **Gather and check.** Each ministry head sends its staff (plain code) to fetch live data and
   7-day series from South Tyrol's open data. The head accepts or rejects each fact with a reason.
   Rejected facts stay visible.
4. **Propose and merge.** Heads propose measures citing only accepted facts. The orchestrator merges
   them into plan options with costs and trade-offs.
5. **Judge.** The critic checks every option against the [constitution](constitution.yaml): five city
   rules no agent can change, checked by code. It can block.
6. **Decide.** When the rules reserve a decision for a person (over budget, or safety only possible
   over budget), the system asks the mayor one question.
7. **Re-plan.** A new event (bridge closed, bus line down, +4 °C) re-runs only the affected ministries
   and shows what changed.

Every fact, verdict and decision is logged with its source, so any line of the final plan can
answer "Why?".

## Read more

- [Architecture diagram](docs/architecture.html): download and open it in a browser.
- [Build plan](PLAN.md): scenario, demo script, milestones, team split.
- [Constitution](constitution.yaml): the five articles, who may do what, intake, escalation.
- [Open-data sources](data/API_MAP.md)

## Status

Day 1: architecture and rules agreed. Build starts now, milestone by milestone (see the plan).

## Team

Jayesh Goel, Atul Nayak, Hamed Sangin, Joweria Nakibuuka.

## License

[GNU AGPL v3](LICENSE).
