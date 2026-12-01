# Validação do laboratório (checklist)

Execute após subir a infra. **Não** inicia carga progressiva automaticamente.

## Pré-requisitos

- [ ] Docker Desktop / engine ativo
- [ ] `yolov8n.pt` na raiz do repo ConfVision (montado no worker)
- [ ] Vídeo MP4 em `videos/` (licenciado)
- [ ] `data/reference_camera.json` (cópia do template ou `fetch_reference_camera.py`)

## Passos

1. `.\scripts\start_lab.ps1`
2. Aguardar health Postgres/Redis (`docker compose ps`)
3. `python scripts/generate_cameras.py --count 10 --enable 4`
4. `python scripts/publish_streams.py --video videos/SEU.mp4 --count 4`
5. `docker compose --profile metrics up -d stress-collector`
6. `docker compose --profile worker up confvision-worker-stress`
7. Logs: `docker logs -f confvision-worker-stress` — esperar `[SYNC] 4 camera(s)`
8. Painel: http://localhost:58080 — status e filas
9. Após movimento: eventos `teste=true` em `vis_evento` (porta 55432)

## Critérios de lab OK

| Item | Esperado |
|------|----------|
| API `/health` | 200 |
| Worker sync | `active_ids` = câmeras habilitadas |
| RTSP | Sem backoff contínuo em todas as ativas |
| YOLO | Linhas `[METRICS]` com `inferencias` > 0 sob movimento |
| Eventos | `status=pronto` com `snapshot_url` e `video_url` MinIO |
| Isolamento | Nenhum host produção em `XANO_BASE_URL` |

## NÃO validado neste commit

- Carga 100+ câmeras
- Perfis 3–5 por 30–60 min
- Comparação GEX45

Aguardar autorização explícita para `load_controller.py progressive` e etapas 25→300.