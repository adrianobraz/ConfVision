# Armazenamento local (sem MinIO / S3)

O Stress Lab grava snapshots e clips em volume persistente **`/data/stress-lab`**, compartilhado entre `stress-api` e `confvision-worker-stress`.

## Layout

```text
/data/stress-lab/
  snapshots/{id_franqueado}/{vis_evento_id}/snapshot.jpg
  clips/{id_franqueado}/{vis_evento_id}/clip_001.mp4
  reports/   # relatórios exportados (futuro)
```

## Variáveis

| Variável | Default | Uso |
|----------|---------|-----|
| `STRESS_STORAGE_BACKEND` | `local` | Deve ser `local` (único modo suportado) |
| `STRESS_STORAGE_PATH` | `/data/stress-lab` | Raiz do volume |
| `STRESS_STORAGE_PUBLIC_BASE_URL` | interno `http://stress-api:8080` | Base das URLs salvas em `vis_evento` |
| `STRESS_STORAGE_MAX_BYTES` | `10737418240` (10 GiB) | `0` = sem teto |
| `STRESS_STORAGE_PRUNE_ENABLED` | (vazio) | Precisa `1` para rodar prune |
| `STRESS_STORAGE_PRUNE_MAX_AGE_DAYS` | `30` | Idade mínima dos arquivos |

## URLs servidas

`GET {STRESS_STORAGE_PUBLIC_BASE_URL}/storage/{snapshots|clips|reports}/...`

## Worker sem alterar `confvision/`

O compose monta:

- `worker_patch/storage.py` → `/app/storage.py` (substitui o módulo S3)
- `./` → `/stress-lab` (import do pacote `storage`)

Uploads são **cópia real** para o volume + URL HTTP; não há simulação de sucesso.

## Limpeza (opt-in)

```bash
docker compose -f docker-compose.easypanel.yml run --rm \
  -e STRESS_STORAGE_PRUNE_ENABLED=1 \
  stress-api python scripts/storage_prune.py --dry-run

# remoção real
docker compose ... python scripts/storage_prune.py --confirm
```

Nunca apaga fora de `STRESS_STORAGE_PATH`. **Não** execute prune durante teste de carga sem combinar com a operação.