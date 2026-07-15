/* Вход, аналитика, офлайн-кассы, алерты. */
import { api, errorText, fmtBalance, fmtDateTime } from "../api.js";
import { EmptyState, Spinner, StatusPill } from "../components.js";

export const LoginView = {
  emits: ["logged-in"],
  data() {
    return { username: "", password: "", error: "", busy: false };
  },
  methods: {
    async submit() {
      this.busy = true;
      this.error = "";
      try {
        const { user } = await api.post("/auth/login", {
          username: this.username,
          password: this.password,
        });
        this.$emit("logged-in", user);
      } catch (e) {
        this.error = errorText(e, "Неверный логин или пароль");
      } finally {
        this.busy = false;
      }
    },
  },
  template: `
  <div class="login-wrap">
    <form class="card login-card" @submit.prevent="submit">
      <img src="/static/assets/olma-logo.png" alt="Olma" class="login-logo">
      <h2>Вход в систему</h2>
      <p v-if="error" class="error">{{ error }}</p>
      <label>Логин <input v-model="username" class="input" autofocus required></label>
      <label>Пароль <input v-model="password" type="password" class="input" required></label>
      <button class="btn brand wide" :disabled="busy">{{ busy ? 'Входим...' : 'Войти' }}</button>
    </form>
  </div>`,
};

export const AnalyticsView = {
  components: { Spinner, StatusPill, EmptyState },
  data() {
    return { loading: true, data: null };
  },
  async mounted() {
    try {
      this.data = await api.get("/analytics/fleet");
    } finally {
      this.loading = false;
    }
  },
  computed: {
    statusRows() {
      if (!this.data) return [];
      const order = ["ok", "low", "zero", "unknown", "unsupported"];
      return order
        .filter((s) => this.data.by_status[s])
        .map((s) => ({ status: s, count: this.data.by_status[s] }));
    },
    regionRows() {
      if (!this.data) return [];
      return Object.entries(this.data.by_region)
        .map(([region, byStatus]) => ({
          region,
          total: Object.values(byStatus).reduce((a, b) => a + b, 0),
          problems: (byStatus.low || 0) + (byStatus.zero || 0),
        }))
        .sort((a, b) => b.total - a.total);
    },
    operatorRows() {
      if (!this.data) return [];
      return Object.entries(this.data.by_operator)
        .map(([operator, count]) => ({ operator, count }))
        .sort((a, b) => b.count - a.count);
    },
  },
  methods: { fmtBalance },
  template: `
  <Spinner v-if="loading" />
  <div v-else-if="data">
    <h2>Аналитика по флоту</h2>
    <div class="stat-row">
      <div class="stat">
        <div class="stat-value">{{ data.stores_total }}</div>
        <div class="stat-label">магазинов</div>
      </div>
      <div v-for="r in statusRows" :key="r.status" class="stat">
        <div class="stat-value"><StatusPill :status="r.status" /></div>
        <div class="stat-label">{{ r.count }}</div>
      </div>
    </div>

    <div class="cards">
      <div class="card">
        <h3>По регионам</h3>
        <table class="table compact">
          <thead><tr><th>Регион</th><th>Всего</th><th>Проблемных</th></tr></thead>
          <tbody>
            <tr v-for="r in regionRows" :key="r.region">
              <td>{{ r.region }}</td><td>{{ r.total }}</td>
              <td :class="{ 'text-danger': r.problems }">{{ r.problems || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>По операторам SIM</h3>
        <p class="hint small">Оператора сообщает сам роутер при проверке баланса.</p>
        <table class="table compact">
          <tbody>
            <tr v-for="r in operatorRows" :key="r.operator">
              <td>{{ r.operator }}</td><td><strong>{{ r.count }}</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="cards">
      <div class="card">
        <h3>Меньше всего осталось</h3>
        <EmptyState v-if="!data.lowest_balance.length" text="Замеров ещё не было" icon="📉" />
        <table v-else class="table compact">
          <tbody>
            <tr v-for="s in data.lowest_balance" :key="s.store_id">
              <td><a :href="'#/stores/' + s.store_id" class="link">{{ s.code }}</a></td>
              <td>{{ s.name }}</td>
              <td><strong>{{ fmtBalance(s.balance, s.unit) }}</strong></td>
              <td><StatusPill :status="s.status" /></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Больше всего расходуют</h3>
        <EmptyState v-if="!data.top_consumers.length" text="Нужно минимум два замера подряд" icon="📊" />
        <table v-else class="table compact">
          <tbody>
            <tr v-for="s in data.top_consumers" :key="s.store_id">
              <td><a :href="'#/stores/' + s.store_id" class="link">{{ s.code }}</a></td>
              <td>{{ s.name }}</td>
              <td><strong>{{ fmtBalance(s.used, 'MB') }}</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>`,
};

export const OfflineCashView = {
  components: { Spinner, EmptyState },
  data() {
    return { loading: true, items: [], timer: null };
  },
  async mounted() {
    await this.load();
    this.timer = setInterval(() => this.load(), 15000);
  },
  unmounted() {
    clearInterval(this.timer);
  },
  methods: {
    fmtDateTime,
    async load() {
      try {
        const data = await api.get("/statuses/offline-cash");
        this.items = data.offline;
      } finally {
        this.loading = false;
      }
    },
  },
  template: `
  <div>
    <h2>Офлайн кассы</h2>
    <Spinner v-if="loading" />
    <EmptyState v-else-if="!items.length" text="Все кассы онлайн 🎉" icon="✅" />
    <div v-else class="table-wrap">
      <table class="table">
        <thead>
          <tr><th>Регион</th><th>Магазин</th><th>Касса</th><th>Адрес</th><th>Офлайн с</th><th>Неудач подряд</th></tr>
        </thead>
        <tbody>
          <tr v-for="i in items" :key="i.store_id + i.kind">
            <td>{{ i.region }}</td>
            <td><a :href="'#/stores/' + i.store_id" class="link"><strong>{{ i.store_code }}</strong></a></td>
            <td>{{ i.kind === 'cash1' ? 'Касса 1' : 'Касса 2' }}</td>
            <td class="mono small">{{ i.target }}</td>
            <td>{{ i.last_online_at ? fmtDateTime(i.last_online_at) : 'ни разу не отвечала' }}</td>
            <td>{{ i.consecutive_failures }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
};

export const AlertsView = {
  components: { Spinner, EmptyState, StatusPill },
  props: ["user"],
  data() {
    return { loading: true, alerts: [] };
  },
  computed: {
    canAck() {
      return ["admin", "engineer"].includes(this.user.role);
    },
  },
  async mounted() {
    await this.load();
  },
  methods: {
    fmtDateTime,
    async load() {
      try {
        const data = await api.get("/alerts");
        this.alerts = data.alerts;
      } finally {
        this.loading = false;
      }
    },
    async ack(alert) {
      await api.post(`/alerts/${alert.id}/ack`);
      await this.load();
    },
  },
  template: `
  <div>
    <h2>Оповещения</h2>
    <Spinner v-if="loading" />
    <EmptyState v-else-if="!alerts.length" text="Активных оповещений нет" icon="🔕" />
    <div v-else class="table-wrap">
      <table class="table">
        <thead><tr><th>Магазин</th><th>Уровень</th><th>Сообщение</th><th>Когда</th><th></th></tr></thead>
        <tbody>
          <tr v-for="a in alerts" :key="a.id">
            <td><a :href="'#/stores/' + a.store_id" class="link">{{ a.store_code }}</a></td>
            <td><StatusPill :status="a.severity" /></td>
            <td>{{ a.message }}</td>
            <td class="small">{{ fmtDateTime(a.sent_at) }}</td>
            <td>
              <span v-if="a.acknowledged" class="muted small">принято</span>
              <button v-else-if="canAck" class="btn tiny" @click="ack(a)">принять</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
};
