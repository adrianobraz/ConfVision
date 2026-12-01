# Rede Docker — Stress Lab × FoxPro (Postgres/Redis)

## Problema

O compose cria a rede interna `confvision-stress-internal` (MediaMTX, API entre si).  
Os hostnames **`foxpro_visionpsql`** e **`foxpro_visionredis`** vivem na **rede Docker do projeto FoxPro**, não na bridge isolada do Stress Lab.

## Solução (recomendada)

1. Na VPS, descubra a rede compartilhada dos apps FoxPro:

```bash
docker network ls
docker inspect foxpro_visionpsql --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}'
```

2. No EasyPanel → projeto **`confvision-stress-lab`** → **Environment**, defina **`STRESS_FOXPRO_DOCKER_NETWORK`** com o **nome real** retornado no passo 1.

   **Não** commitar esse valor no Git — ver `env/stack.env.example` (campo vazio + instrução).

3. O `docker-compose.easypanel.yml` anexa os serviços que precisam de Postgres/Redis às redes:

- `confvision-stress-internal` (lab)
- rede externa mapeada para o alias compose `foxpro_data` (`STRESS_FOXPRO_DOCKER_NETWORK`)

**Não altera** a rede dos containers FoxPro; apenas **conecta** containers do lab como clientes na mesma rede.

## Pendência até preencher na VPS

Enquanto `STRESS_FOXPRO_DOCKER_NETWORK` não estiver definido no EasyPanel, o `docker compose config` / deploy **falha** — comportamento esperado.

## Serviços por rede

| Serviço | Rede interna lab | Rede FoxPro (externa) |
|---------|------------------|----------------------|
| `stress-mediamtx`, `stress-prod-watch` | Sim | Não |
| `stress-api`, `stress-schema-init`, `stress-collector`, worker, `stress-emergency-cli`, `stress-lab-tools` | Sim | Sim |

## Validação (na VPS, após deploy)

```bash
docker run --rm --network "$STRESS_FOXPRO_DOCKER_NETWORK" busybox:1.36 \
  ping -c1 foxpro_visionpsql
```

Se `ping` falhar, o hostname no EasyPanel pode ser outro — ajuste `STRESS_DATABASE_URL` / `STRESS_REDIS_URL` para o **nome de serviço** que o painel expõe.

## O que não fazer

- Não recriar nem remover redes de produção.
- Não publicar portas 5432/6379 do FoxPro no compose do lab.
- Não inventar nome de rede no repositório.