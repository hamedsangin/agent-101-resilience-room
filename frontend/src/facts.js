// A fact from the backend's evidence list, turned into a few words that fit inside a diamond.
const km = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${m} m`);
const short = (s, n = 18) => (s && s.length > n ? `${s.slice(0, n - 1).trim()}…` : s || "");

export function factLabel(ev) {
  if (ev.label) return ev.label;
  const v = ev.value || {};
  switch (v.kind) {
    case "heat_peak": return `${v.apparent_max_c}°C peak at ${v.at}`;
    case "heat_start": return `${v.apparent_c}°C at the start`;
    case "heat_evening": return `${v.apparent_c}°C at ${v.at}`;
    case "measured": return `${v.air_c}°C measured now`;
    case "river": return `River level ${v.level}`;
    case "hospital": return `Hospital ${km(v.distance_m)}`;
    case "water": return `Fountain ${km(v.distance_m)}`;
    case "cooling": return `${short(v.name)} ${km(v.distance_m)}`;
    case "shade": return `Park ${km(v.distance_m)}`;
    case "traffic": {
      const top = Object.entries(v.impact || {}).sort((a, b) => b[1] - a[1])[0];
      return top ? `Traffic CO2: ${top[0]}` : "Traffic sensors";
    }
    case "bluetooth": return "Travel-time counters";
    case "transit_delays": return v.trips ? `Buses ${(v.median_s / 60).toFixed(1)} min late` : "No bus delays";
    case "events": return `${v.count} other event${v.count === 1 ? "" : "s"}`;
    case "rate_card": return "Price list";
    case "injected": return "News report";
    default: break;
  }
  if (v.station && v.free != null) return `${short(String(v.name || (ev.summary || "").split(":")[0].replace(/ garage$/, "") || v.station), 18)}: ${v.free} free`;
  if (v.alerts_total != null) return `${v.alerts_active ?? v.alerts_total} bus alerts`;
  if (v.attendance != null) return `${Number(v.attendance).toLocaleString("en-GB")} people`;
  if (v.budget_limit_eur != null) return `Budget €${Number(v.budget_limit_eur).toLocaleString("en-GB")}`;
  if (v.apparent_max_c != null) return `${v.apparent_max_c}°C peak at ${v.at}`;
  if (v.apparent_c != null) return `${v.apparent_c}°C at ${v.at}`;
  if (v.osm && v.distance_m != null) return `${short((ev.summary || "").split(":")[0], 18)} ${km(v.distance_m)}`;
  return short(ev.summary, 22);
}

// green = fetched live now, amber = saved copy / what-if / scenario, red = thrown out by the department
export const factTone = (f) => (f.rejected ? "rejected" : f.live ? "live" : "notlive");
