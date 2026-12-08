// store.js - this dashboard's REPLICA of the server state.
//
// 1. fetch a REST snapshot (so a reconnecting dashboard resyncs immediately)
// 2. open the WebSocket (wss:// through ngrok) and apply every update
// 3. if the socket drops, retry with backoff and resync from the snapshot again
// Every screen subscribes here instead of opening its own connection.

import { get, session } from "./api.js";

const listeners = new Set();
export const store = {
  nodes: new Map(),          // nodeId -> node state
  stats: {},
  dashboards: 0,
  events: [],                // recent connectivity events (newest first)
  socket: "connecting",      // connecting | live | reconnecting
  operationId: localStorage.getItem("sarlink.op") || "OP-001",
  serverOffsetMs: 0,
};

export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
function emit(kind, data) { for (const fn of listeners) { try { fn(kind, data); } catch (e) { console.error(e); } } }

export function setOperation(id) {
  store.operationId = id;
  try { localStorage.setItem("sarlink.op", id); } catch {}
  emit("operation", id);
}

function applySnapshot(s) {
  store.nodes = new Map(s.nodes.map((n) => [n.nodeId, n]));
  store.stats = s.stats || {};
  store.dashboards = s.dashboards ?? store.dashboards;
  if (s.serverTime) store.serverOffsetMs = Date.parse(s.serverTime) - Date.now();
  emit("snapshot", s);
}

function onMessage(m) {
  switch (m.type) {
    case "snapshot": applySnapshot(m); break;
    case "node.update": store.nodes.set(m.node.nodeId, m.node); emit("node", m); break;
    case "connectivity":
      store.nodes.set(m.node.nodeId, m.node);
      store.events.unshift(m.event); store.events.length = Math.min(store.events.length, 100);
      emit("node", m); emit("connectivity", m.event); break;
    case "broker": store.stats.brokerConnected = m.connected; emit("stats", store.stats); break;
    case "dashboards": store.dashboards = m.count; emit("stats", store.stats); break;
  }
}

let ws = null, retry = 1000, pingTimer = null, started = false;

async function connect() {
  if (!session.token) return;
  store.socket = store.socket === "live" ? "reconnecting" : store.socket;
  emit("socket", store.socket);
  try { applySnapshot(await get("/api/v1/snapshot")); } catch {}
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/live?token=${encodeURIComponent(session.token)}`);
  ws.onopen = () => {
    retry = 1000; store.socket = "live"; emit("socket", "live");
    clearInterval(pingTimer); pingTimer = setInterval(() => ws?.readyState === 1 && ws.send("ping"), 20000);
  };
  ws.onmessage = (e) => onMessage(JSON.parse(e.data));
  ws.onclose = (e) => {
    clearInterval(pingTimer);
    if (e.code === 4401 || !session.token) return;           // bad token: let the login flow handle it
    store.socket = "reconnecting"; emit("socket", "reconnecting");
    setTimeout(connect, retry); retry = Math.min(retry * 2, 15000);
  };
}

export function startLive() { if (!started) { started = true; connect(); } }
export function stopLive() { started = false; ws?.close(); ws = null; }

export const nodesForOp = () =>
  [...store.nodes.values()].filter((n) => !n.operationId || n.operationId === store.operationId)
    .sort((a, b) => a.nodeId.localeCompare(b.nodeId));
