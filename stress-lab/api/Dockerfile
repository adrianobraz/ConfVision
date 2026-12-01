FROM python:3.11-slim
WORKDIR /app
COPY api/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY api/server.py .
COPY lab_config.py .
COPY storage ./storage
COPY control ./control
COPY dashboard ./dashboard
COPY schema ./schema
COPY scripts/apply_cv_stress_schema.py ./scripts/
COPY scripts/apply_migration_003.py ./scripts/
COPY scripts/storage_prune.py ./scripts/
ENV PYTHONPATH=/app
ENV STRESS_LAB_ROOT=/app
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]