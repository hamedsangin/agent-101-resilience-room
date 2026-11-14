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

// Known locations across Bolzano so an incident anywhere (e.g. Viale Druso, Talvera, Fiera, etc.)
// dynamically moves the event site and the "The people" pin to the actual coordinates!
export const BOLZANO_LOCATIONS = {
  "druso": { name: "Viale Druso", place: "Viale Druso", at: [11.3355, 46.4952] },
  "viale druso": { name: "Viale Druso", place: "Viale Druso", at: [11.3355, 46.4952] },
  "via druso": { name: "Via Druso", place: "Via Druso", at: [11.3355, 46.4952] },
  "talvera": { name: "Prati del Talvera", place: "Prati del Talvera", at: [11.3475, 46.5020] },
  "lungotalvera": { name: "Lungotalvera", place: "Lungotalvera", at: [11.3475, 46.5020] },
  "ponte talvera": { name: "Ponte Talvera", place: "Ponte Talvera", at: [11.3485, 46.5005] },
  "walther": { name: "Piazza Walther", place: "Piazza Walther", at: [11.3548, 46.49805] },
  "piazza walther": { name: "Piazza Walther", place: "Piazza Walther", at: [11.3548, 46.49805] },
  "waltherplatz": { name: "Piazza Walther", place: "Piazza Walther", at: [11.3548, 46.49805] },
  "verdi": { name: "Piazza Verdi", place: "Piazza Verdi", at: [11.3556, 46.4961] },
  "piazza verdi": { name: "Piazza Verdi", place: "Piazza Verdi", at: [11.3556, 46.4961] },
  "stazione": { name: "Stazione Bolzano", place: "Stazione", at: [11.3592, 46.4965] },
  "bahnhof": { name: "Stazione Bolzano", place: "Stazione", at: [11.3592, 46.4965] },
  "ospedale": { name: "Ospedale San Maurizio", place: "Ospedale", at: [11.3142, 46.5015] },
  "san maurizio": { name: "Ospedale San Maurizio", place: "Ospedale", at: [11.3142, 46.5015] },
  "tribunale": { name: "Piazza Tribunale", place: "Piazza Tribunale", at: [11.33937, 46.49813] },
  "mazzini": { name: "Piazza Mazzini", place: "Piazza Mazzini", at: [11.33937, 46.49813] },
  "fiera": { name: "Fiera Bolzano", place: "Fiera / Messe", at: [11.3280, 46.4735] },
  "messe": { name: "Fiera Bolzano", place: "Fiera / Messe", at: [11.3280, 46.4735] },
  "europa": { name: "Viale Europa", place: "Viale Europa", at: [11.3290, 46.4930] },
  "roma": { name: "Via Roma", place: "Via Roma", at: [11.3430, 46.4935] },
  "via roma": { name: "Via Roma", place: "Via Roma", at: [11.3430, 46.4935] },
  "corridoni": { name: "Via Corridoni", place: "Via Corridoni", at: [11.3380, 46.4960] },
  "dante": { name: "Piazza Dante", place: "Piazza Dante", at: [11.3570, 46.4975] },
  "resia": { name: "Via Resia", place: "Via Resia", at: [11.3220, 46.4880] },
  "parco": { name: "Parco Berloffa", place: "Parco Berloffa", at: [11.35689, 46.49695] },
  "museion": { name: "Museion", place: "Museion", at: [11.3485, 46.4990] }
};

export function resolveLocationFromText(text) {
  if (!text) return null;
  const t = text.toLowerCase();
  for (const [key, loc] of Object.entries(BOLZANO_LOCATIONS)) {
    if (t.includes(key)) {
      return loc;
    }
  }
  return null;
}

export const MINISTRIES = ["mobility", "health", "operations"];

// Each ministry runs up to three desks (its secretaries). A desk fetches the data; the ministry above it
// vets every fact before it may be used. `staff` lists the bus ids (`staff.<id>`) a desk answers for:
// the recorded demo uses weather/parking/osm/gtfs, the live backend its sub_department ids.
export const DESKS = {
  "health.forecast":   { ministry: "health",     name: "Forecast desk",      staff: ["weather"] },
  "health.stations":   { ministry: "health",     name: "Weather stations",   staff: ["meteo"] },
  "health.care":       { ministry: "health",     name: "Hospitals desk",     staff: ["medical", "osm"] },
  "mobility.parking":  { ministry: "mobility",   name: "Parking desk",       staff: ["parking"] },
  "mobility.transit":  { ministry: "mobility",   name: "Transit desk",       staff: ["gtfs", "transit"] },
  "mobility.traffic":  { ministry: "mobility",   name: "Traffic desk",       staff: ["traffic", "bluetooth"] },
  "operations.venues": { ministry: "operations", name: "Venues desk",        staff: ["osm", "venues"] },
  "operations.civil":  { ministry: "operations", name: "Civil protection",   staff: ["civil_protection"] },
  "operations.events": { ministry: "operations", name: "Events desk",        staff: ["events"] },
};

// Where a ministry's desks pop out to: pixel offsets from its gem, in order of first use, plus the side
// their labels sit on. Chosen so they land in empty map, never on a neighbour (Mobility and Operations are close).
export const DESK_SLOTS = {
  health:     { label: "l", at: [[-62, -24], [-62, 22], [-62, 68]] },
  operations: { label: "l", at: [[-128, 48], [-128, 84], [-128, 120]] },
  mobility:   { label: "l", at: [[-36, 46], [-36, 80], [-36, 114]] },
};

// Which desk of `ministry` a staff actor belongs to. An unknown staff id still gets its own desk.
export function deskOf(staffId, ministry) {
  if (!staffId || !staffId.startsWith("staff.") || !MINISTRIES.includes(ministry)) return null;
  const s = staffId.slice(6);
  const hit = Object.entries(DESKS).find(([, d]) => d.ministry === ministry && d.staff.includes(s));
  if (hit) return { id: hit[0], ...hit[1] };
  const name = `${s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())} desk`;
  return { id: `${ministry}.${s}`, ministry, name, staff: [s] };
}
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
  if (id.startsWith("staff.")) {
    const d = Object.values(DESKS).find((x) => x.staff.includes(id.slice(6)));
    return d ? d.name : `${id.slice(6)} data`;
  }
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
