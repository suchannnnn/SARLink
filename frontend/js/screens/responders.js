// Screen 4 - Responder List. GET /api/v1/responders?team=&status= merged with live updates.
import { get, post } from "../api.js";
import { store, subscribe } from "../store.js";
import { ago, battery, connBadge, esc, kindBadge, pathBadge, toast } from "../ui.js";

export default {
  title: "Responder List",
  mount(el) {
    el.innerHTML = `
      <section class="card">
        <div class="toolbar">
          <label>Team <select id="team"><option value="">All</option><option>Alpha</option><option>Bravo</option></select></label>
          <label>Status <select id="status"><option value="">All</option><option>Online</option><option>Stale</option><option>Offline</option><option>Waiting</option><option>SOS</option><option>Returning</option></select></label>
          <span class="grow"></span>
          <button class="btn btn-ghost" id="add">Register responder</button>
        </div>
        <form id="reg" class="form inline" hidden>
          <input name="id" placeholder="RESP-011" pattern="RESP-\\d{3,4}" required />
          <input name="name" placeholder="Full name" required />
          <select name="team"><option>Alpha</option><option>Bravo</option></select>
          <input name="position" placeholder="Rescuer" />
          <input name="nodeId" placeholder="NODE-11 (optional)" pattern="NODE-\\d{2,4}" />
          <select name="nodeKind"><option value="simulated">Simulated</option><option value="real">Real GPS</option></select>
          <button class="btn btn-primary">Save</button>
        </form>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>Responder</th><th>Team</th><th>Node</th><th>Type</th><th>Network path</th><th>Connectivity</th>
            <th>Status</th><th>Battery</th><th>GPS accuracy</th><th>Last update</th></tr></thead>
          <tbody id="rows"></tbody></table></div>
      </section>`;

    let items = [];
    const team = el.querySelector("#team"), status = el.querySelector("#status");
    async function load() {
      const q = new URLSearchParams(); if (team.value) q.set("team", team.value); if (status.value) q.set("status", status.value);
      items = (await get(`/api/v1/responders?${q}`)).items; draw();
    }
    function draw() {
      el.querySelector("#rows").innerHTML = items.map((r) => {
        const n = (r.nodeId && store.nodes.get(r.nodeId)) || r.live || {};
        return `<tr data-id="${r.id}">
          <td><b>${esc(r.name)}</b><small class="muted"> ${esc(r.id)} · ${esc(r.position)}</small></td>
          <td>${esc(r.team)}</td><td class="mono">${esc(r.nodeId || "-")}</td>
          <td>${r.nodeKind ? kindBadge(r.nodeKind) : "-"}</td><td>${pathBadge(n.network)}</td>
          <td>${connBadge(n.connectivity)}</td><td>${esc(n.status || "-")}</td><td>${battery(n.battery)}</td>
          <td>${n.accuracyM != null ? `${n.accuracyM} m${n.lowAccuracy ? ' <span class="tag tag-warn">low</span>' : ""}` : "-"}</td>
          <td>${ago(n.lastSeen)}</td></tr>`;
      }).join("") || `<tr><td colspan="10" class="muted">No responders match.</td></tr>`;
    }
    el.querySelector("#rows").onclick = (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) location.hash = `#/responders/${tr.dataset.id}`; };
    team.onchange = status.onchange = load;
    const reg = el.querySelector("#reg");
    el.querySelector("#add").onclick = () => (reg.hidden = !reg.hidden);
    reg.onsubmit = async (e) => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(reg)); if (!d.nodeId) delete d.nodeId;
      try { await post("/api/v1/responders", d); toast(`Registered ${d.id}`, "good"); reg.reset(); reg.hidden = true; load(); }
      catch (ex) { toast(`${ex.status}: ${ex.message}`, "bad"); }
    };
    const unsub = subscribe((k) => { if (k === "node" || k === "snapshot") draw(); });
    const t = setInterval(draw, 2000);
    load();
    return () => { unsub(); clearInterval(t); };
  },
};
