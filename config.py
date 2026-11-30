import os

from dotenv import load_dotenv

load_dotenv()

XANO_BASE_URL = os.getenv("XANO_BASE_URL", "").rstrip("/")
VIS_WORKER_API_KEY = os.getenv("VIS_WORKER_API_KEY", "").strip()
CONFMONIT_API_URL = os.getenv("CONFMONIT_API_URL", "").rstrip("/")
# Opcional: Bearer JWT se getArmadoById / getDadosById estiverem Seguro=true
CONFMONIT_API_TOKEN = os.getenv("CONFMONIT_API_TOKEN", "").strip()
ARMADO_CACHE_TTL_SEC = int(os.getenv("ARMADO_CACHE_TTL_SEC", "20"))
MEDIAMTX_RTSP_BASE = os.getenv(
    "MEDIAMTX_RTSP_BASE", "rtsp://foxpro_confvision:8554"
).rstrip("/")
MEDIAMTX_RTMP_PUBLISH_BASE = os.getenv(
    "MEDIAMTX_RTMP_PUBLISH_BASE", "rtmp://31.97.173.119:1935"
).rstrip("/")
MEDIAMTX_HLS_BASE = os.getenv(
    "MEDIAMTX_HLS_BASE", "http://31.97.173.119:8888"
).rstrip("/")

WORKER_ID = os.getenv("WORKER_ID", "worker-01")
WORKER_VERSION = os.getenv("WORKER_VERSION", "0.4.0")
SYNC_INTERVAL_SEC = int(os.getenv("SYNC_INTERVAL_SEC", "60"))
FRAME_SKIP = int(os.getenv("FRAME_SKIP", "5"))
YOLO_MODEL = os.getenv("YOLO_MODEL", "yolov8n.pt")
YOLO_CONF_DEFAULT = float(os.getenv("YOLO_CONF_DEFAULT", "0.5"))
YOLO_DEVICE = os.getenv("YOLO_DEVICE", "").strip()


def _env_bool(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


# RTSP offline: apos N falhas de abrir, backoff local (nao altera cadastro)
RTSP_BACKOFF_ENABLED = _env_bool("RTSP_BACKOFF_ENABLED", "1")
RTSP_OPEN_FAIL_MAX = int(os.getenv("RTSP_OPEN_FAIL_MAX", "6"))
RTSP_OPEN_BACKOFF_SEC = int(os.getenv("RTSP_OPEN_BACKOFF_SEC", "300"))
RTSP_OPEN_RETRY_SEC = int(os.getenv("RTSP_OPEN_RETRY_SEC", "10"))

# Arquitetura YOLO: legacy (main.py + _infer_lock) | distributed (capture + scheduler + batch GPU)
YOLO_ARCH = os.getenv("YOLO_ARCH", "legacy").strip().lower()
YOLO_BATCH_SIZE = int(os.getenv("YOLO_BATCH_SIZE", "16"))
YOLO_BATCH_TIMEOUT_MS = int(os.getenv("YOLO_BATCH_TIMEOUT_MS", "10"))
YOLO_MAX_FRAME_AGE_MS = int(os.getenv("YOLO_MAX_FRAME_AGE_MS", "300"))
YOLO_EVIDENCE_FRAMES = int(os.getenv("YOLO_EVIDENCE_FRAMES", "3"))
FRAME_STORE_DIR = os.getenv("FRAME_STORE_DIR", "/dev/shm/confvision/frames").rstrip("/")
SCHEDULER_BACKEND = os.getenv("SCHEDULER_BACKEND", "redis").strip().lower()
SCHEDULER_QUEUE_KEY = os.getenv("SCHEDULER_QUEUE_KEY", "confvision:yolo:queue").strip()
YOLO_PRIORITY_ENABLED = _env_bool("YOLO_PRIORITY_ENABLED", "1")
# FPS alvo por prioridade (rate-limit no capture worker para slots latest)
YOLO_P2_FPS = float(os.getenv("YOLO_P2_FPS", "5"))
YOLO_P3_FPS = float(os.getenv("YOLO_P3_FPS", "2"))
YOLO_P4_FPS = float(os.getenv("YOLO_P4_FPS", "1"))
# Quantos threads de captura RTSP+MOG2 no orchestrator (distributed)
DISTRIBUTED_CAPTURE_THREADS = int(os.getenv("DISTRIBUTED_CAPTURE_THREADS", "8"))


# Analítico: MOG2 barato → YOLO após movimento; trava ligada enquanto YOLO vê pessoa na área
YOLO_ONLY_ON_MOTION = _env_bool("YOLO_ONLY_ON_MOTION", "1")
YOLO_MOTION_FRAME_SKIP = int(os.getenv("YOLO_MOTION_FRAME_SKIP", "2"))
# Frames YOLO consecutivos sem pessoa na área para desligar (após já ter inferido)
YOLO_MOTION_MISS_FRAMES = int(os.getenv("YOLO_MOTION_MISS_FRAMES", "2"))
# 1 = a leitura RTSP nao espera o YOLO. 0 = lock dentro do ciclo da camera.
YOLO_INFER_DECOUPLED = _env_bool("YOLO_INFER_DECOUPLED", "1")

# Observabilidade do motor. Desligado por padrao: nao muda deteccao, fila nem evento.
DETECTION_METRICS = _env_bool("DETECTION_METRICS", "0")
DETECTION_METRICS_INTERVAL_SEC = int(os.getenv("DETECTION_METRICS_INTERVAL_SEC", "30"))

# Overlay nas fotos de evento (detection_overlay.py)
DETECTION_DRAW_ALL = _env_bool("DETECTION_DRAW_ALL", "0")
DETECTION_OVERLAY_LABELS = _env_bool("DETECTION_OVERLAY_LABELS", "1")

CLIP_DURACAO_SEG = int(os.getenv("CLIP_DURACAO_SEG", "20"))
SNAPSHOT_JPEG_QUALITY = int(os.getenv("SNAPSHOT_JPEG_QUALITY", "85"))
CAPTURE_DIR = os.getenv("CAPTURE_DIR", "/tmp/confvision").rstrip("/")
UPLOAD_WORKERS = int(os.getenv("UPLOAD_WORKERS", "4"))
UPLOAD_RETRIES = int(os.getenv("UPLOAD_RETRIES", "3"))

# Escala nacional — sharding
SHARD_MODE = os.getenv("SHARD_MODE", "auto").strip().lower()
WORKER_SHARD_INDEX = int(os.getenv("WORKER_SHARD_INDEX", "-1"))
WORKER_SHARD_TOTAL = int(os.getenv("WORKER_SHARD_TOTAL", "0"))
MAX_CAMERAS = int(os.getenv("MAX_CAMERAS", "50"))
MEDIAMTX_NODE_ID = int(os.getenv("MEDIAMTX_NODE_ID", "0") or "0")

# Fila de eventos (detecção → captura)
EVENT_QUEUE_BACKEND = os.getenv("EVENT_QUEUE_BACKEND", "memory").strip().lower()
REDIS_URL = os.getenv("REDIS_URL", "").strip()
EVENT_QUEUE_KEY = os.getenv("EVENT_QUEUE_KEY", "confvision:eventos").strip()
EVENT_QUEUE_MAX_SIZE = int(os.getenv("EVENT_QUEUE_MAX_SIZE", "1000"))
CAPTURE_WORKERS = int(os.getenv("CAPTURE_WORKERS", "8"))

# Cache Redis de config (sync agent → workers)
CONFIG_CACHE_BACKEND = os.getenv("CONFIG_CACHE_BACKEND", "memory").strip().lower()
CONFIG_CACHE_TTL_SEC = int(os.getenv("CONFIG_CACHE_TTL_SEC", "120"))
SYNC_USE_UNIFIED_API = os.getenv("SYNC_USE_UNIFIED_API", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Postgres edge — eventos locais + sync opcional para Xano
POSTGRES_URL = os.getenv("POSTGRES_URL", "").strip()
EVENT_STORE = os.getenv("EVENT_STORE", "xano").strip().lower()
EVENT_SYNC_INTERVAL_SEC = int(os.getenv("EVENT_SYNC_INTERVAL_SEC", "30"))
EVENT_SYNC_BATCH_SIZE = int(os.getenv("EVENT_SYNC_BATCH_SIZE", "20"))

# RTMP auth cache longo (guard)
RTMP_AUTH_CACHE_SEC = int(os.getenv("RTMP_AUTH_CACHE_SEC", "300"))
RTMP_AUTH_MISS_TTL_SEC = int(os.getenv("RTMP_AUTH_MISS_TTL_SEC", "900"))
RTMP_REQUIRE_LICENCA = _env_bool("RTMP_REQUIRE_LICENCA", "1")
RTMP_PUBLISH_SECRET = os.getenv("RTMP_PUBLISH_SECRET", "").strip()

# RTSP pull → RTMP relay (ao vivo on-demand)
RTSP_LIVE_RELAY_ENABLED = _env_bool("RTSP_LIVE_RELAY_ENABLED", "1")
RTSP_LIVE_RELAY_POLL_SEC = int(os.getenv("RTSP_LIVE_RELAY_POLL_SEC", "5"))
RTSP_LIVE_RELAY_IDLE_SEC = int(os.getenv("RTSP_LIVE_RELAY_IDLE_SEC", "120"))
RTSP_LIVE_RELAY_WAKE_DEFAULT_SEC = int(os.getenv("RTSP_LIVE_RELAY_WAKE_DEFAULT_SEC", "180"))

# Fase 3: paths MediaMTX sourceOnDemand (no container confvision / MTX)
RTSP_MTX_PATH_SYNC_ENABLED = _env_bool("RTSP_MTX_PATH_SYNC_ENABLED", "0")
RTSP_MTX_PATH_SYNC_POLL_SEC = int(os.getenv("RTSP_MTX_PATH_SYNC_POLL_SEC", "30"))

# Sensor poll (menos carga Xano)
SENSOR_POLL_INTERVAL_SEC = int(os.getenv("SENSOR_POLL_INTERVAL_SEC", "10"))

# Notifica terminal (receptorWeb) apos deteccao analitica — assincrono, sem Xano
RECEPTOR_WEB_URL = os.getenv("RECEPTOR_WEB_URL", "").rstrip("/")
RECEPTOR_WEB_SENHA = os.getenv("RECEPTOR_WEB_SENHA", "")
TERMINAL_NOTIFY_ENABLED = os.getenv("TERMINAL_NOTIFY_ENABLED", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
TERMINAL_NOTIFY_WORKERS = int(os.getenv("TERMINAL_NOTIFY_WORKERS", "4"))
TERMINAL_NOTIFY_RETRIES = int(os.getenv("TERMINAL_NOTIFY_RETRIES", "3"))
TERMINAL_CONTACT_ID = os.getenv("TERMINAL_CONTACT_ID", "CV01").strip() or "CV01"

CONTABO_S3_ACCESS_KEY = os.getenv("CONTABO_S3_ACCESS_KEY", "")
CONTABO_S3_SECRET_KEY = os.getenv("CONTABO_S3_SECRET_KEY", "")
CONTABO_S3_ENDPOINT = os.getenv("CONTABO_S3_ENDPOINT", "https://usc1.contabostorage.com")
CONTABO_S3_BUCKET = os.getenv("CONTABO_S3_BUCKET", "confvision")
CONTABO_S3_REGION = os.getenv("CONTABO_S3_REGION", "us-east-1")
CONTABO_S3_TENANT_ID = os.getenv("CONTABO_S3_TENANT_ID", "").strip()

# DVR — gravacao continua (MediaMTX record + upload S3)
MEDIAMTX_API_BASE = os.getenv(
    "MEDIAMTX_API_BASE", "http://31.97.173.119:9997"
).rstrip("/")
MEDIAMTX_API_USER = os.getenv("MEDIAMTX_API_USER", "").strip()
MEDIAMTX_API_PASS = os.getenv("MEDIAMTX_API_PASS", "").strip()
DVR_RECORD_DIR = os.getenv("DVR_RECORD_DIR", "/recordings").rstrip("/")
DVR_SYNC_INTERVAL_SEC = int(os.getenv("DVR_SYNC_INTERVAL_SEC", "60"))
DVR_SEGMENTO_MINUTOS_DEFAULT = int(os.getenv("DVR_SEGMENTO_MINUTOS_DEFAULT", "5"))
DVR_STABLE_SEC = int(os.getenv("DVR_STABLE_SEC", "3"))
DVR_STORAGE_CACHE_TTL_SEC = int(os.getenv("DVR_STORAGE_CACHE_TTL_SEC", "300"))
DVR_UPLOAD_RETRIES = int(os.getenv("DVR_UPLOAD_RETRIES", "3"))
DVR_WORKER_VERSION = os.getenv("DVR_WORKER_VERSION", "0.1.1")
DVR_MTX_SYNC_API = os.getenv("DVR_MTX_SYNC_API", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Gravacao por movimento (worker separado: python -u motion_main.py)
MOTION_SYNC_INTERVAL_SEC = int(os.getenv("MOTION_SYNC_INTERVAL_SEC", "60"))
MOTION_WORKER_VERSION = os.getenv("MOTION_WORKER_VERSION", "0.1.0")
MOTION_RECORD_DIR = os.getenv("MOTION_RECORD_DIR", "/tmp/confvision/motion").rstrip("/")
MOTION_CLIP_MAX_SEC = int(os.getenv("MOTION_CLIP_MAX_SEC", "300"))
MOTION_POST_ROLL_SEC = int(os.getenv("MOTION_POST_ROLL_SEC", "5"))
MOTION_FRAME_SKIP = int(os.getenv("MOTION_FRAME_SKIP", "3"))
MOTION_MIN_AREA = int(os.getenv("MOTION_MIN_AREA", "1500"))
MOTION_MOG2_HISTORY = int(os.getenv("MOTION_MOG2_HISTORY", "300"))
MOTION_MOG2_THRESHOLD = int(os.getenv("MOTION_MOG2_THRESHOLD", "25"))
MOTION_RECONNECT_SEC = int(os.getenv("MOTION_RECONNECT_SEC", "5"))
MOTION_ANALYSIS_WIDTH = int(os.getenv("MOTION_ANALYSIS_WIDTH", "640"))
# Folga ao redor da demarcacao, em porcentagem da largura ja reduzida do MOG2.
# Valor inicial interno. Nao foi medido em camera real.
MOTION_ROI_MARGIN_PCT = float(os.getenv("MOTION_ROI_MARGIN_PCT", "8"))

# Timelapse Inteligente
# Intervalo entre capturas de frame no modo timelapse (SEGUNDOS — 720 = 12 minutos)
TIMELAPSE_FRAME_INTERVALO_SEG = int(os.getenv("TIMELAPSE_FRAME_INTERVALO_SEG", "720"))
# Frames por segmento antes de montar/enviar MP4 (60 frames x 720s = 12h reais -> 1 min video)
TIMELAPSE_FRAMES_POR_SEGMENTO = int(os.getenv("TIMELAPSE_FRAMES_POR_SEGMENTO", "60"))
