#!/usr/bin/env python3
"""Leitura opcional do banco de REFERENCIA (nunca producao sem URL explicita)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "reference_camera.json"

FRANQ = "2025050602383727046281876"
CLIENTE_NOME = "%MALETA%DEMONSTRAÇÃO%VETTI%"
CAMERA_NOME = "%Entrada Principal%"


def main() -> int:
    url = os.getenv("STRESS_REF_DATABASE_URL", "").strip()
    if not url:
        print(
            "STRESS_REF_DATABASE_URL nao definido — copie data/reference_camera.template.json "
            "para data/reference_camera.json e ajuste manualmente.",
            file=sys.stderr,
        )
        return 1
    if "prod" in url.lower() and os.getenv("STRESS_REF_ALLOW_PROD") != "1":
        print("Leitura de URL marcada como prod bloqueada. Defina STRESS_REF_ALLOW_PROD=1 se autorizado.", file=sys.stderr)
        return 2

    sql_camera = """
SELECT c.id, c.nome, c.id_franqueado, c.id_cliente, c.canal, c.setor,
       c.confianca_min, c.cooldown_seg, c.deteccao_humano, c.captura_analitico,
       c.evento_grava_foto, c.evento_grava_video, c.modo_deteccao, c.somente_armado,
       c.id_dispositivo, c.rtsp_url_sec
FROM vis_camera c
WHERE c.id_franqueado = %s
  AND (c.nome ILIKE %s OR c.canal = '2')
ORDER BY c.id
"""
    sql_cliente = """
SELECT id, nome FROM vis_cliente
WHERE id_franqueado = %s AND nome ILIKE %s
LIMIT 5
"""

    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(sql_cliente, (FRANQ, CLIENTE_NOME))
        clientes = [{"id": r[0], "nome": r[1]} for r in cur.fetchall()]
        cur.execute(sql_camera, (FRANQ, CAMERA_NOME))
        cols = [d.name for d in cur.description]
        cameras = [dict(zip(cols, row)) for row in cur.fetchall()]

        areas = []
        if cameras:
            cam_id = cameras[0]["id"]
            cur.execute(
                """
SELECT nome, poligono_json FROM vis_camera_area
WHERE vis_camera_id = %s AND ativo = TRUE ORDER BY id LIMIT 1
""",
                (cam_id,),
            )
            row = cur.fetchone()
            if row:
                areas.append({"nome": row[0], "poligono_json": row[1]})

    payload = {
        "franqueado_cadastro": FRANQ,
        "clientes_encontrados": clientes,
        "cameras_candidatas": cameras,
        "nota": "id_cliente na UI pode diferir de id_cliente em vis_camera — use clientes_encontrados.",
        "area_referencia": areas[0] if areas else None,
    }
    OUT.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"Salvo em {OUT}")
    print(json.dumps(payload, indent=2, default=str)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())