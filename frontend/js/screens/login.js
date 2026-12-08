// Screen 1 - Secure Login. POST /api/v1/auth/login -> token kept in sessionStorage.
import { post, session } from "../api.js";
import { esc } from "../ui.js";

export default {
  title: "Secure Login",
  mount(el) {
    el.innerHTML = `
      <div class="login">
        <section class="login-art">
          <div class="brand big"><span class="brand-mark"></span><div><b>SARLink</b><small>Distributed Real-Time Responder Tracking</small></div></div>
          <p>Incident command view for search-and-rescue teams: live responder positions, node health, and a complete movement history.</p>
          <ul class="facts">
            <li><b>HTTPS / WSS</b> public edge through ngrok</li>
            <li><b>Private core</b> broker, database and admin on Tailscale</li>
            <li><b>10 nodes</b> 2 real GPS phones + 8 simulated</li>
          </ul>
        </section>
        <form class="card login-card" id="f" autocomplete="on">
          <h2>Sign in</h2>
          <p class="muted">Authorized operators and admins only. Every attempt is audited.</p>
          <label>Username<input name="username" autocomplete="username" required autofocus /></label>
          <label>Password<input name="password" type="password" autocomplete="current-password" required /></label>
          <div id="err" class="err" hidden></div>
          <button class="btn btn-primary" type="submit">Sign in</button>
          <p class="fine">Phone node? Open <a href="phone.html">phone.html</a> to pair this device.</p>
        </form>
      </div>`;
    const f = el.querySelector("#f"), err = el.querySelector("#err");
    f.onsubmit = async (e) => {
      e.preventDefault();
      err.hidden = true;
      const data = Object.fromEntries(new FormData(f));
      try {
        session.set(await post("/api/v1/auth/login", data));
        location.hash = "#/live";
      } catch (ex) {
        err.hidden = false;
        err.innerHTML = ex.status === 429 ? "Too many attempts. Wait a minute and try again." : esc(ex.message);
      }
    };
  },
};
