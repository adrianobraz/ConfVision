"""Trilhas de pessoa por camera. Nao e o Motion Gate.

Cada trilha guarda o lado confirmado (dentro ou fora da uniao das areas)
e, quando o lado muda, uma transicao pendente. A confirmacao exige
observacoes consecutivas no lado novo. Sumico encerra a trilha sem evento.
A primeira vez que a pessoa aparece nao gera evento.

A associacao usa o centro previsto (centro anterior mais o deslocamento)
e o IoU como desempate. Caixas quase coincidentes da mesma pessoa sao
fundidas antes disso. Pessoas apenas sobrepostas continuam distintas.
"""

from __future__ import annotations

from area_utils import modo_efetivo

# Evento periodico de quem permanece dentro. Nao e cooldown da camera.
INTERVALO_PERMANENCIA_SEG = 5.0

# Duplicata: a caixa menor esta quase toda dentro da outra e os centros
# quase coincidem. Sobreposicao parcial de duas pessoas nao entra aqui.
_DUP_CONTENCAO_MIN = 0.85
_DUP_IOU_MIN = 0.50
_DUP_CENTRO_FRACAO = 0.30


def novo_rastreador() -> dict:
    return {"generation": None, "proximo_id": 1, "trilhas": []}


def limpar_rastreador(rastreador: dict) -> None:
    rastreador["trilhas"] = []
    rastreador["proximo_id"] = 1
    rastreador["generation"] = None


def iou(a: tuple, b: tuple) -> float:
    inter = _intersecao(a, b)
    if inter <= 0.0:
        return 0.0
    area_a = _area(a)
    area_b = _area(b)
    uniao = area_a + area_b - inter
    if uniao <= 0.0:
        return 0.0
    return inter / uniao


def _area(bbox: tuple) -> float:
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def _intersecao(a: tuple, b: tuple) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def _centro(bbox: tuple) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def _distancia(a: tuple[float, float], b: tuple[float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _maior_dimensao(bbox: tuple) -> float:
    return max(bbox[2] - bbox[0], bbox[3] - bbox[1])


def _menor_lado(bbox: tuple) -> float:
    return min(max(0.0, bbox[2] - bbox[0]), max(0.0, bbox[3] - bbox[1]))


def _predito(trilha: dict) -> tuple[float, float]:
    centro = trilha.get("centro") or _centro(trilha["bbox"])
    vx, vy = trilha.get("desloc") or (0.0, 0.0)
    return (centro[0] + vx, centro[1] + vy)


def _sao_duplicatas(a: dict, b: dict) -> bool:
    caixa_a = a["bbox"]
    caixa_b = b["bbox"]
    inter = _intersecao(caixa_a, caixa_b)
    if inter <= 0.0:
        return False
    area_a = _area(caixa_a)
    area_b = _area(caixa_b)
    if area_a <= 0.0 or area_b <= 0.0:
        return False
    uniao = area_a + area_b - inter
    if uniao <= 0.0:
        return False
    if inter / uniao < _DUP_IOU_MIN:
        return False
    if inter / min(area_a, area_b) < _DUP_CONTENCAO_MIN:
        return False
    dist = _distancia(_centro(caixa_a), _centro(caixa_b))
    referencia = min(_menor_lado(caixa_a), _menor_lado(caixa_b))
    return dist <= _DUP_CENTRO_FRACAO * referencia


def _fundir_duplicatas(deteccoes: list) -> list:
    if len(deteccoes) < 2:
        return list(deteccoes)
    pai = list(range(len(deteccoes)))

    def achar(indice: int) -> int:
        while pai[indice] != indice:
            pai[indice] = pai[pai[indice]]
            indice = pai[indice]
        return indice

    for i in range(len(deteccoes)):
        for j in range(i + 1, len(deteccoes)):
            if _sao_duplicatas(deteccoes[i], deteccoes[j]):
                pai[achar(j)] = achar(i)
    grupos: dict[int, list[int]] = {}
    for i in range(len(deteccoes)):
        grupos.setdefault(achar(i), []).append(i)
    saida = []
    for indices in grupos.values():
        melhor = max(
            indices,
            key=lambda i: (
                float(deteccoes[i].get("conf") or 0.0),
                _area(deteccoes[i]["bbox"]),
                -i,
            ),
        )
        saida.append(deteccoes[melhor])
    return saida


def _associar(trilhas: list, deteccoes: list) -> list[tuple[int, int]]:
    candidatos = []
    for ti, trilha in enumerate(trilhas):
        previsto = _predito(trilha)
        for di, det in enumerate(deteccoes):
            valor = iou(trilha["bbox"], det["bbox"])
            if valor <= 0.0:
                continue
            dist = _distancia(previsto, _centro(det["bbox"]))
            candidatos.append((dist, -valor, ti, di))
    candidatos.sort()
    usados_t: set[int] = set()
    usados_d: set[int] = set()
    escolhidos = []
    for _dist, _iou_neg, ti, di in candidatos:
        if ti in usados_t or di in usados_d:
            continue
        usados_t.add(ti)
        usados_d.add(di)
        escolhidos.append((ti, di))
    _associar_proximidade(trilhas, deteccoes, usados_t, usados_d, escolhidos)
    return escolhidos


def _associar_proximidade(trilhas, deteccoes, usados_t, usados_d, escolhidos) -> None:
    """Liga IoU zero so quando o par e o unico dentro do limite da caixa."""
    livres_t = [ti for ti in range(len(trilhas)) if ti not in usados_t]
    livres_d = [di for di in range(len(deteccoes)) if di not in usados_d]
    pares = []
    for ti in livres_t:
        trilha = trilhas[ti]
        limite = _maior_dimensao(trilha["bbox"])
        previsto = _predito(trilha)
        for di in livres_d:
            dist = _distancia(previsto, _centro(deteccoes[di]["bbox"]))
            if dist <= limite:
                pares.append((ti, di))
    por_trilha: dict[int, list[int]] = {}
    por_deteccao: dict[int, list[int]] = {}
    for ti, di in pares:
        por_trilha.setdefault(ti, []).append(di)
        por_deteccao.setdefault(di, []).append(ti)
    for ti, deteccoes_viaveis in por_trilha.items():
        if len(deteccoes_viaveis) != 1:
            continue
        di = deteccoes_viaveis[0]
        if len(por_deteccao[di]) != 1:
            continue
        usados_t.add(ti)
        usados_d.add(di)
        escolhidos.append((ti, di))


def _nova_trilha(rastreador: dict, det: dict, agora: float | None) -> dict:
    trilha = {
        "id": rastreador["proximo_id"],
        "estado": "dentro" if det["dentro"] else "fora",
        "pendente": None,
        "contagem": 0,
        "falhas": 0,
        "bbox": det["bbox"],
        "centro": _centro(det["bbox"]),
        "desloc": (0.0, 0.0),
        "ultimo_evento_em": None if agora is None else float(agora),
    }
    rastreador["proximo_id"] += 1
    return trilha


def _atualizar_movimento(trilha: dict, bbox: tuple) -> None:
    cx, cy = _centro(bbox)
    anterior = trilha.get("centro")
    if anterior is None:
        trilha["desloc"] = (0.0, 0.0)
    else:
        trilha["desloc"] = (cx - anterior[0], cy - anterior[1])
    trilha["centro"] = (cx, cy)
    trilha["bbox"] = bbox


def _aplicar_lado(trilha: dict, det: dict, estabilidade: int):
    lado = "dentro" if det["dentro"] else "fora"
    _atualizar_movimento(trilha, det["bbox"])
    trilha["falhas"] = 0
    if lado == trilha["estado"]:
        trilha["pendente"] = None
        trilha["contagem"] = 0
        return None
    if trilha["pendente"] != lado:
        trilha["pendente"] = lado
        trilha["contagem"] = 1
    else:
        trilha["contagem"] += 1
    if trilha["contagem"] < estabilidade:
        return None
    trilha["estado"] = lado
    trilha["pendente"] = None
    trilha["contagem"] = 0
    return {
        "tipo": "entrada" if lado == "dentro" else "saida",
        "trilha_id": trilha["id"],
        "conf": det["conf"],
        "area": det.get("area"),
        "bbox": det["bbox"],
    }


def _permanencia(trilha: dict, det: dict, agora: float) -> dict | None:
    """Um evento a cada 5 s enquanto a trilha segue confirmada dentro."""
    if trilha["estado"] != "dentro" or trilha["pendente"]:
        return None
    ultimo = trilha.get("ultimo_evento_em")
    if ultimo is None:
        trilha["ultimo_evento_em"] = float(agora)
        return None
    if float(agora) - float(ultimo) < INTERVALO_PERMANENCIA_SEG:
        return None
    trilha["ultimo_evento_em"] = float(agora)
    return {
        "tipo": "permanencia",
        "trilha_id": trilha["id"],
        "conf": det["conf"],
        "area": det.get("area"),
        "bbox": det["bbox"],
    }


def observar(
    rastreador: dict,
    generation: int,
    deteccoes: list,
    estabilidade: int,
    agora: float | None = None,
) -> list:
    """Atualiza as trilhas desta geracao e devolve as transicoes confirmadas."""
    if rastreador.get("generation") != generation:
        rastreador["trilhas"] = []
        rastreador["generation"] = generation
    estabilidade = max(1, int(estabilidade))
    deteccoes = _fundir_duplicatas(deteccoes)
    trilhas = list(rastreador["trilhas"])
    escolhidos = _associar(trilhas, deteccoes)
    usados_t = {ti for ti, _di in escolhidos}
    usados_d = {di for _ti, di in escolhidos}
    eventos = []
    for ti, di in escolhidos:
        evento = _aplicar_lado(trilhas[ti], deteccoes[di], estabilidade)
        if evento:
            if evento["tipo"] == "entrada" and agora is not None:
                trilhas[ti]["ultimo_evento_em"] = float(agora)
            eventos.append(evento)
        elif agora is not None:
            periodico = _permanencia(trilhas[ti], deteccoes[di], agora)
            if periodico:
                eventos.append(periodico)
    novas = [
        _nova_trilha(rastreador, det, agora)
        for indice, det in enumerate(deteccoes)
        if indice not in usados_d
    ]
    restantes = []
    for indice, trilha in enumerate(trilhas):
        if indice in usados_t:
            restantes.append(trilha)
            continue
        trilha["falhas"] += 1
        trilha["pendente"] = None
        trilha["contagem"] = 0
        if trilha["falhas"] >= estabilidade:
            continue
        restantes.append(trilha)
    rastreador["trilhas"] = restantes + novas
    return eventos


def precisa_acompanhar(rastreador: dict) -> bool:
    """True enquanto alguem confirmado dentro, ou com a transicao ainda aberta."""
    for trilha in rastreador["trilhas"]:
        if trilha["estado"] == "dentro" or trilha["pendente"]:
            return True
    return False


def filtrar_modo(transicoes: list, modo: str) -> list:
    efetivo = modo_efetivo(modo)
    if efetivo == "ambos":
        return list(transicoes)
    if efetivo == "fora":
        return [item for item in transicoes if item["tipo"] == "saida"]
    return [item for item in transicoes if item["tipo"] in ("entrada", "permanencia")]
