# Stress Lab no EasyPanel (VPS)

Projeto **separado** do ConfVision de produção. Usa `docker-compose.easypanel.yml` na pasta `stress-lab/`.

## Compatibilidade EasyPanel

| Item | Decisão |
|------|---------|
| Modelo | Um **projeto Compose** dedicado (`confvision-stress-lab`) |
| Rede | `confvision-stress-internal` — serviços falam só entre si |
| Exposição pública | Somente `stress-api:8080` via domínio do EasyPanel |
| Postgres / Redis | Serviços **existentes** (`foxpro_visionpsql`, `foxpro_visionredis`) — ver [EXTERNAL_DATASTORE.md](./EXTERNAL_DATASTORE.md) |
| Armazenamento | Volume `confvision-stress-lab-storage` → `/data/stress-lab` (ver [STORAGE_LOCAL.md](./STORAGE_LOCAL.md)) |
| MediaMTX | `expose` interno — **sem** porta publicada no host |
| Worker produção | **Outro** projeto EasyPanel — não alterar |

## Pré-requisitos na VPS

1. Projeto Git (branch com `stress-lab/`) — exemplo: `adrianobraz/ConfVision`.
2. Build path no EasyPanel: **`stress-lab`** (raiz do compose).
3. Compose file: **`docker-compose.easypanel.yml`**.
4. Arquivo de pesos YOLO na VPS (ex.: `/data/confvision/yolov8n.pt`) — variável `STRESS_YOLO_WEIGHTS`.
5. Vídeo MP4 licenciado em `stress-lab/videos/` (já há sample Intel).
6. CPU/RAM reservados para o lab **sem** roubar limite do worker de produção (ajuste `STRESS_*_MEM` / `STRESS_*_CPU`).

## Variáveis obrigatórias (ambiente do projeto)

Copiar de [`env/stack.env.example`](./env/stack.env.example) para o painel de Environment do EasyPanel.

| Variável | Uso |
|----------|-----|
| `STRESS_DATABASE_URL` | Postgres FoxPro (`psql_visionfox`, schema `cv_stress`) |
| `STRESS_REDIS_URL` | Redis FoxPro (prefixo `cv_stress:`) |
| `STRESS_DB_SCHEMA` / `STRESS_REDIS_PREFIX` | Isolamento (defaults documentados) |
| `STRESS_STORAGE_*` | Armazenamento local (sem MinIO) |
| `STRESS_API_KEY` | Header `X-Vis-Worker-Key` para o worker de teste |
| `STRESS_PANEL_TOKEN` | Painel + rotas `/api/stress/control/*` |
| `STRESS_YOLO_WEIGHTS` | Caminho no host do `yolov8n.pt` |
| `STRESS_WORKER_ENV_FILE` | Opcional; default `./env/worker.stress.env` |

## Cadastro no EasyPanel (passo a passo)

1. **Novo projeto** → nome sugerido: `confvision-stress-lab`.
2. **Fonte**: repositório Git, branch estável, **diretório raiz do serviço** = `stress-lab`.
3. **Tipo**: Docker Compose → arquivo `docker-compose.easypanel.yml`.
4. **Environment**: colar variáveis do `stack.env.example` (trocar senhas).
5. **Serviço publicado**:
   - App/domínio apontando para container **`stress-api`**, porta **8080**.
   - Ativar **autenticação** do proxy (Basic Auth ou middleware) **além** de `STRESS_PANEL_TOKEN` nos botões.
6. **Volumes**: `confvision-stress-lab-storage` (mídia de teste), `confvision-stress-capture` (temporário do worker).
7. **Primeiro deploy** (esta etapa): subir **sem** profiles `worker`, `load`, `metrics` (só infra + API).

### Ordem de subida (sem carga)

```bash
# No host (SSH), após deploy EasyPanel da base:
docker compose -f docker-compose.easypanel.yml --profile init run --rm stress-schema-init
docker compose -f docker-compose.easypanel.yml up -d stress-mediamtx stress-api
```

Profiles opcionais (somente após checklist de segurança):

| Profile | Serviço | Quando |
|---------|---------|--------|
| `metrics` | `stress-collector` | Precisa `docker.sock` (métricas CPU/RAM do worker) |
| `worker` | `confvision-worker-stress` | Após publishers e `generate_cameras` |
| `prod-watch` | `stress-prod-watch` | Monitor HTTP read-only da produção |
| `tools` | `stress-emergency-cli` | One-shot emergência (sem worker) |
| `load` | `stress-lab-tools` | Publishers / load_controller (manual) |

## Limites CPU/RAM (padrão no compose)

Ajustáveis por env no compose:

| Serviço | Env memória | Env CPU |
|---------|-------------|---------|
| MediaMTX | `STRESS_MTX_MEM` | `STRESS_MTX_CPU` |
| API | `STRESS_API_MEM` | `STRESS_API_CPU` |
| Worker stress | `STRESS_WORKER_MEM` | `STRESS_WORKER_CPU` |
| Collector | `STRESS_COLLECTOR_MEM` | `STRESS_COLLECTOR_CPU` |

Worker `restart: "no"` — não religa sozinho após falha (controle manual).

## Comunicação entre containers

```text
stress-api ──► foxpro_visionpsql (schema cv_stress) / foxpro_visionredis (prefixo cv_stress:)
confvision-worker-stress ──► stress-api, redis FoxPro, mediamtx, volume /data/stress-lab
stress-collector ──► API + docker.sock (stats do worker)
FFmpeg (lab-tools) ──► rtsp://stress-mediamtx:8554/stress/camNNNN
```

## Monitoramento de produção (degradação)

Serviço opcional `stress-prod-watch` — **somente GET HTTP** em URLs configuradas:

```env
STRESS_PROD_WATCH_URLS=https://vision.confmonit2.com.br/health,https://...
STRESS_PROD_WATCH_INTERVAL_SEC=60
```

Não conecta em Postgres/Redis de produção. Logs em volume `confvision-stress-prod-watch`.

## Emergência independente do worker

1. **Painel**: `POST /api/stress/control/emergency` + header `X-Stress-Panel-Token`.
2. **CLI** (API ainda no ar):

```bash
docker compose -f docker-compose.easypanel.yml run --rm --no-deps \
  stress-emergency-cli
```

3. **CLI customizada**:

```bash
docker compose -f docker-compose.easypanel.yml run --rm \
  --entrypoint python stress-api -m control.emergency_cli emergency --reason ssh
```

Aciona Postgres + Redis do **lab** apenas.

## Arquivos desta etapa

- `docker-compose.easypanel.yml` — stack EasyPanel
- `easypanel/env/stack.env.example` — variáveis
- `easypanel/START_STOP.md` — procedimentos
- `easypanel/SECURITY_CHECKLIST.md` — antes de carga pesada
- `dashboard/index.html` — painel com controles

## O que **não** fazer nesta etapa

- Não subir profile `worker` nem `load` no primeiro deploy de validação.
- Não apontar `worker.stress.env` para URLs de produção.
- Não rodar `run_heavy_stress.py` até checklist assinado.

Mais detalhes: [START_STOP.md](./START_STOP.md) e [SECURITY_CHECKLIST.md](./SECURITY_CHECKLIST.md).