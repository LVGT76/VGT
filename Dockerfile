FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY facturacao ./facturacao
RUN useradd -r -u 10001 fact && mkdir /dados && chown fact /dados
USER fact
ENV FACT_KEYS_DIR=/dados/keys
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/status', timeout=4)"
CMD ["uvicorn", "facturacao.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
