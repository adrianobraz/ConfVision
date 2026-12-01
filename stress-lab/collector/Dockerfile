FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends docker-cli && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY collector/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY collector/metrics_collector.py .
COPY collector/log_metrics_parser.py .
COPY lab_config.py .
ENV PYTHONPATH=/app
CMD ["python", "-u", "metrics_collector.py"]