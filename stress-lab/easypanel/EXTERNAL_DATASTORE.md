# Postgres e Redis compartilhados (EasyPanel)

## Hosts (rede interna)

| Serviço | Hostname EasyPanel | Porta |
|---------|-------------------|-------|
| PostgreSQL | `foxpro_visionpsql` | 5432 |
| Redis | `foxpro_visionredis` | 6379 |

Banco de dados: **`psql_visionfox`** (não criar outro database para o lab).

Schema exclusivo do Stress Lab: **`cv_stress`** (criado por `stress-schema-init`, profile `init`).

## Variáveis obrigatórias

| Variável | Descrição |
|----------|-----------|
| `STRESS_DATABASE_URL` | URL completa sem credenciais no repositório |
| `STRESS_REDIS_URL` | URL completa (user/senha do Redis EasyPanel) |
| `STRESS_DB_SCHEMA` | Default `cv_stress` |
| `STRESS_REDIS_PREFIX` | Default `cv_stress:` |
| `EVENT_QUEUE_KEY` | Default `cv_stress:eventos` — **não** usar `confvision:eventos` |

## Isolamento

- **Postgres:** `lab_config.connect()` executa `SET search_path TO cv_stress` (sem fallback `public`); DDL idempotente só em `cv_stress`.
- **Redis:** chaves de controle (`emergency`, `load_armed`) e fila de eventos usam prefixo `cv_stress:`; worker força `SCHEDULER_BACKEND=memory` e `CONFIG_CACHE_BACKEND=memory` no compose.
- **Proibido:** `FLUSHDB`, `FLUSHALL`, migrations em `public`, chaves sem prefixo.

## Inicialização (uma vez por ambiente)

```bash
docker compose -f docker-compose.easypanel.yml --profile init run --rm stress-schema-init
```

## Rede

Os containers do projeto precisam **resolver** `foxpro_visionpsql` e `foxpro_visionredis`. No EasyPanel, vincule o projeto à mesma rede dos serviços FoxPro ou use os hostnames expostos pelo painel. Sem conectividade, o deploy falha no health da API — **não** é erro do schema.

## Pendência conhecida (worker ConfVision)

O worker usa `EVENT_QUEUE_KEY` e `REDIS_URL` (override no compose). Filas YOLO scheduler ficam em **memory** no perfil EasyPanel. Se no futuro `SCHEDULER_BACKEND=redis` for habilitado, será preciso definir `SCHEDULER_QUEUE_KEY` com prefixo `cv_stress:` (alteração fora de `stress-lab/` no worker — não feita nesta etapa).