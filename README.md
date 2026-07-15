# Olma Mikrotik Monitor

Сервис мониторинга баланса SIM магазинов сети Olma через Mikrotik.

**Что делает:** забирает список активных магазинов из Mikrotik (REST API) → проверяет
баланс интернета/SIM каждого магазина (внешний API оператора) → сигналит о низком/нулевом
балансе в Telegram и на веб-дашборд.

Полное ТЗ ведётся в Google Docs (структура — в плане проекта).

## Стек

**Бэкенд:** FastAPI (JSON API) · httpx · SQLAlchemy 2 (async) · PostgreSQL · Alembic ·
APScheduler · сессионная авторизация на cookie с ролями (RBAC).
**Фронтенд:** Vue 3 SPA (вендорится локально в `app/static/vendor`, без Node и без CDN),
брендовый визуал Olma. Раздаётся самим FastAPI из `app/static`.

## Разработка ведётся по TDD

Сначала тесты (Red), потом код (Green), затем рефакторинг. Покрытие ≥ 90%.

```bash
python -m venv venv && source venv/bin/activate
pip install -e ".[dev]"
pytest                    # прогнать тесты с покрытием
```

## Запуск (Docker)

```bash
cp .env.example .env      # заполнить креды Mikrotik/Telegram
docker compose up --build
# приложение: http://localhost:8000  ·  healthcheck: /healthz
```

## Настройка тестового Mikrotik

См. раздел 3 ТЗ: включить `www-ssl`, создать read-only пользователя и address-list
`olma-stores` с магазинами-записями.
