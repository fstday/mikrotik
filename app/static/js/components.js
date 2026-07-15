/* Мелкие переиспользуемые компоненты. */
import { fmtDateTime } from "./api.js";

const STATUS = {
  ok: { label: "OK", cls: "ok" },
  low: { label: "Низкий", cls: "low" },
  zero: { label: "Нулевой", cls: "zero" },
  unknown: { label: "Нет данных", cls: "unknown" },
  // Осознанно отдельный статус: оператор симки не поддерживается — это не сбой,
  // такие магазины не должны выглядеть вечной проблемой.
  unsupported: { label: "Не поддерж.", cls: "unsupported" },
};

export const StatusPill = {
  props: ["status"],
  computed: {
    info() {
      return STATUS[this.status] || STATUS.unknown;
    },
  },
  template: `<span class="pill" :class="info.cls">{{ info.label }}</span>`,
};

export const PingDot = {
  props: ["online", "lastOnlineAt"],
  computed: {
    cls() {
      if (this.online === null || this.online === undefined) return "unknown";
      return this.online ? "online" : "offline";
    },
    title() {
      if (this.online === null || this.online === undefined) return "Не проверялось";
      if (this.online) return "Онлайн";
      return this.lastOnlineAt
        ? "Офлайн с " + fmtDateTime(this.lastOnlineAt)
        : "Офлайн";
    },
  },
  template: `<span class="dot" :class="cls" :title="title"></span>`,
};

export const Spinner = {
  template: `<div class="spinner" aria-label="Загрузка"></div>`,
};

export const EmptyState = {
  props: { text: String, icon: { type: String, default: "📭" } },
  template: `<div class="empty"><div class="empty-icon">{{ icon }}</div><p>{{ text }}</p></div>`,
};
