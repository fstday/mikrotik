/* Пользователи (с разделом «кем создан») и журнал действий. Только для admin. */
import { api, errorText, fmtDateTime } from "../api.js";
import { EmptyState, Spinner } from "../components.js";

const ROLE_LABEL = {
  admin: "Администратор",
  engineer: "Инженер",
  line1: "Первая линия",
};

const ACTION_LABEL = {
  login: "Вход",
  "user.create": "Создан пользователь",
  "user.update": "Изменён пользователь",
  "user.reset_password": "Сброшен пароль",
  "store.create": "Создан магазин",
  "store.update": "Изменён магазин",
  "store.delete": "Удалён магазин",
  "store.password_reveal": "Показан пароль роутера",
  "balance.check": "Запущена проверка баланса",
};

export const UsersView = {
  components: { Spinner, EmptyState },
  props: ["user"],
  data() {
    return {
      loading: true,
      users: [],
      roles: [],
      form: { username: "", full_name: "", password: "", role: "line1" },
      error: "",
      resetFor: null,
      resetPassword: "",
    };
  },
  async mounted() {
    await this.load();
  },
  methods: {
    fmtDateTime,
    roleLabel: (r) => ROLE_LABEL[r] || r,
    async load() {
      this.loading = true;
      try {
        const data = await api.get("/users");
        this.users = data.users;
        this.roles = data.roles;
      } finally {
        this.loading = false;
      }
    },
    async create() {
      this.error = "";
      try {
        await api.post("/users", this.form);
        this.form = { username: "", full_name: "", password: "", role: "line1" };
        await this.load();
      } catch (e) {
        this.error = errorText(e, "Не удалось создать пользователя");
      }
    },
    async toggleActive(u) {
      try {
        await api.patch(`/users/${u.id}`, { is_active: !u.is_active });
        await this.load();
      } catch (e) {
        alert(errorText(e, "Не удалось изменить"));
      }
    },
    async changeRole(u, role) {
      try {
        await api.patch(`/users/${u.id}`, { role });
        await this.load();
      } catch (e) {
        alert(errorText(e, "Не удалось изменить роль"));
      }
    },
    async doReset(u) {
      try {
        await api.post(`/users/${u.id}/reset-password`, { password: this.resetPassword });
        this.resetFor = null;
        this.resetPassword = "";
        alert("Пароль изменён");
      } catch (e) {
        alert(errorText(e, "Не удалось сбросить пароль"));
      }
    },
  },
  template: `
  <div>
    <h2>Пользователи</h2>
    <Spinner v-if="loading" />
    <div v-else>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>Логин</th><th>Имя</th><th>Роль</th><th>Кем создан</th><th>Создан</th>
                <th>Последний вход</th><th>Активен</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="u in users" :key="u.id">
              <td><strong>{{ u.username }}</strong></td>
              <td>{{ u.full_name || '—' }}</td>
              <td>
                <select class="input tiny" :value="u.role" @change="changeRole(u, $event.target.value)">
                  <option v-for="r in roles" :key="r" :value="r">{{ roleLabel(r) }}</option>
                </select>
              </td>
              <td>
                <span v-if="u.created_by">{{ u.created_by }}</span>
                <span v-else class="muted small" title="Заведён до появления журнала или при первом запуске">—</span>
              </td>
              <td class="small">{{ fmtDateTime(u.created_at) }}</td>
              <td class="small">{{ u.last_login_at ? fmtDateTime(u.last_login_at) : 'ни разу' }}</td>
              <td>
                <span :class="u.is_active ? 'pill ok' : 'pill zero'">{{ u.is_active ? 'да' : 'нет' }}</span>
              </td>
              <td class="tight">
                <button v-if="u.id !== user.id" class="btn tiny" @click="toggleActive(u)">
                  {{ u.is_active ? 'заблокировать' : 'разблокировать' }}
                </button>
                <button class="btn tiny" @click="resetFor = u.id">пароль</button>
                <span v-if="resetFor === u.id" class="inline-form">
                  <input v-model="resetPassword" type="password" class="input tiny" placeholder="новый пароль">
                  <button class="btn tiny brand" @click="doReset(u)">ок</button>
                  <button class="btn tiny" @click="resetFor = null">×</button>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card form-card">
        <h3>Добавить пользователя</h3>
        <p v-if="error" class="error">{{ error }}</p>
        <form @submit.prevent="create" class="grid-2">
          <label>Логин <input v-model="form.username" class="input" required></label>
          <label>Имя <input v-model="form.full_name" class="input"></label>
          <label>Пароль <input v-model="form.password" type="password" class="input" required minlength="4"></label>
          <label>Роль
            <select v-model="form.role" class="input">
              <option v-for="r in roles" :key="r" :value="r">{{ roleLabel(r) }}</option>
            </select>
          </label>
          <div class="form-actions"><button class="btn brand">Создать</button></div>
        </form>
      </div>
    </div>
  </div>`,
};

export const AuditView = {
  components: { Spinner, EmptyState },
  data() {
    return { loading: true, entries: [], actions: [], action: "", actor: "" };
  },
  async mounted() {
    await this.load();
  },
  methods: {
    fmtDateTime,
    actionLabel: (a) => ACTION_LABEL[a] || a,
    async load() {
      this.loading = true;
      try {
        const params = new URLSearchParams();
        if (this.action) params.set("action", this.action);
        if (this.actor) params.set("actor", this.actor);
        const query = params.toString();
        const data = await api.get("/audit" + (query ? "?" + query : ""));
        this.entries = data.entries;
        this.actions = data.actions;
      } finally {
        this.loading = false;
      }
    },
    detailsText(e) {
      if (!e.details) return "";
      if (e.action === "store.update") {
        return Object.keys(e.details).join(", ");
      }
      if (e.action === "store.password_reveal") {
        return e.details.shared ? "общий пароль (line1)" : "настоящий пароль";
      }
      return Object.entries(e.details)
        .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" → ") : v}`)
        .join(", ");
    },
  },
  template: `
  <div>
    <h2>Журнал действий</h2>
    <p class="hint">Кто создал пользователя, кто смотрел пароли роутеров, кто что менял.</p>
    <div class="toolbar">
      <select v-model="action" class="input" @change="load">
        <option value="">Все действия</option>
        <option v-for="a in actions" :key="a" :value="a">{{ actionLabel(a) }}</option>
      </select>
      <input v-model="actor" class="input" placeholder="Логин пользователя" @keyup.enter="load">
      <button class="btn" @click="load">Показать</button>
    </div>
    <Spinner v-if="loading" />
    <EmptyState v-else-if="!entries.length" text="Записей нет" icon="📋" />
    <div v-else class="table-wrap">
      <table class="table">
        <thead><tr><th>Когда</th><th>Кто</th><th>Действие</th><th>Объект</th><th>Подробности</th><th>IP</th></tr></thead>
        <tbody>
          <tr v-for="e in entries" :key="e.id">
            <td class="small">{{ fmtDateTime(e.at) }}</td>
            <td><strong>{{ e.actor }}</strong></td>
            <td>{{ actionLabel(e.action) }}</td>
            <td>{{ e.object_label || '—' }}</td>
            <td class="small muted">{{ detailsText(e) }}</td>
            <td class="mono small muted">{{ e.ip || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
};
