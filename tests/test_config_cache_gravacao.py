"""Testes de gravacao_from_sync_payload e separacao por modalidade nos workers."""

from __future__ import annotations

import sys
from types import ModuleType
from unittest.mock import MagicMock

# config_cache importa redis_client (presente na imagem deploy; pode faltar no branch local)
if "redis_client" not in sys.modules:
    _stub = ModuleType("redis_client")
    _stub.get_redis = MagicMock(return_value=None)
    _stub.redis_available = lambda: False
    sys.modules["redis_client"] = _stub

from config_cache import gravacao_from_sync_payload  # noqa: E402
from sharding import filter_gravacao_cameras  # noqa: E402


def _cam(
    cid: int,
    *,
    continua: bool = False,
    movimento: bool = False,
    timelapse: bool = False,
) -> dict:
    return {
        "id": cid,
        "grava_continua": continua,
        "grava_movimento": movimento,
        "grava_timelapse": timelapse,
    }


def _worker_lists(cameras: list[dict]) -> tuple[list, list, list]:
    cached = gravacao_from_sync_payload({"gravacao": cameras})
    dvr = filter_gravacao_cameras(cached, motion=False)
    motion = filter_gravacao_cameras(cached, motion=True)
    timelapse = filter_gravacao_cameras(cached, timelapse=True)
    return dvr, motion, timelapse


def test_a_lista_completa_tres_modalidades(monkeypatch):
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    payload = {
        "gravacao": [
            _cam(1, continua=True),
            _cam(2, movimento=True),
            _cam(3, timelapse=True),
        ]
    }
    result = gravacao_from_sync_payload(payload)
    assert [c["id"] for c in result] == [1, 2, 3]


def test_b_separacao_por_worker(monkeypatch):
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    cameras = [
        _cam(1, continua=True),
        _cam(2, movimento=True),
        _cam(3, timelapse=True),
    ]
    dvr, motion, tl = _worker_lists(cameras)
    assert [c["id"] for c in dvr] == [1]
    assert [c["id"] for c in motion] == [2]
    assert [c["id"] for c in tl] == [3]


def test_c_sharding_exclui_camera_de_outro_shard(monkeypatch):
    monkeypatch.setattr("sharding.SHARD_MODE", "hash")
    monkeypatch.setattr("sharding.WORKER_SHARD_TOTAL", 2)
    monkeypatch.setattr("sharding.WORKER_SHARD_INDEX", 0)

    cameras = [_cam(10, movimento=True), _cam(11, movimento=True)]
    result = gravacao_from_sync_payload({"gravacao": cameras})
    assert [c["id"] for c in result] == [10]


def test_d_payload_vazio(monkeypatch):
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    assert gravacao_from_sync_payload({}) == []
    assert gravacao_from_sync_payload({"gravacao": []}) == []


def test_e_registros_sem_id(monkeypatch):
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    payload = {
        "gravacao": [
            {"grava_movimento": True},
            _cam(5, movimento=True),
        ]
    }
    result = gravacao_from_sync_payload(payload)
    assert [c["id"] for c in result] == [5]


def test_f_regressao_filtros_worker_inalterados(monkeypatch):
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    raw = [
        _cam(8, continua=True),
        _cam(9, continua=True),
        _cam(10, continua=True),
        _cam(40, movimento=True),
        _cam(43, movimento=True),
        _cam(44, movimento=True),
        _cam(45, movimento=True),
        _cam(51, movimento=True),
    ]
    dvr, motion, tl = _worker_lists(raw)
    assert len(dvr) == 3
    assert len(motion) == 5
    assert len(tl) == 0
    assert {c["id"] for c in dvr} == {8, 9, 10}
    assert {c["id"] for c in motion} == {40, 43, 44, 45, 51}


def test_fase2_cenario_oito_cameras(monkeypatch):
    """Replica contagens medidas na Fase 2 (worker-vps1, 3 contínua + 5 movimento)."""
    monkeypatch.setattr("sharding.shard_enabled", lambda: False)
    gravacao = [
        _cam(8, continua=True),
        _cam(9, continua=True),
        _cam(10, continua=True),
        _cam(40, movimento=True),
        _cam(43, movimento=True),
        _cam(44, movimento=True),
        _cam(45, movimento=True),
        _cam(51, movimento=True),
    ]
    cached = gravacao_from_sync_payload({"gravacao": gravacao})
    assert len(cached) == 8

    dvr = filter_gravacao_cameras(cached, motion=False)
    motion = filter_gravacao_cameras(cached, motion=True)
    timelapse = filter_gravacao_cameras(cached, timelapse=True)

    assert len(dvr) == 3
    assert len(motion) == 5
    assert len(timelapse) == 0