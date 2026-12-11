// Panel administratora Smart Traffic IIoT
// Dane na żywo: WebSocket /ws ; polecenia: REST API (nagłówek X-Admin-Token)
const APPROACHES = ["N", "S", "E", "W"];
const NAMES = { N: "Północ", S: "Południe", E: "Wschód", W: "Zachód" };
const COLORS = { N: "#4cc9f0", S: "#f8961e", E: "#90be6d", W: "#c77dff" };
const MODE_LABELS = { adaptive: "Adaptacyjny", fixed: "Stały cykl", night: "Nocny" };
const STAGE_LABELS = { green: "zielone", yellow: "żółte", all_red: "wszystkie czerwone", night: "migające żółte" };
const LIGHT = { red: "#ff4d4f", yellow: "#f5c518", green: "#2ecc71", off: "#262c33" };
const SVGNS = "http://www.w3.org/2000/svg";

let token = sessionStorage.getItem("adminToken") || "";
let pendingAction = null;
let last = null;
const series = { t: [], N: [], S: [], E: [], W: [] };
const HISTORY_S = 300;

const $ = (id) => document.getElementById(id);
function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

// ---------------------------------------------------------------- mapa SVG
const map = $("map");
const lights = {};   // lights[a] = {red, yellow, green}
const qLabels = {};
let carsLayer;

function drawStatic() {
  el("rect", { x: 0, y: 0, width: 500, height: 500, fill: "#14301f" }, map);
  el("rect", { x: 200, y: 0, width: 100, height: 500, fill: "#2b2f36" }, map);
  el("rect", { x: 0, y: 200, width: 500, height: 100, fill: "#2b2f36" }, map);
  // linie środkowe
  const dash = { stroke: "#d9d9d9", "stroke-width": 2, "stroke-dasharray": "10 10" };
  el("line", { x1: 250, y1: 0, x2: 250, y2: 192, ...dash }, map);
  el("line", { x1: 250, y1: 308, x2: 250, y2: 500, ...dash }, map);
  el("line", { x1: 0, y1: 250, x2: 192, y2: 250, ...dash }, map);
  el("line", { x1: 308, y1: 250, x2: 500, y2: 250, ...dash }, map);
  // linie zatrzymania
  const stop = { stroke: "#fff", "stroke-width": 4 };
  el("line", { x1: 200, y1: 196, x2: 250, y2: 196, ...stop }, map);   // N
  el("line", { x1: 250, y1: 304, x2: 300, y2: 304, ...stop }, map);   // S
  el("line", { x1: 304, y1: 200, x2: 304, y2: 250, ...stop }, map);   // E
  el("line", { x1: 196, y1: 250, x2: 196, y2: 300, ...stop }, map);   // W
  // przejścia dla pieszych (zebra)
  for (let i = 0; i < 6; i++) {
    const o = 204 + i * 16;
    el("rect", { x: o, y: 178, width: 9, height: 14, fill: "#cfd3d8", opacity: .5 }, map);
    el("rect", { x: o, y: 308, width: 9, height: 14, fill: "#cfd3d8", opacity: .5 }, map);
    el("rect", { x: 178, y: o, width: 14, height: 9, fill: "#cfd3d8", opacity: .5 }, map);
    el("rect", { x: 308, y: o, width: 14, height: 9, fill: "#cfd3d8", opacity: .5 }, map);
  }
  carsLayer = el("g", {}, map);
  // sygnalizatory: [x, y, etykieta x, y]
  const heads = { N: [160, 120], E: [330, 140], S: [320, 324], W: [150, 316] };
  for (const a of APPROACHES) {
    const [x, y] = heads[a];
    const g = el("g", {}, map);
    el("rect", { x, y, width: 22, height: 58, rx: 5, fill: "#111", stroke: "#444" }, g);
    lights[a] = {
      red: el("circle", { cx: x + 11, cy: y + 11, r: 7 }, g),
      yellow: el("circle", { cx: x + 11, cy: y + 29, r: 7 }, g),
      green: el("circle", { cx: x + 11, cy: y + 47, r: 7 }, g),
    };
    const lx = a === "N" || a === "W" ? x - 8 : x + 30;
    const anchor = a === "N" || a === "W" ? "end" : "start";
    const t = el("text", { x: lx, y: y + 22, fill: COLORS[a], "font-size": 15, "font-weight": 700, "text-anchor": anchor }, g);
    t.textContent = NAMES[a];
    qLabels[a] = el("text", { x: lx, y: y + 42, fill: "#e6edf3", "font-size": 13, "text-anchor": anchor }, g);
  }
}

function car(x, y, w, h, color) {
  el("rect", { x, y, width: w, height: h, rx: 4, fill: color, stroke: "#0008" }, carsLayer);
}

function drawCars(queues) {
  carsLayer.innerHTML = "";
  const L = 22, G = 6, MAX = 5;
  for (const a of APPROACHES) {
    const q = queues[a] || 0, n = Math.min(q, MAX);
    for (let i = 0; i < n; i++) {
      const d = i * (L + G);
      if (a === "N") car(213, 170 - d - L, 24, L, COLORS.N);
      if (a === "S") car(263, 330 + d, 24, L, COLORS.S);
      if (a === "E") car(330 + d, 213, L, 24, COLORS.E);
      if (a === "W") car(170 - d - L, 263, L, 24, COLORS.W);
    }
    if (q > MAX) {
      const pos = { N: [225, 6], S: [275, 498], E: [494, 230], W: [6, 280] }[a];
      const t = el("text", { x: pos[0], y: pos[1] + (a === "N" ? 12 : a === "S" ? -4 : 0), fill: "#fff",
        "font-size": 12, "font-weight": 700, "text-anchor": a === "E" ? "end" : a === "W" ? "start" : "middle" }, carsLayer);
      t.textContent = `+${q - MAX}`;
    }
  }
}

function drawLights(signals) {
  for (const a of APPROACHES) {
    const s = signals ? signals[a] : "off";
    const L = lights[a];
    for (const c of ["red", "yellow", "green"]) {
      L[c].setAttribute("fill", LIGHT.off);
      L[c].classList.remove("blink");
    }
    if (s === "red") L.red.setAttribute("fill", LIGHT.red);
    else if (s === "yellow") L.yellow.setAttribute("fill", LIGHT.yellow);
    else if (s === "green") L.green.setAttribute("fill", LIGHT.green);
    else if (s === "yellow_blink") { L.yellow.setAttribute("fill", LIGHT.yellow); L.yellow.classList.add("blink"); }
  }
}

// ---------------------------------------------------------------- render
function render(s) {
  last = s;
  const c = s.controller || {};
  const sim = s.simulator || {};
  const queues = {};
  for (const a of APPROACHES) queues[a] = s.sensors?.[a]?.queue ?? sim.queues?.[a] ?? 0;

  // połączenie i urządzenia
  const conn = $("conn");
  conn.textContent = s.mqtt_connected ? "MQTT połączony" : "MQTT rozłączony";
  conn.className = "pill " + (s.mqtt_connected ? "ok" : "bad");
  const names = { simulator: "symulator", controller: "sterownik", signals: "sygnalizatory", backend: "backend" };
  $("devices").innerHTML = Object.keys(names).map((k) =>
    `<span class="dev"><span class="dot ${s.devices?.[k]?.online ? "on" : ""}"></span>${names[k]}</span>`).join("");

  // mapa
  drawCars(queues);
  drawLights(s.signals?.signals);
  for (const a of APPROACHES) qLabels[a].textContent = `kolejka: ${queues[a]}`;
  $("queueSummary").innerHTML = APPROACHES.map((a) =>
    `<div class="qbox" style="border-color:${COLORS[a]}"><label>${NAMES[a]}</label><b>${queues[a]}</b> <span class="muted small">aut · ${sim.arrivals_per_min?.[a] ?? 0}/min</span></div>`).join("");
  $("scenarioLabel").textContent = sim.scenario ? `scenariusz: ${scenarioNames[sim.scenario] || sim.scenario}` : "";

  // status sterownika
  $("mode").textContent = MODE_LABELS[c.mode] || "–";
  $("phase").textContent = c.stage === "night" ? "–" : (c.phase === "NS" ? "Północ–Południe" : c.phase === "EW" ? "Wschód–Zachód" : "–");
  $("tstage").textContent = c.t_stage != null ? `${c.t_stage.toFixed(0)} s` : "–";
  $("switches").textContent = c.switch_count ?? "–";
  $("reason").textContent = c.reason || "–";
  const badge = $("stageBadge");
  badge.textContent = STAGE_LABELS[c.stage] || "brak danych";
  badge.className = "pill " + (c.stage === "green" ? "ok" : c.stage ? "warn" : "bad");
  document.querySelectorAll("#modeSeg button").forEach((b) => b.classList.toggle("active", b.dataset.mode === c.mode));

  // banery
  const banner = $("banner");
  let msg = null, cls = "warning";
  if (s.signals?.fail_safe) { msg = `⚠ ALARM: sygnalizatory w trybie awaryjnym – ${s.signals.error || "konflikt"}. Wymagany reset.`; cls = "error"; }
  else if (c.degraded) { msg = "⚠ Brak danych z czujników – sterownik pracuje w trybie awaryjnym (stały cykl)."; cls = "error"; }
  else if (c.override) { msg = `🚑 Priorytet dla pojazdu uprzywilejowanego: oś ${c.override.phase === "NS" ? "Północ–Południe" : "Wschód–Zachód"}, pozostało ${c.override.remaining.toFixed(0)} s`; }
  else if (!s.mqtt_connected) { msg = "Brak połączenia z brokerem MQTT."; cls = "error"; }
  banner.classList.toggle("hidden", !msg);
  if (msg) { banner.textContent = msg; banner.className = "banner " + cls; }
  $("resetBtn").classList.toggle("hidden", !s.signals?.fail_safe);
  const fb = $("faultBtn");
  fb.textContent = `Awaria czujników: ${sim.sensor_fault ? "WŁ" : "WYŁ"}`;
  fb.classList.toggle("toggled", !!sim.sensor_fault);

  // statystyki
  $("passed").textContent = sim.passed ?? "–";
  $("avgWait").textContent = sim.avg_wait != null ? `${sim.avg_wait.toFixed(1)} s` : "–";
  $("maxWait").textContent = sim.max_wait != null ? `${sim.max_wait.toFixed(0)} s` : "–";
  $("totalQueue").textContent = APPROACHES.reduce((x, a) => x + queues[a], 0);

  // konfiguracja (nie nadpisujemy, gdy użytkownik edytuje)
  if (s.config && !$("cfgForm").contains(document.activeElement)) {
    for (const [k, v] of Object.entries(s.config)) {
      const inp = $("cfgForm").elements[k];
      if (inp) inp.value = v;
    }
  }
  if (sim.scenario && document.activeElement !== $("scenario")) $("scenario").value = sim.scenario;

  // seria do wykresu (co ~2 s)
  const now = s.ts;
  if (!series.t.length || now - series.t[series.t.length - 1] >= 2) {
    series.t.push(now);
    for (const a of APPROACHES) series[a].push(queues[a]);
    while (series.t.length && now - series.t[0] > HISTORY_S) { series.t.shift(); for (const a of APPROACHES) series[a].shift(); }
    drawChart();
  }
}

// ---------------------------------------------------------------- wykres
function drawChart() {
  const cv = $("chart"), ctx = cv.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, H = 220;
  cv.width = W * dpr; cv.height = H * dpr; ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);
  const pad = { l: 34, r: 10, t: 10, b: 24 };
  const now = series.t.length ? series.t[series.t.length - 1] : Date.now() / 1000;
  const maxQ = Math.max(5, ...APPROACHES.flatMap((a) => series[a]));
  const yMax = Math.ceil(maxQ / 5) * 5;
  const X = (t) => pad.l + (1 - (now - t) / HISTORY_S) * (W - pad.l - pad.r);
  const Y = (q) => H - pad.b - (q / yMax) * (H - pad.t - pad.b);
  ctx.font = "11px system-ui"; ctx.fillStyle = "#8b98a5"; ctx.strokeStyle = "#2a333d"; ctx.lineWidth = 1;
  for (let i = 0; i <= 5; i++) {
    const q = (yMax / 5) * i, y = Y(q);
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(W - pad.r, y); ctx.stroke();
    ctx.fillText(q.toFixed(0), 6, y + 4);
  }
  for (let m = 0; m <= 5; m++) {
    const x = X(now - m * 60);
    ctx.fillText(m === 0 ? "teraz" : `-${m} min`, x - (m === 0 ? 28 : 14), H - 6);
  }
  ctx.lineWidth = 2;
  for (const a of APPROACHES) {
    ctx.strokeStyle = COLORS[a]; ctx.beginPath();
    series.t.forEach((t, i) => { const x = X(t), y = Y(series[a][i]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
    ctx.stroke();
  }
}

// ---------------------------------------------------------------- API
async function api(method, path, body) {
  const r = await fetch(path, {
    method, headers: { "Content-Type": "application/json", "X-Admin-Token": token },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) { token = ""; sessionStorage.removeItem("adminToken"); updateLogin(); throw new Error("401"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
  return data;
}

function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 2500);
}

function admin(method, path, body, okMsg) {
  const run = () => api(method, path, body).then(() => { toast(okMsg); loadEvents(); })
    .catch((e) => { if (e.message === "401") { pendingAction = run; showLogin(); } else toast("Błąd: " + e.message); });
  if (!token) { pendingAction = run; showLogin(); } else run();
}

function showLogin() { $("loginErr").textContent = ""; $("loginModal").classList.remove("hidden"); $("tokenInput").focus(); }
function updateLogin() { $("loginBtn").textContent = token ? "Wyloguj (admin)" : "Zaloguj"; }

$("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  token = $("tokenInput").value;
  try {
    await api("POST", "/api/auth/check");
    sessionStorage.setItem("adminToken", token);
    $("loginModal").classList.add("hidden"); $("tokenInput").value = "";
    updateLogin();
    if (pendingAction) { const p = pendingAction; pendingAction = null; p(); }
  } catch { $("loginErr").textContent = "Niepoprawne hasło"; }
});
$("loginCancel").onclick = () => { pendingAction = null; $("loginModal").classList.add("hidden"); };
$("loginBtn").onclick = () => { if (token) { token = ""; sessionStorage.removeItem("adminToken"); updateLogin(); } else showLogin(); };

document.querySelectorAll("#modeSeg button").forEach((b) =>
  b.onclick = () => admin("POST", "/api/mode", { mode: b.dataset.mode }, `Tryb: ${MODE_LABELS[b.dataset.mode]}`));
document.querySelectorAll("[data-override]").forEach((b) =>
  b.onclick = () => admin("POST", "/api/override", { phase: b.dataset.override, duration: 20 }, "Wysłano żądanie priorytetu"));
$("cancelOverride").onclick = () => admin("DELETE", "/api/override", null, "Priorytet anulowany");
$("scenario").onchange = (e) => admin("POST", "/api/simulator/scenario", { scenario: e.target.value }, "Zmieniono scenariusz");
$("faultBtn").onclick = () => admin("POST", "/api/simulator/sensor-fault", { active: !last?.simulator?.sensor_fault }, "Przełączono awarię czujników");
$("conflictBtn").onclick = () => admin("POST", "/api/signal/test-conflict", null, "Wysłano kolizyjny rozkaz (test)");
$("resetBtn").onclick = () => admin("POST", "/api/signal/reset", null, "Zresetowano alarm");
$("cfgForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const body = {};
  for (const inp of e.target.querySelectorAll("input")) if (inp.value !== "") body[inp.name] = Number(inp.value);
  admin("PUT", "/api/config", body, "Zapisano konfigurację");
});

// ---------------------------------------------------------------- dziennik
const fmtTime = (ts) => new Date(ts * 1000).toLocaleTimeString("pl-PL");
async function loadEvents() {
  try {
    const ev = await (await fetch("/api/events?limit=40")).json();
    $("events").innerHTML = ev.map((e) =>
      `<li class="${e.level}"><time>${fmtTime(e.ts)}</time><span class="src">${e.source}</span><span class="msg">${e.message.replace(/</g, "&lt;")}</span></li>`).join("");
  } catch { /* backend chwilowo niedostępny */ }
}

// ---------------------------------------------------------------- start
let scenarioNames = {};
async function init() {
  drawStatic();
  updateLogin();
  $("chartLegend").innerHTML = APPROACHES.map((a) => `<span><i style="background:${COLORS[a]}"></i>${NAMES[a]}</span>`).join("");
  try {
    const sc = await (await fetch("/api/scenarios")).json();
    scenarioNames = Object.fromEntries(sc.map((s) => [s.id, s.label]));
    $("scenario").innerHTML = sc.map((s) => `<option value="${s.id}">${s.label}</option>`).join("");
    const hist = await (await fetch("/api/history?minutes=5&bucket=2")).json();
    for (const h of hist) { series.t.push(h.ts); for (const a of APPROACHES) series[a].push(h[a] ?? 0); }
  } catch { /* brak */ }
  drawChart();
  loadEvents();
  setInterval(loadEvents, 3000);
  connect();
}

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onmessage = (m) => render(JSON.parse(m.data));
  ws.onclose = () => {
    $("conn").textContent = "brak połączenia z serwerem"; $("conn").className = "pill bad";
    setTimeout(connect, 2000);
  };
}
window.addEventListener("resize", drawChart);
init();
