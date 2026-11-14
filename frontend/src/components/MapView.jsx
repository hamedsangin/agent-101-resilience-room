import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { AGENTS, DESK_SLOTS, MINISTRIES, ORDER } from "../agents.js";
import ROUTES from "../routes.json";

const STYLE_URL = "https://tiles.openfreemap.org/styles/dark";
const DEFAULT_SITE = AGENTS.operator.at;
// If the tile server cannot be reached the city is missing, but the agents, routes and messages still work.
const BARE_STYLE = { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#060c18" } }] };
const CAMERA = { pitch: 55, bearing: 10 };
const fc = (features = []) => ({ type: "FeatureCollection", features });

// ---- geometry helpers: a route as a polyline with running distance, so a message can move along it
const dist = (a, b) => {
  const kx = 111320 * Math.cos((a[1] * Math.PI) / 180);
  return Math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * 110540);
};
function measured(coords) {
  const cum = [0];
  for (let i = 1; i < coords.length; i++) cum.push(cum[i - 1] + dist(coords[i - 1], coords[i]));
  return { coords, cum, total: cum.at(-1) || 1 };
}
function routeBetween(a, b) {
  const fwd = ROUTES[`${a}|${b}`];
  if (fwd) return measured(fwd);
  const back = ROUTES[`${b}|${a}`];
  if (back) return measured([...back].reverse());
  return measured([AGENTS[a].at, AGENTS[b].at]);
}
function pointAt(r, d) {
  if (d <= 0) return r.coords[0];
  if (d >= r.total) return r.coords.at(-1);
  let i = 1;
  while (r.cum[i] < d) i++;
  const t = (d - r.cum[i - 1]) / (r.cum[i] - r.cum[i - 1] || 1);
  const p = r.coords[i - 1], q = r.coords[i];
  return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
}
function slice(r, d0, d1) {
  const out = [pointAt(r, d0)];
  for (let i = 0; i < r.coords.length; i++) if (r.cum[i] > d0 && r.cum[i] < d1) out.push(r.coords[i]);
  out.push(pointAt(r, d1));
  return out;
}
const ring = (c, rx, ry) => [...Array(73)].map((_, i) => { const a = (i / 72) * 2 * Math.PI; return [c[0] + Math.cos(a) * rx, c[1] + Math.sin(a) * ry]; });
const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

async function loadStyle() {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 5000);
    const r = await fetch(STYLE_URL, { signal: ctl.signal });
    clearTimeout(t);
    if (!r.ok) throw new Error("style");
    return { style: await r.json(), city: true };
  } catch {
    return { style: BARE_STYLE, city: false };
  }
}

// Recolour the base map to the room's slate-navy, so only the agents and their messages carry colour.
function tint(map) {
  const set = (id, prop, v) => { try { if (map.getLayer(id)) map.setPaintProperty(id, prop, v); } catch { /* layer differs between style versions */ } };
  set("background", "background-color", "#060c18");
  set("water", "fill-color", "#0a2145");
  set("waterway", "line-color", "#0a2145");
  set("landuse_residential", "fill-color", "#081122");
  set("landuse_park", "fill-color", "#0a1b2c");
  set("landcover_wood", "fill-color", "#0a1b2c");
  set("building", "fill-color", "#0c1830");
  for (const l of map.getStyle().layers) {
    if (l.type === "line" && /^(highway|road)/.test(l.id)) {
      set(l.id, "line-color", /casing/.test(l.id) ? "#0a1426" : /major|motorway/.test(l.id) ? "#1d3157" : "#16264a");
    }
    if (l.type === "line" && /^railway/.test(l.id)) set(l.id, "line-color", "#15233f");
    if (l.type === "symbol") {
      set(l.id, "text-color", "#6a82ab");
      set(l.id, "text-halo-color", "#060c18");
      set(l.id, "text-halo-width", 1.2);
      set(l.id, "icon-opacity", 0.35);
    }
  }
}

function addLayers(map, city) {
  if (city && map.getSource("openmaptiles")) {
    map.addLayer({ id: "rr-b3d", type: "fill-extrusion", source: "openmaptiles", "source-layer": "building", minzoom: 13,
      paint: {
        "fill-extrusion-color": ["interpolate", ["linear"], ["coalesce", ["get", "render_height"], 10], 0, "#13213d", 18, "#1c3260", 40, "#2a4a85"],
        "fill-extrusion-height": ["coalesce", ["get", "render_height"], 10],
        "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0],
        "fill-extrusion-opacity": 0.9,
      } });
  }
  const below = map.getLayer("rr-b3d") ? "rr-b3d" : undefined;
  // the event site, coloured by the heat level
  map.addSource("rr-zone", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring(DEFAULT_SITE, 0.0021, 0.00145)] } } });
  map.addLayer({ id: "rr-zone-fill", type: "fill", source: "rr-zone", paint: { "fill-color": "#22d3ee", "fill-opacity": 0.1 } }, below);
  map.addLayer({ id: "rr-zone-line", type: "line", source: "rr-zone", paint: { "line-color": "#22d3ee", "line-width": 1.6, "line-dasharray": [2, 2], "line-opacity": 0.8 } });
  // every street route an agent-to-agent message can take, as a hairline
  const base = Object.entries(ROUTES).map(([k, c]) => ({ type: "Feature", properties: { k }, geometry: { type: "LineString", coordinates: c } }));
  map.addSource("rr-routes", { type: "geojson", data: fc(base) });
  map.addLayer({ id: "rr-routes", type: "line", source: "rr-routes", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#5b9bff", "line-width": 1.8, "line-opacity": 0.5 } });
  // facts: a thin data line from the real place to the ministry that owns it
  map.addSource("rr-data", { type: "geojson", data: fc() });
  map.addLayer({ id: "rr-data", type: "line", source: "rr-data", paint: { "line-color": ["get", "c"], "line-width": 1.3, "line-dasharray": [1, 2.2], "line-opacity": ["get", "o"] } });
  // a message in flight: comet trail and head
  map.addSource("rr-trail", { type: "geojson", data: fc() });
  map.addLayer({ id: "rr-trail-glow", type: "line", source: "rr-trail", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "c"], "line-width": 14, "line-blur": 9, "line-opacity": ["*", 0.6, ["get", "o"]] } });
  map.addLayer({ id: "rr-trail", type: "line", source: "rr-trail", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "c"], "line-width": 3.2, "line-opacity": ["get", "o"] } });
  map.addSource("rr-head", { type: "geojson", data: fc() });
  map.addLayer({ id: "rr-head-glow", type: "circle", source: "rr-head", paint: { "circle-radius": 17, "circle-color": ["get", "c"], "circle-opacity": 0.32, "circle-blur": 0.9, "circle-pitch-alignment": "map" } });
  map.addLayer({ id: "rr-head", type: "circle", source: "rr-head", paint: { "circle-radius": 5.5, "circle-color": "#ffffff", "circle-stroke-color": ["get", "c"], "circle-stroke-width": 2.5 } });
}

// Put the seven actors inside the free part of the screen: under the header, above the hologram.
// fitBounds ignores the pitch, so the frame is found by projecting the real points and correcting.
function frame(map, extra = null) {
  const box = map.getContainer();
  const w = box.clientWidth, h = box.clientHeight;
  const x0 = w * 0.072, x1 = w * 0.925, y0 = h * 0.37, y1 = h * 0.63;
  map.jumpTo({ center: [11.3495, 46.4985], zoom: 14.8, ...CAMERA });
  const span = () => {
    const pts = ORDER.map((id) => map.project(AGENTS[id].at)).concat(extra ? [map.project(extra)] : []);
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
    return { minx: Math.min(...xs), maxx: Math.max(...xs), miny: Math.min(...ys), maxy: Math.max(...ys) };
  };
  for (let i = 0; i < 7; i++) {
    let b = span();
    const s = Math.min((x1 - x0) / (b.maxx - b.minx), (y1 - y0) / (b.maxy - b.miny));
    map.jumpTo({ zoom: map.getZoom() + Math.log2(s) });
    b = span();
    map.panBy([(b.minx + b.maxx) / 2 - (x0 + x1) / 2, (b.miny + b.maxy) / 2 - (y0 + y1) / 2], { animate: false });
  }
}

const clip = (s, n) => (s && s.length > n ? `${s.slice(0, n - 1).trim()}…` : s || "");

// ---- a ministry's desks: they pop out of the ministry when they work, and fold back in a few seconds later
const HOLD = 7000, FADE = 650;

function Desks({ id, room, mode }) {
  const [tick, setTick] = useState(0);
  const slots = DESK_SLOTS[id];
  const toward = slots.label;
  const mine = Object.values(room.desks).filter((d) => d.ministry === id).sort((a, b) => a.first - b.first);
  const now = Date.now();
  // a late joiner to a live run gets the whole history at once: only fresh activity pops a desk out
  const alive = (d) => now - d.at < HOLD && !(mode === "live" && d.ts && now - Date.parse(d.ts) > 15000);

  useEffect(() => {
    const t = Date.now();
    const next = mine.flatMap((d) => [d.at + HOLD - FADE, d.at + HOLD]).filter((x) => x > t);
    if (!next.length) return undefined;
    const h = setTimeout(() => setTick((k) => k + 1), Math.min(...next) - t + 30);
    return () => clearTimeout(h);
  }, [room.desks, tick]);      // eslint-disable-line react-hooks/exhaustive-deps

  const boss = AGENTS[id].name;
  return (
    <span className={`desks to-${toward}`} aria-hidden="true">
      {mine.map((d, slot) => {
        if (!alive(d)) return null;
        // a fourth desk (unknown staff id) continues the column
        const [x, y] = slots.at[slot] || [slots.at.at(-1)[0], slots.at.at(-1)[1] + (slot - slots.at.length + 1) * 38];
        const tone = d.state === "vetted" ? (d.thrown ? "bad" : "good") : d.state;
        const line = d.state === "fetching" ? `fetching ${clip(d.job || "data", 22)}`
          : d.state === "delivered" ? `${d.facts.length} fact${d.facts.length === 1 ? "" : "s"} sent up`
          : d.thrown ? `${boss} threw out ${d.thrown}` : `${boss} kept ${d.kept}`;
        return (
          <span key={d.id} className={`desk ${tone} ${now - d.at > HOLD - FADE ? "out" : ""}`}
            style={{ "--x": `${x}px`, "--y": `${y}px`, "--a": `${Math.atan2(y, x)}rad`, "--len": `${Math.hypot(x, y)}px` }}>
            <span className="wire"><i key={`${d.state}-${d.seq}`} className={d.state === "delivered" ? "up" : "down"} /></span>
            <span className="node"><i /></span>
            <span className="dlabel"><b>{d.name}</b><em key={`${d.state}-${d.seq}`}>{line}</em></span>
          </span>
        );
      })}
    </span>
  );
}

// One actor standing on its building. The gem floats on a stem above the real spot.
function Pin({ id, room, mode, onOpen }) {
  const a = AGENTS[id];
  const ministry = MINISTRIES.includes(id);
  const idle = ministry && room.question && room.departments.length > 0 && !room.departments.includes(id);
  const skipped = room.skipped.find((x) => x.actor === id);
  const speaking = room.speaker === id;
  const facts = Object.values(room.facts).filter((f) => f.owner === id);
  const status = id === "operator" ? room.site : idle ? "not needed" : room.status[id];
  return (
    <button
      type="button"
      className={`pin ${a.big ? "big" : ""} ${a.branch} ${room.tone[id] || ""} ${speaking ? "speaking" : ""} ${idle ? "idle" : ""}`}
      style={{ "--c": a.color, "--lift": `${a.lift}px` }}
      onClick={(ev) => onOpen(id, ev.currentTarget.querySelector(".gem").getBoundingClientRect())}
      title={idle && skipped ? `Not called: ${skipped.reason}` : `${a.name} · ${a.place}. Click for its own conversation.`}
    >
      <span className={`head ${a.side}`}>
        {speaking && room.line && <span className={`bubble pop-${a.pop}`} key={room.lineSeq}>{clip(room.line, 96)}</span>}
        {ministry && <Desks id={id} room={room} mode={mode} />}
        <span className="gem"><i /></span>
        <span className="tag">
          <b>{a.name}</b>
          {status ? <em>{status}</em> : <small>{a.place}</small>}
          {ministry && facts.length > 0 && (
            <span className="gems" aria-label={`${facts.length} facts`}>
              {facts.map((f) => <i key={f.id} className={f.rejected ? "rejected" : f.live ? "live" : "notlive"} />)}
            </span>
          )}
        </span>
      </span>
      <span className="stem" />
    </button>
  );
}

export default function MapView({ room, mode, onAgent }) {
  const box = useRef(null);
  const mapRef = useRef(null);
  const [pins, setPins] = useState(null);      // agent id -> marker element
  const [city, setCity] = useState(true);
  const flights = useRef([]);
  const datalines = useRef([]);
  const factMarkers = useRef(new Map());
  const agentMarkers = useRef({});
  const raf = useRef(0);
  const seen = useRef(0);
  const incident = useRef(null);
  const focus = useRef(null);

  // ---- the map, once
  useEffect(() => {
    let dead = false;
    let map;
    const els = {};
    (async () => {
      const { style, city: hasCity } = await loadStyle();
      if (dead) return;
      setCity(hasCity);
      map = new maplibregl.Map({ container: box.current, style, center: [11.352, 46.4984], zoom: 14.6, ...CAMERA, antialias: true, attributionControl: false, maxPitch: 70 });
      map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
      mapRef.current = map;
      window.__rrmap = map;
      map.on("load", () => {
        if (dead) return;
        if (hasCity) tint(map);
        addLayers(map, hasCity);
        frame(map);
        for (const id of ORDER) {
          const el = document.createElement("div");
          el.className = "pin-host";
          els[id] = el;
          const marker = new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat(AGENTS[id].at).addTo(map);
          agentMarkers.current[id] = marker;
        }
        setPins(els);
        document.documentElement.dataset.map = "ready";
      });
    })();
    const onResize = () => { if (mapRef.current?.loaded()) frame(mapRef.current, focus.current); };
    window.addEventListener("resize", onResize);
    return () => { dead = true; window.removeEventListener("resize", onResize); cancelAnimationFrame(raf.current); map?.remove(); mapRef.current = null; };
  }, []);

  // ---- animation loop: only runs while something is moving
  const tick = () => {
    const map = mapRef.current;
    if (!map || !map.getSource("rr-trail")) { raf.current = 0; return; }
    const now = performance.now();
    const trails = [], heads = [], lines = [];
    flights.current = flights.current.filter((f) => now < f.t0 + f.dur + 700);
    for (const f of flights.current) {
      const t = Math.min(1, Math.max(0, (now - f.t0) / f.dur));
      const d = ease(t) * f.r.total;
      const fade = t < 1 ? 1 : Math.max(0, 1 - (now - f.t0 - f.dur) / 700);
      const tail = Math.max(0, d - f.r.total * 0.55 * (t < 1 ? 1 : fade));
      if (d > 0) trails.push({ type: "Feature", properties: { c: f.c, o: fade }, geometry: { type: "LineString", coordinates: slice(f.r, tail, d) } });
      if (t > 0 && t < 1) heads.push({ type: "Feature", properties: { c: f.c }, geometry: { type: "Point", coordinates: pointAt(f.r, d) } });
    }
    datalines.current = datalines.current.filter((l) => now < l.t0 + 1500);
    for (const l of datalines.current) {
      const o = Math.max(0, 1 - (now - l.t0) / 1500);
      lines.push({ type: "Feature", properties: { c: l.c, o: o * 0.9 }, geometry: { type: "LineString", coordinates: [l.a, l.b] } });
    }
    map.getSource("rr-trail").setData(fc(trails));
    map.getSource("rr-head").setData(fc(heads));
    map.getSource("rr-data").setData(fc(lines));
    raf.current = flights.current.length || datalines.current.length ? requestAnimationFrame(tick) : 0;
  };
  const kick = () => { if (!raf.current) raf.current = requestAnimationFrame(tick); };

  // ---- a message leaves one building and travels the streets to another
  useEffect(() => {
    const p = room.pulse;
    if (!p || !pins || p.seq === seen.current) return;
    seen.current = p.seq;
    // a late joiner receives the whole run at once: do not replay old messages as traffic
    if (mode === "live" && p.ts && Date.now() - Date.parse(p.ts) > 8000) return;
    const c = p.news ? "#ffb020" : p.raw === "constitution" ? "#ffb020" : p.tone === "bad" ? "#ff4d5e" : AGENTS[p.from].color;
    p.to.forEach((to, i) => {
      const r = routeBetween(p.from, to);
      flights.current.push({ r, c, t0: performance.now() + i * 140, dur: Math.min(2300, 850 + r.total * 0.62) });
    });
    kick();
  }, [room.pulse, pins, mode]);

  // ---- facts appear at their real places; a data line shows which ministry they belong to
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !pins) return;
    const have = factMarkers.current;
    const ids = new Set(Object.keys(room.facts));
    for (const [id, m] of have) if (!ids.has(id)) { m.marker.remove(); have.delete(id); }
    for (const f of Object.values(room.facts)) {
      if (f.lat == null || f.lon == null) continue;
      const tone = f.rejected ? "rejected" : f.live ? "live" : "notlive";
      let m = have.get(f.id);
      if (!m) {
        const host = document.createElement("div");      // maplibre owns this element's classes and transform
        host.innerHTML = '<div class="fact"><i></i><span></span></div>';
        m = { el: host.firstChild, marker: new maplibregl.Marker({ element: host }).setLngLat([f.lon, f.lat]).addTo(map) };
        have.set(f.id, m);
        if (AGENTS[f.owner]) { datalines.current.push({ a: [f.lon, f.lat], b: AGENTS[f.owner].at, c: AGENTS[f.owner].color, t0: performance.now() }); kick(); }
      }
      m.el.className = `fact ${tone}`;
      m.el.style.setProperty("--c", AGENTS[f.owner]?.color || "#7f95ba");
      m.el.lastChild.textContent = f.rejected ? `${f.label} · thrown out` : f.label;
    }
  }, [room.facts, pins]);

  // ---- where it happened: the zone and a marker move to the place named in the question
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !pins || !map.getSource("rr-zone")) return;
    const pl = room.place;
    const c = pl ? [pl.lon, pl.lat] : (room.siteLocation || DEFAULT_SITE);
    const r = pl?.radius_m || 0;
    const rx = r ? r / (111320 * Math.cos((c[1] * Math.PI) / 180)) : 0.0021;
    const ry = r ? r / 110540 : 0.00145;
    map.getSource("rr-zone").setData({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring(c, rx, ry)] } });
    if (!pl && !room.siteLocation) {
      incident.current?.remove();
      incident.current = null;
      if (focus.current) { focus.current = null; frame(map); }
      return;
    }
    if (!incident.current) {
      const host = document.createElement("div");
      host.innerHTML = '<div class="incident"><i></i><span></span></div>';
      incident.current = new maplibregl.Marker({ element: host }).setLngLat(c).addTo(map);
    } else incident.current.setLngLat(c);
    const wide = r >= 1000;
    const what = pl && /heat/i.test(pl.threat) ? "Heat wave" : pl && /flood|rain/i.test(pl.threat) ? "Flood" : "Incident";
    const locName = pl ? pl.name : (room.sitePlace || "Incident location");
    incident.current.getElement().querySelector("span").textContent =
      wide ? `${what} area: ${pl?.found ? "around " + pl.name : "Bolzano"} (estimate)` : (pl?.found || room.sitePlace) ? `${what}: ${locName}` : `${what}: place not given, city centre`;
    focus.current = wide ? null : c;
    frame(map, focus.current);

    if (agentMarkers.current?.["operator"]) {
      agentMarkers.current["operator"].setLngLat(c);
    }
    AGENTS.operator.at = c;
    if (room.sitePlace || pl?.name) {
      AGENTS.operator.place = pl?.name || room.sitePlace;
    }
  }, [room.place, room.siteLocation, room.sitePlace, pins]);

  // ---- the event site changes colour with the heat
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !pins || !map.getLayer("rr-zone-fill")) return;
    const spot = room.place && !/heat/i.test(room.place.threat || "");     // an accident, a broken bridge, a flood: red
    const c = spot ? "#ff3b4e" : room.heat == null ? "#22d3ee" : room.heat >= 39 ? "#ff3b4e" : room.heat >= 32 ? "#ff8a2f" : "#22d3ee";
    map.setPaintProperty("rr-zone-fill", "fill-color", c);
    map.setPaintProperty("rr-zone-fill", "fill-opacity", spot ? 0.22 : room.heat >= 39 ? 0.3 : room.heat >= 32 ? 0.2 : 0.1);
    map.setPaintProperty("rr-zone-line", "line-color", c);
  }, [room.heat, room.place, pins]);

  return (
    <div className="map-wrap">
      <div ref={box} className="map" />
      <div className="map-shade" aria-hidden="true" />
      {!city && <p className="map-note">City map could not be loaded. Agents, routes and messages are live.</p>}
      <button type="button" className="recenter" onClick={() => mapRef.current && frame(mapRef.current)} title="Back to the whole city">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><circle cx="12" cy="12" r="3.2" /><path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4" /></svg>
      </button>
      {pins && ORDER.map((id) => createPortal(<Pin id={id} room={room} mode={mode} onOpen={onAgent} />, pins[id], id))}
    </div>
  );
}
