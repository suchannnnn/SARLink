// Screen 5 - Responder Tracking Details. Live telemetry + movement path + paginated fixes.
import { get } from "../api.js";
import { store, subscribe } from "../store.js";
import { ago, battery, connBadge, coord, esc, kindBadge, makeMap, ms, nodeIcon, pathBadge, time } from "../ui.js";

export default {
  title: "Responder Tracking Details",
  mount(el, [rid]) {
    el.innerHTML = `
      <a href="#/responders" class="back">&larr; All responders</a>
      <div id="head" class="detail-head"></div>
      <div class="grid-2 detail">
        <section class="card"><h2>Live telemetry</h2><dl id="tele" class="tele"></dl></section>
        <section class="card map-card"><h2>Movement path <small class="muted">${esc(store.operationId)}</small></h2><div id="map"></div></section>
      </div>
      <section class="card">
        <div class="toolbar"><h2>Recorded fixes</h2><span class="grow"></span>
          <button class="btn btn-ghost" id="prev">Newer</button><span id="pg" class="muted"></span><button class="btn btn-ghost" id="next">Older</button></div>
        <div class="table-wrap"><table class="table"><thead><tr><th>Occurred (node clock)</th><th>Received (server)</th><th>Seq</th><th>Lat</th><th>Lng</th>
          <th>Accuracy</th><th>Battery</th><th>Path</th><th>Flags</th></tr></thead><tbody id="rows"></tbody></table></div>
      </section>`;

    let resp = null, page = 1, total = 0;
    const map = makeMap(el.querySelector("#map"));
    const line = L.polyline([], { color: "#3b6fd8", weight: 3 }).addTo(map);
    let marker = null;

    function nodeState() { return resp?.nodeId ? store.nodes.get(resp.nodeId) || resp.live : null; }

    function drawHead() {
      const n = nodeState() || {};
      el.querySelector("#head").innerHTML = `
        <div><h2>${esc(resp.name)}</h2><p class="muted">${esc(resp.id)} · ${esc(resp.position)} · Team ${esc(resp.team)} · ${esc(resp.nodeId || "no node")}</p></div>
        <div class="head-badges">${resp.nodeKind ? kindBadge(resp.nodeKind) : ""} ${pathBadge(n.network)} ${connBadge(n.connectivity)}</div>`;
      const rows = [
        ["Status", esc(n.status || "-")], ["Battery", battery(n.battery)],
        ["Latitude", coord(n.latitude)], ["Longitude", coord(n.longitude)],
        ["GPS accuracy", n.accuracyM != null ? `${n.accuracyM} m${n.lowAccuracy ? " (flagged low accuracy)" : ""}` : "-"],
        ["Last update", `${ago(n.lastSeen)} <small class="muted">${time(n.lastSeen)}</small>`],
        ["Latency (node → server)", `${ms(n.latencyMs)} <small class="muted">avg ${ms(n.latencyAvgMs)}</small>`],
        ["Sequence", n.sequence ?? "-"], ["Messages / heartbeats", `${n.messages ?? 0} / ${n.heartbeats ?? 0}`],
        ["Reconnects", n.reconnects ?? 0], ["Ingest path", esc(n.ingestPath || "-")],
      ];
      el.querySelector("#tele").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
      if (n.latitude != null) {
        if (!marker) marker = L.marker([n.latitude, n.longitude]).addTo(map);
        marker.setLatLng([n.latitude, n.longitude]); marker.setIcon(nodeIcon(n));
      }
    }

    async function loadRows() {
      const d = await get(`/api/v1/responders/${rid}/track?page=${page}&limit=25&operationId=${store.operationId}`);
      total = d.total;
      el.querySelector("#pg").textContent = `page ${page} of ${Math.max(1, Math.ceil(total / 25))} · ${total} fixes`;
      el.querySelector("#rows").innerHTML = d.items.map((f) => `<tr>
        <td>${time(f.occurredAt)}</td><td>${time(f.receivedAt)}</td><td class="mono">${f.sequence}</td>
        <td class="mono">${coord(f.latitude)}</td><td class="mono">${coord(f.longitude)}</td><td>${f.accuracyM ?? "-"} m</td>
        <td>${f.battery}%</td><td>${esc(f.network || f.ingestPath)}</td>
        <td>${f.buffered ? '<span class="tag">buffered</span>' : ""}${!f.appliedToState ? '<span class="tag tag-warn">out of order</span>' : ""}${f.lowAccuracy ? '<span class="tag tag-warn">low acc</span>' : ""}</td></tr>`).join("")
        || `<tr><td colspan="9" class="muted">No fixes recorded for this operation yet.</td></tr>`;
    }
    el.querySelector("#prev").onclick = () => { if (page > 1) { page--; loadRows(); } };
    el.querySelector("#next").onclick = () => { if (page * 25 < total) { page++; loadRows(); } };

    (async () => {
      resp = await get(`/api/v1/responders/${rid}`);
      drawHead(); loadRows();
      const path = await get(`/api/v1/responders/${rid}/track?page=1&limit=500&operationId=${store.operationId}`);
      const pts = path.items.filter((f) => f.appliedToState).reverse().map((f) => [f.latitude, f.longitude]);
      line.setLatLngs(pts);
      if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 17 });
    })().catch((e) => (el.querySelector("#head").innerHTML = `<p class="err">${esc(e.message)}</p>`));

    const unsub = subscribe((k, m) => {
      if (!resp) return;
      if (k === "node" && m.node.nodeId === resp.nodeId) {
        drawHead();
        if (m.fix?.applied) line.addLatLng([m.fix.lat, m.fix.lng]);
      }
    });
    const t = setInterval(() => resp && drawHead(), 1000);
    setTimeout(() => map.invalidateSize(), 50);
    return () => { unsub(); clearInterval(t); map.remove(); };
  },
};
