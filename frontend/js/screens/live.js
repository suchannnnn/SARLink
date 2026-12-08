// Screen 3 - Live Tracking Dashboard. Map markers + movement trails + live event feed.
// Everything here is driven by the shared store (WebSocket replica).
import { get } from "../api.js";
import { nodesForOp, store, subscribe } from "../store.js";
import { ago, battery, connBadge, esc, kindBadge, makeMap, nodeIcon, pathBadge, time } from "../ui.js";

const TRAIL = 200;

export default {
  title: "Live Tracking Dashboard",
  mount(el) {
    el.innerHTML = `
      <div class="live">
        <div class="live-map"><div id="map"></div>
          <div class="legend"><span><i class="dot real"></i>Real GPS</span><span><i class="dot sim"></i>Simulated</span>
            <span><i class="sw" style="--c:#1f9d6b"></i>Online</span><span><i class="sw" style="--c:#d49a0a"></i>Stale</span><span><i class="sw" style="--c:#d24545"></i>Offline</span></div>
        </div>
        <aside class="live-side">
          <div class="kpis" id="kpis"></div>
          <h3>Responders</h3><div id="roster" class="roster"></div>
          <h3>Connectivity events</h3><ol id="feed" class="feed"></ol>
        </aside>
      </div>`;

    const map = makeMap(el.querySelector("#map"));
    const markers = new Map(), trails = new Map();
    let fitted = false;

    get(`/api/v1/operations/${store.operationId}`).then((op) => map.setView([op.config.centerLat, op.config.centerLng], 15)).catch(() => {});
    get(`/api/v1/operations/${store.operationId}/tracks?perNode=${TRAIL}`).then(({ tracks }) => {
      for (const [id, pts] of Object.entries(tracks)) trail(id).setLatLngs(pts.map((p) => [p.lat, p.lng]));
    }).catch(() => {});

    function trail(id) {
      if (!trails.has(id)) {
        const real = store.nodes.get(id)?.kind === "real";
        trails.set(id, L.polyline([], { color: real ? "#e8590c" : "#3b6fd8", weight: real ? 3 : 2, opacity: 0.55,
                                        dashArray: real ? null : "4 4" }).addTo(map));
      }
      return trails.get(id);
    }

    function draw(n) {
      if (n.latitude == null) return;
      let m = markers.get(n.nodeId);
      if (!m) {
        m = L.marker([n.latitude, n.longitude], { icon: nodeIcon(n) }).addTo(map);
        m.on("click", () => (location.hash = `#/responders/${n.responderId}`));
        markers.set(n.nodeId, m);
      }
      m.setLatLng([n.latitude, n.longitude]);
      m.setIcon(nodeIcon(n));
      m.bindTooltip(`<b>${esc(n.responderName)}</b> · ${esc(n.nodeId)}<br>${esc(n.connectivity)} · ${n.battery ?? "-"}% · ${n.accuracyM ?? "-"} m${n.lowAccuracy ? " (low accuracy)" : ""}<br>${esc(n.network || "")} · ${ago(n.lastSeen)}`);
    }

    function side() {
      const nodes = nodesForOp();
      const c = { Online: 0, Stale: 0, Offline: 0, Waiting: 0 };
      nodes.forEach((n) => c[n.connectivity]++);
      el.querySelector("#kpis").innerHTML = ["Online", "Stale", "Offline", "Waiting"].map((k) =>
        `<div class="kpi kpi-${k.toLowerCase()}"><b>${c[k]}</b><span>${k}</span></div>`).join("");
      el.querySelector("#roster").innerHTML = nodes.map((n) => `
        <a class="r" href="#/responders/${n.responderId}">
          <span class="r-name"><b>${esc(n.responderName)}</b><small>${esc(n.nodeId)} · ${esc(n.team)}</small></span>
          ${kindBadge(n.kind)} ${connBadge(n.connectivity)}
          <span class="r-meta">${battery(n.battery)}<small>${ago(n.lastSeen)}</small></span>
        </a>`).join("");
      el.querySelector("#feed").innerHTML = store.events.slice(0, 15).map((e) => `
        <li class="${e.eventType === "NodeWentOffline" ? "bad" : "good"}"><time>${time(e.at)}</time>
          <b>${esc(e.nodeId)}</b> ${e.eventType === "NodeWentOffline" ? "went offline" : "reconnected"}<small>${esc(e.detail)}</small></li>`).join("")
        || `<li class="muted">No connectivity events yet. Stop a bot to see one.</li>`;
    }

    function all() {
      nodesForOp().forEach(draw); side();
      const pts = nodesForOp().filter((n) => n.latitude != null).map((n) => [n.latitude, n.longitude]);
      if (!fitted && pts.length > 1) { map.fitBounds(pts, { padding: [40, 40], maxZoom: 16 }); fitted = true; }
    }

    const unsub = subscribe((kind, m) => {
      if (kind === "snapshot") all();
      if (kind === "node" && (!m.node.operationId || m.node.operationId === store.operationId)) {
        draw(m.node);
        if (m.fix?.applied) {
          const t = trail(m.node.nodeId); t.addLatLng([m.fix.lat, m.fix.lng]);
          const ll = t.getLatLngs(); if (ll.length > TRAIL) t.setLatLngs(ll.slice(-TRAIL));
        }
      }
    });
    const tick = setInterval(side, 1000);  // "last update" ages keep counting
    all();
    setTimeout(() => map.invalidateSize(), 50);
    return () => { unsub(); clearInterval(tick); map.remove(); };
  },
};
