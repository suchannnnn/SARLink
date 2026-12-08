// api.js - the ONLY place the dashboard talks REST.
// Adds the bearer token, parses the shared error format, and sends the user
// back to the login screen when the token is missing or expired (401).

const KEY = "sarlink.session";

export const session = {
  get() { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } },
  set(s) { try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch {} },
  clear() { try { sessionStorage.removeItem(KEY); } catch {} },
  get token() { return this.get()?.accessToken || ""; },
};

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error?.message || `HTTP ${status}`);
    this.status = status; this.code = body?.error?.code; this.field = body?.error?.field;
  }
}

export async function api(path, { method = "GET", body, raw = false } = {}) {
  // ngrok-skip-browser-warning: never get the free-plan interstitial page instead of JSON
  const headers = { Accept: "application/json", "ngrok-skip-browser-warning": "1" };
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401 && !path.endsWith("/auth/login")) {
    session.clear();
    location.hash = "#/login";
  }
  if (!res.ok) {
    let data = null; try { data = await res.json(); } catch {}
    throw new ApiError(res.status, data);
  }
  return raw ? res : res.json();
}

export const get = (p) => api(p);
export const post = (p, body) => api(p, { method: "POST", body });
export const patch = (p, body) => api(p, { method: "PATCH", body });
