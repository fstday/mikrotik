FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# iputils-ping: в python:3.12-slim бинарника ping нет вовсе, а ping-мониторинг
# кассовых аппаратов на него опирается. Без этого монитор молча считает офлайном
# весь флот. Нужен ещё net.ipv4.ping_group_range (см. docker-compose.yml).
RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
