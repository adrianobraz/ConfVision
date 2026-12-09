"""Contador de bytes do Guard. Sem rede e sem MediaMTX."""

import rtmp_online as ro
from rtmp_token import chave_rtmp, stream_path_from_chave

SECRET = "teste-bytes-guard"


def _path(camera_id: int) -> str:
    return stream_path_from_chave(chave_rtmp(camera_id, secret=SECRET))


def _item(name: str, **extra) -> dict:
    base = {
        "name": name,
        "online": True,
        "onlineTime": "2026-12-09T18:00:00Z",
        "tracks": ["H264"],
        "readers": [{"type": "hlsMuxer"}],
    }
    base.update(extra)
    return base


def _api(monkeypatch, items, conns=None):
    monkeypatch.setenv("RTMP_PUBLISH_SECRET", SECRET)

    def fake(path, timeout=5.0):
        if str(path).startswith("/v3/paths/list"):
            return {"items": items}
        if str(path).startswith("/v3/rtmpconns/list"):
            return {"items": conns or []}
        return None

    monkeypatch.setattr(ro, "_api_get", fake)


def _pub(path: str, ip: str) -> dict:
    return {"state": "publish", "path": path, "remoteAddr": ip + ":12345"}


def test_publicacao_com_contador(monkeypatch):
    path = _path(43)
    _api(monkeypatch, [_item(path, inboundBytes=250000)], [_pub(path, "45.235.186.208")])
    resp = ro.listar_online()
    assert resp["status"] == "ok"
    assert resp["fonte"] == "mediamtx-api"
    assert resp["total"] == 1
    item = resp["dados"][0]
    assert item["path"] == path
    assert item["camera_id"] == 43
    assert item["bytes_recebidos"] == 250000
    assert item["ip"] == "45.235.186.208"
    assert item["online_desde"] == "2026-12-09T18:00:00Z"
    assert item["tracks"] == ["H264"]
    assert item["leitores"] == 1


def test_publicacao_sem_contador_nao_vira_zero(monkeypatch):
    path = _path(43)
    _api(monkeypatch, [_item(path)], [_pub(path, "45.235.186.208")])
    item = ro.listar_online()["dados"][0]
    assert "bytes_recebidos" in item
    assert item["bytes_recebidos"] is None
    assert item["tracks"] == ["H264"]
    assert item["leitores"] == 1


def test_bytes_received_legado(monkeypatch):
    path = _path(43)
    _api(monkeypatch, [_item(path, bytesReceived=800)], [_pub(path, "10.0.0.8")])
    assert ro.listar_online()["dados"][0]["bytes_recebidos"] == 800


def test_inbound_bytes_tem_prioridade(monkeypatch):
    path = _path(43)
    _api(
        monkeypatch,
        [_item(path, inboundBytes=10, bytesReceived=99)],
        [_pub(path, "10.0.0.8")],
    )
    assert ro.listar_online()["dados"][0]["bytes_recebidos"] == 10


def test_zero_real_permanece_zero(monkeypatch):
    path = _path(43)
    _api(monkeypatch, [_item(path, inboundBytes=0)], [_pub(path, "10.0.0.8")])
    assert ro.listar_online()["dados"][0]["bytes_recebidos"] == 0


def test_duas_consultas_com_aumento(monkeypatch):
    path = _path(43)
    estado = {"n": 1000}

    def fake(api_path, timeout=5.0):
        if str(api_path).startswith("/v3/paths/list"):
            return {"items": [_item(path, inboundBytes=estado["n"])]}
        return {"items": [_pub(path, "45.235.186.208")]}

    monkeypatch.setenv("RTMP_PUBLISH_SECRET", SECRET)
    monkeypatch.setattr(ro, "_api_get", fake)
    antes = ro.listar_online()
    estado["n"] = 4500
    depois = ro.listar_online()
    assert antes["dados"][0]["bytes_recebidos"] == 1000
    assert depois["dados"][0]["bytes_recebidos"] == 4500
    assert depois["dados"][0]["path"] == antes["dados"][0]["path"]


def test_duas_consultas_sem_aumento(monkeypatch):
    path = _path(52)
    _api(monkeypatch, [_item(path, inboundBytes=3200)], [_pub(path, "168.205.42.24")])
    primeira = ro.listar_online()["dados"][0]["bytes_recebidos"]
    segunda = ro.listar_online()["dados"][0]["bytes_recebidos"]
    assert primeira == 3200
    assert segunda == 3200


def test_cameras_com_contadores_independentes(monkeypatch):
    path_a = _path(43)
    path_b = _path(53)
    _api(
        monkeypatch,
        [
            _item(path_a, inboundBytes=111),
            _item(path_b, inboundBytes=9999),
        ],
        [_pub(path_a, "45.235.186.208"), _pub(path_b, "168.205.42.24")],
    )
    por_camera = {item["camera_id"]: item for item in ro.listar_online()["dados"]}
    assert por_camera[43]["bytes_recebidos"] == 111
    assert por_camera[43]["ip"] == "45.235.186.208"
    assert por_camera[53]["bytes_recebidos"] == 9999
    assert por_camera[53]["ip"] == "168.205.42.24"


def test_camera_sem_publicacao_nao_entra(monkeypatch):
    publicada = _path(43)
    offline = _path(40)
    _api(
        monkeypatch,
        [
            _item(publicada, inboundBytes=500),
            _item(offline, online=False, inboundBytes=8000),
        ],
        [_pub(publicada, "45.235.186.208")],
    )
    dados = ro.listar_online()["dados"]
    ids = [item["camera_id"] for item in dados]
    assert ids == [43]
    assert dados[0]["bytes_recebidos"] == 500


def test_preserva_campos_antigos(monkeypatch):
    path = _path(54)
    _api(monkeypatch, [_item(path, inboundBytes=42)], [_pub(path, "45.235.186.208")])
    resp = ro.listar_online()
    assert set(resp.keys()) >= {"status", "dados", "fonte", "total"}
    item = resp["dados"][0]
    assert set(item.keys()) >= {
        "path",
        "path_label",
        "camera_id",
        "id_franqueado_sufixo",
        "legado",
        "ip",
        "online_desde",
        "tracks",
        "leitores",
        "bytes_recebidos",
    }
