# ConfVision Stress Lab

Laboratório **isolado** para teste de capacidade end-to-end com o worker Python real.

## Arquitetura

Ver [ARCHITECTURE.md](./ARCHITECTURE.md).

## Câmera de referência (MALETA VETTI)

1. **Somente leitura** (com autorização):

```powershell
$env:STRESS_REF_DATABASE_URL = "postgresql://..."  # cópia/homolog, não produção
$env:STRESS_REF_ALLOW_PROD = "1"                   # apenas se explicitamente autorizado
python scripts/fetch_reference_camera.py
```

2. SQL manual (franqueado `2025050602383727046281876`):

```sql
SELECT c.id, c.nome, c.id_cliente, c.canal FROM vis_camera c
WHERE c.id_franqueado = '2025050602383727046281876'
ORDER BY c.id;
```

3. Copiar `data/reference_camera.template.json` → `data/reference_camera.json`.

**IDs de teste:** `900001+` — nunca reutilizar IDs de produção.

## Início rápido

```powershell
cd stress-lab
.\scripts\start_lab.ps1

pip install psycopg redis requests  # host scripts
python scripts/generate_cameras.py --count 25 --enable 25

# terminal separado — publishers
python scripts/publish_streams.py --video videos\SEU_VIDEO.mp4 --count 25

docker compose --profile metrics up -d stress-collector
docker compose --profile worker up confvision-worker-stress
```

Painel: **http://localhost:58080**

## Carga progressiva (pesada, automatizada)

```powershell
pip install psycopg redis requests
docker compose up -d
docker compose --profile worker --profile metrics up -d
python scripts/run_heavy_stress.py
```

Níveis: 12 → 25 → 50 → 100 → 150 → 200 → 300 → 400 → 500 → 600 (+50 se estável).
Resultados em `results/<timestamp>/`.

Passos manuais (parciais):

```powershell
python scripts/load_controller.py progressive --total 200 --dry-run
python scripts/load_controller.py apply --total 200 --active 50 --profile motion_moderate
python scripts/load_controller.py watch --duration-min 30 --cpu-max 90
```

## Parada

```powershell
# encerrar publish_streams (Ctrl+C)
.\scripts\stop_lab.ps1
```

## Perfis

| Perfil | Comando `apply --profile` | Descrição |
|--------|---------------------------|-----------|
| 1 | `video` | Streams contínuos |
| 2 | `motion_moderate` | Vídeo com movimento periódico (escolha do clipe) |
| 3 | `worst_case` | 100% ativas + movimento intenso |
| 4 | `event_storm` | Pior caso + cooldown baixo no template (ajustar ref JSON) |
| 5 | `stability` | `watch --duration-min 60` na maior N sustentável |

## Relatório final

Após testes autorizados, exportar:

```sql
SELECT payload FROM stress_metrics ORDER BY collected_at;
SELECT status, COUNT(*) FROM vis_evento WHERE teste GROUP BY status;
```

Use planilha modelo (futuro `scripts/export_report.py`).

## EasyPanel (VPS) — projeto dedicado

Implantação **isolada** do laboratório (sem alterar ConfVision produção):

- Compose: [`docker-compose.easypanel.yml`](./docker-compose.easypanel.yml)
- Guia: [`easypanel/DEPLOY_EASYPANEL.md`](./easypanel/DEPLOY_EASYPANEL.md)
- Start/stop: [`easypanel/START_STOP.md`](./easypanel/START_STOP.md)
- Checklist: [`easypanel/SECURITY_CHECKLIST.md`](./easypanel/SECURITY_CHECKLIST.md)
- Variáveis: [`easypanel/env/stack.env.example`](./easypanel/env/stack.env.example)

**Nesta fase:** preparar cadastro no EasyPanel e validar infra + painel — **não** iniciar carga pesada nem profile `worker` até o checklist.

## Produção

- **Não** apontar `worker.stress.env` para APIs ou Postgres de produção.
- **Não** misturar este compose com o app EasyPanel do worker de clientes.