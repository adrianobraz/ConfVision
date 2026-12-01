# Inicialização e parada — Stress Lab (EasyPanel)

## 1. Preparação (uma vez)

1. Criar projeto EasyPanel com compose `docker-compose.easypanel.yml`.
2. Definir `STRESS_PANEL_TOKEN`, URLs Postgres/Redis, `STRESS_STORAGE_*`, `STRESS_API_KEY`.
3. Garantir `STRESS_YOLO_WEIGHTS` no host (arquivo `.pt` legível pelo Docker).
4. Domínio do painel com proxy autenticado.

## 2. Inicialização controlada (sem carga)

| Passo | Ação |
|-------|------|
| 1 | Deploy compose (EasyPanel) — serviços base |
| 2 | Abrir painel `https://<dominio-stress-lab>/` |
| 3 | Verificar `GET /health` → `{"ok": true}` |
| 4 | (Opcional) `docker compose ... --profile metrics up -d stress-collector` |
| 5 | **Não** habilitar profile `worker` até publishers prontos |

Gerar câmeras (baixa carga, manual):

```bash
docker compose -f docker-compose.easypanel.yml run --rm stress-lab-tools \
  python generate_cameras.py --count 10 --enable 0
```

## 3. Iniciar teste (após autorização)

Ordem recomendada:

1. Painel → **Preparar teste** (arm) — não liga streams sozinho.
2. Publishers FFmpeg (`stress-lab-tools` profile `load`) — ver `DEPLOY_EASYPANEL.md`.
3. Ajustar câmeras ativas (`load_controller.py apply` ou painel futuro).
4. `docker compose ... --profile worker up confvision-worker-stress`.
5. Coletor `--profile metrics` se métricas desejadas.
6. `stress-prod-watch` se monitorar produção.

## 4. Parar carga (normal)

1. Painel → **Parar carga**.
2. Encerrar publishers (parar container `stress-lab-tools` ou processos FFmpeg).
3. `docker compose ... --profile worker stop confvision-worker-stress`.

## 5. Parada de emergência

1. Painel → **Parada de emergência** (preferencial).
2. Ou CLI `stress-emergency-cli` / `control.emergency_cli emergency`.
3. Parar worker: `docker compose ... stop confvision-worker-stress`.
4. Verificar fila Redis lab: fila deve esvaziar com o tempo; câmeras `id >= 900001` desativadas.

## 6. Encerramento completo

```bash
cd stress-lab
docker compose -f docker-compose.easypanel.yml --profile worker --profile metrics --profile prod-watch down
docker compose -f docker-compose.easypanel.yml down
```

Volumes `confvision-stress-minio` / `capture` permanecem. Métricas e dados de teste ficam no schema **`cv_stress`** do Postgres FoxPro — não usar `TRUNCATE`/`DROP` fora desse schema.

## 7. Rollback

- Parar projeto no EasyPanel.
- Restaurar variáveis de ambiente anteriores.
- Volumes Postgres/MinIO conservam estado — documentar snapshot antes de testes destrutivos.