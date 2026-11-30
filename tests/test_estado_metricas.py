"""Fase 4.2: tempos e contagens do gate, sem mudar a transicao."""

from __future__ import annotations

import sys
import threading
import types

import numpy as np

ultralytics = types.ModuleType("ultralytics")
ultralytics.YOLO = object
sys.modules.setdefault("ultralytics", ultralytics)

import detection_metrics
import detector as detector_mod
from motion_gate import novo_gate, registrar_movimento


def setup_function():
    detection_metrics.stop_reporter()
    detection_metrics.configure(True, 30)
    detection_metrics.reset()
    detection_metrics.clear_queues()


def teardown_function():
    detection_metrics.stop_reporter()
    detection_metrics.configure(False, 30)
    detection_metrics.reset()
    detection_metrics.clear_queues()


def _relogio(monkeypatch):
    agora = {"t": 0.0}
    monkeypatch.setattr(detection_metrics.time, "monotonic", lambda: agora["t"])
    return agora


def _linha(camera_id: int) -> str:
    linhas = detection_metrics.collect_lines(30)
    prefixo = f"[METRICS] camera={camera_id} "
    achadas = [linha for linha in linhas if linha.startswith(prefixo)]
    assert achadas, linhas
    return achadas[0]


def _campo(linha: str, nome: str) -> str:
    token = nome + "="
    for parte in linha.split():
        if parte.startswith(token):
            return parte[len(token):]
    raise AssertionError(f"{nome} ausente em {linha}")


def test_acumula_tempo_e_transicoes(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(3, "ocioso")
    agora["t"] = 2.5
    detection_metrics.record_gate(3, "verificando")
    agora["t"] = 3.0
    detection_metrics.record_gate(3, "acompanhando")
    agora["t"] = 3.25
    linha = _linha(3)
    assert _campo(linha, "tempo_ocioso_ms") == "2500.0"
    assert _campo(linha, "tempo_verificando_ms") == "500.0"
    assert _campo(linha, "tempo_acompanhando_ms") == "250.0"
    assert _campo(linha, "transicoes_estado") == "2"
    assert _campo(linha, "gate") == "acompanhando"


def test_estado_sem_amostra_fica_ausente(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(4, "ocioso")
    agora["t"] = 1.0
    linha = _linha(4)
    assert _campo(linha, "tempo_ocioso_ms") == "1000.0"
    assert _campo(linha, "tempo_verificando_ms") == "-"
    assert _campo(linha, "tempo_acompanhando_ms") == "-"
    assert _campo(linha, "tempo_confirmacao_pessoa_ms") == "-"
    assert _campo(linha, "transicoes_estado") == "0"


def test_janela_seguinte_nao_repete_o_tempo(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(5, "ocioso")
    agora["t"] = 1.0
    primeira = _linha(5)
    assert _campo(primeira, "tempo_ocioso_ms") == "1000.0"
    agora["t"] = 5.0
    linhas = detection_metrics.collect_lines(30)
    assert all(not linha.startswith("[METRICS] camera=5 ") for linha in linhas)


def test_inferencias_por_estado_e_evitadas(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(6, "ocioso", "evitada")
    agora["t"] = 0.1
    detection_metrics.record_gate(6, "ocioso", "evitada")
    agora["t"] = 0.2
    detection_metrics.record_gate(6, "verificando", "solicitada")
    agora["t"] = 0.3
    detection_metrics.record_gate(6, "acompanhando", "solicitada")
    agora["t"] = 0.4
    detection_metrics.record_gate(6, "acompanhando", "solicitada")
    linha = _linha(6)
    assert _campo(linha, "inferencias_por_estado") == "ocioso:0,verificando:1,acompanhando:2"
    assert _campo(linha, "inferencias_evitadas") == "2"
    assert _campo(linha, "transicoes_estado") == "2"


def test_confirmacao_so_quando_ha_pessoa(monkeypatch):
    agora = _relogio(monkeypatch)
    agora["t"] = 10.0
    detection_metrics.note_gate_aberto(8)
    agora["t"] = 10.2
    detection_metrics.note_pessoa_confirmada(8)
    agora["t"] = 11.0
    detection_metrics.note_gate_aberto(8)
    detection_metrics.descartar_confirmacao_pendente(8)
    detection_metrics.note_pessoa_confirmada(8)
    linha = _linha(8)
    assert _campo(linha, "tempo_confirmacao_pessoa_ms") == "200.0"


def test_reconexao_preserva_acumulado_e_descarta_marco(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(9, "verificando")
    agora["t"] = 1.0
    detection_metrics.note_gate_aberto(9)
    detection_metrics.descartar_confirmacao_pendente(9)
    detection_metrics.record_gate(9, "ocioso")
    agora["t"] = 1.5
    detection_metrics.note_pessoa_confirmada(9)
    linha = _linha(9)
    assert _campo(linha, "tempo_verificando_ms") == "1000.0"
    assert _campo(linha, "tempo_ocioso_ms") == "500.0"
    assert _campo(linha, "transicoes_estado") == "1"
    assert _campo(linha, "tempo_confirmacao_pessoa_ms") == "-"


def test_cameras_nao_se_misturam(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_gate(1, "ocioso")
    detection_metrics.record_gate(2, "acompanhando")
    agora["t"] = 1.0
    detection_metrics.record_gate(1, "ocioso", "evitada")
    detection_metrics.record_gate(2, "acompanhando", "solicitada")
    linhas = detection_metrics.collect_lines(30)
    uma = next(linha for linha in linhas if linha.startswith("[METRICS] camera=1 "))
    outra = next(linha for linha in linhas if linha.startswith("[METRICS] camera=2 "))
    assert _campo(uma, "tempo_ocioso_ms") == "1000.0"
    assert _campo(uma, "tempo_acompanhando_ms") == "-"
    assert _campo(uma, "inferencias_evitadas") == "1"
    assert _campo(outra, "tempo_acompanhando_ms") == "1000.0"
    assert _campo(outra, "tempo_ocioso_ms") == "-"
    assert _campo(outra, "inferencias_por_estado") == "ocioso:0,verificando:0,acompanhando:1"


def test_linha_anterior_continua_legivel(monkeypatch):
    agora = _relogio(monkeypatch)
    detection_metrics.record_rtsp_read(2, 0.02)
    detection_metrics.record_gate(2, "ocioso")
    agora["t"] = 0.5
    linha = _linha(2)
    assert "inferencias=0" in linha
    assert "gate=ocioso" in linha
    assert "leitura_rtsp_ms_medio=20.0" in linha
    assert "movimento_ate_evento_ms=-" in linha
    assert "yolo_ms_p95=-" in linha
    assert _campo(linha, "tempo_ocioso_ms") == "500.0"


def test_flag_desligada_nao_mede_estado():
    detection_metrics.configure(False, 30)
    detection_metrics.record_gate(1, "ocioso")
    detection_metrics.note_gate_aberto(1)
    detection_metrics.note_pessoa_confirmada(1)
    detection_metrics.configure(True, 30)
    linhas = detection_metrics.collect_lines(30)
    assert all(not linha.startswith("[METRICS] camera=") for linha in linhas)


class _Caixa:
    def __init__(self, cls_id, conf):
        self.cls = np.array([cls_id])
        self.conf = np.array([conf], dtype=float)
        self.xyxy = [np.array([1, 1, 6, 6], dtype=float)]


def _pessoa(gate, generation):
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = lambda frame, device=None, verbose=False: [types.SimpleNamespace(boxes=[])]
    session = {
        "generation": generation,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": gate,
        "gate_lock": threading.Lock(),
    }
    return person, session


def _pedido(session, gate, generation, camera_id, zonas=None):
    return types.SimpleNamespace(
        camera_id=camera_id,
        generation=generation,
        frame=np.zeros((8, 8, 3), np.uint8),
        session=session,
        captured_at=0.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=lambda *_args: None,
        zonas=zonas or [],
        modo="ambos",
        should_continue=lambda: True,
        gate=gate,
        gate_lock=session["gate_lock"],
        queue_s=0.0,
    )


def test_geracao_antiga_nao_contamina_a_confirmacao(monkeypatch):
    agora = _relogio(monkeypatch)
    gate = novo_gate()
    registrar_movimento(gate)
    person, session = _pessoa(gate, 2)
    agora["t"] = 10.0
    detection_metrics.note_gate_aberto(7)
    detection_metrics.descartar_confirmacao_pendente(7)
    agora["t"] = 12.0
    detection_metrics.note_gate_aberto(7)
    detection_metrics.record_gate(7, "verificando")
    resultado = types.SimpleNamespace(boxes=[_Caixa(0, 0.95)])
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 0, "y": 0},
                {"x": 100, "y": 0},
                {"x": 100, "y": 100},
                {"x": 0, "y": 100},
            ]
        },
    }
    person._handle_detection(_pedido(session, gate, 1, 7, zonas=[zona]), resultado, 0.0, 0.01)
    assert gate["motion_pending_verify"] is True
    agora["t"] = 12.4
    person._handle_detection(_pedido(session, gate, 2, 7, zonas=[zona]), resultado, 0.0, 0.01)
    assert gate["motion_pending_verify"] is False
    assert gate["yolo_ligado"] is True
    linha = _linha(7)
    assert _campo(linha, "tempo_confirmacao_pessoa_ms") == "400.0"
