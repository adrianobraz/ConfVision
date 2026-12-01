#!/usr/bin/env python3
"""Cria câmeras sintéticas no Postgres do stress lab."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lab_config  # noqa: E402
REF_PATH = ROOT / "data" / "reference_camera.json"
TEMPLATE = ROOT / "data" / "reference_camera.template.json"
BASE_ID = 900_000


def load_reference() -> dict:
    path = REF_PATH if REF_PATH.is_file() else TEMPLATE
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Gerador de câmeras sintéticas ConfVision Stress Lab")
    parser.add_argument("--count", type=int, required=True, help="Quantidade total a cadastrar")
    parser.add_argument("--enable", type=int, default=None, help="Quantas ficam ativas (default: count)")
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--resolution", default="1280x720")
    parser.add_argument(
        "--database-url",
        default=os.getenv("STRESS_DATABASE_URL", "postgresql://stress:stress@localhost:55432/stresslab"),
    )
    args = parser.parse_args()
    if args.count < 1 or args.count > 2000:
        print("count deve estar entre 1 e 2000", file=sys.stderr)
        return 1

    ref = load_reference()
    enable = args.enable if args.enable is not None else args.count
    poly = ref.get("poligono_json")
    if ref.get("area_referencia") and ref["area_referencia"].get("poligono_json"):
        poly = ref["area_referencia"]["poligono_json"]

    id_franq = ref.get("stress_id_franqueado") or "STRESS_FRANQ"
    id_cliente = ref.get("stress_id_cliente") or "STRESS_CLIENT"

    with lab_config.connect(args.database_url) as conn, conn.cursor() as cur:
        for seq in range(1, args.count + 1):
            cam_id = BASE_ID + seq
            path = f"stress/cam{seq:04d}"
            rtsp = f"rtsp://stress-mediamtx:8554/{path}"
            nome = f"TEST_CAMERA_{seq:04d}"
            ativo = seq <= enable
            cur.execute("DELETE FROM vis_camera_area WHERE vis_camera_id = %s", (cam_id,))
            cur.execute("DELETE FROM vis_camera WHERE id = %s", (cam_id,))
            cur.execute(
                """
INSERT INTO vis_camera (
    id, nome, id_franqueado, id_cliente, id_dispositivo, canal, setor,
    rtsp_url_sec, confianca_min, cooldown_seg, somente_armado,
    deteccao_humano, captura_analitico, evento_grava_foto, evento_grava_video,
    modo_deteccao, worker_id, ativo, vis_mediamtx_node_id
) VALUES (
    %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
    TRUE, TRUE, TRUE, TRUE, %s, 'stress-worker-lab', %s, 1
)""",
                (
                    cam_id,
                    nome,
                    id_franq,
                    id_cliente,
                    ref.get("id_dispositivo"),
                    ref.get("canal") or str(seq),
                    ref.get("setor"),
                    rtsp,
                    ref.get("confianca_min", 0.5),
                    ref.get("cooldown_seg", 15),
                    bool(ref.get("somente_armado", False)),
                    ref.get("modo_deteccao", "dentro"),
                    ativo,
                ),
            )
            cur.execute(
                """
INSERT INTO vis_camera_area (vis_camera_id, nome, ativo, poligono_json)
VALUES (%s, %s, TRUE, %s::jsonb)
""",
                (cam_id, "Area stress", json.dumps(poly)),
            )
            cur.execute(
                """
INSERT INTO stress_camera_state (camera_id, path, fps_target, resolution, motion_profile, connected)
VALUES (%s, %s, %s, %s, 'moderate', FALSE)
ON CONFLICT (camera_id) DO UPDATE SET
  path=EXCLUDED.path, fps_target=EXCLUDED.fps_target, resolution=EXCLUDED.resolution
""",
                (cam_id, path, args.fps, args.resolution),
            )

        cur.execute(
            """
UPDATE stress_lab_control SET
  cameras_enabled = %s,
  max_cameras_lab = GREATEST(max_cameras_lab, %s),
  updated_at = NOW()
WHERE id = 1
""",
            (enable, args.count),
        )
        conn.commit()

    print(f"Criadas {args.count} câmeras (ids {BASE_ID+1}..{BASE_ID+args.count}), ativas={enable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())