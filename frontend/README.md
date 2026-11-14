# Resilience Room · frontend

The operator screen: the agents on a 3D map of Bolzano/Bozen, with the whole conversation in a
holographic panel.

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

- **Map:** every agent stands on a real building. A message travels the real street route between
  two buildings. Facts appear at their real places: green live, amber what-if, red thrown out.
- **Top strip:** the passage of a bill, left to right: people ask, government proposes, the court
  checks, the mayor decides. The constitution is the bar along the bottom.
- **Bottom right:** the conversation as a mini hologram. Click it to open everything: each message,
  its reason, its sources, the court's findings and the exact model prompts.
- **Click an agent:** its own screen, with its powers from the constitution, the facts it holds and
  only its own conversation.
- **Keys:** Space pauses, Esc closes a screen.

## Backend

By default the screen plays the recorded run in `public/demo-heatwave.jsonl` and calls no backend.
To follow a live backend on `:8000` (the dev server proxies `/api` to it):

```bash
VITE_BACKEND=1 npm run dev
```

It expects `GET /api/stream` (server-sent events), `POST /api/run`, `POST /api/inject`,
`POST /api/answer` and `GET /api/constitution`. All screen state is built from the event stream in
`src/useRoom.js`; adapt a different event shape there and nowhere else.

Agent locations and label placement: `src/agents.js`. Street routes between them: `src/routes.json`.
