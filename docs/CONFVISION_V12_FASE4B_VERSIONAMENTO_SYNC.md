# CONFVISION V12 — Fase 4B: Versionamento da sincronização de gravação

**Data:** 2026-12-08  
**Repositório:** `C:\sistemaconfmonit\core4`  
**Commit de referência (início da sessão):** `b2c7ceac87433d96d14917036e24e0d4abb2e023`

---

## 1. Problema original

`buildConfigVersion` considerava apenas **câmeras analíticas** e **áreas** (`Nc-Na-{ids}`). O handler `GET /vis_camera_sync_ativas`:

1. Calculava a versão **antes** de carregar `gravacao` (quando `include_gravacao=true`).
2. Comparava `since_version` só com essa versão analítica.
3. Respondia `unchanged: true` **sem** bloco `gravacao`, mesmo após ativar `grava_movimento`, trocar licença ou mudar `worker_id`.

O sync-agent Python (`run_sync_cycle` + Redis) deixava de atualizar o cache de gravação até que analítico/áreas mudassem ou o TTL expirasse.

**Fluxo Redis:** `fetch_unified_sync(since_version)` → se `unchanged`, não chama `write_sync("gravacao", ...)`.

---

## 2. Auditoria pré-alteração

| Componente | Comportamento |
|------------|----------------|
| `workers.go` `buildConfigVersion` | `len(cameras)`, `len(areas)`, IDs analíticos na ordem da query |
| `router.go` `vis_camera_sync_ativas` | Versão → `since_version` → talvez `unchanged` → depois lista gravacao |
| `visapi/handlers.go` | Duplicata da mesma lógica via `repo.go` |
| Payload gravacao | `ListGravacaoCameras`: flags `grava_*`, `gravacao_status`, `vis_licenca_gravacao_id`, `worker_id`, `vis_mediamtx_node_id`, … |
| Testes sync versão | **Inexistentes** antes da 4B |
| Python 4A | **Não alterado** nesta fase |

---

## 3. Estratégia escolhida (menor risco)

**Incorporar gravação ao `config_version` existente** com sufixo determinístico `-g{count}-{tokens…}`, em vez de campo separado ou hash opaco.

**Justificativa:**

- Clientes com `include_gravacao=true` (sync-agent) passam a invalidar cache quando gravação muda.
- Clientes **sem** `include_gravacao` passam `gravacao=nil` → string **idêntica** à versão legada (`2c-1a-7-8`).
- Não expõe segredos; tokens usam IDs e flags já enviados no payload.
- Ordem de listagem normalizada por **sort por `id`**.
- Formato legível em logs (similar ao já observado em produção com sufixo longo).

Alternativa rejeitada: `config_version_gravacao` separado exigiria mudança no sync-agent Python e em todos os clientes.

---

## 4. Código anterior e novo

### Anterior (`workers.go`)

```go
func buildConfigVersion(cameras, areas []map[string]any) string {
    // Nc-Na + ids analíticos
}
```

### Novo (`config_version.go`)

- `BuildConfigVersion(cameras, areas, gravacao []map[string]any)`
- `gravacao == nil` → sem sufixo `-g` (modo legado).
- `gravacao != nil` → `-g0` se vazio, ou `-gN-id:gc:gm:gt:status:lic:worker:node` por câmera ordenada por `id`.

### Handler (`router.go`)

1. Se `include_gravacao=true`, carrega `ListGravacaoCameras` **antes** da versão.
2. Passa slice para `buildConfigVersion(cams, areas, gravForVersion)`.

`visapi/handlers.go` alinhado via `visdata.BuildConfigVersion`.

---

## 5. Arquivos modificados

| Arquivo | Alteração |
|---------|-----------|
| `home/confmonit/v4.0/confcam/src/modulos/visdata/config_version.go` | **Novo** — versionamento |
| `home/confmonit/v4.0/confcam/src/modulos/visdata/config_version_test.go` | **Novo** — testes |
| `home/confmonit/v4.0/confcam/src/modulos/visdata/router.go` | Ordem gravacao + versão |
| `home/confmonit/v4.0/confcam/src/modulos/visdata/workers.go` | Remoção da função antiga; import `strconv` órfão removido |
| `home/confmonit/v4.0/confcam/src/modulos/visapi/handlers.go` | Mesma ordem; `visdata.BuildConfigVersion` |
| `home/confmonit/v4.0/confcam/src/modulos/visapi/repo.go` | Remoção duplicata `buildConfigVersion` |

**Fora do escopo (inalterados):** PostgreSQL/Redis produção, Python 4A, S3, MediaMTX, deploy, cotas.

---

## 6. Testes executados

```text
go test ./src/modulos/visdata/ -run BuildConfigVersion -count=1 -v
--- PASS: TestBuildConfigVersion_GravaMovimentoAlteraVersao
--- PASS: TestBuildConfigVersion_GravaContinuaAlteraVersao
--- PASS: TestBuildConfigVersion_GravaTimelapseAlteraVersao
--- PASS: TestBuildConfigVersion_LicencaAlteraVersao
--- PASS: TestBuildConfigVersion_OrdemGravacaoIrrelevante
--- PASS: TestBuildConfigVersion_CampoIrrelevanteNaoAltera
--- PASS: TestBuildConfigVersion_SemGravacaoNilCompativel
--- PASS: TestBuildConfigVersion_GravacaoVaziaComInclude
--- PASS: TestBuildConfigVersion_ClienteAntigoSinceVersionAnalitico
--- PASS: TestBuildConfigVersion_FluxoModalidades
--- PASS: TestBuildConfigVersion_WorkerIDAlteraVersao
ok   confvision/src/modulos/visdata   0.190s
```

### Fluxo simulado (`TestBuildConfigVersion_FluxoModalidades`)

Etapas: sem gravação → movimento → contínua → timelapse → desativada — **versões distintas** entre transições de modalidade.

---

## 7. Compatibilidade

| Cliente | Efeito |
|---------|--------|
| Sync-agent (`include_gravacao=true`) | Nova versão quando gravação muda; `unchanged` deixa de omitir atualizações só-gravação |
| Cliente só analítico (`include_gravacao` ausente/false) | Versão inalterada se analítico/áreas iguais |
| `since_version` legado após deploy | Primeiro poll pode receber payload completo (versão não bate) — **comportamento desejado** |
| Fase 4A Python | Independente; sem mudanças |

---

## 8. Riscos remanescentes

- **Formato de versão mais longo** — logs/Redis; aceitável.
- **Campos não versionados** em gravacao (ex. `retencao_dias`, `nome`) — mudanças isoladas não invalidam; incluir em token se passar a afetar workers.
- **Deploy ConfCam** sem deploy workers — versão nova + cache 4A ainda exige imagem Python atualizada para gravação funcional end-to-end.

---

## 9. Rollback

1. Reverter commit ConfCam (restaurar `buildConfigVersion` de 2 argumentos e ordem antiga no router).
2. Redeploy API Go.
3. Sync-agent volta a poder receber `unchanged` em mudanças só-gravação até TTL Redis.

---

## 10. Deploy futuro

1. Deploy **API ConfCam** (Go) com esta alteração.
2. Manter **Fase 4A** no pacote Python workers.
3. Reiniciar **sync-agent**; verificar log sem `unchanged` após ativar licença de teste em staging.
4. Confirmar Redis `config_version` contém sufixo `-g` quando `include_gravacao=true`.
5. Validar: ativar `grava_movimento` em câmera de teste → próximo ciclo sync com `gravacao` atualizado no Redis.

---

## 11. Aprovação Fase 4B

| Critério | OK |
|----------|-----|
| Testes automatizados | 11/11 |
| Três modalidades alteram versão | Sim |
| Ordem / campos irrelevantes | Sim |
| Compat legado `nil` gravacao | Sim |
| Produção não tocada | **Confirmado** |

---

## 12. Confirmação

Nenhuma alteração foi feita em **PostgreSQL de produção**, **Redis de produção**, licenças/câmeras reais, S3, MediaMTX, containers, EasyPanel ou deploy. Código **Python da Fase 4A** permaneceu intacto.