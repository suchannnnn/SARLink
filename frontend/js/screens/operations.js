// Screen 2 - Operation Setup. Create operations, set heartbeat timeout, move Draft -> Live -> Ended.
import { get, patch, post, session } from "../api.js";
import { setOperation, store } from "../store.js";
import { dateTime, esc, toast } from "../ui.js";

export default {
  title: "Operation Setup",
  mount(el) {
    el.innerHTML = `
      <div class="grid-2">
        <section class="card">
          <h2>Operations</h2>
          <div id="list" class="ops"></div>
        </section>
        <section class="card">
          <h2>New operation</h2>
          <form id="f" class="form">
            <label>Name<input name="name" required minlength="3" placeholder="Flash flood search, Brgy. San Isidro" /></label>
            <label>Area<input name="area" placeholder="Sector / barangay" /></label>
            <label>Description<textarea name="description" rows="2"></textarea></label>
            <div class="row">
              <label>Heartbeat timeout (s)<input name="heartbeatTimeoutS" type="number" value="30" min="5" max="600" /></label>
              <label>Stale after (s)<input name="staleAfterS" type="number" value="15" min="2" max="600" /></label>
              <label>Low-accuracy flag (m)<input name="lowAccuracyM" type="number" value="50" min="1" /></label>
            </div>
            <div class="row">
              <label>Map centre lat<input name="centerLat" type="number" step="any" value="7.8562" /></label>
              <label>Map centre lng<input name="centerLng" type="number" step="any" value="125.3244" /></label>
            </div>
            <div id="err" class="err" hidden></div>
            <button class="btn btn-primary">Create as Draft</button>
          </form>
          <p class="fine">Nodes are accepted only while an operation is <b>Live</b>. Messages for Draft or Ended operations go to the dead-letter log.</p>
        </section>
      </div>`;

    const list = el.querySelector("#list");
    async function load() {
      const { items } = await get("/api/v1/operations");
      list.innerHTML = items.map((o) => `
        <article class="op ${o.id === store.operationId ? "current" : ""}">
          <header><b>${esc(o.id)}</b><span class="pill pill-op-${o.status.toLowerCase()}">${o.status}</span></header>
          <h3>${esc(o.name)}</h3>
          <p class="muted">${esc(o.area)} · timeout ${o.config.heartbeatTimeoutS}s · stale ${o.config.staleAfterS}s · low accuracy &gt; ${o.config.lowAccuracyM} m</p>
          <p class="fine">Created ${dateTime(o.createdAt)}${o.startedAt ? ` · live since ${dateTime(o.startedAt)}` : ""}${o.endedAt ? ` · ended ${dateTime(o.endedAt)}` : ""}</p>
          <footer>
            ${o.id !== store.operationId ? `<button class="btn btn-ghost" data-use="${o.id}">View this operation</button>` : `<span class="muted">Currently viewing</span>`}
            ${o.status === "Draft" ? `<button class="btn btn-primary" data-status="Live" data-id="${o.id}">Go Live</button>` : ""}
            ${o.status !== "Ended" ? `<button class="btn btn-danger" data-status="Ended" data-id="${o.id}">End</button>` : ""}
          </footer>
        </article>`).join("") || `<p class="muted">No operations yet.</p>`;
    }
    list.onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.use) { setOperation(b.dataset.use); window.dispatchEvent(new Event("sarlink:ops-changed")); load(); return; }
      if (b.dataset.status === "Ended" && !confirmEnd(b.dataset.id)) return;
      try {
        await patch(`/api/v1/operations/${b.dataset.id}`, { status: b.dataset.status });
        toast(`${b.dataset.id} is now ${b.dataset.status}`, "good");
        window.dispatchEvent(new Event("sarlink:ops-changed")); load();
      } catch (ex) { toast(`${ex.status}: ${ex.message}`, "bad"); }
    };
    function confirmEnd(id) {
      // inline two-step confirm instead of a blocking browser dialog
      const b = list.querySelector(`[data-status="Ended"][data-id="${id}"]`);
      if (b.dataset.armed) return true;
      b.dataset.armed = "1"; b.textContent = "Click again to end"; setTimeout(() => { delete b.dataset.armed; b.textContent = "End"; }, 4000);
      return false;
    }

    const f = el.querySelector("#f"), err = el.querySelector("#err");
    f.onsubmit = async (e) => {
      e.preventDefault(); err.hidden = true;
      const d = Object.fromEntries(new FormData(f));
      for (const k of ["heartbeatTimeoutS", "staleAfterS"]) d[k] = parseInt(d[k], 10);
      for (const k of ["lowAccuracyM", "centerLat", "centerLng"]) d[k] = parseFloat(d[k]);
      try {
        const op = await post("/api/v1/operations", d);
        toast(`Created ${op.id} (Draft)`, "good"); f.reset();
        window.dispatchEvent(new Event("sarlink:ops-changed")); load();
      } catch (ex) { err.hidden = false; err.textContent = `${ex.message}${ex.field ? ` (${ex.field})` : ""}`; }
    };
    load();
  },
};
