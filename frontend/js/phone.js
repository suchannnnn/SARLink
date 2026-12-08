// phone.js - the REAL GPS node (report option A: web client in the phone browser).
//
//   pairing    node ID + node key (issued by the private admin app) -> GET /api/v1/ingest/whoami
//   tracking   navigator.geolocation.watchPosition (high accuracy)
//   sending    one WSS connection to /ws/ingest (fix every 3 s, heartbeat every 5 s), each frame acked;
//              falls back to HTTPS POST /api/v1/ingest/* if the WebSocket cannot be used
//   offline    messages stay in a localStorage outbox and are replayed IN ORDER with buffered=true
//   sequence   persisted in localStorage so messageIds stay unique across reloads
//
// Why WSS first: through ngrok's free plan every POST counts against a monthly request quota;
// one WebSocket is one request no matter how many fixes it carries.
// Browsers only allow geolocation on a secure origin, which ngrok's HTTPS URL provides.

const $ = (id) => document.getElementById(id);
const LS = { cfg: "sarlink.phone.cfg", seq: "sarlink.phone.seq", box: "sarlink.phone.outbox" };
const FIX_EVERY_MS = 3000, BEAT_EVERY_MS = 5000, MAX_BOX = 3000;
const NGROK = { "ngrok-skip-browser-warning": "1" };   // skip ngrok's free-plan interstitial page

const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem(k); } catch {} },
};

let cfg = store.get(LS.cfg, null);
let outbox = store.get(LS.box, []);
let seq = store.get(LS.seq, 0);
let latest = null, lastSentFix = null, battery = null, watchId = null, timers = [], wake = null;
let offline = false, sending = false, sent = 0;

function nextSeq() { seq += 1; store.set(LS.seq, seq); return seq; }
function headers() { return { "Content-Type": "application/json", "X-Node-Id": cfg.nodeId, "X-Node-Key": cfg.nodeKey, ...NGROK }; }
function show(el, text, ok = false) { el.hidden = !text; el.textContent = text || ""; el.className = ok ? "msg ok" : "msg"; }

// ---------------------------------------------------------------- pairing
async function pair() {
  const c = { nodeId: $("nodeId").value.trim().toUpperCase(), nodeKey: $("nodeKey").value.trim(), opId: $("opId").value.trim().toUpperCase() };
  if (!c.nodeId || !c.nodeKey || !c.opId) return show($("pairMsg"), "Fill in all three fields.");
  try {
    const r = await fetch("api/v1/ingest/whoami", { headers: { "X-Node-Id": c.nodeId, "X-Node-Key": c.nodeKey, ...NGROK } });
    if (!r.ok) return show($("pairMsg"), r.status === 401 ? "Node ID or key is wrong, or this node was revoked." : `Server said ${r.status}`);
    cfg = c; store.set(LS.cfg, cfg); render();
  } catch { show($("pairMsg"), "Cannot reach the server. Check the URL and your connection."); }
}

// --------------------------------------------------------------- transport
// sendOne(item) -> { status: 200 | 4xx | 0 (network) }. WebSocket first, POST as fallback.
let sock = null, opening = null, wsFailures = 0, pending = null, nextId = 1, authFailed = false, channel = "-";

function openSocket() {
  if (sock) return Promise.resolve(sock);
  if (opening) return opening;
  opening = new Promise((resolve) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const dir = location.pathname.replace(/[^/]*$/, "");
    const s = new WebSocket(`${proto}://${location.host}${dir}ws/ingest`);
    let ready = false;
    s.onopen = () => s.send(JSON.stringify({ type: "auth", nodeId: cfg.nodeId, nodeKey: cfg.nodeKey }));
    s.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === "ready") { ready = true; sock = s; opening = null; wsFailures = 0; resolve(s); return; }
      if (pending && m.ack === pending.id) {
        const p = pending; pending = null; clearTimeout(p.timer);
        p.resolve(m.error ? { status: m.code || 400, error: m.error } : { status: 200 });
      }
    };
    s.onclose = (e) => {
      if (e.code === 4401) authFailed = true;
      if (sock === s) sock = null;
      if (pending) { const p = pending; pending = null; clearTimeout(p.timer); p.resolve({ status: e.code === 4401 ? 401 : 0 }); }
      if (!ready) { wsFailures++; opening = null; resolve(null); }
    };
  });
  return opening;
}

async function sendOne(item) {
  if (wsFailures < 3) {
    const s = await openSocket();
    if (s) {
      channel = "WebSocket (wss)";
      return new Promise((resolve) => {
        const id = nextId++;
        pending = { id, resolve, timer: setTimeout(() => { pending = null; s.close(); resolve({ status: 0 }); }, 10000) };
        s.send(JSON.stringify({ id, kind: item.kind, body: item.body }));
      });
    }
    if (authFailed) return { status: 401 };
  }
  channel = "HTTPS POST (fallback)";
  try {
    const r = await fetch(`api/v1/ingest/${item.kind}`, { method: "POST", headers: headers(), body: JSON.stringify(item.body) });
    const e = r.ok ? null : await r.json().catch(() => ({}));
    if (Math.random() < 0.05) wsFailures = 0;      // now and then, try the WebSocket again
    return { status: r.status === 202 ? 200 : r.status, error: e?.error?.message };
  } catch {
    wsFailures = 0;                                 // the network is down, not the WebSocket
    return { status: 0 };
  }
}

// ------------------------------------------------------------------ outbox
function enqueue(kind, body) {
  body.buffered = offline;                 // created while we could not send = store-and-forward
  outbox.push({ kind, body });
  if (outbox.length > MAX_BOX) outbox.shift();
  store.set(LS.box, outbox);
  flush();
}

async function flush() {
  if (sending || !cfg) return;
  sending = true;
  try {
    while (outbox.length) {
      const item = outbox[0], t = performance.now();
      const r = await sendOne(item);
      if (r.status === 0 || r.status >= 500) { offline = true; break; }   // keep everything, retry later
      if (r.status === 401) { stopTracking(); show($("runMsg"), "This phone's credential was revoked or is wrong. Ask the admin to re-pair."); break; }
      if (r.status === 429) break;                                         // rate limited: retry next tick
      if (r.status >= 400) show($("runMsg"), `Rejected: ${r.error || r.status}`);
      offline = false; sent++;
      $("rtt").textContent = `${Math.round(performance.now() - t)} ms`;
      $("last").textContent = new Date().toLocaleTimeString();
      outbox.shift(); store.set(LS.box, outbox);
    }
  } finally { sending = false; paint(); }
}

// ---------------------------------------------------------------- tracking
function fixTick() {
  if (!latest || latest === lastSentFix) return;
  lastSentFix = latest;
  const c = latest.coords;
  enqueue("location", { operationId: cfg.opId, seq: nextSeq(), timestamp: latest.timestamp,
    coords: { latitude: c.latitude, longitude: c.longitude, accuracy: c.accuracy },
    batteryLevel: battery?.level ?? null, status: "Tracking" });
}
function beatTick() {
  enqueue("heartbeat", { operationId: cfg.opId, seq: nextSeq(), timestamp: Date.now(), batteryLevel: battery?.level ?? null });
}

async function startTracking() {
  if (!("geolocation" in navigator)) return show($("runMsg"), "This browser has no GPS access.");
  if (!window.isSecureContext) return show($("runMsg"), "Open this page through the https:// ngrok URL; GPS needs a secure origin.");
  try { battery = await navigator.getBattery?.(); } catch {}
  watchId = navigator.geolocation.watchPosition(
    (p) => { if (!latest) show($("runMsg"), ""); latest = p; paint(); },
    (e) => {
      if (e.code === 1) show($("runMsg"), "Location permission denied. Allow location for this site in the browser settings.");
      else if (e.code === 2) show($("runMsg"), "GPS position unavailable. Turn on Location and go outdoors or near a window.");
      else if (!latest) show($("runMsg"), "Waiting for the first GPS fix... (heartbeats are still being sent)");
    },
    { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 });
  timers = [setInterval(fixTick, FIX_EVERY_MS), setInterval(beatTick, BEAT_EVERY_MS), setInterval(flush, 4000), setInterval(paint, 1000)];
  await keepAwake();
  $("startBtn").hidden = true; $("stopBtn").hidden = false;
  beatTick(); paint();
}

function stopTracking() {
  if (watchId != null) navigator.geolocation.clearWatch(watchId);
  watchId = null; timers.forEach(clearInterval); timers = [];
  wake?.release?.(); wake = null;
  sock?.close(); sock = null;
  $("startBtn").hidden = false; $("stopBtn").hidden = true; paint();
}

async function keepAwake() {
  try { wake = await navigator.wakeLock.request("screen"); $("wake").textContent = "kept awake"; }
  catch { $("wake").textContent = "not supported - keep screen on manually"; }
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && watchId != null) keepAwake(); });

// -------------------------------------------------------------------- view
function paint() {
  const ring = $("ring");
  if (watchId == null) { ring.className = "ring"; ring.textContent = "IDLE"; }
  else if (offline) { ring.className = "ring buf"; ring.textContent = "BUFFERING"; }
  else if (!latest) { ring.className = "ring"; ring.textContent = "GPS…"; }
  else { ring.className = "ring on"; ring.textContent = "LIVE"; }
  if (latest) {
    const c = latest.coords;
    $("acc").textContent = `${Math.round(c.accuracy)} m${c.accuracy > 50 ? " (weak)" : ""}`;
    $("pos").textContent = `${c.latitude.toFixed(5)}, ${c.longitude.toFixed(5)}`;
  }
  $("bat").textContent = battery ? `${Math.round(battery.level * 100)}%` : "n/a";
  $("sent").textContent = sent; $("queue").textContent = outbox.length; $("chan").textContent = channel;
}

function render() {
  $("pair").hidden = !!cfg; $("run").hidden = !cfg;
  if (cfg) $("who").textContent = `${cfg.nodeId} · ${cfg.opId}`;
  paint();
}

$("pairBtn").onclick = pair;
$("startBtn").onclick = startTracking;
$("stopBtn").onclick = stopTracking;
$("unpair").onclick = () => { stopTracking(); store.del(LS.cfg); cfg = null; render(); };
window.addEventListener("online", flush);
render();
