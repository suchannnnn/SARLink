// ui.js - small shared view helpers (formatting, badges, map setup).

import { store } from "./store.js";

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const STATUS_COLOR = { Online: "#1f9d6b", Stale: "#d49a0a", Offline: "#d24545", Waiting: "#8b95a1" };

export function connBadge(c) { return `<span class="pill pill-${(c || "Waiting").toLowerCase()}">${esc(c || "Waiting")}</span>`; }
export function kindBadge(k) {
  return k === "real" ? `<span class="tag tag-real" title="Android phone, onboard GPS">Real GPS</span>`
                      : `<span class="tag tag-sim" title="Python bot">Simulated</span>`;
}
export function pathBadge(p) { return p ? `<span class="tag tag-path">${esc(p)}</span>` : `<span class="muted">-</span>`; }

export function battery(b) {
  if (b == null) return `<span class="muted">-</span>`;
  const cls = b < 20 ? "low" : b < 50 ? "mid" : "ok";
  return `<span class="batt batt-${cls}"><i style="width:${b}%"></i></span> ${b}%`;
}

export function ago(iso) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() + store.serverOffsetMs - Date.parse(iso)) / 1000);
  if (s < 60) return `${s.toFixed(0)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${Math.floor(s % 60)}s ago`;
  return `${Math.floor(s / 3600)}h ago`;
}
export const time = (iso) => iso ? new Date(iso).toLocaleTimeString() : "-";
export const dateTime = (iso) => iso ? new Date(iso).toLocaleString() : "-";
export const coord = (v) => v == null ? "-" : v.toFixed(5);
export const ms = (v) => v == null ? "-" : `${Math.round(v)} ms`;

export function makeMap(el, center = [7.8562, 125.3244], zoom = 15) {
  const map = L.map(el, { zoomControl: true }).setView(center, zoom);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);
  return map;
}

export function nodeIcon(n) {
  const color = STATUS_COLOR[n.connectivity] || STATUS_COLOR.Waiting;
  const shape = n.kind === "real" ? "real" : "sim";
  const sos = n.status === "SOS" ? " sos" : "";
  return L.divIcon({
    className: "",
    html: `<div class="mk mk-${shape}${sos}" style="--c:${color}"><span>${esc(n.nodeId.slice(5))}</span></div>`,
    iconSize: [28, 28], iconAnchor: [14, 14],
  });
}

export function toast(text, kind = "info") {
  const box = document.getElementById("toasts");
  if (!box) return;
  const t = document.createElement("div");
  t.className = `toast toast-${kind}`; t.textContent = text;
  box.prepend(t);
  setTimeout(() => t.remove(), 6000);
}
