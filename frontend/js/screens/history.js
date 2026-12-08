// Screen 7 - Tracking History and Logs. Paginated event log, CSV export, and map playback.
import { api, get } from "../api.js";
import { store } from "../store.js";
import { STATUS_COLOR, coord, dateTime, esc, makeMap, toast } from "../ui.js";

const LIMIT = 30;

export default {
  title: "Tracking History and Logs",
  mount(el) {
    el.innerHTML = `
      <section class="card">
        <div class="toolbar"><h2>Playback <small class="muted">${esc(store.operationId)}</small></h2><span class="grow"></span>
          <button class="btn btn-ghost" id="play">Play</button>
          <select id="speed"><option value="10">10×</option><option value="30" selected>30×</option><option value="120">120×</option></select>
          <span id="clock" class="mono"></span></div>
        <input type="range" id="slider" min="0" max="1000" value="1000" class="slider" />
        <div id="pmap" class="pmap"></div>
      </section>
      <section class="card">
        <div class="toolbar">
          <h2>Event log</h2>
          <label>Show <select id="kind"><option value="all">All events</option><option value="connectivity">Connectivity only</option><option value="location">Location fixes</option></select></label>
          <label>Node <input id="node" placeholder="NODE-05" size="9" /></label>
          <span class="grow"></span>
          <button class="btn btn-ghost" id="prev">Newer</button><span id="pg" class="muted"></span><button class="btn btn-ghost" id="next">Older</button>
          <button class="btn btn-primary" id="csv">Export CSV</button>
        </div>
        <div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Event</th><th>Node</th><th>Detail</th></tr></thead><tbody id="rows"></tbody></table></div>
      </section>`;

    // ---- event log
    let page = 1, total = 0;
    const kind = el.querySelector("#kind"), node = el.querySelector("#node");
    async function load() {
      const q = new URLSearchParams({ page, limit: LIMIT, kind: kind.value });
      if (node.value.trim()) q.set("nodeId", node.value.trim().toUpperCase());
      const d = await get(`/api/v1/operations/${store.operationId}/events?${q}`);
      total = d.total;
      el.querySelector("#pg").textContent = `page ${page} of ${Math.max(1, Math.ceil(total / LIMIT))}`;
      el.querySelector("#rows").innerHTML = d.items.map((e) => e.kind === "connectivity"
        ? `<tr class="ev-${e.eventType === "NodeWentOffline" ? "bad" : "good"}"><td>${dateTime(e.time)}</td><td><b>${e.eventType}</b></td><td class="mono">${esc(e.nodeId)}</td>
             <td>${esc(e.detail)}${e.downtimeS ? ` · downtime ${e.downtimeS.toFixed(1)} s` : ""}</td></tr>`
        : `<tr><td>${dateTime(e.time)}</td><td>ResponderLocationUpdated</td><td class="mono">${esc(e.nodeId)}</td>
             <td class="mono">#${e.sequence} ${coord(e.latitude)}, ${coord(e.longitude)} · ${e.battery}% · ${esc(e.network)}
             ${e.buffered ? '<span class="tag">buffered</span>' : ""}${!e.appliedToState ? '<span class="tag tag-warn">out of order</span>' : ""}</td></tr>`).join("")
        || `<tr><td colspan="4" class="muted">Nothing recorded yet.</td></tr>`;
    }
    kind.onchange = node.onchange = () => { page = 1; load(); };
    el.querySelector("#prev").onclick = () => { if (page > 1) { page--; load(); } };
    el.querySelector("#next").onclick = () => { if (page * LIMIT < total) { page++; load(); } };
    el.querySelector("#csv").onclick = async () => {
      try {
        const res = await api(`/api/v1/operations/${store.operationId}/export?format=csv`, { raw: true });
        const url = URL.createObjectURL(await res.blob());
        const a = Object.assign(document.createElement("a"), { href: url, download: `${store.operationId}-history.csv` });
        a.click(); URL.revokeObjectURL(url);
      } catch (ex) { toast(ex.message, "bad"); }
    };

    // ---- playback
    const map = makeMap(el.querySelector("#pmap"));
    let tracks = {}, t0 = 0, t1 = 0, layers = [], timer = null;
    const slider = el.querySelector("#slider"), clock = el.querySelector("#clock");
    get(`/api/v1/operations/${store.operationId}/tracks?perNode=2000`).then((d) => {
      tracks = Object.fromEntries(Object.entries(d.tracks).map(([k, v]) => [k, v.map((p) => ({ ...p, t: Date.parse(p.at) }))]));
      const all = Object.values(tracks).flat();
      if (!all.length) { clock.textContent = "no data yet"; return; }
      t0 = Math.min(...all.map((p) => p.t)); t1 = Math.max(...all.map((p) => p.t));
      map.fitBounds(all.map((p) => [p.lat, p.lng]), { padding: [30, 30] });
      drawAt(t1);
    });
    function drawAt(t) {
      layers.forEach((l) => l.remove()); layers = [];
      clock.textContent = new Date(t).toLocaleTimeString();
      for (const [id, pts] of Object.entries(tracks)) {
        const upto = pts.filter((p) => p.t <= t);
        if (!upto.length) continue;
        const real = store.nodes.get(id)?.kind === "real";
        layers.push(L.polyline(upto.map((p) => [p.lat, p.lng]), { color: real ? "#e8590c" : "#3b6fd8", weight: 2, opacity: 0.6 }).addTo(map));
        const last = upto[upto.length - 1];
        const stale = t - last.t > 30000;
        layers.push(L.circleMarker([last.lat, last.lng], { radius: 7, weight: 2, color: "#fff",
          fillColor: stale ? STATUS_COLOR.Offline : STATUS_COLOR.Online, fillOpacity: 1 })
          .bindTooltip(`${id} · ${new Date(last.t).toLocaleTimeString()}`).addTo(map));
      }
    }
    slider.oninput = () => drawAt(t0 + (t1 - t0) * (slider.value / 1000));
    el.querySelector("#play").onclick = (e) => {
      if (timer) { clearInterval(timer); timer = null; e.target.textContent = "Play"; return; }
      e.target.textContent = "Pause";
      let t = slider.value >= 1000 ? t0 : t0 + (t1 - t0) * (slider.value / 1000);
      timer = setInterval(() => {
        t += 200 * Number(el.querySelector("#speed").value);
        if (t >= t1) { t = t1; clearInterval(timer); timer = null; e.target.textContent = "Play"; }
        slider.value = Math.round(((t - t0) / (t1 - t0 || 1)) * 1000); drawAt(t);
      }, 200);
    };

    load();
    setTimeout(() => map.invalidateSize(), 50);
    return () => { clearInterval(timer); map.remove(); };
  },
};
