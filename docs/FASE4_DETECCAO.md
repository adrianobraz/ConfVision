# Fase 4 — detecção dentro da área

A regra de dentro da área, o rastreamento e o intervalo de 1 segundo seguem da branch `feat/roi-motion-gate` para `main`. O valor de `modo_deteccao` no banco não é alterado. `FRAME_SKIP` permanece 5.

O fechamento não repete as cenas de entrada, saída, duas pessoas, oclusão e desconexão do Larix. Essas cenas não foram confirmadas e não estão marcadas como aprovadas. A pessoa parada, a permanência e a queda de inferências foram medidas na câmera 6.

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

## Máscara do Motion Gate

A máscara só entra no MOG2, na imagem já reduzida. O YOLO continua recebendo o quadro inteiro. Não há recorte nem máscara na entrada do modelo.

A região é a união dos polígonos ativos, mais uma folga. A folga é `MOTION_ROI_MARGIN_PCT`, em porcentagem da largura dessa imagem reduzida. O padrão interno é 8. Esse número não foi medido em câmera real. Ele existe para a pessoa ser vista ainda fora do polígono, na folga, antes de cruzar. Sem isso a primeira observação já nasce dentro e a entrada não sai.

Sem polígono utilizável, com geometria inválida, máscara vazia ou erro ao montar, o gate vê o quadro inteiro.

A máscara é refeita quando os polígonos, o tamanho da imagem ou a folga mudam. O MOG2 é recriado nesse momento, para não guardar fundo de fora da região. O primeiro quadro de um subtrator novo acende a imagem inteira e pode abrir o gate uma vez. Isso é de propósito: uma pessoa que já esteja na região nova não pode virar fundo sem ter sido vista. Nos quadros seguintes, só movimento dentro da região ou da folga abre o gate.

A chave da câmera inclui a geometria. Editar o polígono sem trocar o id reinicia a thread no próximo sync, sem reinício manual do processo. Enquanto a thread segue, a leitura da área também atualiza a máscara. Reconexão descarta a máscara. Resultado de geração antiga não a troca.

A regra dos eventos não muda. Quem aparece já dentro não emite entrada. O evento é a permanência aos 5 segundos. Quem atravessa a folga pode ser visto fora e, nas inferências seguintes, confirmar a entrada.

## Intervalo de 1 segundo no acompanhamento

Durante o acompanhamento estável, a câmera espera 1 segundo entre envios ao YOLO. A primeira inferência do estado sai na hora. Ocioso, verificando e qualquer trilha com transição pendente continuam no `FRAME_SKIP` 5. O relógio de permanência continua em cada trilha, por tempo real de 5 segundos. A reconexão zera o carimbo.

Arquivos deste intervalo: `detector.py` e `tests/test_intervalo_acompanhando.py`. A suíte da branch passou com 158 testes em 30/11/2026. Não há variável nova e o `FRAME_SKIP` não mudou.

## Publicação

Sobre `d3961da`, a fase tem três commits: rastreamento individual, máscara do motion gate e intervalo de 1 segundo. A suíte da branch passou com 158 testes em 30/11/2026.

Por volta de 16:59 UTC o worker que acompanhava a branch reiniciou: a memória RSS caiu de cerca de 1611 MB para 1111 MB e depois estabilizou em 1457 MB, e o `fps_recebido` da câmera 6 ficou em 1,9 por três minutos antes de voltar a cerca de 14,5. Não houve leitura do SHA dentro do container.

O fechamento leva essa branch para `main` e o serviço existente `confvision-worker` passa a usar `main`. Não há segundo worker, mudança de banco nem mudança de variável.

## Métricas medidas

Janela de 30 segundos. CPU em que 100 equivale a um núcleo. São médias das amostras, não estimativa.

Antes, 16:10–16:58 UTC, 103 amostras, código anterior, câmera 6 em acompanhamento:

| Medida | Média | P95 |
|---|---:|---:|
| CPU do worker | 120,4 | 139,7 |
| RSS do worker (MB) | 1611,3 | 1611,4 |
| Inferências da câmera 6 | 83,3 | 88,9 |
| YOLO médio (ms) | 134,7 | 173,8 |
| YOLO P95 (ms) | 219,7 | 305,8 |
| Fila média (ms) | 6,6 | 26,5 |
| Fila P95 (ms) | 32,6 | 189,6 |
| Eventos de permanência | 5,6 | 6,0 |
| Entradas | 0 | 0 |

Depois, 17:10–17:40 UTC, 55 amostras, câmera 6 em acompanhamento o tempo todo:

| Medida | Média | P95 |
|---|---:|---:|
| CPU do worker | 92,7 | 106,2 |
| RSS do worker (MB) | 1456,5 | 1457,0 |
| Inferências da câmera 6 | 25,8 | 27,0 |
| YOLO médio (ms) | 149,0 | 178,8 |
| YOLO P95 (ms) | 240,1 | 347,8 |
| Fila média (ms) | 3,4 | 11,5 |
| Fila P95 (ms) | 16,8 | 66,1 |
| Eventos de permanência | 5,7 | 9,0 |
| Entradas | 0 | 0 |

A fila de espera do modelo ficou em zero nas duas janelas. O tempo de cada inferência não caiu. O que caiu foi a quantidade de inferências, de cerca de 2,8 por segundo para cerca de 0,86 por segundo. A queda de RSS coincide com o reinício do processo; não está isolada do algoritmo.

Na última coleta, as câmeras 5, 11, 12, 13, 14, 15, 36, 37 e 40 recebiam quadro e tinham zero inferências.

## Homologação na câmera 6

Medido, com uma pessoa já dentro e uma caixa por evento:

- Permanência antes do reinício: intervalos em geral entre 4,9 e 5,4 segundos.
- Permanência depois, 17:03–17:30 UTC, 296 eventos: mediana 5,71 s, P95 6,18 s. Houve grupos mais curtos, até 0,68 s, e um intervalo de 11,32 s. Nenhum evento tinha duas caixas.

Não confirmado:

- Entrada na área: nenhum `transicao=entrada` nessa janela.
- Saída: esta versão não grava evento de saída.
- Duas pessoas ao mesmo tempo: os intervalos curtos não identificam uma segunda pessoa.
- Desligar e religar o Larix: não foi feito. A queda para 1,9 fps foi a subida do worker.

## Limitações conhecidas

O atraso da permanência acompanha o vão até a próxima inferência. Com a câmera 6 a cerca de 14,5 fps, esse vão fica perto de 1,0 a 1,3 segundos, e o evento medido ficou em geral entre 5,1 e 6,3 segundos. Um quadro lento aumenta esse atraso. A associação da trilha não foi alterada: um deslocamento grande entre inferências de 1 segundo pode separar a identidade.

## Decisão futura

Fora da área será um recurso premium, com implementação própria, numa implantação separada. Ambos será removido nessa mesma atualização. Até lá o cadastro dessas opções permanece, sem migração e sem efeito próprio no worker.
