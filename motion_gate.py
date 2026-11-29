"""Gate de movimento por camera. As regras sao as que ja estavam em detector.py.

ocioso: YOLO desligado.
verificando: movimento abriu o gate e a primeira inferencia ainda nao voltou.
acompanhando: uma inferencia ja confirmou pessoa.
"""

from __future__ import annotations


def novo_gate() -> dict:
    return {
        "yolo_ligado": False,
        "motion_pending_verify": False,
        "miss_streak": 0,
    }


def nome_estado(gate: dict, motion_ligado: bool) -> str:
    if not motion_ligado:
        return "desligado"
    if not gate["yolo_ligado"]:
        return "ocioso"
    if gate["motion_pending_verify"]:
        return "verificando"
    return "acompanhando"


def gate_aberto(gate: dict) -> bool:
    return bool(gate["yolo_ligado"])


def registrar_movimento(gate: dict) -> bool:
    """Abre o gate so quando estava ocioso. Nao mexe no acompanhamento."""
    if gate["yolo_ligado"]:
        return False
    gate["yolo_ligado"] = True
    gate["motion_pending_verify"] = True
    gate["miss_streak"] = 0
    return True


def aplicar_resultado(gate: dict, pessoa_confirmada: bool, miss_frames: int, motion_ligado: bool) -> None:
    if not motion_ligado:
        return
    if pessoa_confirmada:
        gate["motion_pending_verify"] = False
        gate["miss_streak"] = 0
        return
    if gate["motion_pending_verify"]:
        gate["yolo_ligado"] = False
        gate["motion_pending_verify"] = False
        gate["miss_streak"] = 0
        return
    gate["miss_streak"] += 1
    if gate["miss_streak"] >= max(1, int(miss_frames)):
        gate["yolo_ligado"] = False
        gate["miss_streak"] = 0
