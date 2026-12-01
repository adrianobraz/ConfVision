# Primeiro deploy — confvision-stress-lab (EasyPanel)

Sem carga. Sem profile `worker` / `load`.

## Pré-requisitos

- Branch `stress-lab-easypanel` (ou superior), path **`stress-lab`**, compose **`docker-compose.easypanel.yml`**
- Environment preenchido (ver `env/stack.env.example`)
- `STRESS_FOXPRO_DOCKER_NETWORK` definido — ver [EASYPANEL_NETWORK.md](./EASYPANEL_NETWORK.md)
- Domínio HTTPS → `stress-api:8080`

## Variáveis obrigatórias (checklist)

| Variável | Obrigatória |
|----------|-------------|
| `STRESS_DATABASE_URL` | Sim |
| `STRESS_REDIS_URL` | Sim |
| `STRESS_FOXPRO_DOCKER_NETWORK` | Sim |
| `STRESS_API_KEY` | Sim |
| `STRESS_PANEL_TOKEN` | Sim |
| `STRESS_STORAGE_BACKEND` | Sim (`local`) |
| `STRESS_STORAGE_PATH` | Sim (`/data/stress-lab`) |
| `STRESS_STORAGE_PUBLIC_BASE_URL` | Sim (HTTPS do domínio do painel) |
| `STRESS_DB_SCHEMA` | Opcional (`cv_stress`) |
| `STRESS_REDIS_PREFIX` | Opcional (`cv_stress:`) |
| `EVENT_QUEUE_KEY` | Opcional (`cv_stress:eventos`) |

URLs (sem credenciais reais no Git):

```env
STRESS_DATABASE_URL=postgresql://USER:PASS@foxpro_visionpsql:5432/psql_visionfox
STRESS_REDIS_URL=redis://USER:PASS@foxpro_visionredis:6379/0
```

## Comandos (SSH na VPS, pasta do projeto)

```bash
cd stress-lab

# 1) Schema cv_stress (idempotente)
docker compose -f docker-compose.easypanel.yml --profile init run --rm stress-schema-init

# 2) Infra base do lab (sem worker)
docker compose -f docker-compose.easypanel.yml up -d stress-mediamtx stress-api

# 3) Health
curl -sS http://127.0.0.1:<porta-proxy-ou-internal>/health
```

No EasyPanel: `STRESS_FOXPRO_DOCKER_NETWORK` **obrigatório** (ver [EASYPANEL_NETWORK.md](./EASYPANEL_NETWORK.md)).  
Deploy padrão sobe **`stress-mediamtx`** e **`stress-api`** (sem profiles `worker`, `load`, `metrics`, `init` automaticos).

## Profiles (não usar no primeiro dia)

| Profile | Uso |
|---------|-----|
| `init` | Apenas criação schema/tabelas `cv_stress` |
| `metrics` | Coletor (docker.sock) |
| `worker` | Worker YOLO |
| `load` | Publishers / ferramentas |
| `prod-watch` | HTTP read-only produção |
| `tools` | Emergência one-shot |

## Pós-deploy

- Painel com `STRESS_PANEL_TOKEN`
- Checklist: [SECURITY_CHECKLIST.md](./SECURITY_CHECKLIST.md)