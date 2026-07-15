/* Карточка магазина (история + устройства) и форма создания/правки. */
import { api, errorText, fmtBalance, fmtDateTime } from "../api.js";
import { EmptyState, PingDot, Spinner, StatusPill } from "../components.js";
import { navigate } from "../router.js";

const KIND_LABEL = {
  mikrotik: "MikroTik",
  cash1: "Касса 1",
  cash2: "Касса 2",
  cctv: "CCTV",
};

export const StoreDetailView = {
  components: { StatusPill, PingDot, Spinner, EmptyState },
  props: ["user", "storeId"],
  data() {
    return { loading: true, store: null, devices: [], snapshots: [], consumption: [], checking: false, error: "" };
  },
  computed: {
    canEdit() {
      return ["admin", "engineer"].includes(this.user.role);
    },
    maxBalance() {
      return Math.max(1, ...this.snapshots.map((s) => s.balance || 0));
    },
    chartPoints() {
      // Свежие справа — читается как обычный график времени.
      return this.snapshots.slice().reverse();
    },
  },
  async mounted() {
    await this.load();
  },
  methods: {
    fmtBalance,
    fmtDateTime,
    kindLabel: (k) => KIND_LABEL[k] || k,
    async load() {
      this.loading = true;
      try {
        const data = await api.get(`/stores/${this.storeId}`);
        this.store = data.store;
        this.devices = data.devices;
        const history = await api.get(`/stores/${this.storeId}/balance/history`);
        this.snapshots = history.snapshots;
        this.consumption = history.consumption;
      } catch (e) {
        this.error = errorText(e, "Магазин не найден");
      } finally {
        this.loading = false;
      }
    },
    async check() {
      this.checking = true;
      try {
        const { task_id } = await api.post("/balance/check", { store_ids: [this.store.id] });
        const timer = setInterval(async () => {
          const task = await api.get(`/balance/tasks/${task_id}`);
          if (task.finished) {
            clearInterval(timer);
            this.checking = false;
            await this.load();
          }
        }, 2000);
      } catch (e) {
        this.checking = false;
        alert(errorText(e, "Не удалось запустить проверку"));
      }
    },
    barHeight(snap) {
      return Math.max(2, Math.round(((snap.balance || 0) / this.maxBalance) * 100));
    },
  },
  template: `
  <Spinner v-if="loading" />
  <p v-else-if="error" class="error">{{ error }}</p>
  <div v-else>
    <div class="page-head">
      <div>
        <h2>{{ store.code }} <span class="muted">· {{ store.name }}</span></h2>
        <p class="muted">{{ store.region }} · {{ store.isp || 'ISP не указан' }}
          <span v-if="store.sim_operator"> · SIM: {{ store.sim_operator }}</span>
        </p>
      </div>
      <span class="grow"></span>
      <button v-if="canEdit" class="btn brand" :disabled="checking" @click="check">
        {{ checking ? 'Проверяем...' : 'Проверить баланс' }}
      </button>
      <a :href="'#/stores/' + store.id + '/edit'" class="btn">Изменить</a>
    </div>

    <div class="cards">
      <div class="card">
        <h3>Устройства</h3>
        <table class="table compact">
          <tbody>
            <tr v-for="d in devices" :key="d.id">
              <td><PingDot :online="d.online" :last-online-at="d.last_online_at" /></td>
              <td><strong>{{ kindLabel(d.kind) }}</strong></td>
              <td class="mono small">{{ d.ip_address || '—' }}</td>
              <td class="mono small muted">{{ d.dns_name || '—' }}</td>
              <td>
                <span v-if="d.needs_ip_review" class="pill low" title="Помечено в инвентаре как устаревший IP">IP устарел</span>
                <span v-else-if="!d.is_ping_target" class="pill unknown" title="Адрес не подтверждён — не пингуем">без пинга</span>
              </td>
            </tr>
          </tbody>
        </table>
        <EmptyState v-if="!devices.length" text="Устройства не заведены" icon="🖥" />
      </div>

      <div class="card">
        <h3>Реквизиты</h3>
        <dl class="props">
          <dt>Шлюз</dt><dd class="mono">{{ store.gateway_ip || '—' }}</dd>
          <dt>MikroTik DNS</dt><dd class="mono">{{ store.mikrotik_dns || '—' }}</dd>
          <dt>Логин роутера</dt><dd class="mono">{{ store.login_mikrotik || '—' }}</dd>
          <dt>AnyDesk</dt><dd class="mono">{{ store.anydesk_id || '—' }}</dd>
          <dt>Логин интернета</dt><dd class="mono">{{ store.login_internet || '—' }}</dd>
          <dt>Симка</dt><dd class="mono">{{ store.sim_number || '—' }}</dd>
          <dt>LTE-интерфейс</dt><dd class="mono">{{ store.lte_interface || 'lte1' }}</dd>
          <dt>Изменил</dt><dd>{{ store.updated_by || '—' }} · {{ fmtDateTime(store.updated_at) }}</dd>
        </dl>
      </div>
    </div>

    <div class="card">
      <h3>История остатка интернета</h3>
      <EmptyState v-if="!snapshots.length" text="Замеров пока не было — нажмите «Проверить баланс»" icon="📈" />
      <div v-else>
        <div class="chart">
          <div v-for="(s, i) in chartPoints" :key="i" class="bar-wrap" :title="fmtDateTime(s.checked_at) + ' — ' + fmtBalance(s.balance, s.unit)">
            <div class="bar" :class="s.status" :style="{height: barHeight(s) + '%'}"></div>
          </div>
        </div>
        <table class="table compact">
          <thead><tr><th>Когда</th><th>Остаток</th><th>Статус</th></tr></thead>
          <tbody>
            <tr v-for="(s, i) in snapshots" :key="i">
              <td>{{ fmtDateTime(s.checked_at) }}</td>
              <td><strong>{{ fmtBalance(s.balance, s.unit) }}</strong></td>
              <td><StatusPill :status="s.status" /></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="consumption.length" class="card">
      <h3>Расход между замерами</h3>
      <table class="table compact">
        <thead><tr><th>Период</th><th>Израсходовано</th></tr></thead>
        <tbody>
          <tr v-for="(p, i) in consumption" :key="i">
            <td class="small">{{ fmtDateTime(p.from_at) }} → {{ fmtDateTime(p.to_at) }}</td>
            <td><strong>{{ fmtBalance(p.used, 'MB') }}</strong></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
};

export const StoreFormView = {
  components: { Spinner },
  props: ["user", "storeId"],
  data() {
    return {
      loading: true,
      saving: false,
      error: "",
      form: {
        code: "", name: "", region: "", gateway_ip: "", mikrotik_dns: "",
        anydesk_id: "", login_mikrotik: "", password: "", isp: "",
        login_internet: "", sim_number: "", lte_interface: "lte1", balance_provider: "",
      },
    };
  },
  computed: {
    isNew() {
      return !this.storeId;
    },
    // Роль line1 правит только 4 поля. Форма это лишь отражает —
    // настоящая граница на сервере: остальные поля он просто не примет.
    isLine1() {
      return this.user.role === "line1";
    },
    title() {
      return this.isNew ? "Новый магазин" : "Изменение магазина";
    },
  },
  async mounted() {
    if (this.isNew) {
      this.loading = false;
      return;
    }
    try {
      const { store } = await api.get(`/stores/${this.storeId}`);
      Object.keys(this.form).forEach((k) => {
        if (store[k] !== undefined && store[k] !== null) this.form[k] = store[k];
      });
      this.form.password = "";
    } catch (e) {
      this.error = errorText(e, "Магазин не найден");
    } finally {
      this.loading = false;
    }
  },
  methods: {
    async save() {
      this.saving = true;
      this.error = "";
      try {
        if (this.isNew) {
          const { store } = await api.post("/stores", this.form);
          navigate(`/stores/${store.id}`);
        } else {
          const payload = { ...this.form };
          delete payload.code;
          if (!payload.password) delete payload.password; // пусто = не менять
          await api.patch(`/stores/${this.storeId}`, payload);
          navigate(`/stores/${this.storeId}`);
        }
      } catch (e) {
        this.error = errorText(e, "Не удалось сохранить");
      } finally {
        this.saving = false;
      }
    },
  },
  template: `
  <Spinner v-if="loading" />
  <div v-else class="card form-card">
    <h2>{{ title }}</h2>
    <p v-if="isLine1" class="hint">Вашей роли доступны AnyDesk ID, ISP, логин интернета и номер симки.</p>
    <p v-if="error" class="error">{{ error }}</p>
    <form @submit.prevent="save">
      <div class="grid-2">
        <label>Код магазина
          <input v-model="form.code" class="input" :disabled="!isNew || isLine1" required placeholder="M101">
        </label>
        <label>Название
          <input v-model="form.name" class="input" :disabled="isLine1" placeholder="по умолчанию — код">
        </label>
        <label>Регион
          <input v-model="form.region" class="input" :disabled="isLine1" required>
        </label>
        <label>Шлюз (IP)
          <input v-model="form.gateway_ip" class="input mono" :disabled="isLine1" placeholder="10.1.0.1">
        </label>
        <label>MikroTik DNS
          <input v-model="form.mikrotik_dns" class="input mono" :disabled="isLine1">
        </label>
        <label>Логин роутера
          <input v-model="form.login_mikrotik" class="input mono" :disabled="isLine1">
        </label>
        <label>Пароль роутера
          <input v-model="form.password" type="password" class="input" :disabled="isLine1"
                 :placeholder="isNew ? '' : 'оставьте пустым — не менять'">
        </label>
        <label>LTE-интерфейс
          <input v-model="form.lte_interface" class="input mono" :disabled="isLine1" placeholder="lte1">
        </label>

        <label>AnyDesk ID
          <input v-model="form.anydesk_id" class="input mono">
        </label>
        <label>ISP (проводной)
          <input v-model="form.isp" class="input">
        </label>
        <label>Логин интернета
          <input v-model="form.login_internet" class="input mono">
        </label>
        <label>Номер симки
          <input v-model="form.sim_number" class="input mono">
        </label>

        <label>Провайдер баланса
          <select v-model="form.balance_provider" class="input" :disabled="isLine1">
            <option value="">Определять по оператору симки</option>
            <option value="uzmobile">Всегда Uzmobile (*100*2#)</option>
          </select>
          <span class="hint small">Пригодится, если проводной ISP другой, а симка Uzmobile.</span>
        </label>
      </div>
      <div class="form-actions">
        <button class="btn brand" type="submit" :disabled="saving">{{ saving ? 'Сохраняем...' : 'Сохранить' }}</button>
        <a class="btn" :href="isNew ? '#/' : '#/stores/' + storeId">Отмена</a>
      </div>
    </form>
  </div>`,
};
