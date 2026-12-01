# ConfVision Stress Lab — Arquitetura

Ambiente **isolado** que executa o worker ConfVision real (`main.py`) contra API, Redis, MediaMTX, Postgres e armazenamento local de teste.

## Componentes

| Componente | Função | Porta (host) |
|------------|--------|----------------|
| `stress-postgres` | `vis_camera`, `vis_camera_area`, `vis_evento` de teste | 55432 |
| `stress-redis` | Fila de eventos + cache config | 56379 |
| `stress_lab_storage` | Volume `/data/stress-lab` (snapshots, clips, reports) | — |
| `stress-mediamtx` | RTSP por câmera (`stress/camNNNN`) | 58554 |
| `stress-api` | API mínima compatível com worker (`/vis_*`) + painel | 58080 |
| `stress-publishers` | FFmpeg em loop → RTSP (sobe com perfil de carga) | — |
| `confvision-worker-stress` | Worker real (imagem do repo), **profile manual** | — |
| `stress-collector` | Métricas 5s → Postgres `stress_metrics` | — |

## Fluxo de dados

```text
FFmpeg (vídeo com pessoas) → MediaMTX path stress/camNNNN
       ↓ RTSP
Worker thread/câmera → MOG2 → Motion Gate → YOLO → EventQueue (Redis)
       ↓
capture_workers → processar_deteccao → API teste + storage local + FFmpeg clip
```

## Isolamento

- IDs de câmera de teste: `900000 + seq` (nunca IDs de produção).
- `id_franqueado` / cliente: prefixo `STRESS_`.
- `WORKER_ID=stress-worker-lab`.
- `TERMINAL_NOTIFY_ENABLED=false`.
- Sem conexão obrigatória ao Postgres de produção (`fetch_reference_camera.py` só com `STRESS_REF_DATABASE_URL` explícito).

## O que **não** é mockado

- `detector.py`, `motion_gate.py`, `event_capture.py`, `capture_workers.py`, YOLO, FFmpeg de captura.

## O que é substituído no lab

- API ConfCam/Xano → `stress-lab/api` (mesmos paths usados pelo worker).
- Contabo → volume local + URLs servidas por `stress-api` (`/storage/...`).
- Streams reais → loops FFmpeg licenciados em `stress-lab/videos/`.

## Limites

- `MAX_CAMERAS` do worker: sobrescrito por `STRESS_MAX_CAMERAS` no `worker.stress.env` (produção permanece 50).
- Carga progressiva: comando `load_controller.py` — **não** inicia sozinho no `docker compose up`.

## EasyPanel

Stack paralela em `docker-compose.easypanel.yml`:

```text
[Domínio HTTPS] → stress-api (painel + API teste)
                      ↓
    Postgres/Redis FoxPro | volume storage | stress-mediamtx
                      ↓ (profile worker)
              confvision-worker-stress (build ../confvision)
```

- Rede dedicada `confvision-stress-internal`.
- Emergência via API/`control.lab_control` — **não** depende do worker.
- Monitor opcional `stress-prod-watch` (HTTP GET em produção, read-only).
- Detalhes: [easypanel/DEPLOY_EASYPANEL.md](./easypanel/DEPLOY_EASYPANEL.md).

## Referência câmera #2 (MALETA VETTI)

Confirmar em produção (somente leitura, com autorização):

```sql
SELECT c.id, c.nome, c.id_franqueado, c.id_cliente, c.canal, c.deteccao_humano,
       c.captura_analitico, c.confianca_min, c.cooldown_seg, c.modo_deteccao,
       c.worker_id, c.rtsp_url_sec
FROM vis_camera c
WHERE c.id_franqueado = '2025050602383727046281876'
ORDER BY c.id;
```

Cliente na UI pode ser `id_cliente` distinto de `2025050602485569286470534` — cruzar com cadastro cliente pelo nome.