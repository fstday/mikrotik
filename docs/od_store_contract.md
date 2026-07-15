# Контракт «OD → сервис мониторинга»: список магазинов

Сервис **OD (Opening)** отдаёт список активных магазинов в формате ниже. Наш сервис
(`HttpODClient` в `app/clients/od.py`) парсит его в `StoreInfo` (`app/schemas.py`) 1:1.

## Эндпоинт

```
GET {OD_BASE_URL}/stores
X-API-Key: <ключ доступа>
→ 200 application/json
```

## Пример ответа

См. `od_store_contract.example.json` (рядом).

```json
{
  "generated_at": "2026-07-14T09:30:00Z",
  "count": 2,
  "stores": [
    {
      "store_id": "OLMA-001",
      "name": "Olma Chilonzor",
      "is_active": true,
      "mikrotik_host": "10.1.0.1",
      "lte_interface": "lte1",
      "sim_number": "+998901112233",
      "subnet": "10.1.0.0/24"
    }
  ]
}
```

## Поля объекта магазина

| Поле | Тип | Обяз. | → `StoreInfo` | Назначение |
|------|-----|:---:|---|---|
| `store_id` | string | да | `mikrotik_id` | уникальный код магазина, стабилен во времени (ключ upsert) |
| `name` | string | да | `name` | название для дашборда |
| `is_active` | boolean | да | `is_active` | активен ли магазин |
| `mikrotik_host` | string | да | `mikrotik_host` | IP/адрес роутера магазина — по нему берём баланс |
| `lte_interface` | string | нет (def `lte1`) | `lte_interface` | имя LTE-интерфейса |
| `sim_number` | string | нет | `sim_number` | номер SIM |
| `subnet` | string | нет | `subnet` | подсеть магазина |

## Правила

- Кодировка UTF-8; даты в ISO-8601 (UTC).
- Пустой список — `{"count": 0, "stores": []}`, а не `404`.
- При ошибке — HTTP 4xx/5xx и тело `{"error": "текст"}`.
- Логины/пароли роутеров в этом ответе **не передаются** — только адрес (`mikrotik_host`).
  Доступ к роутерам — единый сервис-аккаунт на нашей стороне (см. план, «Модель доступа»).

## Ключевая зависимость

`mikrotik_host` **обязателен**: без адреса роутера магазина сервис не сможет получать
баланс. Если OD этого не хранит — нужен отдельный реестр «магазин → адрес роутера».
