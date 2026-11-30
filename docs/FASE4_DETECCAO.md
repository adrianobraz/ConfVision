# Fase 4 — detecção dentro da área

Regra local. Não houve commit, publicação nem reinício de serviço. O valor de `modo_deteccao` no banco não é alterado.

## Combo, regra provisória

O cadastro continua com três opções: Dentro da área, Fora da área e Ambos. Nesta versão o worker trata qualquer uma como **Dentro da área**.

- A pessoa só gera evento se um ponto de prova da caixa cair num polígono ativo. Retângulo desenhado no editor é um polígono de quatro pontos e entra na mesma conta.
- Quem está só fora das áreas não gera evento, em nenhuma opção do combo.
- Fora da área e Ambos não têm comportamento próprio.
- Câmera sem área ativa não abre a análise, inclusive quando o cadastro está em Ambos.

`modo_efetivo` devolve `dentro`. O valor gravado segue no log como `modo=`; `efetivo=` mostra a regra aplicada.

## Eventos dentro da área

A confirmação da entrada continua exigindo duas inferências seguidas no lado de dentro (`YOLO_MOTION_MISS_FRAMES`, padrão 2). A primeira vez que a pessoa aparece já dentro não é entrada.

1. Entrada confirmada: um evento na hora. O intervalo daquela trilha começa nesse instante.
2. Permanência: outro evento a cada 5 segundos, enquanto a trilha segue confirmada dentro e foi vista naquele resultado.
3. Cada trilha tem o próprio relógio (`ultimo_evento_em`). Uma pessoa não segura a outra. Não há cooldown global da câmera.
4. Saída confirmada ou trilha expirada: os eventos periódicos param. Não há evento de saída nesta versão.
5. Sumiço, oclusão ou falha de leitura não são saída. A trilha some depois de duas inferências sem a pessoa e não emite evento.
6. O mesmo instante não emite de novo. O relógio só anda quando um evento daquela trilha sai.

O `bbox_json` continua uma lista. Cada item mantém `cls`, `conf` e as porcentagens. O campo `transicao` vale `entrada` ou `permanencia`. O tipo do evento continua `humano`. O caminho é o mesmo: `on_person` → fila → `vis_evento`.

## Motion Gate

O gate não mudou. Ele só decide se o YOLO está ligado.

- Ocioso: sem movimento relevante, sem inferência.
- Verificando: o movimento abriu o gate e a primeira inferência ainda não confirmou ninguém para acompanhar.
- Acompanhando: alguém está confirmado dentro, ou ainda há uma transição de lado pendente.

Quem está só fora não segura o gate. Quem está dentro, ou no meio da confirmação da saída, continua acompanhado até a saída se confirmar. Aí o gate volta a poder fechar. `FRAME_SKIP` permanece 5. Continua um modelo e uma fila.

## Limitações do rastreamento

- A associação usa o centro previsto. No primeiro passo ainda não há deslocamento. Um cruzamento que já termina nesse passo pode trocar as caixas.
- Sem sobreposição, a trilha só continua se houver um único candidato dentro da maior dimensão da caixa anterior. Dois candidatos nessa faixa não são ligados. Um salto maior que a caixa nasce como pessoa nova e não vira entrada.
- Duas caixas da mesma pessoa se fundem quando a menor está quase toda dentro da maior e os centros quase coincidem. Sobreposição parcial de duas pessoas não funde.
- O caminho `YOLO_ARCH=distributed` não recebe esta regra. O `main.py` não o usa.

## Decisão futura

Fora da área será um recurso premium, com implementação própria, numa implantação separada. Ambos será removido nessa mesma atualização. Até lá o cadastro dessas opções permanece, sem migração e sem efeito próprio no worker.
