FROM python:3.12-slim

WORKDIR /app

COPY requirements.lock ./
COPY vendor ./vendor
RUN pip install --no-cache-dir --find-links ./vendor -r requirements.lock && rm -rf ./vendor

COPY backend ./backend
COPY app.py ./

RUN useradd --uid 10001 --create-home scanner \
    && mkdir -p /data \
    && chown scanner:scanner /data

ENV STOCK_SCANNER_CACHE_DIR=/data \
    PYTHONUNBUFFERED=1

USER scanner

EXPOSE 8501

CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8501"]
