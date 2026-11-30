"""Fase 4.1: o gate extraido conserva as transicoes que ja existiam."""

from __future__ import annotations

import sys
import threading
import types

import numpy as np

ultralytics = types.ModuleType("ultralytics")
ultralytics.YOLO = object
sys.modules.setdefault("ultralytics", ultralytics)

import detector as detector_mod
from motion_gate import aplicar_resultado, gate_aberto, nome_estado, novo_gate, registrar_movimento


def _gate_verificando():
    gate = novo_gate()
    assert registrar_movimento(gate) is True
    return gate


def _gate_acompanhando():
    gate = _gate_verificando()
    aplicar_resultado(gate, True, 2, True)
    return gate


def test_ocioso_nao_chama_yolo():
    gate = novo_gate()
    assert nome_estado(gate, True) == "ocioso"
    assert gate_aberto(gate) is False


def test_movimento_abre_verificando_uma_vez():
    gate = novo_gate()
    assert registrar_movimento(gate) is True
    assert nome_estado(gate, True) == "verificando"
    assert registrar_movimento(gate) is False
    assert gate["miss_streak"] == 0


def test_movimento_nao_mexe_no_acompanhamento():
    gate = _gate_acompanhando()
    gate["miss_streak"] = 1
    assert registrar_movimento(gate) is False
    assert gate["miss_streak"] == 1
    assert nome_estado(gate, True) == "acompanhando"


def test_verificando_sem_pessoa_fecha_na_primeira():
    gate = _gate_verificando()
    aplicar_resultado(gate, False, 2, True)
    assert nome_estado(gate, True) == "ocioso"
    assert gate["miss_streak"] == 0


def test_pessoa_confirmada_entra_em_acompanhamento():
    gate = _gate_verificando()
    aplicar_resultado(gate, True, 2, True)
    assert nome_estado(gate, True) == "acompanhando"
    assert gate_aberto(gate) is True


def test_acompanhando_volta_ao_ocioso_na_segunda_falha():
    gate = _gate_acompanhando()
    aplicar_resultado(gate, False, 2, True)
    assert nome_estado(gate, True) == "acompanhando"
    assert gate["miss_streak"] == 1
    aplicar_resultado(gate, False, 2, True)
    assert nome_estado(gate, True) == "ocioso"
    assert gate["miss_streak"] == 0


def test_pessoa_no_acompanhamento_zera_a_falha():
    gate = _gate_acompanhando()
    aplicar_resultado(gate, False, 2, True)
    aplicar_resultado(gate, True, 2, True)
    assert gate["miss_streak"] == 0
    assert nome_estado(gate, True) == "acompanhando"


def test_reconexao_zera_o_gate():
    gate = _gate_acompanhando()
    gate.clear()
    gate.update(novo_gate())
    assert nome_estado(gate, True) == "ocioso"
    assert gate["miss_streak"] == 0


def test_duas_cameras_nao_compartilham_o_gate():
    uma = _gate_verificando()
    outra = novo_gate()
    aplicar_resultado(uma, False, 2, True)
    assert nome_estado(uma, True) == "ocioso"
    assert nome_estado(outra, True) == "ocioso"
    assert uma is not outra


def test_motion_desligado_nao_altera_o_gate():
    gate = _gate_acompanhando()
    aplicar_resultado(gate, False, 2, False)
    assert gate["yolo_ligado"] is True
    assert nome_estado(gate, False) == "desligado"


def test_resultado_de_geracao_antiga_nao_muda_o_gate():
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = lambda frame, device=None, verbose=False: [types.SimpleNamespace(boxes=[])]
    gate = _gate_verificando()
    session = {
        "generation": 2,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": gate,
        "gate_lock": threading.Lock(),
    }
    frame = np.zeros((8, 8, 3), np.uint8)
    pedido = types.SimpleNamespace(
        camera_id=7,
        generation=1,
        frame=frame,
        session=session,
        captured_at=0.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=lambda *_args: None,
        zonas=[],
        modo="ambos",
        should_continue=lambda: True,
        gate=gate,
        gate_lock=session["gate_lock"],
        queue_s=0.0,
    )
    person._handle_detection(pedido, types.SimpleNamespace(boxes=[]), 0.0, 0.01)
    assert nome_estado(gate, True) == "verificando"


def test_resultado_sem_pessoa_passa_pelo_detector():
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = lambda frame, device=None, verbose=False: [types.SimpleNamespace(boxes=[])]
    gate = _gate_verificando()
    session = {
        "generation": 1,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": gate,
        "gate_lock": threading.Lock(),
    }
    frame = np.zeros((8, 8, 3), np.uint8)
    pedido = types.SimpleNamespace(
        camera_id=8,
        generation=1,
        frame=frame,
        session=session,
        captured_at=0.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=lambda *_args: None,
        zonas=[],
        modo="ambos",
        should_continue=lambda: True,
        gate=gate,
        gate_lock=session["gate_lock"],
        queue_s=0.0,
    )
    person._handle_detection(pedido, types.SimpleNamespace(boxes=[]), 0.0, 0.01)
    assert nome_estado(gate, True) == "ocioso"
