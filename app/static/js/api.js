/* Обёртка над fetch. Vue берём с window — вендорная сборка глобальная, не ESM. */

async function request(method, url, body) {
  const opts = {
    method,
    credentials: "same-origin",
    // Сервер требует этот заголовок на мутирующих ручках (защита от CSRF):
    // поставить его может только наш же XHR — форма со стороннего сайта не сможет.
    headers: { "X-Requested-With": "XMLHttpRequest" },
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch("/api" + url, opts);
  if (res.status === 304) return null;
  if (!res.ok) {
    const err = new Error("HTTP " + res.status);
    err.status = res.status;
    try {
      err.data = await res.json();
    } catch (e) {
      err.data = null;
    }
    throw err;
  }
  return res.status === 204 ? null : res.json();
}

export const api = {
  get: (u) => request("GET", u),
  post: (u, b) => request("POST", u, b),
  patch: (u, b) => request("PATCH", u, b),
  del: (u) => request("DELETE", u),
};

export function errorText(err, fallback = "Что-то пошло не так") {
  return (err && err.data && err.data.detail) || fallback;
}

/** Человекочитаемая дата-время. */
export function fmtDateTime(value) {
  if (!value) return "—";
  const d = new Date(value);
  if (isNaN(d)) return "—";
  return d.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Остаток интернета в удобных единицах: 35829 МБ → «35.0 ГБ». */
export function fmtBalance(mb, unit) {
  if (mb === null || mb === undefined) return "—";
  if (unit && unit !== "MB") return `${mb} ${unit}`;
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} ГБ`;
  return `${Math.round(mb)} МБ`;
}

/** Сортировка по-русски и с числами внутри строк: M9 идёт перед M10. */
export const collator = new Intl.Collator("ru", { numeric: true, sensitivity: "base" });
