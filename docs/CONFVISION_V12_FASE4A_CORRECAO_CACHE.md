# CONFVISION V12 — Fase 4A: Correção do filtro de modalidades no cache

**Data:** 2026-12-08  
**Repositório:** `C:\sistemaconfmonit\core4`  
**Commit inicial (baseline):** `b2c7ceac87433d96d14917036e24e0d4abb2e023`  
**Branch:** `consolidate/confvision-phase7`

---

## 1. Estado anterior

### 1.1 Verificações pré-alteração

| Item | Achado |
|------|--------|
| `gravacao_from_sync_payload` | Aplicava `filter_gravacao_cameras(gravacao, motion=False)` — removia movimento e timelapse |
| `filter_gravacao_cameras` | Em `sharding.py`: modos `motion`, `timelapse` ou contínua (default exclui motion+timelapse) |
| `camera_belongs_to_shard` | Em `SHARD_MODE=worker_id`, retorna sempre `True` (shard na API); em `hash`, usa `camera_id % WORKER_SHARD_TOTAL` |
| `motion_main` / `dvr_main` / `timelapse_main` | No branch local, entrypoints **removidos** do working tree (`D confvision/motion_main.py`, etc.). Referência de deploy: GitHub `ConfVision` / `DEPLOY_EASYPANEL.md` — `core4/confvision/` como pasta documentada; worktree `core4-roi-motion/confvision-mediamtx/confvision/` mantém `*_main.py` com filtros `motion=True`, `motion=False`, `timelapse=True` |
| Testes cache gravação | **Nenhum** antes desta fase |
| Paridade produção | Imagem EasyPanel builda a partir do repo ConfVision (`Dockerfile-mediamtx` lista `config_cache.py`, `redis_client.py`, …). Branch local tem `redis_client.py` ausente no working tree; testes usam stub — **validar** `redis_client.py` no commit/tag deployado antes de publicar |

### 1.2 Comportamento bugado (simulação Fase 2)

Payload Redis: **8** câmeras (3 contínuas + 5 movimento).

| Etapa | Contínua | Movimento | Timelapse |
|-------|---------:|----------:|----------:|
| Após `gravacao_from_sync_payload` (antes) | 3 | 0 | 0 |
| Após filtros `*_main` | DVR **3** | Motion **0** | TL **0** |

---

## 2. Arquivos alterados

| Arquivo | Ação |
|---------|------|
| `confvision/config_cache.py` | Corrigido |
| `confvision/tests/test_config_cache_gravacao.py` | **Criado** |
| `docs/CONFVISION_V12_FASE4A_CORRECAO_CACHE.md` | Este relatório |

**Escopo respeitado:** nenhuma alteração em PostgreSQL, Redis, APIs Go, workers entrypoints, deploy ou infra.

---

## 3. Código anterior e novo

### Antes

```python
def gravacao_from_sync_payload(payload: dict) -> list:
    gravacao = payload.get("gravacao") or []
    return filter_gravacao_cameras(gravacao, motion=False)
```

### Depois (opção A — Fase 3B)

```python
def gravacao_from_sync_payload(payload: dict) -> list:
    """Lista gravacao do sync sem filtro de modalidade (DVR/motion/timelapse filtram nos *_main)."""
    gravacao = payload.get("gravacao") or []
    return [
        cam
        for cam in gravacao
        if cam.get("id") is not None and camera_belongs_to_shard(cam["id"])
    ]
```

Import: `camera_belongs_to_shard` no lugar de `filter_gravacao_cameras` em `config_cache.py`.

**Redis:** estrutura de `write_sync` / chaves inalterada.

---

## 4. Testes criados

Arquivo: `confvision/tests/test_config_cache_gravacao.py`

| Teste | Objetivo |
|-------|----------|
| `test_a_lista_completa_tres_modalidades` | A — 3 modalidades retornadas pelo cache |
| `test_b_separacao_por_worker` | B — DVR / motion / timelapse disjuntos |
| `test_c_sharding_exclui_camera_de_outro_shard` | C — hash shard 0/2 exclui id ímpar |
| `test_d_payload_vazio` | D — `{}` e `gravacao:[]` |
| `test_e_registros_sem_id` | E — entrada sem `id` ignorada |
| `test_f_regressao_filtros_worker_inalterados` | F — filtros `filter_gravacao_cameras` inalterados |
| `test_fase2_cenario_oito_cameras` | Cenário Fase 2: 8 → DVR 3, motion 5, timelapse 0 |

Stub `redis_client` no módulo de teste quando o arquivo não existe no branch local (não altera produção).

---

## 5. Testes executados e resultados

```text
pytest tests/test_config_cache_gravacao.py -v
============================== 7 passed in 0.11s ==============================
```

Diretório de execução: `c:\sistemaconfmonit\core4\confvision`

---

## 6. Comparação de quantidades por modalidade

### Cenário Fase 2 (8 câmeras, shard desabilitado nos testes)

| Worker | Antes (cache + main) | Depois (cache + main) |
|--------|---------------------:|----------------------:|
| DVR | 3 | **3** |
| Motion | 0 | **5** |
| Timelapse | 0 | **0** |

### Uma câmera por modalidade (teste B)

| Worker | IDs |
|--------|-----|
| DVR | 1 |
| Motion | 2 |
| Timelapse | 3 |

---

## 7. Compatibilidade com workers

| Worker | Impacto |
|--------|---------|
| `get_cameras_gravacao_ativas_cached()` | Passa a receber lista **completa** do shard |
| `dvr_main` | Sem mudança de código; filtro `motion=False` mantém só contínuas |
| `motion_main` | Passa a ver câmeras `grava_movimento` após deploy |
| `timelapse_main` | Passa a ver câmeras `grava_timelapse` após deploy |
| `sync_agent` | Sem alteração; continua gravando payload integral no Redis |

Nenhum worker precisa ser alterado nesta fase.

---

## 8. Riscos remanescentes

| Risco | Nota |
|-------|------|
| `buildConfigVersion` sem gravação | Cache pode ficar stale até TTL — **fora** do escopo 4A |
| `worker_id` / S3 / streams | Motion ainda não grava sem dados operacionais |
| Branch local vs imagem | Confirmar `config_cache.py` + `redis_client.py` no artefato de deploy |
| `SHARD_MODE=hash` | Opção A preserva `camera_belongs_to_shard`; em `worker_id`, API já filtra |

---

## 9. Deploy futuro (instruções)

1. Garantir commit com `config_cache.py` + testes no repo **ConfVision** usado pelo EasyPanel.
2. Build imagem workers (motion / dvr / timelapse / sync-agent compartilham código).
3. Ordem sugerida: **sync-agent** → aguardar 1 ciclo (`SYNC_INTERVAL_SEC`) → reiniciar motion, dvr, timelapse.
4. Validar logs: `[MOTION] SYNC N` com N>0 onde houver licenças movimento; DVR `[DVR] SYNC 3` inalterado no cenário atual.
5. **Não** considerar sucesso só por heartbeat — exigir IDs corretos no log SYNC.

---

## 10. Rollback

1. Reverter commit ou restaurar função antiga:

   `return filter_gravacao_cameras(gravacao, motion=False)`

2. Redeploy imagem anterior nos serviços Python.
3. Redis expira cache em `CONFIG_CACHE_TTL_SEC` (120s) se necessário aguardar.

---

## 11. Aprovação Fase 4A

| Critério | Status |
|----------|--------|
| Testes automatizados passam | **Sim** (7/7) |
| Lista completa preservada | **Sim** |
| Filtros nos workers corretos | **Sim** (testes B, F, fase2) |
| Sharding | **Sim** (teste C) |
| Sem alterações fora do escopo | **Sim** |

---

## 12. Confirmação operacional

- **Não** foram alterados: PostgreSQL, Redis, containers, serviços EasyPanel, APIs Go, S3, MediaMTX, licenças, `worker_id`.
- **Não** foi realizado deploy nem reinício de serviços.