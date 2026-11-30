import os
import threading
import time
from typing import Callable, Optional

import cv2
import numpy as np
from ultralytics import YOLO

from area_utils import areas_ativas, find_area_for_box, modo_efetivo, normalize_modo_deteccao
from detection_overlay import anotar_transicao, boxes_to_bbox_json, draw_person_boxes_on_frame
from config import (
    FRAME_SKIP,
    MOTION_ROI_MARGIN_PCT,
    YOLO_DEVICE,
    YOLO_INFER_DECOUPLED,
    YOLO_MODEL,
    YOLO_MOTION_FRAME_SKIP,
    YOLO_MOTION_MISS_FRAMES,
    YOLO_ONLY_ON_MOTION,
)
from detection_metrics import (
    mark_event,
    mark_motion,
    metrics_enabled,
    note_capture_closed,
    note_capture_opened,
    note_frame_size,
    descartar_confirmacao_pendente,
    note_gate_aberto,
    note_pessoa_confirmada,
    record_discard,
    record_gate,
    record_infer_dropped,
    record_mog2,
    record_motion_stages,
    record_read_interval,
    record_rtsp_read,
    record_yolo_timing,
    register_queue,
)
from inference_scheduler import InferRequest, InferenceScheduler
from motion_detect import (
    avaliar_movimento,
    create_motion_detector,
    descartar_roi,
    novo_estado_roi,
)
from motion_gate import aplicar_resultado, gate_aberto, nome_estado, novo_gate, registrar_movimento
from person_track import filtrar_modo, limpar_rastreador, novo_rastreador, observar, precisa_acompanhar
from rtsp_backoff import after_open_failure, after_open_success, wait_if_backoff

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

# Intervalo minimo entre envios com acompanhamento estavel. Nao e o
# relogio de permanencia: esse continua em cada trilha, por tempo real.
INTERVALO_ACOMPANHANDO_SEG = 1.0


def esquecer_intervalo_acompanhando(session: dict) -> None:
    session["ultima_infer_acompanhando"] = None


def adiar_inferencia_acompanhando(session: dict, agora_mono: float) -> bool:
    """Adia o quadro so no acompanhamento estavel, uma vez por segundo.

    A primeira inferencia desse estado sai na hora. Ocioso, verificando
    e transicao pendente nao esperam. O carimbo e da camera e nao altera
    trilhas nem o relogio de permanencia.
    """
    with session["gate_lock"]:
        acompanhando = nome_estado(session["gate"], YOLO_ONLY_ON_MOTION) == "acompanhando"
        pendente = bool(session.get("transicao_pendente"))
    if not acompanhando or pendente:
        esquecer_intervalo_acompanhando(session)
        return False
    ultima = session.get("ultima_infer_acompanhando")
    if ultima is None:
        session["ultima_infer_acompanhando"] = float(agora_mono)
        return False
    if float(agora_mono) - float(ultima) < INTERVALO_ACOMPANHANDO_SEG:
        return True
    session["ultima_infer_acompanhando"] = float(agora_mono)
    return False


def warmup_model(model, device: str, infer_lock: threading.Lock) -> float:
    """Uma inferencia em frame sintetico. Nao abre RTSP e nao gera evento."""
    frame = np.zeros((640, 640, 3), dtype=np.uint8)
    started = time.perf_counter()
    with infer_lock:
        model(frame, device=device, verbose=False)
    return time.perf_counter() - started


def safe_warmup(model, device: str, infer_lock: threading.Lock) -> bool:
    try:
        elapsed = warmup_model(model, device, infer_lock)
    except Exception as exc:
        print(
            f"[YOLO] aquecimento falhou — worker segue sem aquecer: {exc}",
            flush=True,
        )
        return False
    print(f"[YOLO] aquecimento ok duracao_ms={elapsed * 1000:.0f}", flush=True)
    return True


class PersonDetector:
    def __init__(self):
        self.model = YOLO(YOLO_MODEL)
        self.device = self._resolve_device()
        self._infer_lock = threading.Lock()
        self._scheduler = None
        gate = "sim" if YOLO_ONLY_ON_MOTION else "nao"
        print(
            f"[YOLO] model={YOLO_MODEL} device={self.device} "
            f"motion_gate={gate} latch=sim miss={YOLO_MOTION_MISS_FRAMES} "
            f"infer_desacoplada={'sim' if YOLO_INFER_DECOUPLED else 'nao'}"
        )
        if YOLO_INFER_DECOUPLED:
            self._scheduler = InferenceScheduler(
                self._call_model,
                self._infer_lock,
                self._handle_detection,
            )
            self._scheduler.start()
            register_queue("infer_wait", self._scheduler.pending_count)
        safe_warmup(self.model, self.device, self._infer_lock)

    def _resolve_device(self) -> str:
        if YOLO_DEVICE:
            return YOLO_DEVICE
        try:
            import torch

            if torch.cuda.is_available():
                name = torch.cuda.get_device_name(0)
                print(f"[YOLO] GPU detectada: {name}")
                return "cuda:0"
        except Exception:
            pass
        return "cpu"

    def _call_model(self, frame):
        return self.model(frame, device=self.device, verbose=False)[0]

    def _open_capture(self, rtsp_url):
        if rtsp_url.startswith("rtmp://"):
            raise ValueError(
                f"Use RTSP para leitura, nao RTMP: {rtsp_url}. "
                f"Ex.: rtsp://foxpro_confvision:8554/cam/{{hash12}}"
            )
        cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _reset_motion_gate(self):
        return novo_gate()

    def _handle_detection(self, job: InferRequest, results, lock_wait_s: float, infer_s: float):
        camera_id = job.camera_id
        try:
            record_yolo_timing(
                camera_id,
                lock_wait_s,
                infer_s,
                getattr(job, "queue_s", 0.0),
            )
        except Exception:
            pass
        try:
            session = job.session
            if session["generation"] != job.generation:
                return
            if not job.should_continue():
                return
            frame = job.frame
            h, w = frame.shape[:2]
            pessoas = 0
            boxes = getattr(results, "boxes", None) or []
            modo = job.modo
            zonas = job.zonas
            conf_min = job.conf_min
            deteccoes = []

            for box in boxes:
                if int(box.cls[0]) != 0:
                    continue
                conf = float(box.conf[0])
                if conf < conf_min:
                    continue
                pessoas += 1
                area = find_area_for_box(box, w, h, zonas) if zonas else None
                xy = box.xyxy[0].tolist()
                deteccoes.append(
                    {
                        "bbox": (float(xy[0]), float(xy[1]), float(xy[2]), float(xy[3])),
                        "dentro": area is not None,
                        "conf": conf,
                        "area": area,
                    }
                )

            rastreador = session.get("rastreador")
            if rastreador is None:
                rastreador = novo_rastreador()
                session["rastreador"] = rastreador
            transicoes = observar(
                rastreador,
                session["generation"],
                deteccoes,
                YOLO_MOTION_MISS_FRAMES,
                job.captured_at,
            )
            eventos = filtrar_modo(transicoes, modo)
            acompanhar = precisa_acompanhar(rastreador)
            with job.gate_lock:
                antes = nome_estado(job.gate, YOLO_ONLY_ON_MOTION)
                aplicar_resultado(
                    job.gate,
                    acompanhar,
                    YOLO_MOTION_MISS_FRAMES,
                    YOLO_ONLY_ON_MOTION,
                )
                depois = nome_estado(job.gate, YOLO_ONLY_ON_MOTION)
                gate_open = gate_aberto(job.gate)
                session["transicao_pendente"] = any(
                    bool(trilha.get("pendente"))
                    for trilha in (rastreador.get("trilhas") or [])
                )
            if antes != depois:
                record_gate(camera_id, depois)
                if antes == "verificando" and depois == "acompanhando":
                    note_pessoa_confirmada(camera_id)
                elif antes == "verificando":
                    descartar_confirmacao_pendente(camera_id)

            agora = job.captured_at
            if agora - session["ultimo_diag"] >= 15:
                session["ultimo_diag"] = agora
                pessoas_dentro = sum(1 for item in deteccoes if item["dentro"])
                if eventos:
                    print(
                        f"[DETECT] transicoes={len(eventos)} modo={modo} "
                        f"pessoas={pessoas} url={job.rtsp_url}"
                    )
                elif pessoas_dentro:
                    print(
                        f"[DETECT] pessoa dentro sem transicao modo={modo} "
                        f"pessoas={pessoas} url={job.rtsp_url}"
                    )
                elif pessoas:
                    print(
                        f"[DETECT] pessoa sem match modo={modo} pessoas={pessoas} "
                        f"conf_min={conf_min} url={job.rtsp_url}"
                    )
                elif gate_open or not YOLO_ONLY_ON_MOTION:
                    print(
                        f"[DETECT] nenhuma pessoa conf>={conf_min} modo={modo} url={job.rtsp_url}"
                    )
                elif YOLO_ONLY_ON_MOTION:
                    print(
                        f"[DETECT] movimento sem pessoa — gate off modo={modo} url={job.rtsp_url}"
                    )

            if session["generation"] != job.generation or not job.should_continue():
                return
            for evento in eventos:
                x1, y1, x2, y2 = evento["bbox"]
                caixa = (int(x1), int(y1), int(x2), int(y2), float(evento["conf"]))
                frame_snapshot = draw_person_boxes_on_frame(frame, [caixa])
                bbox_json = anotar_transicao(
                    boxes_to_bbox_json([caixa], w, h),
                    evento["tipo"],
                )
                if metrics_enabled():
                    mark_event(camera_id, time.time(), evento.get("tipo"))
                job.on_person(evento["conf"], frame_snapshot, evento.get("area"), bbox_json)
                area = evento.get("area") or {}
                area_nome = area.get("nome") or area.get("id") or modo
                print(
                    f"[EVENTO] pessoa modo={modo} transicao={evento['tipo']} "
                    f"area={area_nome} conf={evento['conf']:.2f} url={job.rtsp_url}"
                )
        except Exception as exc:
            print(f"[YOLO] resultado isolado camera={camera_id}: {exc}", flush=True)

    def _dispatch_infer(
        self,
        frame,
        session: dict,
        camera_id: int,
        rtsp_url: str,
        conf_min: float,
        cooldown_sec: float,
        on_person,
        zonas,
        modo: str,
        should_continue: Callable[[], bool],
        captured_at: float,
    ):
        scheduler = getattr(self, "_scheduler", None)
        if scheduler is not None:
            job = InferRequest(
                camera_id=camera_id,
                generation=session["generation"],
                frame=frame.copy(),
                session=session,
                captured_at=captured_at,
                rtsp_url=rtsp_url,
                conf_min=conf_min,
                cooldown_sec=cooldown_sec,
                on_person=on_person,
                zonas=zonas,
                modo=modo,
                should_continue=should_continue,
            )
            if scheduler.submit(job):
                record_infer_dropped(camera_id)
            return
        started = time.perf_counter()
        with self._infer_lock:
            waited = time.perf_counter() - started
            t_infer = time.perf_counter()
            results = self._call_model(frame)
            infer_s = time.perf_counter() - t_infer
        job = InferRequest(
            camera_id=camera_id,
            generation=session["generation"],
            frame=frame,
            session=session,
            captured_at=captured_at,
            rtsp_url=rtsp_url,
            conf_min=conf_min,
            cooldown_sec=cooldown_sec,
            on_person=on_person,
            zonas=zonas,
            modo=modo,
            should_continue=should_continue,
        )
        self._handle_detection(job, results, waited, infer_s)

    def process_camera(
        self,
        rtsp_url,
        conf_min,
        cooldown_sec,
        on_person,
        areas,
        should_continue: Optional[Callable[[], bool]] = None,
        modo_deteccao: str = "dentro",
        camera_id: int = 0,
        zonas_fonte=None,
    ):
        if should_continue is None:
            should_continue = lambda: True

        modo = normalize_modo_deteccao(modo_deteccao)
        efetivo = modo_efetivo(modo)
        zonas = areas_ativas(areas)

        def _ler_zonas():
            nonlocal zonas
            if zonas_fonte is None:
                return zonas
            try:
                novas = areas_ativas(zonas_fonte() or [])
            except Exception:
                return zonas
            zonas = novas
            return zonas

        if efetivo != "ambos" and not zonas:
            print(f"[AREA] sem area ativa — deteccao ignorada: {rtsp_url}")
            return

        if wait_if_backoff(camera_id, rtsp_url, should_continue):
            return

        cap = self._open_capture(rtsp_url)
        session = None
        opened = False

        try:
            if not cap.isOpened():
                try:
                    cap.release()
                except Exception:
                    pass
                cap = None
                time.sleep(after_open_failure(camera_id, rtsp_url))
                return

            after_open_success(camera_id, rtsp_url)
            opened = True
            note_capture_opened(camera_id)

            motion_fgbg = None
            motion_kernel = None
            gate = self._reset_motion_gate()
            motion_buffers = {}
            if YOLO_ONLY_ON_MOTION:
                motion_fgbg, motion_kernel = create_motion_detector()
            session = {
                "generation": 0,
                "ultimo_evento": 0.0,
                "ultimo_diag": 0.0,
                "gate": gate,
                "gate_lock": threading.Lock(),
                "rastreador": novo_rastreador(),
                "roi": novo_estado_roi(),
                "transicao_pendente": False,
            }

            print(
                f"[OK] Stream aberto: {rtsp_url} areas={len(zonas)} modo={modo} "
                f"efetivo={efetivo} "
                f"motion_gate={'sim' if YOLO_ONLY_ON_MOTION else 'nao'}"
            )
            frame_index = 0
            falhas = 0
            measure = metrics_enabled()
            size_noted = False
            last_read_mono = None

            def _observe_gate(ciclo: str = ""):
                if not measure:
                    return
                with session["gate_lock"]:
                    state = nome_estado(session["gate"], YOLO_ONLY_ON_MOTION)
                record_gate(camera_id, state, ciclo)

            while should_continue():
                if measure:
                    t_read = time.perf_counter()
                ok, frame = cap.read()
                if measure and ok:
                    read_done = time.perf_counter()
                    record_rtsp_read(camera_id, read_done - t_read)
                    now_mono = time.monotonic()
                    if last_read_mono is not None:
                        record_read_interval(camera_id, now_mono - last_read_mono)
                    last_read_mono = now_mono
                    if not size_noted:
                        size_noted = note_frame_size(camera_id, frame)
                if not should_continue():
                    break
                if not ok:
                    falhas += 1
                    print(f"[WARN] Frame perdido ({falhas}x), reconectando: {rtsp_url}")
                    session["generation"] += 1
                    if session.get("rastreador") is not None:
                        limpar_rastreador(session["rastreador"])
                    esquecer_intervalo_acompanhando(session)
                    scheduler = getattr(self, "_scheduler", None)
                    if scheduler is not None:
                        scheduler.invalidate(camera_id)
                    try:
                        cap.release()
                    except Exception:
                        pass
                    if not should_continue():
                        cap = None
                        break
                    time.sleep(min(30, 2 * falhas))
                    cap = self._open_capture(rtsp_url)
                    if not cap.isOpened():
                        time.sleep(after_open_failure(camera_id, rtsp_url))
                        return
                    after_open_success(camera_id, rtsp_url)
                    size_noted = False
                    last_read_mono = None
                    with session["gate_lock"]:
                        session["gate"] = self._reset_motion_gate()
                        session["transicao_pendente"] = False
                        estado = nome_estado(session["gate"], YOLO_ONLY_ON_MOTION)
                    if measure:
                        descartar_confirmacao_pendente(camera_id)
                        record_gate(camera_id, estado)
                    if YOLO_ONLY_ON_MOTION:
                        motion_fgbg, motion_kernel = create_motion_detector()
                        motion_buffers = {}
                    descartar_roi(session["roi"])
                    continue

                falhas = 0
                frame_index += 1
                agora = time.time()
                ran_mog2 = False
                zonas = _ler_zonas()

                if YOLO_ONLY_ON_MOTION:
                    if frame_index % max(1, YOLO_MOTION_FRAME_SKIP) == 0:
                        ran_mog2 = True
                        timings = {} if measure else None
                        if measure:
                            t_mog2 = time.perf_counter()
                        moved, motion_fgbg, motion_kernel, motion_buffers = avaliar_movimento(
                            frame,
                            motion_fgbg,
                            motion_kernel,
                            motion_buffers,
                            session["roi"],
                            zonas,
                            MOTION_ROI_MARGIN_PCT,
                            timings=timings,
                        )
                        if measure:
                            record_mog2(camera_id, time.perf_counter() - t_mog2)
                            record_motion_stages(camera_id, timings)
                        if moved:
                            with session["gate_lock"]:
                                abriu = registrar_movimento(session["gate"])
                            if abriu and measure:
                                mark_motion(camera_id, agora)
                                note_gate_aberto(camera_id)
                    with session["gate_lock"]:
                        gate_open = gate_aberto(session["gate"])
                    if not gate_open:
                        if measure and not ran_mog2:
                            record_discard(camera_id)
                        _observe_gate("evitada")
                        continue

                if frame_index % FRAME_SKIP != 0:
                    if measure and not ran_mog2:
                        record_discard(camera_id)
                    _observe_gate("evitada")
                    continue

                if adiar_inferencia_acompanhando(session, time.monotonic()):
                    if measure and not ran_mog2:
                        record_discard(camera_id)
                    _observe_gate("evitada")
                    continue

                _observe_gate("solicitada")
                self._dispatch_infer(
                    frame,
                    session,
                    int(camera_id),
                    rtsp_url,
                    conf_min,
                    cooldown_sec,
                    on_person,
                    zonas,
                    modo,
                    should_continue,
                    agora,
                )
        finally:
            if session is not None:
                session["generation"] += 1
                if session.get("rastreador") is not None:
                    limpar_rastreador(session["rastreador"])
                scheduler = getattr(self, "_scheduler", None)
                if scheduler is not None:
                    scheduler.invalidate(camera_id)
                descartar_confirmacao_pendente(camera_id)
            if opened:
                note_capture_closed(camera_id)
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
