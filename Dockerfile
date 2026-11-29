FROM node:22-bookworm-slim AS frontend-build
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY backend ./backend
COPY app.py ./
COPY --from=frontend-build /web/dist ./frontend/dist
RUN useradd --uid 10001 --create-home scanner && mkdir /data && chown scanner:scanner /data
ENV STOCK_SCANNER_CACHE_DIR=/data
USER scanner
EXPOSE 8501
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8501"]
