"""Mascara do Motion Gate. Sem RTSP e sem pesos.

A folga usada aqui e a dos casos sinteticos. Nao e uma medida de camera.
"""

from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

import numpy as np

ultralytics = types.ModuleType("ultralytics")
ultralytics.YOLO = object
sys.modules.setdefault("ultralytics", ultralytics)

import detector as detector_mod
from area_utils import areas_ativas, find_area_for_box
from config import FRAME_SKIP
from detection_metrics import collect_lines, configure, mark_event, record_mog2, record_rtsp_read, record_yolo_timing, reset
from inference_scheduler import InferRequest
from motion_detect import (
    assinatura_zonas,
    avaliar_movimento,
    atualizar_roi,
    construir_mascara,
    create_motion_detector,
    descartar_roi,
    frame_has_motion,
    novo_estado_roi,
)
from motion_gate import aplicar_resultado, gate_aberto, novo_gate, registrar_movimento
from person_track import (
    INTERVALO_PERMANENCIA_SEG,
    filtrar_modo,
    novo_rastreador,
    observar,
    precisa_acompanhar,
)


class _Caixa:
    def __init__(self, xyxy):
        self.cls = np.array([0])
        self.conf = np.array([0.9])
        self.xyxy = [np.array(xyxy, dtype=float)]


class _Results:
    def __init__(self, boxes):
        self.boxes = boxes


def _zona(x1, y1, x2, y2, nome="Area", zona_id=1):
    return {
        "id": zona_id,
        "ativo": True,
        "nome": nome,
        "poligono_json": {
            "pontos": [
                {"x": x1, "y": y1},
                {"x": x2, "y": y1},
                {"x": x2, "y": y2},
                {"x": x1, "y": y2},
            ]
        },
    }


def _quadro():
    return np.zeros((360, 640, 3), np.uint8)


def _blob(x1, y1, x2, y2):
    frame = _quadro()
    frame[y1:y2, x1:x2] = 255
    return frame


def _passos(zonas, margin, frames):
    roi = novo_estado_roi()
    fgbg = None
    kernel = None
    buffers = {}
    saida = []
    for frame in frames:
        moveu, fgbg, kernel, buffers = avaliar_movimento(
            frame, fgbg, kernel, buffers, roi, zonas, margin
        )
        saida.append(moveu)
    return saida, roi


def _det(bbox, dentro):
    return {
        "bbox": bbox,
        "dentro": dentro,
        "conf": 0.9,
        "area": {"nome": "Area"} if dentro else None,
    }


def test_frame_skip_e_o_intervalo_permanecem():
    assert FRAME_SKIP == 5
    assert INTERVALO_PERMANENCIA_SEG == 5.0


def test_movimento_fora_da_margem_nao_abre():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(0, 140, 50, 190)])
    assert saida[0] is True
    assert saida[1] is False
    assert saida[2] is False


def test_movimento_na_margem_abre():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(198, 140, 248, 190)])
    assert saida[2] is True
    assert find_area_for_box(_Caixa((198, 140, 248, 190)), 640, 360, [zona]) is None


def test_movimento_dentro_abre():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(320, 140, 370, 190)])
    assert saida[2] is True
    assert find_area_for_box(_Caixa((320, 120, 400, 220)), 640, 360, [zona]) is not None


def test_pessoa_atravessa_a_margem_gera_entrada():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(198, 140, 248, 190)])
    assert saida[2] is True
    assert find_area_for_box(_Caixa((198, 140, 248, 190)), 640, 360, [zona]) is None
    gate = novo_gate()
    assert registrar_movimento(gate) is True
    rast = novo_rastreador()
    fora = _det((200, 100, 280, 260), False)
    dentro = _det((240, 100, 320, 260), True)
    assert find_area_for_box(_Caixa(fora["bbox"]), 640, 360, [zona]) is None
    assert find_area_for_box(_Caixa(dentro["bbox"]), 640, 360, [zona]) is not None
    assert filtrar_modo(observar(rast, 1, [fora], 2, 0.0), "dentro") == []
    assert filtrar_modo(observar(rast, 1, [dentro], 2, 1.0), "dentro") == []
    eventos = filtrar_modo(observar(rast, 1, [dentro], 2, 2.0), "dentro")
    assert [item["tipo"] for item in eventos] == ["entrada"]
    assert precisa_acompanhar(rast) is True


def test_pessoa_aparece_dentro_gera_permanencia():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(320, 140, 370, 190)])
    assert saida[2] is True
    rast = novo_rastreador()
    dentro = _det((320, 120, 400, 220), True)
    primeiro = filtrar_modo(observar(rast, 1, [dentro], 2, 0.0), "dentro")
    assert primeiro == []
    assert rast["trilhas"][0]["estado"] == "dentro"
    assert precisa_acompanhar(rast) is True
    depois = filtrar_modo(observar(rast, 1, [dentro], 2, 5.0), "dentro")
    assert [item["tipo"] for item in depois] == ["permanencia"]


def test_pessoa_dentro_parada_continua_acompanhada():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    parado = _blob(320, 140, 370, 190)
    saida, _roi = _passos([zona], 10, [preto, preto, parado, parado])
    assert saida[2] is True
    assert saida[3] is False
    gate = novo_gate()
    registrar_movimento(gate)
    rast = novo_rastreador()
    dentro = _det((320, 120, 400, 220), True)
    observar(rast, 1, [dentro], 2, 0.0)
    assert precisa_acompanhar(rast) is True
    aplicar_resultado(gate, True, 2, True)
    assert gate_aberto(gate) is True
    seguir = filtrar_modo(observar(rast, 1, [dentro], 2, 1.0), "dentro")
    assert seguir == []
    assert rast["trilhas"][0]["estado"] == "dentro"
    assert precisa_acompanhar(rast) is True
    assert gate_aberto(gate) is True


def test_pessoa_fora_nao_gera_evento():
    zona = _zona(40, 20, 70, 80)
    preto = _quadro()
    saida, _roi = _passos([zona], 10, [preto, preto, _blob(0, 140, 50, 190)])
    assert saida[2] is False
    gate = novo_gate()
    assert gate_aberto(gate) is False
    rast = novo_rastreador()
    eventos = filtrar_modo(observar(rast, 1, [_det((0, 140, 50, 190), False)], 2, 0.0), "dentro")
    assert eventos == []
    assert precisa_acompanhar(rast) is False


def test_poligono_invalido_usa_quadro_inteiro():
    ruim = {"ativo": True, "nome": "Ruim", "poligono_json": {"pontos": [{"x": 1, "y": 1}, {"x": 2, "y": 2}]}}
    assert construir_mascara([ruim], 640, 360, 10) is None
    preto = _quadro()
    saida, roi = _passos([ruim], 10, [preto, preto, _blob(0, 140, 80, 190)])
    assert roi["mask"] is None
    assert saida[2] is True


def test_mascara_vazia_usa_quadro_inteiro():
    assert construir_mascara([], 640, 360, 10) is None
    fgbg, kernel = create_motion_detector()
    buffers = {}
    vazia = np.zeros((360, 640), np.uint8)
    preto = _quadro()
    assert frame_has_motion(preto, fgbg, kernel, buffers=buffers, roi_mask=vazia) is True
    assert frame_has_motion(preto, fgbg, kernel, buffers=buffers, roi_mask=vazia) is False
    assert frame_has_motion(_blob(0, 140, 80, 190), fgbg, kernel, buffers=buffers, roi_mask=vazia) is True
    assert np.count_nonzero(preto) == 0


def test_retangulo_e_varios_poligonos():
    esquerda = _zona(5, 20, 25, 80, "Esq", 1)
    direita = _zona(70, 20, 95, 80, "Dir", 2)
    preto = _quadro()
    no_meio, _roi = _passos([esquerda, direita], 0, [preto, preto, _blob(200, 140, 280, 190)])
    na_esquerda, _roi = _passos([esquerda, direita], 0, [preto, preto, _blob(40, 140, 120, 190)])
    na_direita, _roi = _passos([esquerda, direita], 0, [preto, preto, _blob(480, 140, 560, 190)])
    assert no_meio[2] is False
    assert na_esquerda[2] is True
    assert na_direita[2] is True
    retangulo = construir_mascara([_zona(30, 20, 60, 80)], 640, 360, 0)
    assert retangulo is not None
    assert int(retangulo[180, 320]) == 255
    assert int(retangulo[180, 10]) == 0


def test_duas_resolucoes():
    zona = _zona(40, 20, 70, 80)
    baixa = construir_mascara([zona], 320, 180, 10)
    alta = construir_mascara([zona], 640, 360, 10)
    assert baixa is not None and alta is not None
    assert baixa.shape == (180, 320)
    assert alta.shape == (360, 640)

    def ligado(mask, fx, fy):
        y = int(round(fy * (mask.shape[0] - 1)))
        x = int(round(fx * (mask.shape[1] - 1)))
        return int(mask[y, x]) == 255

    assert ligado(baixa, 0.50, 0.50) is True
    assert ligado(alta, 0.50, 0.50) is True
    assert ligado(baixa, 0.02, 0.50) is False
    assert ligado(alta, 0.02, 0.50) is False


def test_alteracao_da_demarcacao_em_execucao():
    esquerda = _zona(0, 20, 20, 80, "Esq", 1)
    direita = _zona(70, 20, 95, 80, "Dir", 1)
    preto = _quadro()
    blob_esq = _blob(10, 140, 90, 190)
    blob_dir = _blob(470, 140, 550, 190)
    roi = novo_estado_roi()
    fgbg = None
    kernel = None
    buffers = {}

    def passo(frame, zona):
        nonlocal fgbg, kernel, buffers
        moveu, fgbg, kernel, buffers = avaliar_movimento(
            frame, fgbg, kernel, buffers, roi, [zona], 0
        )
        return moveu

    passo(preto, esquerda)
    assert passo(preto, esquerda) is False
    assert passo(blob_esq, esquerda) is True
    antes = roi["mask"].copy()
    geracao = roi["geracao"]
    passo(preto, direita)
    assert not np.array_equal(roi["mask"], antes)
    assert roi["geracao"] == geracao + 1
    assert passo(preto, direita) is False
    assert passo(blob_esq, direita) is False
    assert passo(blob_dir, direita) is True
    assert atualizar_roi(roi, [direita], 640, 360, 0) is False


def test_reconexao_descarta_a_mascara(monkeypatch):
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = lambda frame, device=None, verbose=False: [_Results([])]
    discarded = []
    real = detector_mod.descartar_roi

    def wrapped(estado):
        discarded.append(estado.get("chave"))
        return real(estado)

    monkeypatch.setattr(detector_mod, "descartar_roi", wrapped)
    monkeypatch.setattr(detector_mod.time, "sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(detector_mod, "wait_if_backoff", lambda *_args, **_kwargs: False)

    class _Cap:
        def __init__(self):
            self.n = 0

        def isOpened(self):
            return True

        def read(self):
            self.n += 1
            if self.n == 1:
                return False, None
            return True, _quadro()

        def release(self):
            return None

    monkeypatch.setattr(detector_mod.PersonDetector, "_open_capture", lambda _self, _url: _Cap())
    restante = {"n": 4}

    def seguir():
        restante["n"] -= 1
        return restante["n"] > 0

    person.process_camera(
        "rtsp://camera.local/stream",
        0.5,
        30,
        lambda *_args: None,
        [_zona(40, 20, 70, 80)],
        seguir,
        "dentro",
        14,
    )
    assert discarded


def test_geracao_antiga_nao_reutiliza_mascara():
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    session = {
        "generation": 2,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": {"yolo_ligado": True, "motion_pending_verify": False, "miss_streak": 0},
        "gate_lock": threading.Lock(),
        "rastreador": novo_rastreador(),
        "roi": novo_estado_roi(),
    }
    zona = _zona(0, 0, 100, 100)
    atualizar_roi(session["roi"], [zona], 640, 360, 8)
    antes = session["roi"]["mask"].copy()
    geracao = session["roi"]["geracao"]
    events = []

    def on_person(*_args, **_kwargs):
        events.append(True)

    job = InferRequest(
        camera_id=14,
        generation=1,
        frame=_quadro(),
        session=session,
        captured_at=10.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=on_person,
        zonas=[zona],
        modo="dentro",
        should_continue=lambda: True,
    )
    person._handle_detection(job, _Results([_Caixa((320, 120, 400, 220))]), 0.0, 0.01)
    assert events == []
    assert session["roi"]["geracao"] == geracao
    assert np.array_equal(session["roi"]["mask"], antes)


def test_permanencia_continua_a_cada_5_segundos():
    rast = novo_rastreador()
    dentro = _det((320, 120, 400, 220), True)
    assert filtrar_modo(observar(rast, 1, [dentro], 2, 0.0), "dentro") == []
    assert filtrar_modo(observar(rast, 1, [dentro], 2, 5.0), "dentro")[0]["tipo"] == "permanencia"
    assert filtrar_modo(observar(rast, 1, [dentro], 2, 9.0), "dentro") == []
    seguinte = filtrar_modo(observar(rast, 1, [dentro], 2, 10.0), "dentro")
    assert [item["tipo"] for item in seguinte] == ["permanencia"]


def test_chave_da_camera_inclui_geometria():
    estreita = assinatura_zonas(areas_ativas([_zona(10, 10, 20, 20)]))
    larga = assinatura_zonas(areas_ativas([_zona(10, 10, 80, 80)]))
    assert estreita != larga
    texto = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
    assert "assinatura_zonas(areas_ativas(areas))" in texto


def test_quadro_original_nao_e_alterado():
    zona = _zona(40, 20, 70, 80)
    frame = _blob(0, 140, 80, 190)
    antes = frame.copy()
    avaliar_movimento(frame, None, None, {}, novo_estado_roi(), [zona], 10)
    assert np.array_equal(frame, antes)


def test_metricas_separam_gate_e_yolo():
    configure(True, 30)
    reset()
    try:
        record_rtsp_read(14, 0.01)
        record_mog2(14, 0.002)
        record_mog2(14, 0.004)
        record_yolo_timing(14, 0.0, 0.01, 0.003)
        mark_event(14, 1.0, "entrada")
        mark_event(14, 2.0, "permanencia")
        linhas = collect_lines(2.0)
    finally:
        reset()
        configure(False, 30)
    processo = linhas[0]
    camera = next(linha for linha in linhas if linha.startswith("[METRICS] camera=14"))
    assert "cpu_pct=" in processo
    assert "rss_mb=" in processo
    assert "frames_recebidos=1" in camera
    assert "avaliacoes_movimento=2" in camera
    assert "fps_analisado=1.00" in camera
    assert "inferencias=1" in camera
    assert "inferencias=2" not in camera
    assert "mog2_ms_medio=" in camera
    assert "mog2_ms_p95=" in camera
    assert "yolo_ms_medio=" in camera
    assert "yolo_ms_p95=" in camera
    assert "yolo_fila_ms_medio=" in camera
    assert "yolo_fila_ms_p95=" in camera
    assert "eventos_entrada=1" in camera
    assert "eventos_permanencia=1" in camera
