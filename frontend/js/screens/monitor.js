// Screen 6 - Distributed Node Monitor. The "evidence screen" for the distributed part:
// per-node heartbeats, latency, network path, broker status, connected dashboards, message counters.
import { get } from "../api.js";
import { nodesForOp, store, subscribe } from "../store.js";
import { ago, connBadge, esc, kindBadge, ms, pathBadge } from "../ui.js";

export default {
  title: "Distributed Node Monitor",
  mount(el) {
    el.innerHTML = `
      <div class="tiles" id="tiles"></div>
      <section class="card">
        <div class="toolbar"><h2>Nodes</h2><span class="grow"></span><span class="fine">Latency = server receivedAt − node occurredAt. For phones it includes clock skew between the phone and the server.</span></div>
        <div class="table-wrap"><table class="table mon">
          <thead><tr><th>Node</th><th>Responder</th><th>Type</th><th>Network path</th><th>Ingest</th><th>Connectivity</th>
            <th>Last heard</th><th>Latency</th><th>Avg</th><th>Messages</th><th>Heartbeats</th><th>Reconnects</th><th>Seq</th></tr></thead>
          <tbody id="rows"></tbody></table></div>
      </section>
      <section class="card"><h2>Who is watching</h2><p id="users" class="muted"></p></section>`;

    function draw() {
      const nodes = nodesForOp(), s = store.stats || {};
      const online = nodes.filter((n) => n.connectivity === "Online").length;
      const tiles = [
        ["Nodes online", `${online}<small>/${nodes.length}</small>`, online === nodes.length ? "good" : "warn"],
        ["MQTT broker", s.brokerConnected ? "connected" : "down", s.brokerConnected ? "good" : "bad"],
        ["WSS dashboards", store.dashboards, ""],
        ["Accepted", s.accepted ?? 0, ""],
        ["via MQTT / HTTPS", `${s.byPath?.mqtt ?? 0} / ${s.byPath?.https ?? 0}`, ""],
        ["Duplicates dropped", s.duplicates ?? 0, ""],
        ["Out of order", s.outOfOrder ?? 0, ""],
        ["Invalid (dead-letter)", s.invalid ?? 0, s.invalid ? "warn" : ""],
      ];
      el.querySelector("#tiles").innerHTML = tiles.map(([k, v, c]) => `<div class="tile ${c}"><span>${k}</span><b>${v}</b></div>`).join("");
      el.querySelector("#rows").innerHTML = nodes.map((n) => `<tr class="row-${n.connectivity.toLowerCase()}">
        <td class="mono"><b>${esc(n.nodeId)}</b></td><td>${esc(n.responderName)}</td><td>${kindBadge(n.kind)}</td>
        <td>${pathBadge(n.network)}</td><td class="mono">${esc(n.ingestPath || "-")}</td><td>${connBadge(n.connectivity)}</td>
        <td>${ago(n.lastSeen)}</td><td>${ms(n.latencyMs)}</td><td>${ms(n.latencyAvgMs)}</td>
        <td>${n.messages}</td><td>${n.heartbeats}</td><td>${n.reconnects}</td><td class="mono">${n.sequence}</td></tr>`).join("");
    }
    async function users() {
      try { const d = await get("/api/v1/nodes"); el.querySelector("#users").textContent =
        `${d.dashboards} dashboard replica(s) connected: ${d.dashboardUsers.join(", ") || "none"}`; } catch {}
    }
    const unsub = subscribe((k) => { if (k !== "operation") draw(); if (k === "stats") users(); });
    const t = setInterval(draw, 1000);
    draw(); users();
    return () => { unsub(); clearInterval(t); };
  },
};
