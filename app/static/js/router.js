/* Хеш-роутинг: без сборщика и без history-API-фолбэков на сервере. */

export function parseHash() {
  const raw = (location.hash || "").replace(/^#/, "") || "/";
  const [path] = raw.split("?");

  let m = path.match(/^\/stores\/(\d+)\/edit$/);
  if (m) return { name: "store-form", id: Number(m[1]) };
  if (path === "/stores/new") return { name: "store-form", id: null };
  m = path.match(/^\/stores\/(\d+)$/);
  if (m) return { name: "store-detail", id: Number(m[1]) };

  if (path.startsWith("/analytics")) return { name: "analytics" };
  if (path.startsWith("/offline-cash")) return { name: "offline-cash" };
  if (path.startsWith("/users")) return { name: "users" };
  if (path.startsWith("/audit")) return { name: "audit" };
  if (path.startsWith("/alerts")) return { name: "alerts" };
  if (path.startsWith("/login")) return { name: "login" };
  return { name: "registry" };
}

export function navigate(path) {
  location.hash = path;
}

export function onRouteChange(handler) {
  window.addEventListener("hashchange", () => handler(parseHash()));
}
