// app.js - shell + hash router. Each screen is a module in js/screens/ that
// exports { title, mount(el, params) -> cleanupFn }.
//
//   #/login             Secure Login                 (screens/login.js)
//   #/operations        Operation Setup              (screens/operations.js)
//   #/live              Live Tracking Dashboard      (screens/live.js)
//   #/responders        Responder List               (screens/responders.js)
//   #/responders/ID     Responder Tracking Details   (screens/details.js)
//   #/nodes             Distributed Node Monitor     (screens/monitor.js)
//   #/history           Tracking History and Logs    (screens/history.js)

import { get, session } from "./api.js";
import { setOperation, startLive, stopLive, store, subscribe } from "./store.js";
import { toast } from "./ui.js";
import login from "./screens/login.js";
import operations from "./screens/operations.js";
import live from "./screens/live.js";
import responders from "./screens/responders.js";
import details from "./screens/details.js";
import monitor from "./screens/monitor.js";
import historyScreen from "./screens/history.js";

const routes = [
  [/^#\/operations$/, operations], [/^#\/live$/, live], [/^#\/responders$/, responders],
  [/^#\/responders\/([\w-]+)$/, details], [/^#\/nodes$/, monitor], [/^#\/history$/, historyScreen],
];

let cleanup = null;

async function render() {
  if (cleanup) { try { cleanup(); } catch {} cleanup = null; }
  const hash = location.hash || "#/live";
  const shell = document.getElementById("shell"), loginView = document.getElementById("login-view");

  if (!session.token || hash === "#/login") {
    stopLive(); shell.hidden = true; loginView.hidden = false;
    cleanup = login.mount(loginView, []);
    return;
  }
  shell.hidden = false; loginView.hidden = true; loginView.innerHTML = "";
  startLive(); renderChrome();

  for (const [re, screen] of routes) {
    const m = hash.match(re);
    if (m) {
      document.getElementById("title").textContent = screen.title;
      document.title = `${screen.title} · SARLink`;
      document.querySelectorAll("#nav a").forEach((a) =>
        a.classList.toggle("active", hash.startsWith(a.getAttribute("href"))));
      const view = document.getElementById("view");
      view.innerHTML = "";
      cleanup = screen.mount(view, m.slice(1)) || null;
      return;
    }
  }
  location.hash = "#/live";
}

let opsLoaded = false;
async function renderChrome() {
  const s = session.get();
  document.getElementById("who").innerHTML = `<b>${s.username}</b><small>${s.role}</small>`;
  if (opsLoaded) return;
  opsLoaded = true;
  try {
    const { items } = await get("/api/v1/operations");
    const sel = document.getElementById("op");
    sel.innerHTML = items.map((o) => `<option value="${o.id}">${o.id} · ${o.name} (${o.status})</option>`).join("");
    if (!items.some((o) => o.id === store.operationId) && items[0]) setOperation(items[0].id);
    sel.value = store.operationId;
    sel.onchange = () => { setOperation(sel.value); render(); };
  } catch { opsLoaded = false; }
}
// Operation Setup fires this after creating / changing an operation.
window.addEventListener("sarlink:ops-changed", () => { opsLoaded = false; renderChrome(); });

subscribe((kind, data) => {
  if (kind === "socket") {
    const el = document.getElementById("sock");
    el.className = `sock sock-${data}`; el.textContent = data === "live" ? "live" : data;
  }
  if (kind === "stats" || kind === "snapshot") {
    document.getElementById("dash").textContent = `${store.dashboards} dashboard${store.dashboards === 1 ? "" : "s"}`;
  }
  if (kind === "connectivity") {
    toast(`${data.nodeId} ${data.eventType === "NodeWentOffline" ? "went OFFLINE" : "reconnected"} - ${data.detail}`,
          data.eventType === "NodeWentOffline" ? "bad" : "good");
  }
});

document.getElementById("logout").onclick = () => { session.clear(); opsLoaded = false; location.hash = "#/login"; };
window.addEventListener("hashchange", render);
render();
