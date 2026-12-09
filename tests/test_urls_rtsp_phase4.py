"""rtsp_pull online usa o RTSP interno do MediaMTX; offline continua na origem."""

import os

os.environ.setdefault("RTMP_PUBLISH_SECRET", "teste-salt-confvision")

from urls import rtsp_url_for_camera


def test_rtsp_pull_online_usa_mtx_interno():
    cam = {
        "id": 34,
        "fonte_ingresso": "rtsp_pull",
        "status": "online",
        "rtsp_url_sec": "rtsp://nvr.example/stream",
        "mediamtx_rtsp_base": "rtsp://mtx.internal:8554",
    }
    url = rtsp_url_for_camera(cam)
    assert url.startswith("rtsp://mtx.internal:8554/cam/")
    assert "nvr.example" not in url


def test_rtsp_pull_offline_usa_origem_cliente():
    cam = {
        "id": 34,
        "fonte_ingresso": "rtsp_pull",
        "status": "offline",
        "rtsp_url_sec": "rtsp://nvr.example/stream",
        "mediamtx_rtsp_base": "rtsp://mtx.internal:8554",
    }
    url = rtsp_url_for_camera(cam)
    assert url == "rtsp://nvr.example/stream"


def test_rtmp_push_inalterado():
    cam = {
        "id": 7,
        "fonte_ingresso": "rtmp_push",
        "status": "online",
        "rtsp_url_sec": "",
        "mediamtx_rtsp_base": "rtsp://mtx.internal:8554",
    }
    url = rtsp_url_for_camera(cam)
    assert url.startswith("rtsp://mtx.internal:8554/cam/")
