/* Реестр магазинов: фильтры, поиск, сортировка, выбор и проверка баланса. */
import { api, collator, errorText, fmtBalance, fmtDateTime } from "../api.js";
import { EmptyState, PingDot, Spinner, StatusPill } from "../components.js";

export const RegistryView = {
  components: { StatusPill, PingDot, Spinner, EmptyState },
  props: ["user"],
  data() {
    return {
      loading: true,
      stores: [],
      regions: [],
      isps: [],
      statuses: {},
      search: "",
      region: "",
      isp: "",
      status: "",
      sortKey: "code",
      sortAsc: true,
      selected: new Set(),
      revealed: {},
      task: null,
      taskTimer: null,
      statusTimer: null,
      error: "",
    };
  },
  computed: {
    canEdit() {
      return ["admin", "engineer"].includes(this.user.role);
    },
    filtered() {
      const q = this.search.trim().toLowerCase();
      let rows = this.stores.filter((s) => {
        if (this.region && s.region !== this.region) return false;
        if (this.isp && s.isp !== this.isp) return false;
        if (this.status && s.status !== this.status) return false;
        if (!q) return true;
        return [s.code, s.name, s.gateway_ip, s.mikrotik_dns, s.anydesk_id, s.sim_number]
          .filter(Boolean)
          .some((v) => String(v).toLowerCase().includes(q));
      });
      const key = this.sortKey;
      rows = rows.slice().sort((a, b) => {
        const av = a[key], bv = b[key];
        if (av === null || av === undefined) return 1;
        if (bv === null || bv === undefined) return -1;
        if (typeof av === "number" && typeof bv === "number") return av - bv;
        return collator.compare(String(av), String(bv));
      });
      return this.sortAsc ? rows : rows.reverse();
    },
    allSelected() {
      return this.filtered.length > 0 && this.filtered.every((s) => this.selected.has(s.id));
    },
    selectedCount() {
      return this.selected.size;
    },
    taskPercent() {
      if (!this.task || !this.task.total) return 0;
      return Math.round((this.task.done / this.task.total) * 100);
    },
  },
  async mounted() {
    await this.load();
    await this.loadStatuses();
    this.statusTimer = setInterval(() => this.loadStatuses(), 15000);
  },
  unmounted() {
    clearInterval(this.statusTimer);
    clearInterval(this.taskTimer);
  },
  methods: {
    fmtBalance,
    fmtDateTime,
    async load() {
      this.loading = true;
      try {
        const data = await api.get("/stores");
        this.stores = data.stores;
        this.regions = data.regions;
        this.isps = data.isps;
      } catch (e) {
        this.error = errorText(e, "Не удалось загрузить реестр");
      } finally {
        this.loading = false;
      }
    },
    async loadStatuses() {
      try {
        const data = await api.get("/statuses");
        if (!data) return; // 304 — ничего не изменилось
        const map = {};
        for (const s of data.statuses) {
          map[s.store_id] = map[s.store_id] || {};
          map[s.store_id][s.kind] = s;
        }
        this.statuses = map;
      } catch (e) {
        /* статусы не критичны для страницы */
      }
    },
    ping(storeId, kind) {
      return (this.statuses[storeId] || {})[kind] || {};
    },
    sortBy(key) {
      if (this.sortKey === key) this.sortAsc = !this.sortAsc;
      else {
        this.sortKey = key;
        this.sortAsc = true;
      }
    },
    sortMark(key) {
      if (this.sortKey !== key) return "";
      return this.sortAsc ? " ▲" : " ▼";
    },
    toggle(id) {
      const next = new Set(this.selected);
      next.has(id) ? next.delete(id) : next.add(id);
      this.selected = next;
    },
    toggleAll() {
      const next = new Set(this.selected);
      if (this.allSelected) this.filtered.forEach((s) => next.delete(s.id));
      else this.filtered.forEach((s) => next.add(s.id));
      this.selected = next;
    },
    async reveal(store) {
      try {
        const data = await api.post(`/stores/${store.id}/reveal-password`);
        this.revealed = { ...this.revealed, [store.id]: data.password };
      } catch (e) {
        alert(errorText(e, "Не удалось показать пароль"));
      }
    },
    hide(storeId) {
      const next = { ...this.revealed };
      delete next[storeId];
      this.revealed = next;
    },
    async checkSelected(all = false) {
      const body = all ? { all: true } : { store_ids: [...this.selected] };
      try {
        const { task_id } = await api.post("/balance/check", body);
        this.task = { id: task_id, done: 0, total: 0, finished: false, results: [] };
        this.pollTask(task_id);
      } catch (e) {
        alert(errorText(e, "Не удалось запустить проверку"));
      }
    },
    pollTask(taskId) {
      clearInterval(this.taskTimer);
      // Проверка одного магазина — это USSD и ожидание SMS, т.е. десятки секунд.
      // Поэтому задача фоновая: со страницы можно уйти и вернуться.
      this.taskTimer = setInterval(async () => {
        try {
          const task = await api.get(`/balance/tasks/${taskId}`);
          this.task = task;
          if (task.finished) {
            clearInterval(this.taskTimer);
            await this.load();
          }
        } catch (e) {
          clearInterval(this.taskTimer);
        }
      }, 2000);
    },
    dismissTask() {
      clearInterval(this.taskTimer);
      this.task = null;
    },
    async remove(store) {
      if (!confirm(`Удалить магазин ${store.code}?`)) return;
      try {
        await api.del(`/stores/${store.id}`);
        await this.load();
      } catch (e) {
        alert(errorText(e, "Не удалось удалить"));
      }
    },
  },
  template: `
  <div>
    <div class="toolbar">
      <input v-model="search" class="input search" placeholder="Поиск: магазин, IP, DNS, AnyDesk, симка...">
      <select v-model="region" class="input">
        <option value="">Все регионы</option>
        <option v-for="r in regions" :key="r" :value="r">{{ r }}</option>
      </select>
      <select v-model="isp" class="input">
        <option value="">Все ISP</option>
        <option v-for="i in isps" :key="i" :value="i">{{ i }}</option>
      </select>
      <select v-model="status" class="input">
        <option value="">Все статусы</option>
        <option value="ok">OK</option>
        <option value="low">Низкий</option>
        <option value="zero">Нулевой</option>
        <option value="unknown">Нет данных</option>
        <option value="unsupported">Не поддерживается</option>
      </select>
      <span class="grow"></span>
      <a v-if="canEdit" href="#/stores/new" class="btn">+ Магазин</a>
    </div>

    <div v-if="canEdit" class="check-bar">
      <button class="btn brand" :disabled="!selectedCount" @click="checkSelected(false)">
        Проверить баланс ({{ selectedCount }})
      </button>
      <button class="btn" @click="checkSelected(true)">Проверить все</button>
      <span class="muted small">Проверка идёт в фоне — можно уйти со страницы</span>
    </div>

    <div v-if="task" class="task-panel">
      <div class="task-head">
        <strong>Проверка баланса</strong>
        <span>{{ task.done }} из {{ task.total }}</span>
        <span class="grow"></span>
        <button class="btn small" @click="dismissTask">Скрыть</button>
      </div>
      <div class="progress"><div class="progress-bar" :style="{width: taskPercent + '%'}"></div></div>
      <div v-if="task.results && task.results.length" class="task-results">
        <div v-for="r in task.results.slice().reverse()" :key="r.store_id" class="task-row">
          <StatusPill :status="r.status" />
          <strong>{{ r.code }}</strong>
          <span>{{ fmtBalance(r.balance, r.unit) }}</span>
          <span v-if="r.error" class="muted small">{{ r.error }}</span>
        </div>
      </div>
    </div>

    <Spinner v-if="loading" />
    <p v-else-if="error" class="error">{{ error }}</p>
    <EmptyState v-else-if="!filtered.length" text="Магазины не найдены" icon="🔍" />
    <div v-else class="table-wrap">
      <table class="table registry-table">
        <thead>
          <tr>
            <th class="tight"><input type="checkbox" :checked="allSelected" @change="toggleAll"></th>
            <th @click="sortBy('code')">Магазин{{ sortMark('code') }}</th>
            <th @click="sortBy('region')">Регион{{ sortMark('region') }}</th>
            <th>Шлюз</th>
            <th class="tight">MikroTik</th>
            <th class="tight">Касса 1</th>
            <th class="tight">Касса 2</th>
            <th @click="sortBy('status')">Остаток{{ sortMark('status') }}</th>
            <th @click="sortBy('isp')">ISP{{ sortMark('isp') }}</th>
            <th>AnyDesk</th>
            <th>Логин</th>
            <th>Пароль</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in filtered" :key="s.id">
            <td><input type="checkbox" :checked="selected.has(s.id)" @change="toggle(s.id)"></td>
            <td><a :href="'#/stores/' + s.id" class="link"><strong>{{ s.code }}</strong></a></td>
            <td>{{ s.region }}</td>
            <td class="mono small">{{ s.gateway_ip || '—' }}</td>
            <td><PingDot :online="ping(s.id,'mikrotik').online" :last-online-at="ping(s.id,'mikrotik').last_online_at" /></td>
            <td><PingDot :online="ping(s.id,'cash1').online" :last-online-at="ping(s.id,'cash1').last_online_at" /></td>
            <td><PingDot :online="ping(s.id,'cash2').online" :last-online-at="ping(s.id,'cash2').last_online_at" /></td>
            <td class="balance">
              <StatusPill :status="s.status" />
              <span class="small muted"> {{ fmtBalance(s.balance, s.unit) }}</span>
            </td>
            <td>{{ s.isp || '—' }}</td>
            <td class="mono small">{{ s.anydesk_id || '—' }}</td>
            <td class="mono small">{{ s.login_mikrotik || '—' }}</td>
            <td>
              <span v-if="revealed[s.id]" class="mono small">{{ revealed[s.id] }}
                <button class="btn tiny" @click="hide(s.id)">скрыть</button>
              </span>
              <button v-else class="btn tiny" @click="reveal(s)">показать</button>
            </td>
            <td class="tight">
              <a :href="'#/stores/' + s.id + '/edit'" class="btn tiny">изм.</a>
              <button v-if="canEdit" class="btn tiny danger" @click="remove(s)">уд.</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
};
