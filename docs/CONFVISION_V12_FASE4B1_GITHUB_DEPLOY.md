# CONFVISION V12 — Fase 4B.1: GitHub e preparação de deploy

**Data:** 2026-12-08  
**Repositório local:** `C:\sistemaconfmonit\core4`

---

## 1. Repositórios identificados

| Papel | Caminho local | Git root | Remote GitHub |
|-------|---------------|----------|---------------|
| **Monorepo único** | `C:\sistemaconfmonit\core4` | Sim (`.git` na raiz) | `https://github.com/adrianobraz/ConfVision.git` |
| Python ConfVision workers | `core4/confvision/` | ↑ mesmo repo | ↑ |
| API ConfCam Go | `core4/home/confmonit/v4.0/confcam/` | ↑ mesmo repo | ↑ |

**Não há repositório Git separado** para Python vs Go neste workspace. Worktrees adicionais (`core4-roi-motion`, etc.) apontam para o mesmo `.git` de `core4`.

**Build documentado:**

| Pacote | Origem GitHub (doc) | Branch documentada EasyPanel | Branch publicada nesta fase |
|--------|---------------------|------------------------------|---------------------------|
| Python workers | `adrianobraz/ConfVision` | `main` (`DEPLOY_EASYPANEL.md`) | `consolidate/confvision-phase7` |
| Go ConfCam | Mesmo repo, `home/confmonit/v4.0/confcam` | Proxmox / `confmonit4confvision` (`DEPLOY_PROXMOX.md`) | ↑ |

> **Ação antes do deploy:** confirmar no EasyPanel/Proxmox se o build usa `main` ou `consolidate/confvision-phase7` (ou fazer merge/cherry-pick para `main`).

---

## 2. Remotes, branches e baseline

| Item | Valor |
|------|--------|
| Remote `origin` | `https://github.com/adrianobraz/ConfVision.git` |
| Branch local | `consolidate/confvision-phase7` |
| Baseline pré-commits | `b2c7ceac87433d96d14917036e24e0d4abb2e023` |
| Divergência pós-`git fetch` | `0 ahead / 0 behind` remoto (antes do push) |

`git fetch` emitiu avisos de permissão ao limpar worktrees órfãos — **não** impediu o push.

---

## 3. Commits criados e hashes

| Ordem | Hash | Mensagem |
|-------|------|----------|
| 1 (4A Python) | `5c005c8` | `fix(confvision): preserve recording modalities in sync cache` |
| 2 (4B Go) | `9d377d1` | `fix(confcam): include recording configuration in sync version` |

**Arquivos por commit**

**`5c005c8`:** `confvision/config_cache.py`, `confvision/tests/test_config_cache_gravacao.py`, `docs/CONFVISION_V12_FASE4A_CORRECAO_CACHE.md`

**`9d377d1`:** `visdata/config_version.go`, `config_version_test.go`, `router.go` (somente trecho `vis_camera_sync_ativas`), `workers.go`, `visapi/handlers.go`, `visapi/repo.go`, `docs/CONFVISION_V12_FASE4B_VERSIONAMENTO_SYNC.md`

**Proteção do working tree:** `router.go` no disco continha ~247 linhas de rotas não relacionadas (audit, RTSP relay, …). O commit `9d377d1` inclui **apenas** o patch de sync (~19 linhas). O backup completo foi restaurado no working copy após o commit.

**Não incluídos:** `.env`, credenciais, alterações Xano/outros milhares de arquivos modificados no repo.

---

## 4. Push GitHub

| Resultado | Detalhe |
|-----------|---------|
| Comando | `git push origin consolidate/confvision-phase7` |
| Ref atualizada | `b2c7cea..9d377d1` → `origin/consolidate/confvision-phase7` |
| Force push | **Não** utilizado |

**Links**

- Repositório: https://github.com/adrianobraz/ConfVision  
- Commit 4A: https://github.com/adrianobraz/ConfVision/commit/5c005c8  
- Commit 4B: https://github.com/adrianobraz/ConfVision/commit/9d377d1  
- Branch: https://github.com/adrianobraz/ConfVision/tree/consolidate/confvision-phase7  

---

## 5. Resultado dos testes (reexecução Fase 4B.1)

| Suíte | Comando | Resultado |
|-------|---------|-----------|
| Python 4A | `pytest confvision/tests/test_config_cache_gravacao.py -v` | **7 passed** |
| Go 4B | `go test ./src/modulos/visdata/ -run BuildConfigVersion` | **ok** (11 testes) |

---

## 6. Serviços EasyPanel / runtime (auditoria documental)

**Projeto EasyPanel:** `foxpro` (`confvision/DEPLOY_EASYPANEL.md`)

| Serviço EasyPanel | Pacote | Dockerfile / build | Entrypoint | Atualizar p/ 4A/4B |
|-------------------|--------|---------------------|------------|---------------------|
| *(API Go — ver nota)* | `home/.../confcam` | Binário `confvision` (Proxmox) ou serviço dedicado | API `vision.confmonit2.com.br` | **4B** (`9d377d1`) |
| `confvision-sync-agent` | `confvision/` | `Dockerfile` (imagem Python worker) | `python -u sync_agent_main.py` | **4A + depende 4B** |
| `confvision-motion` | `confvision/` | Mesma imagem `Dockerfile` | `python -u motion_main.py` | **4A** |
| `confvision-dvr` | `confvision/` | Mesma imagem | `python -u dvr_main.py` | **4A** |
| `confvision-timelapse` | `confvision/` | Mesma imagem | `python -u timelapse_main.py` | **4A** |
| `confvision` | MediaMTX+Guard | `Dockerfile-mediamtx` / `Dockerfile.mediamtx` | `start_mediamtx_guard.py` | **Não** (fora escopo) |
| `confvision-worker` | YOLO analítico | `Dockerfile` | `python -u main.py` | **Não** (sem mudança 4A/4B) |
| `confvision-rtmp-guard` / `rtmp-watch` | legado | — | — | **Não** |

**Sync-agent:** configurado em `confvision-mediamtx/confvision/easypanel/sync-agent.env` (nome `confvision-sync-agent`); código em `core4/confvision/sync_agent_main.py`.

**Python:** motion, DVR, timelapse e sync-agent **compartilham** a mesma imagem base (`confvision/Dockerfile`, `COPY . .`); CMD/args diferem por serviço.

**API Go:** deploy típico via `home/confmonit/v4.0/confcam` → binário no path documentado como `confmonit4confvision` (porta 8086). Endpoints `vis_camera_sync_ativas` roteados por `visdata/router.go`.

---

## 7. Ordem de build e deploy (planejamento — não executado)

1. **Build/restart API ConfCam** com commit `9d377d1` (Go).
2. **Validar** `GET /vis_camera_sync_ativas?include_gravacao=true` — `config_version` com sufixo `-g` após mudança de gravação.
3. **Build imagem Python** com commit `5c005c8` (incluir `redis_client.py` e entrypoints presentes no branch/tag de deploy).
4. **Deploy `confvision-sync-agent`** → um ciclo de sync; Redis `gravacao` atualizado.
5. **Deploy `confvision-motion`**, depois **`confvision-dvr`**, **`confvision-timelapse`**.
6. **Validar logs:** `[MOTION] SYNC N>0`, `[DVR] SYNC` contínuas inalteradas, `config_version` novo após ativação de licença em staging.

**Não atualizar** sem necessidade: `confvision-worker`, MediaMTX `confvision`, relays legados.

---

## 8. Serviços que não precisam de atualização

- `confvision-worker` (analítico YOLO)
- `confvision` (MediaMTX + Guard) — salvo rotina de release conjunta
- `confvision-rtsp-relay` / legados RTMP (se existirem)
- Rust processor / XanoScript no escopo V12 gravação

---

## 9. Riscos e dependências

| Risco | Mitigação |
|-------|-----------|
| EasyPanel em `main`, commits em `consolidate/confvision-phase7` | Ajustar branch de build ou merge antes do deploy |
| Branch local sem `motion_main.py` / `redis_client.py` | Usar tag/commit que a imagem de produção já espera + cherry-pick `5c005c8` |
| API Go em Proxmox vs Docker | Seguir `DEPLOY_PROXMOX.md` (binário + restart `confmonit4confvision`) |
| Versão `config_version` muda formato | Primeiro poll pós-deploy força refresh Redis (esperado) |

---

## 10. Rollback

1. `git revert 9d377d1` / `5c005c8` ou deploy de imagem/binário anterior.
2. Redeploy API Go → workers Python na ordem inversa.
3. Redis TTL 120s (`CONFIG_CACHE_TTL_SEC`) ou aguardar ciclo sync.

---

## 11. Confirmação desta fase

- **Commits e push:** realizados em `origin/consolidate/confvision-phase7`.
- **Deploy, build de produção, reinício de serviços, PG, Redis, S3, MediaMTX:** **não** executados.
- **Working tree:** demais alterações do usuário **preservadas** (não commitadas).

---

## 12. Tabela resumo

| Componente | Repositório | Commit | Push |
|------------|-------------|--------|------|
| Python ConfVision (4A) | `adrianobraz/ConfVision` | `5c005c8` | Sim → `consolidate/confvision-phase7` |
| Go ConfCam (4B) | `adrianobraz/ConfVision` (mesmo) | `9d377d1` | Sim → `consolidate/confvision-phase7` |

**Serviços EasyPanel (foxpro) a atualizar no deploy:** `confvision-sync-agent`, `confvision-motion`, `confvision-dvr`, `confvision-timelapse` + **API Go** (`confmonit4confvision` / vision API).