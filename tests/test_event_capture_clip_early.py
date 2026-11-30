"""Captura antecipada de clip (YOLO + foto + video) em processar_deteccao."""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import pytest

import capture
import event_capture
from config import CLIP_DURACAO_SEG


def _camera():
    return {
        "id": 6,
        "id_franqueado": 1,
        "evento_grava_foto": True,
        "evento_grava_video": True,
        "rtsp_path": "cam6",
    }


def _jpeg(tmp_path: Path) -> Path:
    p = tmp_path / "detect.jpg"
    p.write_bytes(b"\xff\xd8\xfffakejpeg")
    return p


def _future_url(url: str) -> Future:
    fut: Future = Future()
    fut.set_result(url)
    return fut


@pytest.fixture
def capture_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(capture, "CAPTURE_DIR", str(tmp_path))


def _mock_clip_ok(rtsp, clip_path, duration_sec=None, camera_id=None):
    dest = Path(clip_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"mp4")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}


def _run_yolo_path(camera, jpeg: Path, **patches):
    """Executa processar_deteccao com mocks padrao; patches sobrescrevem."""
    defaults = {
        "is_camera_active": lambda *_: True,
        "rtsp_url_for_camera": lambda *_: "rtsp://test/cam6",
        "create_evento": lambda *a, **k: {"id": 42, "dados": {"id": 42}},
        "evento_id_from_response": lambda e: e.get("id") or (e.get("dados") or {}).get("id"),
        "is_edge_evento": lambda *_: False,
        "start_clip_capture": _mock_clip_ok,
        "submit_upload": lambda path, key, mime: _future_url(f"https://s3/{Path(path).name}"),
        "finalizar_evento": lambda *a, **k: None,
        "put_evento": lambda *a, **k: None,
        "submit_terminal_notify": lambda *a, **k: None,
    }
    defaults.update(patches)
    with patch.multiple("event_capture", **defaults):
        event_capture.processar_deteccao(camera, 0.9, snapshot_source=str(jpeg))


def test_clip_inicia_antes_de_create_evento(capture_tmp, tmp_path):
  calls: list[str] = []

  def clip_first(*_a, **_k):
    calls.append("clip")
    dest = Path(_a[1])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"mp4")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  def create_after(*_a, **_k):
    calls.append("create_evento")
    return {"id": 7}

  _run_yolo_path(
    _camera(),
    _jpeg(tmp_path),
    start_clip_capture=clip_first,
    create_evento=create_after,
  )
  assert calls.index("clip") < calls.index("create_evento")


def test_api_lenta_nao_atrasa_inicio_gravação(capture_tmp, tmp_path):
  t0 = time.monotonic()
  clip_at: float | None = None
  create_done: float | None = None

  def slow_create(*_a, **_k):
    nonlocal create_done
    time.sleep(0.25)
    create_done = time.monotonic()
    return {"id": 8}

  def mark_clip(*_a, **_k):
    nonlocal clip_at
    clip_at = time.monotonic()
    dest = Path(_a[1])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"mp4")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  _run_yolo_path(_camera(), _jpeg(tmp_path), create_evento=slow_create, start_clip_capture=mark_clip)

  assert clip_at is not None and create_done is not None
  assert clip_at - t0 < 0.15
  assert create_done - t0 >= 0.24


def test_foto_e_video_independentes_clip_falha(capture_tmp, tmp_path):
  finalized = {}

  def failing_clip(*_a, **_k):
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {"clip": RuntimeError("ffmpeg caiu")}

  def cap_finalizar(evento_id, **kwargs):
    finalized.update(kwargs)
    finalized["evento_id"] = evento_id

  _run_yolo_path(
    _camera(),
    _jpeg(tmp_path),
    start_clip_capture=failing_clip,
    finalizar_evento=cap_finalizar,
  )
  assert finalized.get("snapshot_url")
  assert finalized.get("video_url") is None
  assert finalized.get("clip_count") == 0


def test_ambas_urls_mesmo_evento(capture_tmp, tmp_path):
  finalized = {}

  def ok_clip(rtsp, clip_path, duration_sec=None, camera_id=None):
    dest = Path(clip_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"mp4data")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  def cap_finalizar(evento_id, snapshot_url=None, video_url=None, **kwargs):
    finalized["evento_id"] = evento_id
    finalized["snapshot_url"] = snapshot_url
    finalized["video_url"] = video_url
    finalized["clip_count"] = kwargs.get("clip_count")

  _run_yolo_path(_camera(), _jpeg(tmp_path), start_clip_capture=ok_clip, finalizar_evento=cap_finalizar)

  assert finalized["evento_id"] == 42
  assert finalized["snapshot_url"] == "https://s3/snapshot.jpg"
  assert finalized["video_url"] == "https://s3/clip_001.mp4"
  assert finalized["clip_count"] == 1


def test_falha_upload_video_nao_impede_foto(capture_tmp, tmp_path):
  uploads = 0

  def upload(path, key, mime):
    nonlocal uploads
    uploads += 1
    if "clip" in str(path):
      fut: Future = Future()
      fut.set_exception(RuntimeError("s3 clip"))
      return fut
    return _future_url("https://s3/snapshot.jpg")

  finalized = {}

  def ok_clip(*_a, **_k):
    dest = Path(_a[1])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"mp4")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  _run_yolo_path(
    _camera(),
    _jpeg(tmp_path),
    start_clip_capture=ok_clip,
    submit_upload=upload,
    finalizar_evento=lambda eid, **kw: finalized.update(kw),
  )
  assert uploads >= 2
  assert finalized.get("snapshot_url")


def test_create_evento_falha_limpa_temp_e_libera_lock(capture_tmp, tmp_path):
  pending_made: list[Path] = []
  cancel_called = []

  def clip_to_pending(rtsp, clip_path, duration_sec=None, camera_id=None):
    p = Path(clip_path)
    pending_made.append(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"partial")
    ev = threading.Event()

    def work():
      ev.wait(3)

    t = threading.Thread(target=work)
    t.start()
    return t, {}

  def boom(*_a, **_k):
    raise RuntimeError("api 503")

  def cancel(cid):
    cancel_called.append(cid)

  with patch.multiple(
    "event_capture",
    is_camera_active=lambda *_: True,
    rtsp_url_for_camera=lambda *_: "rtsp://test",
    create_evento=boom,
    start_clip_capture=clip_to_pending,
    cancel_camera_captures=cancel,
    evento_id_from_response=lambda e: e.get("id"),
    is_edge_evento=lambda *_: False,
    submit_terminal_notify=lambda *_: None,
    put_evento=lambda *_: None,
  ):
    event_capture.processar_deteccao(_camera(), 0.8, snapshot_source=str(_jpeg(tmp_path)))

  assert cancel_called == [6]
  for p in pending_made:
    assert not p.exists()
  assert capture.try_iniciar_captura(6) is True
  capture.finalizar_captura(6)


def test_duracao_clip_preservada(capture_tmp, tmp_path):
  durations: list[int | None] = []

  def clip(rtsp, clip_path, duration_sec=None, camera_id=None):
    durations.append(duration_sec)
    dest = Path(clip_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"x")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  _run_yolo_path(_camera(), _jpeg(tmp_path), start_clip_capture=clip)
  assert durations == [CLIP_DURACAO_SEG]


def test_promove_clip_temp_para_pasta_evento(capture_tmp, tmp_path):
  seen_pending: list[Path] = []
  upload_paths: list[str] = []

  def clip(rtsp, clip_path, duration_sec=None, camera_id=None):
    p = Path(clip_path)
    seen_pending.append(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"videodata")
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    return t, {}

  def upload(path, key, mime):
    upload_paths.append(str(path))
    return _future_url(f"https://s3/{Path(path).name}")

  _run_yolo_path(_camera(), _jpeg(tmp_path), start_clip_capture=clip, submit_upload=upload)

  assert seen_pending and seen_pending[0].parts[-2] == "pending"
  assert not any(p.exists() for p in seen_pending)
  assert any(p.endswith("42\\clip_001.mp4") or p.endswith("42/clip_001.mp4") for p in upload_paths)


def test_helpers_pending_e_promote(capture_tmp, tmp_path):
  p = capture.pending_clip_path(9)
  assert "pending" in p.parts
  p.write_bytes(b"tmp")
  final = tmp_path / "ev" / "clip_001.mp4"
  capture.promote_clip_to_evento(p, final)
  assert final.read_bytes() == b"tmp"
  assert not p.exists()
  capture.discard_pending_clip(None)
  capture.discard_pending_clip(final)
  assert not final.exists()