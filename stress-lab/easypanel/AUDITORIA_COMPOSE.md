# Auditoria Docker Compose — Stress Lab

Referência: `docker-compose.yml` (dev local) e `docker-compose.easypanel.yml` (VPS).

## Serviços

| Serviço | Imagem / build | Persistência | Portas dev | EasyPanel |
|---------|----------------|--------------|------------|-----------|
| `stress-postgres` | postgres:16-alpine | volume `stress_pg` | 55432 | só rede interna |
| `stress-redis` | redis:7-alpine | efêmera (sem AOF) | 56379 | interna |
| `stress-minio` | minio | volume `stress_minio` | 59000/59001 | interna |
| `stress-minio-init` | mc | — | — | one-shot |
| `stress-mediamtx` | mediamtx+ffmpeg | config ro | 58554/99997 | interna |
| `stress-api` | build `api/Dockerfile` | dashboard embutido | 58080 | domínio → 8080 |
| `stress-collector` | build collector | docker.sock ro | — | profile metrics |
| `confvision-worker-stress` | build `../confvision` | capture vol + yolo ro | — | profile worker |
| `stress-emergency-cli` | mesma API image | — | — | profile tools |
| `stress-prod-watch` | scripts/Dockerfile.prod-watch | volume log | — | profile prod-watch |
| `stress-lab-tools` | scripts/Dockerfile.lab-tools | videos ro | — | profile load |

## Correções aplicadas (vs. compose inicial)

1. **API build context** = raiz `stress-lab/` (inclui `control/` e `dashboard/`).
2. **Worker build** = `../confvision/Dockerfile` (não raiz do repo sem Dockerfile).
3. **EasyPanel** remove bind de portas administrativas no host.
4. **Worker** `restart: no` no EasyPanel para evitar loop sob stress.

## Compatibilidade EasyPanel

- Compose v2+ com `name:` e volumes nomeados explícitos.
- Serviço HTTP único para publish: `stress-api`.
- Secrets via Environment do projeto (não commitar `.env` com senhas).
- Profiles para não subir worker/carga no primeiro `up`.

## Dependências externas ao compose

- Arquivo `yolov8n.pt` no host (`STRESS_YOLO_WEIGHTS`).
- Vídeo MP4 em `videos/`.
- Socket Docker no host para collector (opcional).