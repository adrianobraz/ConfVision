-- DDL do Stress Lab — executar somente no schema cv_stress (apply_cv_stress_schema.py).
-- Não aplicar em public nem em schemas de produção (search_path somente cv_stress).

SET search_path TO cv_stress;

CREATE TABLE IF NOT EXISTS vis_mediamtx_node (
    id SERIAL PRIMARY KEY,
    rtsp_internal TEXT NOT NULL DEFAULT 'rtsp://stress-mediamtx:8554'
);

INSERT INTO vis_mediamtx_node (id, rtsp_internal)
VALUES (1, 'rtsp://stress-mediamtx:8554')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS vis_camera (
    id INTEGER PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    bloqueado BOOLEAN NOT NULL DEFAULT FALSE,
    nome TEXT NOT NULL,
    id_franqueado TEXT NOT NULL,
    id_cliente TEXT,
    id_dispositivo TEXT,
    conta TEXT,
    particao TEXT,
    canal TEXT,
    setor TEXT,
    protocolo TEXT DEFAULT 'rtsp',
    fonte_ingresso TEXT DEFAULT 'stress_lab',
    rtsp_url_sec TEXT,
    confianca_min NUMERIC(6,4) DEFAULT 0.5,
    cooldown_seg INT DEFAULT 15,
    somente_armado BOOLEAN NOT NULL DEFAULT FALSE,
    deteccao_humano BOOLEAN NOT NULL DEFAULT TRUE,
    deteccao_veiculo BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT DEFAULT 'online',
    worker_id TEXT NOT NULL DEFAULT 'stress-worker-lab',
    captura_analitico BOOLEAN NOT NULL DEFAULT TRUE,
    analitico_pausado BOOLEAN NOT NULL DEFAULT FALSE,
    evento_grava_foto BOOLEAN NOT NULL DEFAULT TRUE,
    evento_grava_video BOOLEAN NOT NULL DEFAULT TRUE,
    modo_deteccao TEXT DEFAULT 'dentro',
    vis_mediamtx_node_id INT DEFAULT 1,
    vis_licenca_id INT
);

CREATE TABLE IF NOT EXISTS vis_camera_area (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    vis_camera_id INT NOT NULL REFERENCES vis_camera(id) ON DELETE CASCADE,
    nome TEXT NOT NULL DEFAULT 'Area teste',
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    poligono_json JSONB NOT NULL,
    cor TEXT
);

CREATE TABLE IF NOT EXISTS vis_evento (
    id BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    vis_camera_id INT NOT NULL,
    id_franqueado TEXT,
    id_cliente TEXT,
    tipo_deteccao TEXT DEFAULT 'humano',
    confianca NUMERIC(6,4),
    snapshot_url TEXT,
    video_url TEXT,
    bbox_json TEXT,
    status TEXT DEFAULT 'capturando',
    clip_count INT DEFAULT 0,
    clip_duracao_seg INT,
    processado BOOLEAN DEFAULT FALSE,
    ignorado BOOLEAN DEFAULT FALSE,
    teste BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS idx_vis_evento_camera ON vis_evento (vis_camera_id, created_at DESC);

CREATE TABLE IF NOT EXISTS stress_lab_control (
    id INT PRIMARY KEY DEFAULT 1,
    cameras_enabled INT NOT NULL DEFAULT 0,
    profile TEXT NOT NULL DEFAULT 'idle',
    status TEXT NOT NULL DEFAULT 'NORMAL',
    max_cameras_lab INT NOT NULL DEFAULT 500,
    notes TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO stress_lab_control (id, cameras_enabled, profile, status)
VALUES (1, 0, 'idle', 'NORMAL')
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS stress_metrics (
    id BIGSERIAL PRIMARY KEY,
    collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    payload JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stress_metrics_time ON stress_metrics (collected_at DESC);

CREATE TABLE IF NOT EXISTS stress_camera_state (
    camera_id INT PRIMARY KEY,
    path TEXT NOT NULL,
    publisher_pid INT,
    fps_target INT NOT NULL DEFAULT 15,
    resolution TEXT NOT NULL DEFAULT '1280x720',
    motion_profile TEXT NOT NULL DEFAULT 'moderate',
    connected BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);