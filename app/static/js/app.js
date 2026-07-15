/* Корень SPA. Vue — глобальный (вендорная сборка), модули — родные ES-модули:
   без Node, без сборщика, без CDN. */
import { api } from "./api.js";
import { navigate, onRouteChange, parseHash } from "./router.js";
import { Spinner } from "./components.js";
import { RegistryView } from "./views/registry.js";
import { StoreDetailView, StoreFormView } from "./views/store.js";
import { AlertsView, AnalyticsView, LoginView, OfflineCashView } from "./views/misc.js";
import { AuditView, UsersView } from "./views/admin.js";

const { createApp } = window.Vue;

const ROLE_LABEL = {
  admin: "Администратор",
  engineer: "Инженер",
  line1: "Первая линия",
};

// Разделы только для админа. Ссылок на них другим ролям не показываем, но по
// прямому адресу зайти можно — тогда честно говорим «нет доступа», а не рисуем
// пустой экран с формой, которую сервер всё равно отклонит.
const ADMIN_ONLY = ["users", "audit"];

const ForbiddenView = {
  template: `
  <div class="empty">
    <div class="empty-icon">🔒</div>
    <p>Доступ запрещён</p>
    <p class="small muted">У вашей роли нет прав на этот раздел.</p>
    <p><a href="#/" class="btn">К магазинам</a></p>
  </div>`,
};

createApp({
  components: {
    Spinner, LoginView, RegistryView, StoreDetailView, StoreFormView,
    AnalyticsView, OfflineCashView, AlertsView, UsersView, AuditView, ForbiddenView,
  },
  data() {
    return { ready: false, user: null, route: parseHash() };
  },
  computed: {
    isAdmin() {
      return this.user && this.user.role === "admin";
    },
    forbidden() {
      return ADMIN_ONLY.includes(this.route.name) && !this.isAdmin;
    },
    roleLabel() {
      return this.user ? ROLE_LABEL[this.user.role] || this.user.role : "";
    },
    // Ключ пересоздаёт вьюху при смене маршрута — иначе при переходе
    // между магазинами остаются данные предыдущего.
    viewKey() {
      return this.route.name + ":" + (this.route.id ?? "");
    },
  },
  async mounted() {
    try {
      const { user } = await api.get("/auth/me");
      this.user = user;
    } catch (e) {
      this.user = null;
    }
    this.ready = true;
    onRouteChange((route) => {
      this.route = route;
    });
  },
  methods: {
    onLoggedIn(user) {
      this.user = user;
      navigate("/");
      this.route = parseHash();
    },
    async logout() {
      await api.post("/auth/logout");
      this.user = null;
      navigate("/login");
    },
    isActive(name) {
      return this.route.name === name && !this.forbidden;
    },
  },
  template: `
  <Spinner v-if="!ready" />
  <LoginView v-else-if="!user" @logged-in="onLoggedIn" />
  <div v-else class="shell">
    <header class="nav">
      <a href="#/" class="brand-link">
        <img src="/static/assets/olma-logo.png" alt="Olma" class="nav-logo">
        <span>Мониторинг сети</span>
      </a>
      <nav class="nav-links">
        <a href="#/" :class="{active: isActive('registry')}">Магазины</a>
        <a href="#/offline-cash" :class="{active: isActive('offline-cash')}">Офлайн кассы</a>
        <a href="#/analytics" :class="{active: isActive('analytics')}">Аналитика</a>
        <a href="#/alerts" :class="{active: isActive('alerts')}">Оповещения</a>
        <a v-if="isAdmin" href="#/users" :class="{active: isActive('users')}">Пользователи</a>
        <a v-if="isAdmin" href="#/audit" :class="{active: isActive('audit')}">Журнал</a>
      </nav>
      <span class="grow"></span>
      <span class="user-chip">{{ user.full_name || user.username }} <em>{{ roleLabel }}</em></span>
      <button class="btn tiny" @click="logout">Выйти</button>
    </header>

    <main class="main">
      <ForbiddenView v-if="forbidden" />
      <RegistryView v-else-if="isActive('registry')" :key="viewKey" :user="user" />
      <StoreDetailView v-else-if="isActive('store-detail')" :key="viewKey" :user="user" :store-id="route.id" />
      <StoreFormView v-else-if="isActive('store-form')" :key="viewKey" :user="user" :store-id="route.id" />
      <AnalyticsView v-else-if="isActive('analytics')" :key="viewKey" />
      <OfflineCashView v-else-if="isActive('offline-cash')" :key="viewKey" />
      <AlertsView v-else-if="isActive('alerts')" :key="viewKey" :user="user" />
      <UsersView v-else-if="isActive('users')" :key="viewKey" :user="user" />
      <AuditView v-else-if="isActive('audit')" :key="viewKey" />
      <RegistryView v-else :key="viewKey" :user="user" />
    </main>
  </div>`,
}).mount("#app");
