"""Entrada e saida por trilha. Sem RTSP e sem pesos."""

from __future__ import annotations

import json
import sys
import threading
import types

import numpy as np

ultralytics = types.ModuleType("ultralytics")
ultralytics.YOLO = object
sys.modules.setdefault("ultralytics", ultralytics)

import detector as detector_mod
from detection_overlay import anotar_transicao, boxes_to_bbox_json
from inference_scheduler import InferRequest
from motion_gate import nome_estado
from person_track import (
    INTERVALO_PERMANENCIA_SEG,
    filtrar_modo,
    iou,
    limpar_rastreador,
    novo_rastreador,
    observar,
    precisa_acompanhar,
)
from area_utils import modo_efetivo


class Box:
    def __init__(self, cls_id, conf, xyxy):
        self.cls = np.array([cls_id])
        self.conf = np.array([conf], dtype=float)
        self.xyxy = [np.array(xyxy, dtype=float)]


class Results:
    def __init__(self, boxes):
        self.boxes = boxes


def _person():
    person = detector_mod.PersonDetector.__new__(detector_mod.PersonDetector)
    person.device = "cpu"
    person._infer_lock = threading.Lock()
    person._scheduler = None
    person.model = lambda frame, device=None, verbose=False: [Results([])]
    return person


def _session(generation=0, gate=None):
    return {
        "generation": generation,
        "ultimo_evento": 0.0,
        "ultimo_diag": 10**9,
        "gate": gate
        or {"yolo_ligado": True, "motion_pending_verify": False, "miss_streak": 0},
        "gate_lock": threading.Lock(),
    }


def _job(person, session, frame, generation=None, modo="ambos", zonas=None):
    events = []

    def on_person(conf, snap, area=None, bbox_json=None):
        events.append((conf, snap, area, bbox_json))

    job = InferRequest(
        camera_id=7,
        generation=session["generation"] if generation is None else generation,
        frame=frame,
        session=session,
        captured_at=0.0,
        rtsp_url="rtsp://camera.local/stream",
        conf_min=0.5,
        cooldown_sec=30,
        on_person=on_person,
        zonas=zonas or [],
        modo=modo,
        should_continue=lambda: True,
    )
    return job, events


def _det(bbox, dentro, conf=0.9, nome="Area"):
    return {
        "bbox": bbox,
        "dentro": dentro,
        "conf": conf,
        "area": {"nome": nome} if dentro else None,
    }


def _passos(sequencia, modo, estabilidade=2, generation=1, tempos=None):
    rastreador = novo_rastreador()
    saida = []
    for indice, deteccoes in enumerate(sequencia):
        agora = None if tempos is None else tempos[indice]
        transicoes = observar(rastreador, generation, deteccoes, estabilidade, agora)
        saida.append(filtrar_modo(transicoes, modo))
    return rastreador, saida


def _tipos(eventos):
    return [item["tipo"] for item in eventos]


def test_pessoa_fora_entrando():
    fora = _det((0, 0, 10, 20), False)
    dentro = _det((0, 0, 10, 20), True)
    _rast, eventos = _passos([[fora], [dentro], [dentro]], "dentro")
    assert _tipos(eventos[0]) == []
    assert _tipos(eventos[1]) == []
    assert _tipos(eventos[2]) == ["entrada"]


def test_pessoa_dentro_permanecendo():
    dentro = _det((0, 0, 10, 20), True)
    _rast, eventos = _passos([[dentro], [dentro], [dentro]], "dentro")
    assert eventos == [[], [], []]


def test_pessoa_dentro_saindo():
    dentro = _det((0, 0, 10, 20), True)
    fora = _det((0, 0, 10, 20), False)
    rast, eventos = _passos([[dentro], [fora], [fora]], "fora", tempos=[0, 1, 2])
    assert eventos == [[], [], []]
    assert rast["trilhas"][0]["estado"] == "fora"
    depois = filtrar_modo(observar(rast, 1, [fora], 2, 30), "fora")
    assert depois == []


def test_pessoa_sempre_fora():
    fora = _det((0, 0, 10, 20), False)
    for modo in ("dentro", "fora", "ambos"):
        rast, eventos = _passos([[fora], [fora], [fora]], modo)
        assert eventos == [[], [], []]
        assert precisa_acompanhar(rast) is False


def test_ja_dentro_na_primeira_identificacao():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos([[dentro], [dentro]], "ambos")
    assert eventos == [[], []]
    assert rast["trilhas"][0]["estado"] == "dentro"
    assert rast["trilhas"][0]["pendente"] is None


def test_desaparece_temporariamente():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos([[dentro], [], [dentro]], "ambos")
    assert eventos == [[], [], []]
    assert len(rast["trilhas"]) == 1
    assert rast["trilhas"][0]["falhas"] == 0


def test_oculta_por_veiculo_nao_gera_saida():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos([[dentro], []], "fora")
    assert eventos == [[], []]
    assert rast["trilhas"][0]["estado"] == "dentro"
    assert rast["trilhas"][0]["falhas"] == 1


def test_duas_pessoas_entrando():
    a_fora = _det((0, 0, 10, 10), False)
    b_fora = _det((40, 40, 55, 55), False)
    a_dentro = _det((0, 0, 10, 10), True)
    b_dentro = _det((40, 40, 55, 55), True)
    _rast, eventos = _passos(
        [[a_fora, b_fora], [a_dentro, b_dentro], [a_dentro, b_dentro]],
        "dentro",
    )
    assert _tipos(eventos[2]) == ["entrada", "entrada"]


def test_uma_entra_enquanto_outra_sai():
    dentro = _det((0, 0, 10, 20), True)
    fora = _det((40, 40, 55, 70), False)
    sai = _det((0, 0, 10, 20), False)
    entra = _det((40, 40, 55, 70), True)
    rast, eventos = _passos([[dentro, fora], [sai, entra], [sai, entra]], "ambos")
    assert _tipos(eventos[2]) == ["entrada"]
    assert {trilha["estado"] for trilha in rast["trilhas"]} == {"dentro", "fora"}


def test_sai_e_entra_de_novo():
    dentro = _det((0, 0, 10, 20), True)
    fora = _det((0, 0, 10, 20), False)
    _rast, eventos = _passos(
        [[fora], [dentro], [dentro], [fora], [fora], [dentro], [dentro]],
        "ambos",
    )
    tipos = [tipo for passo in eventos for tipo in _tipos(passo)]
    assert tipos == ["entrada", "entrada"]


def test_circula_entre_dois_poligonos():
    um = _det((0, 0, 10, 20), True, nome="Um")
    dois = _det((2, 2, 12, 22), True, nome="Dois")
    _rast, eventos = _passos([[um], [dois], [um]], "ambos")
    assert eventos == [[], [], []]


def test_oscilacao_na_borda():
    dentro = _det((0, 0, 10, 20), True)
    fora = _det((0, 0, 10, 20), False)
    _rast, eventos = _passos([[dentro], [fora], [dentro], [dentro]], "ambos")
    assert eventos == [[], [], [], []]


def test_reconexao_limpa_sem_saida():
    rast = novo_rastreador()
    dentro = _det((0, 0, 10, 20), True)
    observar(rast, 1, [dentro], 2)
    limpar_rastreador(rast)
    eventos = filtrar_modo(observar(rast, 2, [dentro], 2), "ambos")
    assert eventos == []
    assert rast["trilhas"][0]["estado"] == "dentro"


def test_geracao_antiga_nao_vira_saida():
    rast = novo_rastreador()
    dentro = _det((0, 0, 10, 20), True)
    fora = _det((0, 0, 10, 20), False)
    observar(rast, 1, [dentro], 2)
    eventos = filtrar_modo(observar(rast, 2, [fora], 2), "fora")
    assert eventos == []
    assert rast["trilhas"][0]["estado"] == "fora"


def test_expiracao_nao_gera_saida():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos([[dentro], [], []], "fora")
    assert eventos == [[], [], []]
    assert rast["trilhas"] == []


def test_transicao_confirmada_nao_repete_e_nao_bloqueia_outra():
    a = _det((0, 0, 10, 10), False)
    b = _det((40, 0, 50, 10), False)
    a_dentro = _det((0, 0, 10, 10), True)
    b_dentro = _det((40, 0, 50, 10), True)
    _rast, eventos = _passos(
        [[a, b], [a_dentro, b], [a_dentro, b_dentro], [a_dentro, b_dentro]],
        "dentro",
    )
    assert _tipos(eventos[2]) == ["entrada"]
    assert _tipos(eventos[3]) == ["entrada"]
    assert eventos[2][0]["trilha_id"] != eventos[3][0]["trilha_id"]


def test_payload_continua_lista_e_nao_troca_o_tipo():
    bruto = boxes_to_bbox_json([(0, 0, 50, 80, 0.8)], 100, 100)
    anotado = anotar_transicao(bruto, "entrada")
    original = json.loads(bruto)
    dados = json.loads(anotado)
    assert isinstance(dados, list)
    assert dados[0]["cls"] == "pessoa"
    assert dados[0]["x1_pct"] == original[0]["x1_pct"]
    assert dados[0]["y2_pct"] == original[0]["y2_pct"]
    assert dados[0]["transicao"] == "entrada"
    assert "tipo_deteccao" not in dados[0]
    assert "transicao" not in original[0]


def test_resultado_velho_nao_mexe_na_trilha():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    session = _session(generation=2)
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 0, "y": 0},
                {"x": 100, "y": 0},
                {"x": 100, "y": 100},
                {"x": 0, "y": 100},
            ]
        },
    }
    job, events = _job(person, session, frame, generation=2, modo="dentro", zonas=[zona])
    person._handle_detection(job, Results([Box(0, 0.9, (10, 10, 40, 80))]), 0.0, 0.01)
    assert events == []
    assert session["rastreador"]["trilhas"][0]["estado"] == "dentro"
    velho, events = _job(person, session, frame, generation=1, modo="dentro", zonas=[zona])
    person._handle_detection(velho, Results([Box(0, 0.9, (70, 70, 90, 95))]), 0.0, 0.01)
    assert events == []
    assert session["rastreador"]["trilhas"][0]["estado"] == "dentro"


def test_quem_sempre_esteve_fora_nao_segura_o_gate():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    gate = {"yolo_ligado": True, "motion_pending_verify": True, "miss_streak": 0}
    session = _session(gate=gate)
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 80, "y": 80},
                {"x": 100, "y": 80},
                {"x": 100, "y": 100},
                {"x": 80, "y": 100},
            ]
        },
    }
    job, events = _job(person, session, frame, modo="dentro", zonas=[zona])
    person._handle_detection(job, Results([Box(0, 0.9, (0, 0, 10, 10))]), 0.0, 0.01)
    assert events == []
    assert gate["yolo_ligado"] is False


def test_veiculo_nao_conta_como_pessoa_vista():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    session = _session()
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 0, "y": 0},
                {"x": 100, "y": 0},
                {"x": 100, "y": 100},
                {"x": 0, "y": 100},
            ]
        },
    }
    job, events = _job(person, session, frame, modo="fora", zonas=[zona])
    person._handle_detection(job, Results([Box(0, 0.9, (10, 10, 40, 80))]), 0.0, 0.01)
    person._handle_detection(job, Results([Box(2, 0.99, (10, 10, 40, 80))]), 0.0, 0.01)
    assert events == []
    assert session["rastreador"]["trilhas"][0]["falhas"] == 1
    assert session["rastreador"]["trilhas"][0]["estado"] == "dentro"


def _grade(quantidade, dentro, largura=8, passo=10):
    return [
        _det((indice * passo, 0, indice * passo + largura, 20), dentro)
        for indice in range(quantidade)
    ]


def _eventos_de(passos):
    return [tipo for passo in passos for tipo in _tipos(passo)]


def test_cinco_pessoas_simultaneas():
    rast, eventos = _passos([_grade(5, False), _grade(5, True), _grade(5, True)], "ambos")
    assert _eventos_de(eventos) == ["entrada"] * 5
    ids = [trilha["id"] for trilha in rast["trilhas"]]
    assert len(ids) == 5
    assert len(set(ids)) == 5
    assert {trilha["estado"] for trilha in rast["trilhas"]} == {"dentro"}
    assert all(trilha["pendente"] is None for trilha in rast["trilhas"])


def test_dez_pessoas_simultaneas():
    rast, eventos = _passos([_grade(10, False), _grade(10, True), _grade(10, True)], "ambos")
    assert _eventos_de(eventos) == ["entrada"] * 10
    ids = [trilha["id"] for trilha in rast["trilhas"]]
    assert len(ids) == 10
    assert len(set(ids)) == 10
    assert {trilha["estado"] for trilha in rast["trilhas"]} == {"dentro"}


def test_duas_pessoas_cruzando_trajetorias():
    a0 = _det((0, 0, 20, 40), True)
    b0 = _det((50, 0, 70, 40), False)
    a1 = _det((15, 0, 35, 40), True)
    b1 = _det((35, 0, 55, 40), False)
    a2 = _det((30, 0, 50, 40), False)
    b2 = _det((20, 0, 40, 40), True)
    a3 = _det((45, 0, 65, 40), False)
    b3 = _det((5, 0, 25, 40), True)
    assert iou(a1["bbox"], a2["bbox"]) < iou(a1["bbox"], b2["bbox"])
    assert iou(b1["bbox"], b2["bbox"]) < iou(b1["bbox"], a2["bbox"])
    rast = novo_rastreador()
    observar(rast, 1, [a0, b0], 2)
    observar(rast, 1, [a1, b1], 2)
    id_dentro = next(trilha["id"] for trilha in rast["trilhas"] if trilha["estado"] == "dentro")
    id_fora = next(trilha["id"] for trilha in rast["trilhas"] if trilha["estado"] == "fora")
    no_cruzamento = observar(rast, 1, [a2, b2], 2)
    depois = observar(rast, 1, [a3, b3], 2)
    por_id = {evento["trilha_id"]: evento["tipo"] for evento in no_cruzamento + depois}
    assert por_id.get(id_dentro) == "saida"
    assert por_id.get(id_fora) == "entrada"
    assert len(por_id) == 2


def test_deslocamento_com_iou_zero():
    origem = _det((0, 0, 10, 20), False)
    destino = _det((10, 0, 20, 20), True)
    assert iou(origem["bbox"], destino["bbox"]) == 0.0
    rast = novo_rastreador()
    observar(rast, 1, [origem], 2)
    identificador = rast["trilhas"][0]["id"]
    primeiro = observar(rast, 1, [destino], 2)
    segundo = observar(rast, 1, [destino], 2)
    assert [evento["tipo"] for evento in primeiro + segundo] == ["entrada"]
    assert [trilha["id"] for trilha in rast["trilhas"]] == [identificador]
    assert rast["trilhas"][0]["estado"] == "dentro"


def test_duas_caixas_da_mesma_pessoa():
    caixa_a = (0, 0, 20, 40)
    caixa_b = (2, 0, 22, 40)
    assert iou(caixa_a, caixa_b) > 0.5
    fora = [_det(caixa_a, False), _det(caixa_b, False)]
    dentro = [_det(caixa_a, True), _det(caixa_b, True)]
    rast, eventos = _passos([fora, dentro, dentro], "ambos")
    assert _eventos_de(eventos) == ["entrada"]
    assert len(rast["trilhas"]) == 1
    assert rast["trilhas"][0]["estado"] == "dentro"


def test_uma_deteccao_fora_e_desaparecimento_nao_e_saida():
    dentro = _det((0, 0, 20, 40), True)
    fora = _det((10, 0, 30, 40), False)
    assert iou(dentro["bbox"], fora["bbox"]) > 0.0
    rast, eventos = _passos([[dentro], [fora], []], "fora")
    assert eventos == [[], [], []]
    assert len(rast["trilhas"]) == 1
    assert rast["trilhas"][0]["estado"] == "dentro"
    assert rast["trilhas"][0]["pendente"] is None
    assert rast["trilhas"][0]["falhas"] == 1


def test_gate_permanece_aberto_na_saida_pendente():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    gate = {"yolo_ligado": True, "motion_pending_verify": True, "miss_streak": 0}
    session = _session(gate=gate)
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 0, "y": 0},
                {"x": 30, "y": 0},
                {"x": 30, "y": 100},
                {"x": 0, "y": 100},
            ]
        },
    }
    dentro, events = _job(person, session, frame, modo="fora", zonas=[zona])
    person._handle_detection(dentro, Results([Box(0, 0.9, (0, 10, 28, 90))]), 0.0, 0.01)
    assert events == []
    assert nome_estado(gate, True) == "acompanhando"
    saindo, events = _job(person, session, frame, modo="fora", zonas=[zona])
    person._handle_detection(saindo, Results([Box(0, 0.9, (18, 10, 62, 90))]), 0.0, 0.01)
    assert events == []
    trilha = session["rastreador"]["trilhas"][0]
    assert trilha["estado"] == "dentro"
    assert trilha["pendente"] == "fora"
    assert precisa_acompanhar(session["rastreador"]) is True
    assert gate["yolo_ligado"] is True
    assert gate["motion_pending_verify"] is False
    assert gate["miss_streak"] == 0
    assert nome_estado(gate, True) == "acompanhando"


def test_pessoa_distante_nao_herda_estado_de_outra():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos([[dentro], [dentro]], "ambos")
    assert eventos == [[], []]
    identificador = rast["trilhas"][0]["id"]
    distante = _det((80, 0, 90, 20), False)
    assert iou(dentro["bbox"], distante["bbox"]) == 0.0
    transicoes = filtrar_modo(observar(rast, 1, [distante], 2), "ambos")
    assert transicoes == []
    por_id = {trilha["id"]: trilha for trilha in rast["trilhas"]}
    assert por_id[identificador]["estado"] == "dentro"
    assert por_id[identificador]["pendente"] is None
    assert por_id[identificador]["falhas"] == 1
    nova = [trilha for trilha in rast["trilhas"] if trilha["id"] != identificador]
    assert len(nova) == 1
    assert nova[0]["estado"] == "fora"
    assert nova[0]["pendente"] is None


def _cruza(a0, b0, a1, b1, a2, b2, a3, b3):
    assert iou(a1["bbox"], a2["bbox"]) < iou(a1["bbox"], b2["bbox"])
    assert iou(b1["bbox"], b2["bbox"]) < iou(b1["bbox"], a2["bbox"])
    rast = novo_rastreador()
    observar(rast, 1, [a0, b0], 2)
    observar(rast, 1, [a1, b1], 2)
    id_dentro = next(trilha["id"] for trilha in rast["trilhas"] if trilha["estado"] == "dentro")
    id_fora = next(trilha["id"] for trilha in rast["trilhas"] if trilha["estado"] == "fora")
    no_cruzamento = observar(rast, 1, [a2, b2], 2)
    depois = observar(rast, 1, [a3, b3], 2)
    por_id = {evento["trilha_id"]: evento["tipo"] for evento in no_cruzamento + depois}
    assert por_id.get(id_dentro) == "saida"
    assert por_id.get(id_fora) == "entrada"
    assert len(por_id) == 2
    assert len(rast["trilhas"]) == 2


def test_cruzamento_vertical():
    _cruza(
        _det((0, 0, 40, 20), True),
        _det((0, 50, 40, 70), False),
        _det((0, 15, 40, 35), True),
        _det((0, 35, 40, 55), False),
        _det((0, 30, 40, 50), False),
        _det((0, 20, 40, 40), True),
        _det((0, 45, 40, 65), False),
        _det((0, 5, 40, 25), True),
    )


def test_cruzamento_diagonal():
    _cruza(
        _det((0, 0, 20, 20), True),
        _det((50, 50, 70, 70), False),
        _det((15, 15, 35, 35), True),
        _det((35, 35, 55, 55), False),
        _det((30, 30, 50, 50), False),
        _det((20, 20, 40, 40), True),
        _det((45, 45, 65, 65), False),
        _det((5, 5, 25, 25), True),
    )


def test_duas_pessoas_sobrepostas_nao_fundem():
    caixa_a = (0, 0, 20, 40)
    caixa_b = (6, 0, 26, 40)
    assert 0.0 < iou(caixa_a, caixa_b) < 0.75
    fora = [_det(caixa_a, False), _det(caixa_b, False)]
    dentro = [_det(caixa_a, True), _det(caixa_b, True)]
    rast, eventos = _passos([fora, dentro, dentro], "ambos")
    assert sorted(_eventos_de(eventos)) == ["entrada", "entrada"]
    ids = [trilha["id"] for trilha in rast["trilhas"]]
    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert {trilha["estado"] for trilha in rast["trilhas"]} == {"dentro"}


def test_duplicata_fica_com_a_maior_confianca():
    baixa = _det((0, 0, 20, 40), False, conf=0.6)
    alta = _det((2, 0, 22, 40), False, conf=0.95)
    rast, eventos = _passos([[baixa, alta]], "ambos")
    assert eventos == [[]]
    assert len(rast["trilhas"]) == 1
    assert rast["trilhas"][0]["bbox"] == alta["bbox"]
    assert rast["trilhas"][0]["estado"] == "fora"


def test_proximidade_so_liga_o_candidato_sem_ambiguidade():
    origem = _det((0, 0, 10, 20), False)
    perto = _det((10, 0, 20, 20), True)
    longe = _det((80, 0, 90, 20), True)
    assert iou(origem["bbox"], perto["bbox"]) == 0.0
    assert iou(origem["bbox"], longe["bbox"]) == 0.0
    rast = novo_rastreador()
    observar(rast, 1, [origem], 2)
    identificador = rast["trilhas"][0]["id"]
    primeiro = observar(rast, 1, [perto, longe], 2)
    assert primeiro == []
    por_id = {trilha["id"]: trilha for trilha in rast["trilhas"]}
    assert por_id[identificador]["pendente"] == "dentro"
    assert por_id[identificador]["contagem"] == 1
    outras = [trilha for trilha in rast["trilhas"] if trilha["id"] != identificador]
    assert len(outras) == 1
    assert outras[0]["estado"] == "dentro"
    assert outras[0]["pendente"] is None
    segundo = observar(rast, 1, [perto, longe], 2)
    assert [evento["tipo"] for evento in segundo] == ["entrada"]
    assert segundo[0]["trilha_id"] == identificador


def test_dois_candidatos_proximos_sem_sobreposicao_nao_herdam():
    origem = _det((0, 0, 10, 20), True)
    um = _det((10, 0, 20, 20), False)
    dois = _det((14, 0, 24, 20), False)
    assert iou(origem["bbox"], um["bbox"]) == 0.0
    assert iou(origem["bbox"], dois["bbox"]) == 0.0
    rast = novo_rastreador()
    observar(rast, 1, [origem], 2)
    identificador = rast["trilhas"][0]["id"]
    eventos = observar(rast, 1, [um, dois], 2)
    assert eventos == []
    por_id = {trilha["id"]: trilha for trilha in rast["trilhas"]}
    assert por_id[identificador]["estado"] == "dentro"
    assert por_id[identificador]["falhas"] == 1
    assert por_id[identificador]["pendente"] is None
    novas = [trilha for trilha in rast["trilhas"] if trilha["id"] != identificador]
    assert len(novas) == 2
    assert {trilha["estado"] for trilha in novas} == {"fora"}


def test_intervalo_permanencia_e_cinco_segundos():
    assert INTERVALO_PERMANENCIA_SEG == 5


def test_primeira_entrada_gera_evento():
    fora = _det((0, 0, 10, 20), False)
    dentro = _det((0, 0, 10, 20), True)
    _rast, eventos = _passos(
        [[fora], [dentro], [dentro]],
        "dentro",
        tempos=[0, 0.1, 0.2],
    )
    assert _tipos(eventos[0]) == []
    assert _tipos(eventos[1]) == []
    assert _tipos(eventos[2]) == ["entrada"]


def test_permanencia_so_depois_de_cinco_segundos():
    fora = _det((0, 0, 10, 20), False)
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos(
        [[fora], [dentro], [dentro], [dentro], [dentro]],
        "dentro",
        tempos=[0, 0.1, 0.2, 4.999, 5.2],
    )
    assert _tipos(eventos[2]) == ["entrada"]
    assert eventos[3] == []
    assert _tipos(eventos[4]) == ["permanencia"]
    assert rast["trilhas"][0]["ultimo_evento_em"] == 5.2
    repetido = filtrar_modo(observar(rast, 1, [dentro], 2, 5.2), "dentro")
    assert repetido == []


def test_permanencia_continua_a_cada_cinco_segundos():
    dentro = _det((0, 0, 10, 20), True)
    _rast, eventos = _passos(
        [[dentro], [dentro], [dentro], [dentro]],
        "dentro",
        tempos=[0, 5, 10, 15],
    )
    assert _tipos(eventos[0]) == []
    assert _tipos(eventos[1]) == ["permanencia"]
    assert _tipos(eventos[2]) == ["permanencia"]
    assert _tipos(eventos[3]) == ["permanencia"]


def test_duas_pessoas_tem_intervalos_independentes():
    a_fora = _det((0, 0, 10, 10), False)
    b_fora = _det((40, 0, 50, 10), False)
    a_dentro = _det((0, 0, 10, 10), True)
    b_dentro = _det((40, 0, 50, 10), True)
    _rast, eventos = _passos(
        [
            [a_fora, b_fora],
            [a_dentro, b_fora],
            [a_dentro, b_fora],
            [a_dentro, b_dentro],
            [a_dentro, b_dentro],
            [a_dentro, b_dentro],
            [a_dentro, b_dentro],
        ],
        "ambos",
        tempos=[0, 0, 0, 3, 3, 5, 8],
    )
    assert _tipos(eventos[2]) == ["entrada"]
    assert _tipos(eventos[4]) == ["entrada"]
    assert _tipos(eventos[5]) == ["permanencia"]
    assert eventos[5][0]["trilha_id"] == 1
    assert _tipos(eventos[6]) == ["permanencia"]
    assert eventos[6][0]["trilha_id"] == 2


def test_quem_sai_deixa_de_gerar_eventos():
    fora = _det((0, 0, 10, 20), False)
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos(
        [[fora], [dentro], [dentro], [dentro], [fora], [fora], [fora]],
        "dentro",
        tempos=[0, 0.1, 0.2, 5.2, 6, 7, 30],
    )
    assert _tipos(eventos[2]) == ["entrada"]
    assert _tipos(eventos[3]) == ["permanencia"]
    assert eventos[4] == []
    assert eventos[5] == []
    assert eventos[6] == []
    assert rast["trilhas"][0]["estado"] == "fora"
    assert "saida" not in _eventos_de(eventos)


def test_desaparecimento_nao_gera_saida_nem_permanencia():
    dentro = _det((0, 0, 10, 20), True)
    rast, eventos = _passos(
        [[dentro], [dentro], [], []],
        "fora",
        tempos=[0, 5, 6, 7],
    )
    assert _tipos(eventos[0]) == []
    assert _tipos(eventos[1]) == ["permanencia"]
    assert eventos[2] == []
    assert eventos[3] == []
    assert rast["trilhas"] == []


def test_combo_inteiro_vale_como_dentro():
    for modo in ("dentro", "fora", "ambos"):
        assert modo_efetivo(modo) == "dentro"
        fora = _det((0, 0, 10, 20), False)
        dentro = _det((0, 0, 10, 20), True)
        _rast, eventos = _passos(
            [[fora], [dentro], [dentro]],
            modo,
            tempos=[0, 1, 2],
        )
        assert _eventos_de(eventos) == ["entrada"]
        so_fora = _det((0, 0, 10, 20), False)
        _rast, vazios = _passos(
            [[so_fora], [so_fora], [so_fora]],
            modo,
            tempos=[0, 5, 10],
        )
        assert vazios == [[], [], []]


def test_pessoa_fora_do_poligono_nao_gera_evento_em_nenhum_modo():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 70, "y": 70},
                {"x": 100, "y": 70},
                {"x": 100, "y": 100},
                {"x": 70, "y": 100},
            ]
        },
    }
    for modo in ("dentro", "fora", "ambos"):
        session = _session()
        for instante in (0, 5, 10):
            job, events = _job(person, session, frame, modo=modo, zonas=[zona])
            job.captured_at = instante
            person._handle_detection(
                job,
                Results([Box(0, 0.9, (0, 0, 10, 20))]),
                0.0,
                0.01,
            )
            assert events == []


def test_reconexao_nao_reutiliza_intervalo():
    dentro = _det((0, 0, 10, 20), True)
    rast = novo_rastreador()
    observar(rast, 1, [dentro], 2, 0)
    primeiro = filtrar_modo(observar(rast, 1, [dentro], 2, 5), "dentro")
    assert _tipos(primeiro) == ["permanencia"]
    limpar_rastreador(rast)
    logo_depois = filtrar_modo(observar(rast, 2, [dentro], 2, 6), "dentro")
    assert logo_depois == []
    ainda = filtrar_modo(observar(rast, 2, [dentro], 2, 10.9), "dentro")
    assert ainda == []
    de_novo = filtrar_modo(observar(rast, 2, [dentro], 2, 11), "dentro")
    assert _tipos(de_novo) == ["permanencia"]


def test_geracao_antiga_nao_gera_evento():
    person = _person()
    frame = np.zeros((100, 100, 3), np.uint8)
    session = _session(generation=2)
    zona = {
        "ativo": True,
        "nome": "Area",
        "poligono_json": {
            "pontos": [
                {"x": 0, "y": 0},
                {"x": 100, "y": 0},
                {"x": 100, "y": 100},
                {"x": 0, "y": 100},
            ]
        },
    }
    job, events = _job(person, session, frame, generation=2, modo="fora", zonas=[zona])
    job.captured_at = 0
    person._handle_detection(job, Results([Box(0, 0.9, (10, 10, 40, 80))]), 0.0, 0.01)
    assert events == []
    session["rastreador"]["trilhas"][0]["ultimo_evento_em"] = 0.0
    velho, events = _job(person, session, frame, generation=1, modo="fora", zonas=[zona])
    velho.captured_at = 10
    person._handle_detection(velho, Results([Box(0, 0.9, (10, 10, 40, 80))]), 0.0, 0.01)
    assert events == []
    assert session["rastreador"]["trilhas"][0]["ultimo_evento_em"] == 0.0
    atual, events = _job(person, session, frame, generation=2, modo="fora", zonas=[zona])
    atual.captured_at = 5
    person._handle_detection(atual, Results([Box(0, 0.9, (10, 10, 40, 80))]), 0.0, 0.01)
    assert len(events) == 1
    dados = json.loads(events[0][3])
    assert dados[0]["transicao"] == "permanencia"
    assert dados[0]["cls"] == "pessoa"


def test_deduplicacao_continua_um_evento_por_intervalo():
    caixa_a = (0, 0, 20, 40)
    caixa_b = (2, 0, 22, 40)
    assert iou(caixa_a, caixa_b) > 0.5
    fora = [_det(caixa_a, False, conf=0.6), _det(caixa_b, False, conf=0.95)]
    dentro = [_det(caixa_a, True, conf=0.6), _det(caixa_b, True, conf=0.95)]
    rast, eventos = _passos(
        [fora, dentro, dentro, dentro],
        "ambos",
        tempos=[0, 0.1, 0.2, 5.2],
    )
    assert _eventos_de(eventos) == ["entrada", "permanencia"]
    assert len(rast["trilhas"]) == 1
