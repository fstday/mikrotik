/* Olma Monitor — Vue 3 SPA (без сборщика, глобальная сборка Vue) */
const { createApp } = Vue;

const STATUS = {
  ok: { label: "OK", cls: "ok" },
  low: { label: "Низкий", cls: "low" },
  zero: { label: "Нулевой", cls: "zero" },
  unknown: { label: "Нет данных", cls: "unknown" },
};

async function apiReq(method, url, body) {
  const opts = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch("/api" + url, opts);
  if (!res.ok) {
    const err = new Error("HTTP " + res.status);
    err.status = res.status;
    try { err.data = await res.json(); } catch (e) {}
    throw err;
  }
  return res.status === 204 ? null : res.json();
}
const api = {
  get: (u) => apiReq("GET", u),
  post: (u, b) => apiReq("POST", u, b),
};

function parseHash() {
  const h = (location.hash || "").replace(/^#/, "") || "/";
  const m = h.match(/^\/stores\/(\d+)/);
  if (m) return { name: "history", id: Number(m[1]) };
  if (h.startsWith("/reports")) return { name: "reports" };
  if (h.startsWith("/users")) return { name: "users" };
  if (h.startsWith("/login")) return { name: "login" };
  return { name: "dashboard" };
}

const StatusPill = {
  props: ["status"],
  computed: { info() { return STATUS[this.status] || STATUS.unknown; } },
  template: `<span class="pill" :class="info.cls">{{ info.label }}</span>`,
};

const app = createApp({
  components: { StatusPill },
  data() {
    return {
      user: null,
      ready: false,
      route: parseHash(),
      loginForm: { username: "", password: "" },
      loginError: "",
      stores: [],
      alerts: [],
      users: [],
      roles: [],
      history: null,
      newUser: { username: "", email: "", password: "", role: "viewer" },
      refreshing: false,
      toast: "",
    };
  },
  computed: {
    canAct() { return this.user && ["superadmin", "operator"].includes(this.user.role); },
    isAdmin() { return this.user && this.user.role === "superadmin"; },
    summary() {
      const c = { total: this.stores.length, ok: 0, low: 0, zero: 0, unknown: 0 };
      this.stores.forEach((s) => { c[s.status] = (c[s.status] || 0) + 1; });
      return c;
    },
    maxUsed() {
      if (!this.history || !this.history.consumption.length) return 1;
      return Math.max(...this.history.consumption.map((p) => p.used));
    },
  },
  watch: {
    route: { handler() { this.loadRoute(); }, immediate: false },
  },
  async mounted() {
    window.addEventListener("hashchange", () => { this.route = parseHash(); });
    try {
      const r = await api.get("/auth/me");
      this.user = r.user;
    } catch (e) { this.user = null; }
    this.ready = true;
    this.loadRoute();
  },
  methods: {
    go(hash) { location.hash = hash; },
    fmt(dt) {
      if (!dt) return "—";
      const d = new Date(dt);
      return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit",
        year: "numeric", hour: "2-digit", minute: "2-digit" });
    },
    bal(row) {
      if (row.balance === null || row.balance === undefined) return "—";
      return row.balance + " " + (row.unit || "");
    },
    showToast(msg) { this.toast = msg; setTimeout(() => { this.toast = ""; }, 2600); },

    async loadRoute() {
      if (!this.user) return;
      const r = this.route;
      try {
        if (r.name === "dashboard") this.stores = (await api.get("/stores")).stores;
        else if (r.name === "reports") this.alerts = (await api.get("/alerts")).alerts;
        else if (r.name === "history") this.history = await api.get("/stores/" + r.id + "/history");
        else if (r.name === "users" && this.isAdmin) {
          const u = await api.get("/users"); this.users = u.users; this.roles = u.roles;
        }
      } catch (e) {
        if (e.status === 401) { this.user = null; }
      }
    },
    async doLogin() {
      this.loginError = "";
      try {
        const r = await api.post("/auth/login", this.loginForm);
        this.user = r.user;
        this.go("#/");
        this.route = parseHash();
        this.loadRoute();
      } catch (e) {
        this.loginError = (e.data && e.data.detail) || "Не удалось войти";
      }
    },
    async logout() { try { await api.post("/auth/logout"); } catch (e) {} this.user = null; this.go("#/login"); },
    async refresh() {
      this.refreshing = true;
      try {
        const r = await api.post("/refresh");
        this.stores = (await api.get("/stores")).stores;
        this.showToast(`Проверено магазинов: ${r.stores_total}, проблемных: ${r.problem_store_ids.length}`);
      } catch (e) { this.showToast("Ошибка проверки"); }
      finally { this.refreshing = false; }
    },
    async ack(id) {
      try { await api.post("/alerts/" + id + "/ack"); this.alerts = (await api.get("/alerts")).alerts;
        this.showToast("Алерт квитирован"); } catch (e) { this.showToast("Ошибка"); }
    },
    async createUser() {
      try {
        await api.post("/users", this.newUser);
        this.newUser = { username: "", email: "", password: "", role: "viewer" };
        const u = await api.get("/users"); this.users = u.users;
        this.showToast("Пользователь создан");
      } catch (e) { this.showToast((e.data && e.data.detail) || "Ошибка создания"); }
    },
    async changeRole(u) {
      try { await api.post("/users/" + u.id + "/role", { role: u.role }); this.showToast("Роль обновлена"); }
      catch (e) { this.showToast("Ошибка"); }
    },
  },
  template: `
<div v-if="!ready" class="login-wrap"><div class="muted">Загрузка…</div></div>

<!-- LOGIN -->
<div v-else-if="!user" class="login-wrap">
  <form class="login-card" @submit.prevent="doLogin">
    <img src="/static/assets/olma-logo.png" alt="Olma">
    <div class="tag">Мониторинг баланса SIM магазинов</div>
    <div v-if="loginError" class="err">{{ loginError }}</div>
    <div class="field"><label>Логин</label>
      <input v-model="loginForm.username" autofocus autocomplete="username"></div>
    <div class="field"><label>Пароль</label>
      <input v-model="loginForm.password" type="password" autocomplete="current-password"></div>
    <button class="btn primary" style="width:100%;justify-content:center" type="submit">Войти</button>
  </form>
</div>

<!-- APP -->
<template v-else>
  <header class="appbar">
    <div class="brand">
      <img src="/static/assets/olma-logo.png" alt="Olma">
      <span class="sub">Мониторинг SIM</span>
    </div>
    <nav class="nav">
      <a href="#/" :class="{active: route.name==='dashboard' || route.name==='history'}">Дашборд</a>
      <a href="#/reports" :class="{active: route.name==='reports'}">Отчёты</a>
      <a v-if="isAdmin" href="#/users" :class="{active: route.name==='users'}">Пользователи</a>
    </nav>
    <span class="spacer"></span>
    <div class="userchip">
      <span class="who">{{ user.username }}</span>
      <span class="role">{{ user.role }}</span>
      <a href="#" @click.prevent="logout">Выйти</a>
    </div>
  </header>

  <main class="container">
    <!-- DASHBOARD -->
    <template v-if="route.name==='dashboard'">
      <div class="page-head">
        <div>
          <h1>Состояние магазинов</h1>
          <p class="desc">Список — из сервиса OD, баланс интернета — с Mikrotik магазина.</p>
        </div>
        <span class="spacer"></span>
        <button v-if="canAct" class="btn primary" :disabled="refreshing" @click="refresh">
          <span v-if="refreshing" class="spin"></span>{{ refreshing ? 'Проверяю…' : 'Проверить сейчас' }}
        </button>
      </div>

      <div class="tiles">
        <div class="tile total"><span class="stripe"></span><div class="k">Всего</div><div class="v">{{ summary.total }}</div></div>
        <div class="tile ok"><span class="stripe"></span><div class="k">OK</div><div class="v">{{ summary.ok }}</div></div>
        <div class="tile low"><span class="stripe"></span><div class="k">Низкий</div><div class="v">{{ summary.low }}</div></div>
        <div class="tile zero"><span class="stripe"></span><div class="k">Нулевой</div><div class="v">{{ summary.zero }}</div></div>
        <div class="tile none"><span class="stripe"></span><div class="k">Нет данных</div><div class="v">{{ summary.unknown }}</div></div>
      </div>

      <div class="card table-wrap">
        <table>
          <thead><tr><th>ID</th><th>Магазин</th><th>Роутер</th><th>SIM</th><th>Статус</th><th class="num">Баланс</th><th>Проверено</th></tr></thead>
          <tbody>
            <tr v-for="s in stores" :key="s.id">
              <td class="mono">{{ s.mikrotik_id }}</td>
              <td><a :href="'#/stores/'+s.id">{{ s.name }}</a></td>
              <td class="mono">{{ s.mikrotik_host || '—' }}</td>
              <td class="mono">{{ s.sim_number || '—' }}</td>
              <td><status-pill :status="s.status"></status-pill></td>
              <td class="num">{{ bal(s) }}</td>
              <td class="mono">{{ fmt(s.checked_at) }}</td>
            </tr>
            <tr v-if="!stores.length"><td colspan="7"><div class="empty">Магазинов нет. Нажмите «Проверить сейчас».</div></td></tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- HISTORY -->
    <template v-else-if="route.name==='history' && history">
      <a class="back" href="#/">← к дашборду</a>
      <div class="page-head">
        <div>
          <h1>{{ history.store.name }} <span class="mono" style="font-size:15px">{{ history.store.mikrotik_id }}</span></h1>
          <p class="desc">Роутер: {{ history.store.mikrotik_host || '—' }} · SIM: {{ history.store.sim_number || '—' }}</p>
        </div>
      </div>

      <div class="section-title">Расход трафика по периодам</div>
      <div class="card">
        <div v-if="history.consumption.length" class="chart">
          <div v-for="(p,i) in history.consumption" :key="i" class="bar"
               :style="{height: Math.max(6, p.used/maxUsed*100) + '%'}" :title="p.used">
            <span class="cap">{{ p.used }}</span>
          </div>
        </div>
        <div v-else class="empty">Недостаточно данных для расчёта расхода.</div>
      </div>

      <div class="section-title">История замеров баланса</div>
      <div class="card table-wrap">
        <table>
          <thead><tr><th>Когда</th><th class="num">Остаток</th><th>Статус</th></tr></thead>
          <tbody>
            <tr v-for="(s,i) in history.snapshots" :key="i">
              <td class="mono">{{ fmt(s.checked_at) }}</td>
              <td class="num">{{ s.balance===null ? '—' : s.balance + ' ' + (s.unit||'') }}</td>
              <td><status-pill :status="s.status"></status-pill></td>
            </tr>
            <tr v-if="!history.snapshots.length"><td colspan="3"><div class="empty">Замеров пока нет.</div></td></tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- REPORTS -->
    <template v-else-if="route.name==='reports'">
      <div class="page-head"><div><h1>Активные алерты</h1>
        <p class="desc">Магазины с низким или нулевым балансом.</p></div></div>
      <div class="card table-wrap">
        <table>
          <thead><tr><th>Магазин</th><th>Уровень</th><th>Сообщение</th><th>Отправлено</th><th>Статус</th><th v-if="canAct"></th></tr></thead>
          <tbody>
            <tr v-for="a in alerts" :key="a.id">
              <td>{{ a.store_name }}</td>
              <td><status-pill :status="a.severity"></status-pill></td>
              <td>{{ a.message }}</td>
              <td class="mono">{{ fmt(a.sent_at) }}</td>
              <td>{{ a.acknowledged ? 'квитирован' : '—' }}</td>
              <td v-if="canAct">
                <button v-if="!a.acknowledged" class="btn small" @click="ack(a.id)">Квитировать</button>
              </td>
            </tr>
            <tr v-if="!alerts.length"><td :colspan="canAct?6:5"><div class="empty">Активных алертов нет 🎉</div></td></tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- USERS -->
    <template v-else-if="route.name==='users' && isAdmin">
      <div class="page-head"><div><h1>Пользователи</h1>
        <p class="desc">Управление доступом: superadmin / operator / viewer.</p></div></div>
      <div class="grid-2">
        <div class="card table-wrap">
          <table>
            <thead><tr><th>Логин</th><th>Email</th><th>Роль</th></tr></thead>
            <tbody>
              <tr v-for="u in users" :key="u.id">
                <td>{{ u.username }}</td>
                <td class="mono">{{ u.email || '—' }}</td>
                <td><select v-model="u.role" @change="changeRole(u)" style="max-width:150px">
                  <option v-for="r in roles" :value="r">{{ r }}</option></select></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="card" style="padding:20px">
          <div class="section-title" style="margin-top:0">Создать пользователя</div>
          <form @submit.prevent="createUser">
            <div class="field"><label>Логин</label><input v-model="newUser.username" required></div>
            <div class="field"><label>Email</label><input v-model="newUser.email"></div>
            <div class="field"><label>Пароль</label><input v-model="newUser.password" type="password" required></div>
            <div class="field"><label>Роль</label>
              <select v-model="newUser.role"><option v-for="r in roles" :value="r">{{ r }}</option></select></div>
            <button class="btn primary" type="submit">Создать</button>
          </form>
        </div>
      </div>
    </template>
  </main>

  <div v-if="toast" class="toast">{{ toast }}</div>
</template>
`,
});

app.mount("#app");
