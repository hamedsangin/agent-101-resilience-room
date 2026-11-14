# Resilience Room database schema (v3)

Status: agreed design from the 13 Nov discussion, not built yet.

This merges three positions:
- Jayesh's six tables
- Atul's case for keeping evidence and plans
- Claude's counter

The result is one SQLite file with seven tables:
- 2 fixed lists (`departments`, `sub_departments`), filled once from `constitution.yaml` at start-up
- 5 tables that fill up during a run

The diagram renders on GitHub, Gitea and VS Code (with a Mermaid preview extension), or paste it into https://mermaid.live.

```mermaid
erDiagram
    questions ||--o{ events : "has"
    questions ||--o{ evidence : "has"
    questions ||--o{ plans : "has"
    questions ||--o{ agent_responses : "has"
    departments ||--o{ sub_departments : "contains"
    sub_departments |o--o{ evidence : "fetches"
    departments |o--o{ agent_responses : "head answers for"
    agent_responses |o--o{ agent_responses : "parent of"
    agent_responses ||--o{ plans : "made_by"
    agent_responses |o--o{ plans : "judged_by"
    agent_responses |o--o{ evidence : "reviewed_by"
    plans }o--o{ evidence : "cites (ids in JSON)"

    questions {
        TEXT id PK
        TEXT text
        TEXT status
        TEXT constitution_hash
        TEXT asked_at
    }
    departments {
        TEXT id PK
        TEXT name
    }
    sub_departments {
        TEXT id PK
        TEXT department_id FK
        TEXT name
        TEXT data_source
    }
    agent_responses {
        INTEGER id PK
        TEXT question_id FK
        INTEGER parent_id FK
        TEXT role
        TEXT department_id FK
        TEXT step
        TEXT prompt
        JSON output
        TEXT model
        INTEGER tokens_in
        INTEGER latency_ms
    }
    evidence {
        TEXT question_id PK, FK
        TEXT id PK
        TEXT sub_department_id FK
        TEXT source
        TEXT fetched_at
        JSON value
        TEXT summary
        TEXT status
        TEXT reason
        INTEGER reviewed_by FK
    }
    plans {
        TEXT question_id PK, FK
        TEXT id PK
        INTEGER revision PK
        INTEGER made_by FK
        JSON plan
        REAL total_cost_eur
        TEXT verdict
        JSON findings
        INTEGER judged_by FK
        TEXT constitution_hash
    }
    events {
        INTEGER seq PK
        TEXT question_id FK
        TEXT time
        TEXT actor
        TEXT type
        TEXT ref
        JSON payload
    }
```

## Jayesh's six tables, and what happened to each

| Jayesh proposed | Result | In v3 | Why |
|---|---|---|---|
| questions | kept | `questions` | Same as Claude's `runs`. One row per question |
| department | kept | `departments` | A real lookup table, better than a free-text column |
| sub-department | kept | `sub_departments` | Points to its department and names its data source. A sub-department is the staff tool that fetches that data |
| agent response | kept | `agent_responses` | One table for every agent. Uses `department_id` instead of sub-department, because heads, the orchestrator and the critic have no sub-department. Adds Atul's `parent_id` chain |
| orchestrator | folded in | `agent_responses`, role = orchestrator | Jayesh said agent response holds "any agent", so a second table would hold the same rows |
| critique | folded in | `agent_responses`, role = critic | Same reason. The verdict itself is written on the plan revision it judged |
| (not in the six) | added | `evidence` | Atul's point (first dispute below) |
| (not in the six) | added | `plans` | Atul's point, for a different reason (second dispute below) |
| (not in the six) | added | `events` | Holds the steps that are not agent responses: the intake question, the operator's answer, the judge's +4 °C, the escalation and the mayor's decision. It is also the one timeline the screen reads |

## The two disputes

### 1. Do we need an evidence table?
- **Jayesh:** no. The agent's JSON answer already contains the source.
- **Atul:** yes. Evidence has to be stored on its own.
- **Ruling: keep it.** If a model writes both the fact and its source, nothing can catch an invented number: the critic would be checking the model against its own text.
- **How the table prevents that:** code writes each fact from the real API before any model speaks. A model can only cite an id like `E2`, and a cite to an id code never wrote fails Article 2.
- **It also allows:**
  - two departments to cite the same fact
  - a head to reject a fact while it stays visible

### 2. Do we need a plans table?
- **Jayesh:** no. Append each plan to the orchestrator table.
- **Atul:** yes, because every agent and sub-agent has its own plan.
- **Ruling: keep it, but not for Atul's reason.** In our design:
  - sub-departments fetch data
  - heads write proposals, which are agent responses
  - only the orchestrator's merge makes plans
- **The real reason:** one merge makes P1 and P2, and each can be revised. The critic judges one exact revision and the mayor picks one plan, so each plan needs its own row to point at.

## Who writes, who reads

| Table | Written by | Read by | Rule |
|---|---|---|---|
| departments, sub_departments | Start-up code, from `constitution.yaml` | Routing, staff tools, prompt queries | Never changes during a run |
| questions | Orchestrator | Frontend, replay | One row per question |
| agent_responses | The one wrapper around the models (and the routing rules) | Merge, replay, the "why" view | Every row names its parent call |
| evidence | Staff tools (code) add facts as pending. The head of that department accepts or rejects them | Heads (own department), critic (cited facts only), constitution checks | Only code creates a fact. Rejected facts stay, marked |
| plans | Orchestrator writes the plan. Critic writes the verdict | Critic, escalation, mayor, frontend | A revision is a new row |
| events | Everyone, through one `emit()` function | Frontend, live over SSE | Append only |

## SQL (SQLite)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- fixed lists, filled once from constitution.yaml
CREATE TABLE departments (
    id    TEXT PRIMARY KEY,               -- mobility, health, operations
    name  TEXT NOT NULL
);

CREATE TABLE sub_departments (
    id            TEXT PRIMARY KEY,       -- traffic, transit, parking, weather, venues
    department_id TEXT NOT NULL REFERENCES departments(id),
    name          TEXT NOT NULL,
    data_source   TEXT NOT NULL           -- odh-mobility, gtfs, open-meteo, overpass
);

-- one row per question
CREATE TABLE questions (
    id                TEXT PRIMARY KEY,   -- Q1
    text              TEXT NOT NULL,
    status            TEXT NOT NULL,      -- intake, waiting for answer, running, needs_human, done
    constitution_hash TEXT NOT NULL,
    asked_at          TEXT NOT NULL
);

-- every agent step: orchestrator, department heads, critic
CREATE TABLE agent_responses (
    id            INTEGER PRIMARY KEY,
    question_id   TEXT NOT NULL REFERENCES questions(id),
    parent_id     INTEGER REFERENCES agent_responses(id),   -- the call that triggered this one
    role          TEXT NOT NULL CHECK (role IN ('orchestrator', 'head', 'critic')),
    department_id TEXT REFERENCES departments(id),          -- set for heads only
    step          TEXT NOT NULL,          -- route, review + propose, merge, verdict, revise
    prompt        TEXT,
    output        TEXT NOT NULL,          -- the JSON answer
    model         TEXT NOT NULL,          -- qwen3:8b, gemini, or 'rules' for code steps
    tokens_in     INTEGER,
    latency_ms    INTEGER
);

-- facts, written by code only
CREATE TABLE evidence (
    question_id       TEXT NOT NULL REFERENCES questions(id),
    id                TEXT NOT NULL,      -- E1, E2, ...
    sub_department_id TEXT REFERENCES sub_departments(id),  -- empty for operator answers
    source            TEXT NOT NULL,      -- open-meteo, odh-mobility, operator, injected-event
    fetched_at        TEXT NOT NULL,
    value             TEXT NOT NULL,      -- full JSON, incl. the 7-day series (for the chart)
    summary           TEXT NOT NULL,      -- one line, the only part prompts see
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'accepted', 'rejected')),
    reason            TEXT,               -- why it was rejected
    reviewed_by       INTEGER REFERENCES agent_responses(id),
    PRIMARY KEY (question_id, id)
);

-- every plan option and every revision
CREATE TABLE plans (
    question_id       TEXT NOT NULL REFERENCES questions(id),
    id                TEXT NOT NULL,      -- P1, P2
    revision          INTEGER NOT NULL,   -- 0, 1, 2
    made_by           INTEGER NOT NULL REFERENCES agent_responses(id),
    plan              TEXT NOT NULL,      -- JSON: measures and claims, each with cites
    total_cost_eur    REAL NOT NULL,
    verdict           TEXT,               -- pass, block, needs_human, approved
    findings          TEXT,               -- JSON from constitution.py
    judged_by         INTEGER REFERENCES agent_responses(id),
    constitution_hash TEXT,
    PRIMARY KEY (question_id, id, revision)
);

-- the screen's timeline, append only
CREATE TABLE events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL REFERENCES questions(id),
    time        TEXT NOT NULL,
    actor       TEXT NOT NULL,            -- operator, orchestrator, staff, mobility, health, operations, critic, mayor
    type        TEXT NOT NULL,            -- question, intake_question, intake_answer, route, fact, fact_rejected, proposal, plan, verdict, escalation, decision
    ref         TEXT,                     -- E5, #11, P2 ... the row this event is about
    payload     TEXT
);

-- seed data (loaded dynamically from constitution.yaml)
INSERT INTO departments VALUES
    ('mobility', 'Mobility'), ('health', 'Health'), ('operations', 'Operations');
INSERT INTO sub_departments VALUES
    ('traffic',          'mobility',   'Traffic',            'odh-mobility'),
    ('transit',          'mobility',   'Transit',            'gtfs'),
    ('parking',          'mobility',   'Parking',            'odh-mobility'),
    ('weather',          'health',     'Weather',            'open-meteo'),
    ('meteo',            'health',     'Provincial Meteo',   'odh-meteo'),
    ('medical',          'health',     'Medical & Hospitals','overpass-mock-er'),
    ('events',           'operations', 'Events & Crowd',     'odh-tourism'),
    ('venues',           'operations', 'Venues & Cooling',   'overpass'),
    ('civil_protection', 'operations', 'Civil Protection',   'mock-protezione-civile');
```

## How a prompt is built

Every prompt is built fresh from these queries. Prompts use the one-line `summary`, never the raw series, and never the chat history.

```sql
-- Department head (e.g. mobility): its own facts, plus the operator's answers
SELECT e.id, s.id AS sub, e.source, e.fetched_at, e.summary
FROM evidence e
LEFT JOIN sub_departments s ON e.sub_department_id = s.id
WHERE e.question_id = :q
  AND (s.department_id = 'mobility' OR e.source = 'operator');

-- Orchestrator merge: this round's proposals, found through the chain
SELECT department_id, output
FROM agent_responses
WHERE parent_id = :route_call AND step = 'review + propose';

-- Critic: one plan revision, and only the facts it cites
SELECT plan FROM plans
WHERE question_id = :q AND id = :plan
ORDER BY revision DESC LIMIT 1;

SELECT id, source, fetched_at, summary, status
FROM evidence
WHERE question_id = :q AND id IN (:cited_ids);

-- "Why was Health called?"
SELECT parent.output
FROM agent_responses h
JOIN agent_responses parent ON h.parent_id = parent.id
WHERE h.question_id = :q AND h.department_id = 'health';
```

## One run, in agent_responses

| id | parent_id | role | department_id | step | output (shortened) |
|---|---|---|---|---|---|
| 10 | | orchestrator | | route | Call mobility, health, operations (rule: outdoor event + heat) |
| 11 | 10 | head | mobility | review + propose | Rejects E5 (0 cars, 7-day average 412). Extra buses, cites E3 |
| 12 | 10 | head | health | review + propose | Accepts E2. Medical post + heat warning, cites E1, E2 |
| 13 | 10 | head | operations | review + propose | Accepts E4. Cooling stations, or move to 20:00 |
| 14 | 10 | orchestrator | | merge | P1: keep 16:00, €18,500. P2: move to 20:00, €47,500 |
| 15 | 14 | critic | | verdict | P1 legal. P2 legal, over budget |

The step-by-step animated version is in `docs/database-walkthrough.html`. Open it in a browser.
