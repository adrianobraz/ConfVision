"""Detecção barata de movimento (MOG2) — gate antes do YOLO analítico."""

from __future__ import annotations

import time

import cv2
import numpy as np

from area_utils import parse_poligono
from config import (
    MOTION_ANALYSIS_WIDTH,
    MOTION_MIN_AREA,
    MOTION_MOG2_HISTORY,
    MOTION_MOG2_THRESHOLD,
)


def create_motion_detector():
    fgbg = cv2.createBackgroundSubtractorMOG2(
        history=MOTION_MOG2_HISTORY,
        varThreshold=MOTION_MOG2_THRESHOLD,
        detectShadows=False,
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    return fgbg, kernel


def novo_estado_roi() -> dict:
    return {"chave": None, "mask": None, "geracao": 0}


def assinatura_zonas(zonas) -> str:
    partes = []
    for zona in zonas or []:
        poly = None
        if isinstance(zona, dict):
            poly = parse_poligono(zona.get("poligono_json"))
        if not poly:
            partes.append("?")
            continue
        partes.append(
            ";".join(f"{round(float(x), 4)},{round(float(y), 4)}" for x, y in poly)
        )
    return "#".join(partes)


def construir_mascara(zonas, width: int, height: int, margin_pct: float):
    """Mascara uint8 na escala do MOG2. None significa quadro inteiro."""
    try:
        width = int(width)
        height = int(height)
        if width <= 0 or height <= 0 or not zonas:
            return None
        mask = np.zeros((height, width), np.uint8)
        desenhou = False
        for zona in zonas:
            if not isinstance(zona, dict):
                continue
            poly = parse_poligono(zona.get("poligono_json"))
            if not poly or len(poly) < 3:
                continue
            pts = []
            for x, y in poly:
                px = int(round(float(x) / 100.0 * (width - 1)))
                py = int(round(float(y) / 100.0 * (height - 1)))
                pts.append([px, py])
            if len(pts) < 3:
                continue
            cv2.fillPoly(mask, [np.asarray(pts, np.int32)], 255)
            desenhou = True
        if not desenhou:
            return None
        margem = max(0.0, float(margin_pct))
        raio = int(round(margem / 100.0 * width))
        raio = max(0, min(raio, max(width, height)))
        if raio > 0:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (raio * 2 + 1, raio * 2 + 1)
            )
            mask = cv2.dilate(mask, kernel)
        if int(cv2.countNonZero(mask)) <= 0:
            return None
        return mask
    except Exception:
        return None


def atualizar_roi(estado, zonas, width: int, height: int, margin_pct: float) -> bool:
    """True quando a mascara mudou e o subtrator deve ser recriado.

    Em erro a mascara fica vazia. Vazia, no gate, e o quadro inteiro.
    """
    try:
        margem = max(0.0, float(margin_pct))
        chave = (assinatura_zonas(zonas), int(width), int(height), round(margem, 4))
        if estado.get("chave") == chave:
            return False
        estado["chave"] = chave
        estado["mask"] = construir_mascara(zonas, int(width), int(height), margem)
        estado["geracao"] = int(estado.get("geracao") or 0) + 1
        return True
    except Exception:
        estado["chave"] = None
        estado["mask"] = None
        estado["geracao"] = int(estado.get("geracao") or 0) + 1
        return True


def descartar_roi(estado) -> None:
    if not isinstance(estado, dict):
        return
    estado["chave"] = None
    estado["mask"] = None


def _aplicar_roi(small, roi_mask, buffers):
    if roi_mask is None:
        return small
    try:
        if getattr(roi_mask, "ndim", 0) != 2 or roi_mask.shape[:2] != small.shape[:2]:
            return small
        if int(cv2.countNonZero(roi_mask)) <= 0:
            return small
        out = _buffer(buffers, "roi", small.shape, small.dtype)
        if small.ndim == 2:
            cv2.bitwise_and(small, roi_mask, dst=out)
        else:
            cv2.bitwise_and(small, small, mask=roi_mask, dst=out)
        return out
    except Exception:
        return small


def avaliar_movimento(
    frame,
    fgbg,
    kernel,
    buffers,
    roi,
    zonas,
    margin_pct,
    timings=None,
):
    """Decide movimento com a mascara na mesma escala do MOG2.

    Se a mascara mudou, recria o subtrator para ele nao carregar o fundo
    de fora da regiao. O primeiro quadro desse subtrator novo acende a
    imagem inteira: isso abre o gate uma vez, de proposito, para uma
    pessoa que ja esteja na regiao nao ser engolida como fundo.
    """
    height, width = frame.shape[:2]
    target_w, target_h = _analysis_size(width, height)
    if not isinstance(roi, dict):
        roi = novo_estado_roi()
    try:
        mudou = atualizar_roi(roi, zonas, target_w, target_h, margin_pct)
    except Exception:
        roi["chave"] = None
        roi["mask"] = None
        mudou = True
    if fgbg is None or kernel is None or mudou:
        fgbg, kernel = create_motion_detector()
        buffers = {}
    elif buffers is None:
        buffers = {}
    moveu = frame_has_motion(
        frame,
        fgbg,
        kernel,
        buffers=buffers,
        timings=timings,
        roi_mask=roi.get("mask"),
    )
    return moveu, fgbg, kernel, buffers


def mask_has_motion(opened) -> bool:
    """True se algum contorno externo tem area maior que MOTION_MIN_AREA.

    Nao usa a soma dos pixels brancos. O contorno externo inclui buracos,
    entao a area pode passar de 1500 com menos de 1500 pixels brancos.
    """
    contours, _ = cv2.findContours(
        opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    return any(cv2.contourArea(c) > MOTION_MIN_AREA for c in contours)


def _analysis_size(width: int, height: int) -> tuple[int, int]:
    target_w = min(MOTION_ANALYSIS_WIDTH, width)
    target_h = max(1, int(height * target_w / width))
    return target_w, target_h


def _buffer(buffers, key: str, shape, dtype):
    current = None if buffers is None else buffers.get(key)
    if current is None or current.shape != shape or current.dtype != dtype:
        current = np.empty(shape, dtype=dtype)
        if buffers is not None:
            buffers[key] = current
    return current


def _prepare_small(frame, buffers):
    height, width = frame.shape[:2]
    target_w, target_h = _analysis_size(width, height)
    if (
        width == MOTION_ANALYSIS_WIDTH
        and target_w == width
        and target_h == height
    ):
        return frame
    channels = frame.shape[2] if frame.ndim == 3 else 1
    if channels == 1:
        shape = (target_h, target_w)
    else:
        shape = (target_h, target_w, channels)
    small = _buffer(buffers, "small", shape, frame.dtype)
    cv2.resize(frame, (target_w, target_h), dst=small)
    return small


def frame_has_motion(frame, fgbg, kernel, buffers=None, timings=None, roi_mask=None) -> bool:
    measure = timings is not None
    started = time.perf_counter() if measure else 0.0

    mark = time.perf_counter() if measure else 0.0
    small = _prepare_small(frame, buffers)
    small = _aplicar_roi(small, roi_mask, buffers)
    resize_s = (time.perf_counter() - mark) if measure else 0.0

    mark = time.perf_counter() if measure else 0.0
    mask_shape = (small.shape[0], small.shape[1])
    if buffers is None:
        fgmask = fgbg.apply(small)
    else:
        fgmask = _buffer(buffers, "mask", mask_shape, np.uint8)
        fgbg.apply(small, fgmask)
    apply_s = (time.perf_counter() - mark) if measure else 0.0

    mark = time.perf_counter() if measure else 0.0
    _, fgmask = cv2.threshold(fgmask, 200, 255, cv2.THRESH_BINARY, dst=fgmask)
    threshold_s = (time.perf_counter() - mark) if measure else 0.0

    mark = time.perf_counter() if measure else 0.0
    if buffers is None:
        opened = cv2.morphologyEx(fgmask, cv2.MORPH_OPEN, kernel)
    else:
        opened = _buffer(buffers, "opened", fgmask.shape, fgmask.dtype)
        cv2.morphologyEx(fgmask, cv2.MORPH_OPEN, kernel, dst=opened)
    morph_s = (time.perf_counter() - mark) if measure else 0.0

    mark = time.perf_counter() if measure else 0.0
    moved = mask_has_motion(opened)
    contour_s = (time.perf_counter() - mark) if measure else 0.0

    if measure:
        timings["resize_s"] = resize_s
        timings["apply_s"] = apply_s
        timings["threshold_s"] = threshold_s
        timings["morph_s"] = morph_s
        timings["contour_s"] = contour_s
        timings["total_s"] = time.perf_counter() - started
    return moved
