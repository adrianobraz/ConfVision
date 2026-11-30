"""Intervalo de 1 s so no acompanhamento estavel. Sem RTSP e sem pesos."""

from __future__ import annotations

import json
import sys
import threading
import types
from pathlib import Path

import numpy as np

ultralytics = types.ModuleType("ultralytics")
ultralytics.YOLO = object
sys.modules.setdefault("ultralytics", ultralytics)

import detector as detector_mod
from config import FRAME_SKIP
from inference_scheduler import InferRequest
from motion_detect import novo_estado_roi
from person_track import novo_rastreador


class _Caixa:
    def __init__(self, xyxy):
        self.cls = np.array([0])
        self.conf = np.array([0.9])
        self.xyxy = [np.array(xyxy, dtype=float)]


class _Results:
    def __init__(self, boxes):
        self.boxes = boxes


def _zona(x1, y1, x2, y2):
    return {
        "id": 1,
        "ativo": True,
        "nome": "Area",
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


def _gate(aberto=True, verificando=False):
    return {
        "yolo_ligado": aberto,
        "motion_pending_verify": verificando,
        "miss_streak": 0,
    }


def _session(gate=None):
    return {
        "generation": 1,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": gate or _gate(),
        "gate_lock": threading.Lock(),
        "rastreador": novo_rastreador(),
        "roi": novo_estado_roi(),
        "transicao_pendente": False,
    }


def _person(model=None):
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = model or (lambda frame, device=None, verbose=False: [_Results([])])
    return person


def _base(monkeypatch, clock):
    monkeypatch.setattr(detector_mod, "YOLO_ONLY_ON_MOTION", True)
    monkeypatch.setattr(detector_mod, "FRAME_SKIP", 5)
    monkeypatch.setattr(detector_mod, "metrics_enabled", lambda: False)
    monkeypatch.setattr(detector_mod.time, "sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(detector_mod, "wait_if_backoff", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(detector_mod, "after_open_success", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(detector_mod, "after_open_failure", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(detector_mod.time, "monotonic", lambda: clock["ms"] / 1000.0)
    monkeypatch.setattr(
        detector_mod,
        "avaliar_movimento",
        lambda *_args, **_kwargs: (False, None, None, {}),
    )


def test_constantes_e_o_ponto_de_decisao():
    texto = Path(detector_mod.__file__).read_text(encoding="utf-8")
    config = Path(detector_mod.__file__).with_name("config.py").read_text(encoding="utf-8")
    assert FRAME_SKIP == 5
    assert detector_mod.INTERVALO_ACOMPANHANDO_SEG == 1.0
    assert "INTERVALO_ACOMPANHANDO" not in config
    pulo = texto.index("if frame_index % FRAME_SKIP != 0:")
    espera = texto.index("if adiar_inferencia_acompanhando(")
    envio = texto.index("self._dispatch_infer(")
    assert pulo < espera < envio


def test_decisao_por_estado_e_por_camera():
    estavel = _session()
    assert detector_mod.adiar_inferencia_acompanhando(estavel, 10.0) is False
    assert estavel["ultima_infer_acompanhando"] == 10.0
    assert detector_mod.adiar_inferencia_acompanhando(estavel, 10.999) is True
    assert estavel["ultima_infer_acompanhando"] == 10.0
    assert detector_mod.adiar_inferencia_acompanhando(estavel, 11.0) is False
    assert estavel["ultima_infer_acompanhando"] == 11.0

    outra = _session()
    assert detector_mod.adiar_inferencia_acompanhando(outra, 10.2) is False
    assert detector_mod.adiar_inferencia_acompanhando(estavel, 11.2) is True

    ocioso = _session(_gate(False))
    ocioso["ultima_infer_acompanhando"] = 50.0
    assert detector_mod.adiar_inferencia_acompanhando(ocioso, 50.1) is False
    assert ocioso["ultima_infer_acompanhando"] is None

    verificando = _session(_gate(verificando=True))
    verificando["ultima_infer_acompanhando"] = 50.0
    assert detector_mod.adiar_inferencia_acompanhando(verificando, 50.1) is False
    assert verificando["ultima_infer_acompanhando"] is None

    pendente = _session()
    pendente["transicao_pendente"] = True
    pendente["ultima_infer_acompanhando"] = 50.0
    assert detector_mod.adiar_inferencia_acompanhando(pendente, 50.1) is False
    assert pendente["ultima_infer_acompanhando"] is None


def test_adiar_nao_mexe_no_relogio_nem_na_falha():
    session = _session()
    person = _person()
    zona = _zona(0, 0, 100, 100)
    caixa = _Caixa((40, 40, 120, 220))
    job = InferRequest(
        camera_id=32,
        generation=1,
        frame=_quadro(),
        session=session,
        captured_at=100.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=lambda *_args: None,
        zonas=[zona],
        modo="dentro",
        should_continue=lambda: True,
    )
    person._handle_detection(job, _Results([caixa]), 0.0, 0.01)
    trilha = session["rastreador"]["trilhas"][0]
    assert trilha["ultimo_evento_em"] == 100.0
    assert trilha["falhas"] == 0
    assert detector_mod.adiar_inferencia_acompanhando(session, 100.0) is False
    assert detector_mod.adiar_inferencia_acompanhando(session, 100.4) is True
    assert trilha["ultimo_evento_em"] == 100.0
    assert trilha["falhas"] == 0
    assert trilha["bbox"] == (40.0, 40.0, 120.0, 220.0)


def test_duas_pessoas_mantem_relogios_proprios():
    session = _session()
    person = _person()
    zona = _zona(0, 0, 100, 100)
    eventos = []
    pessoa_a = _Caixa((40, 40, 120, 220))
    pessoa_b = _Caixa((400, 40, 480, 220))

    def on_person(_conf, _frame, _area, bbox_json):
        item = json.loads(bbox_json)[0]
        eventos.append((item["transicao"], item["x1_pct"]))

    def disparar(caixas, quando):
        job = InferRequest(
            camera_id=32,
            generation=1,
            frame=_quadro(),
            session=session,
            captured_at=quando,
            rtsp_url="rtsp://camera.local/stream",
            conf_min=0.5,
            cooldown_sec=30,
            on_person=on_person,
            zonas=[zona],
            modo="dentro",
            should_continue=lambda: True,
        )
        person._handle_detection(job, _Results(caixas), 0.0, 0.01)

    disparar([pessoa_a], 0.0)
    relogios = [trilha["ultimo_evento_em"] for trilha in session["rastreador"]["trilhas"]]
    assert detector_mod.adiar_inferencia_acompanhando(session, 0.2) is False
    assert [trilha["ultimo_evento_em"] for trilha in session["rastreador"]["trilhas"]] == relogios
    disparar([pessoa_a, pessoa_b], 3.0)
    assert eventos == []
    disparar([pessoa_a, pessoa_b], 5.0)
    disparar([pessoa_a, pessoa_b], 8.0)
    assert eventos == [("permanencia", 6.25), ("permanencia", 62.5)]
    relogios = {
        trilha["bbox"][0]: trilha["ultimo_evento_em"]
        for trilha in session["rastreador"]["trilhas"]
    }
    assert relogios[40.0] == 5.0
    assert relogios[400.0] == 8.0


def _rodar(monkeypatch, clock, frames, model, zonas, on_person, read=None, movimento=False):
    _base(monkeypatch, clock)
    if movimento:
        monkeypatch.setattr(
            detector_mod,
            "avaliar_movimento",
            lambda *_args, **_kwargs: (True, None, None, {}),
        )
    if clock.get("wall_step"):
        monkeypatch.setattr(
            detector_mod.time, "time", lambda: clock["wall_ms"] / 1000.0
        )
    leituras = {"n": 0}

    class _Cap:
        def isOpened(self):
            return True

        def read(self_cap):
            if leituras["n"] >= frames:
                return False, None
            proximo = leituras["n"] + 1
            if read is not None and read(proximo) is False:
                leituras["n"] = proximo
                return False, None
            leituras["n"] = proximo
            clock["ms"] += 100
            if clock.get("wall_step"):
                clock["wall_ms"] = clock.get("wall_ms", 0) + clock["wall_step"]
            return True, _quadro()

        def release(self):
            return None

    monkeypatch.setattr(
        detector_mod.PersonDetector, "_open_capture", lambda _self, _url: _Cap()
    )
    person = _person(model)
    person.process_camera(
        "rtsp://camera.local/stream",
        0.5,
        30,
        on_person,
        zonas,
        lambda: leituras["n"] < frames,
        "dentro",
        32,
    )
    return leituras


def test_acompanhamento_estavel_envia_uma_vez_por_segundo(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate())

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        return [_Results([_Caixa((40, 40, 120, 220))])]

    _rodar(monkeypatch, clock, 30, model, [_zona(0, 0, 100, 100)], lambda *_args: None)
    assert enviados == [500, 1500, 2500]


def test_ocioso_nao_infere_e_nao_consulta_o_intervalo(monkeypatch):
    clock = {"ms": 0}
    consultas = {"n": 0}
    enviados = []
    real = detector_mod.adiar_inferencia_acompanhando

    def envolvido(session, agora):
        consultas["n"] += 1
        return real(session, agora)

    monkeypatch.setattr(detector_mod, "adiar_inferencia_acompanhando", envolvido)

    def model(_frame, device=None, verbose=False):
        enviados.append(True)
        return [_Results([])]

    _rodar(monkeypatch, clock, 20, model, [_zona(0, 0, 100, 100)], lambda *_args: None)
    assert enviados == []
    assert consultas["n"] == 0


def test_verificando_nao_espera_o_intervalo(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    visto = {}
    real = detector_mod.adiar_inferencia_acompanhando

    def envolvido(session, agora):
        session["ultima_infer_acompanhando"] = agora
        resultado = real(session, agora)
        visto["adiou"] = resultado
        visto["carimbo"] = session.get("ultima_infer_acompanhando")
        return resultado

    monkeypatch.setattr(detector_mod, "adiar_inferencia_acompanhando", envolvido)
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate(verificando=True))

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        return [_Results([])]

    _rodar(monkeypatch, clock, 10, model, [_zona(0, 0, 100, 100)], lambda *_args: None)
    assert enviados == [500]
    assert visto["adiou"] is False
    assert visto["carimbo"] is None


def test_entrada_confirma_na_segunda_amostra_interna(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    eventos = []
    dentro = _Caixa((220, 80, 300, 240))
    fora = _Caixa((290, 80, 370, 240))
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate())

    def on_person(_conf, _frame, _area, bbox_json):
        eventos.append(json.loads(bbox_json)[0]["transicao"])

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        caixa = fora if len(enviados) == 1 else dentro
        return [_Results([caixa])]

    _rodar(monkeypatch, clock, 25, model, [_zona(0, 0, 50, 100)], on_person)
    assert enviados[:3] == [500, 1500, 2000]
    assert eventos == ["entrada"]


def test_saida_confirma_na_segunda_amostra_externa(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    eventos = []
    estados = []
    dentro = _Caixa((220, 80, 300, 240))
    fora = _Caixa((290, 80, 370, 240))
    real = detector_mod.observar
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate())

    def observar(rastreador, generation, deteccoes, estabilidade, agora=None):
        eventos_trilha = real(rastreador, generation, deteccoes, estabilidade, agora)
        estados.append(
            [
                (trilha["estado"], trilha["pendente"], trilha["falhas"])
                for trilha in rastreador["trilhas"]
            ]
        )
        return eventos_trilha

    monkeypatch.setattr(detector_mod, "observar", observar)

    def on_person(_conf, _frame, _area, bbox_json):
        eventos.append(json.loads(bbox_json)[0]["transicao"])

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        caixa = dentro if len(enviados) == 1 else fora
        return [_Results([caixa])]

    _rodar(monkeypatch, clock, 25, model, [_zona(0, 0, 50, 100)], on_person)
    assert enviados[:3] == [500, 1500, 2000]
    assert estados[:3] == [
        [("dentro", None, 0)],
        [("dentro", "fora", 0)],
        [("fora", None, 0)],
    ]
    assert eventos == []


def test_permanencia_segue_o_tempo_real(monkeypatch):
    clock = {"ms": 0, "wall_ms": 0, "wall_step": 400}
    enviados = []
    eventos = []
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate())

    def on_person(_conf, _frame, _area, bbox_json):
        eventos.append((json.loads(bbox_json)[0]["transicao"], clock["wall_ms"]))

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        return [_Results([_Caixa((40, 40, 120, 220))])]

    _rodar(monkeypatch, clock, 46, model, [_zona(0, 0, 100, 100)], on_person)
    assert enviados == [500, 1500, 2500, 3500, 4500]
    assert eventos == [("permanencia", 10000), ("permanencia", 18000)]


def test_oclusao_expira_em_duas_inferencias_sem_evento(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    eventos = []
    estados = []
    real = detector_mod.observar
    monkeypatch.setattr(detector_mod, "novo_gate", lambda: _gate())

    def observar(rastreador, generation, deteccoes, estabilidade, agora=None):
        eventos_trilha = real(rastreador, generation, deteccoes, estabilidade, agora)
        estados.append(
            [
                (trilha["estado"], trilha["falhas"])
                for trilha in rastreador["trilhas"]
            ]
        )
        return eventos_trilha

    monkeypatch.setattr(detector_mod, "observar", observar)

    def on_person(*_args):
        eventos.append(True)

    def model(_frame, device=None, verbose=False):
        enviados.append(clock["ms"])
        if len(enviados) <= 2:
            return [_Results([_Caixa((40, 40, 120, 220))])]
        return [_Results([])]

    _rodar(monkeypatch, clock, 40, model, [_zona(0, 0, 100, 100)], on_person)
    assert enviados == [500, 1500, 2500, 3500]
    assert estados == [
        [("dentro", 0)],
        [("dentro", 0)],
        [("dentro", 1)],
        [],
    ]
    assert eventos == []


def test_reconexao_limpa_carimbo_e_transicao(monkeypatch):
    clock = {"ms": 0}
    antes = []
    depois = []
    sessoes = []
    real = detector_mod.esquecer_intervalo_acompanhando

    def envolvido(session):
        session["transicao_pendente"] = True
        antes.append(session.get("ultima_infer_acompanhando"))
        real(session)
        depois.append(session.get("ultima_infer_acompanhando"))
        sessoes.append(session)

    monkeypatch.setattr(detector_mod, "esquecer_intervalo_acompanhando", envolvido)

    def model(_frame, device=None, verbose=False):
        return [_Results([_Caixa((40, 40, 120, 220))])]

    def read(numero):
        return numero != 12

    _rodar(
        monkeypatch,
        clock,
        14,
        model,
        [_zona(0, 0, 100, 100)],
        lambda *_args: None,
        read,
        movimento=True,
    )
    assert 1.0 in antes
    assert depois[antes.index(1.0)] is None
    assert sessoes[0]["transicao_pendente"] is False
    assert sessoes[0]["rastreador"]["trilhas"] == []


def test_frame_skip_continua_valendo_fora_do_acompanhamento(monkeypatch):
    clock = {"ms": 0}
    enviados = []
    _base(monkeypatch, clock)
    monkeypatch.setattr(detector_mod, "YOLO_ONLY_ON_MOTION", False)

    class _Cap:
        def __init__(self):
            self.n = 0

        def isOpened(self):
            return True

        def read(self):
            self.n += 1
            clock["ms"] += 10000
            if self.n > 11:
                return False, None
            return True, _quadro()

        def release(self):
            return None

    cap = _Cap()
    monkeypatch.setattr(detector_mod.PersonDetector, "_open_capture", lambda _self, _url: cap)

    def model(_frame, device=None, verbose=False):
        enviados.append(cap.n)
        return [_Results([])]

    person = _person(model)
    person.process_camera(
        "rtsp://camera.local/stream",
        0.5,
        30,
        lambda *_args: None,
        [_zona(0, 0, 100, 100)],
        lambda: cap.n < 11,
        "ambos",
        11,
    )
    assert enviados == [5, 10]
