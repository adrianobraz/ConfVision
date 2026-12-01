-- Histórico de execuções do painel / orquestrador (schema cv_stress).

SET search_path TO cv_stress;

CREATE TABLE IF NOT EXISTS stress_test_run (
    id SERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    profile TEXT NOT NULL DEFAULT 'idle',
    cameras_target INT NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'preparado',
    abort_reason TEXT,
    meta JSONB
);

CREATE INDEX IF NOT EXISTS idx_stress_test_run_started ON stress_test_run (started_at DESC);

ALTER TABLE stress_lab_control
    ADD COLUMN IF NOT EXISTS emergency BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE stress_lab_control
    ADD COLUMN IF NOT EXISTS load_armed BOOLEAN NOT NULL DEFAULT FALSE;