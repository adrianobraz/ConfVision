-- Stress Lab dashboard — amostras estruturadas (schema cv_stress).
-- Idempotente: pode reaplicar com apply_migration_003.py

SET search_path TO cv_stress;

CREATE TABLE IF NOT EXISTS stress_metric_sample (
    id BIGSERIAL PRIMARY KEY,
    run_id INT REFERENCES stress_test_run (id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'collector',
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    payload JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stress_metric_sample_ts
    ON stress_metric_sample (ts DESC);

CREATE INDEX IF NOT EXISTS idx_stress_metric_sample_kind_ts
    ON stress_metric_sample (kind, ts DESC);

CREATE INDEX IF NOT EXISTS idx_stress_metric_sample_run_ts
    ON stress_metric_sample (run_id, ts DESC)
    WHERE run_id IS NOT NULL;