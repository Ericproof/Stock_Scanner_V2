FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY stock_scanner ./stock_scanner
COPY app.py ./
COPY .streamlit ./.streamlit
# 非root运行；行情缓存独立持久化，不写入镜像。
RUN useradd --uid 10001 --create-home scanner && mkdir /data && chown scanner:scanner /data
ENV STOCK_SCANNER_CACHE_DIR=/data
USER scanner
EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0"]
