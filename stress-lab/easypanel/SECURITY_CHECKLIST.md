# Checklist de segurança — antes de iniciar carga

Marque **sim/não** antes de qualquer teste com worker ou FFmpeg.

## Isolamento de produção

- [ ] Projeto EasyPanel do Stress Lab é **diferente** do ConfVision produção.
- [ ] `worker.stress.env` usa `XANO_BASE_URL=http://stress-api:8080` (não ConfCam produção).
- [ ] `REDIS_URL` aponta **somente** para `stress-redis`.
- [ ] `CONTABO_S3_ENDPOINT` aponta **somente** para `stress-minio`.
- [ ] `TERMINAL_NOTIFY_ENABLED=false` e URLs de receptor vazias.
- [ ] Nenhuma variável `DATABASE_URL` de produção no projeto.
- [ ] IDs de câmera no lab são `900001+` (`STRESS_` em franqueado).

## Rede e exposição

- [ ] Postgres/Redis/MinIO **sem** porta pública no host.
- [ ] Painel atrás de HTTPS + auth no proxy.
- [ ] `STRESS_PANEL_TOKEN` definido (rotas de controle bloqueadas sem token).
- [ ] `STRESS_API_KEY` diferente de chaves de produção.

## Operação

- [ ] Emergência testada em **idle** (`clear-emergency` depois).
- [ ] Operador sabe executar `stress-emergency-cli` via SSH.
- [ ] `stress-prod-watch` configurado (se quiser alertas de degradação).
- [ ] Limites CPU/RAM do lab não ultrapassam capacidade da VPS com produção.
- [ ] Janela de teste acordada — não rodar carga pesada fora do horário sem aviso.

## Carga

- [ ] Vídeos com licença em `videos/`.
- [ ] `generate_cameras` executado com contagem planejada.
- [ ] Primeiro nível de carga **baixo** (ex.: 10–25 câmeras) antes de escalar.
- [ ] `run_heavy_stress.py` **não** agendado até validação do baseline.

## Pós-teste

- [ ] Parar carga e worker após o teste.
- [ ] Exportar métricas (`stress_metrics`, `stress_test_run`) se necessário.
- [ ] Registar incidentes de produção correlacionados (via prod-watch logs).

**Assinatura operador / data:** _______________________