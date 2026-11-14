// Who is on the map. Every actor stands at a real place in Bolzano/Bozen (lon, lat), so a message
// between two of them can travel the real streets between their buildings.
// `lift`, `side` and `pop` only place the floating marker, its label and its speech bubble so neighbours do not overlap.
// `branch` is the separation of powers: people ask, government proposes, the court checks, the mayor decides.
export const AGENTS = {
  operator:     { name: "The people",   role: "ask the question",           place: "Piazza Walther",              branch: "people",     big: false, color: "#22d3ee", at: [11.3548, 46.49805], lift: 34, side: "l", pop: "c" },
  orchestrator: { name: "Orchestrator", role: "head of government",         place: "Palais Widmann",              branch: "government", big: true,  color: "#3b82f6", at: [11.35785, 46.49783], lift: 44, side: "r", pop: "l" },
  mobility:     { name: "Mobility",     role: "ministry",                   place: "Bus and train station",       branch: "government", big: false, color: "#8b7cf6", at: [11.3592, 46.4965], lift: 22, side: "l", pop: "l" },
  health:       { name: "Health",       role: "ministry",                   place: "Health Authority",            branch: "government", big: false, color: "#f472b6", at: [11.3494, 46.50101], lift: 40, side: "r", pop: "c" },
  operations:   { name: "Operations",   role: "ministry",                   place: "Piazza Verdi",                branch: "government", big: false, color: "#fbbf24", at: [11.3556, 46.4961], lift: 30, side: "l", pop: "c" },
  critic:       { name: "Court",        role: "applies the constitution, can block", place: "Tribunale di Bolzano", branch: "court",    big: true,  color: "#ff4d5e", at: [11.33937, 46.49813], lift: 40, side: "r", pop: "r" },
  human:        { name: "Mayor",        role: "accountable human, decides", place: "Town Hall",                   branch: "mayor",      big: true,  color: "#ffb020", at: [11.3567, 46.4994], lift: 84, side: "r", pop: "c" },
};

export const MINISTRIES = ["mobility", "health", "operations"];
export const ORDER = ["operator", "orchestrator", "mobility", "health", "operations", "critic", "human"];

// Bus actor id -> the node on the map that speaks for it.
// The constitution is code inside the court; `world` is news reaching the city at the event site.
export const seat = (id) => {
  if (!id) return null;
  if (id === "constitution") return "critic";
  if (id === "world") return "operator";
  if (id.startsWith("staff.")) return null;
  return AGENTS[id] ? id : null;
};

export const nameOf = (id) => {
  if (!id) return "";
  if (id === "constitution") return "Constitution";
  if (id === "world") return "News";
  if (id === "operator") return "People";
  if (id.startsWith("staff.")) return `${id.slice(6)} data`;
  return AGENTS[id]?.name || id;
};

export const colorOf = (id) => {
  if (id === "world") return "#ffb020";
  if (id && id.startsWith("staff.")) return "#7f95ba";
  return AGENTS[seat(id)]?.color || "#7f95ba";
};

// The passage of a bill, left to right. Never a hub.
export const STAGES = [
  { id: 1, branch: "people",     label: "People ask" },
  { id: 2, branch: "government", label: "Government proposes" },
  { id: 3, branch: "court",      label: "Court checks" },
  { id: 4, branch: "mayor",      label: "Mayor decides" },
];

export const ARTICLES = { A1: "Public safety", A2: "Transparency", A3: "Equality and accessibility", A4: "Environment", A5: "Budget" };
