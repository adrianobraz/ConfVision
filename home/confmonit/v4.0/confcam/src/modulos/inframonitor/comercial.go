package inframonitor

import (
	"math"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	tetoCPUHost       = 70.0
	tetoRAMHost       = 0.75
	tetoRAMPct        = 75.0
	tetoDiscoPct      = 80.0
	tetoLimiteServico = 0.80
	tetoLink          = 0.70
	minAmostrasPorN   = 3
	minAmostrasExibir = 4
	minTotalExibir    = 8
	alertaRazao       = 0.80
	coletaMaxAtraso   = 60 * time.Second
	r2Minimo          = 0.30
	janelaRecente     = 2 * time.Hour
	spanMinimoMudanca = 6 * time.Hour
	msgAguardando     = "Aguardando medições para calcular capacidade"
	msgVariacao       = "Aguardando variação de câmeras. A quantidade permaneceu constante e ainda não há como estimar o custo incremental."
	msgColetando      = "Coletando histórico. Há mais de uma quantidade de câmeras, mas ainda sem amostras suficientes em cada uma."
	msgPreliminar     = "Estimativa preliminar. A confiança ainda é baixa."
	msgCalculada      = "Capacidade calculada pelo menor recurso medido de cada servidor."
	msgMudanca        = "O comportamento do Worker mudou. As amostras antigas foram separadas e ainda falta variação na condição atual."
	msgDesatualizado  = "Dados desatualizados."
	msgWorker         = "Este Worker está chegando ao limite. Recomendamos expandir antes de receber novas câmeras."
	msgVPS            = "A capacidade física desta VPS está próxima do limite. Recomendamos adicionar outro servidor ou contratar uma VPS superior."
	msgAmbos          = "O Worker e a VPS estão no limite ao mesmo tempo. Ampliar somente o Worker não resolve. Recomendamos uma VPS maior ou outro servidor."
	margemTexto       = "teto de 70% da CPU da maquina e 80% do limite do container"
	msgUmMonitor      = "Um monitor conectado. A capacidade mostrada e somente deste servidor."
)

// Ponto é uma medição real: N câmeras da modalidade e o consumo naquele instante.
type Ponto struct {
	Quando  time.Time
	N       float64
	Consumo float64
}

// Recurso entra na conta só quando a medição existe.
// Teto é o limite operacional seguro, nunca 100%.
type Recurso struct {
	Nome        string
	Pontos      []Ponto
	Teto        float64
	TetoOK      bool
	Obrigatorio bool
}

type ModalidadeVista struct {
	Nome       string   `json:"nome"`
	Titulo     string   `json:"titulo"`
	Estado     string   `json:"estado"`
	Mensagem   string   `json:"mensagem"`
	Cameras    *int     `json:"cameras,omitempty"`
	Gargalo    string   `json:"gargalo,omitempty"`
	Confianca  string   `json:"confianca,omitempty"`
	Amostras   int      `json:"amostras,omitempty"`
	Periodo    string   `json:"periodo,omitempty"`
	Margem     string   `json:"margem,omitempty"`
	Recursos   []string `json:"recursos,omitempty"`
	Ausentes   []string `json:"ausentes,omitempty"`
	Observacao    string   `json:"observacao,omitempty"`
	Soma          *int     `json:"soma,omitempty"`
	Situacao      string   `json:"situacao,omitempty"`
	ConsumoCamera *float64 `json:"consumo_camera,omitempty"`
	ConsumoBase   *float64 `json:"consumo_base,omitempty"`
	Ajuste        float64  `json:"ajuste,omitempty"`
}

type ServidorComercial struct {
	ID          string            `json:"id"`
	Modalidades []ModalidadeVista `json:"modalidades"`
	Alerta      string            `json:"alerta,omitempty"`
}

type ComercialPainel struct {
	Mensagem    string              `json:"mensagem"`
	Escopo      string              `json:"escopo,omitempty"`
	Monitores   int                 `json:"monitores"`
	Modalidades []ModalidadeVista   `json:"modalidades"`
	Servidores  []ServidorComercial `json:"servidores"`
}

// Instante junta as leituras de um mesmo horário e de um mesmo servidor.
type Instante struct {
	Quando          time.Time
	HostCPU         *float64
	HostRAM         *float64
	RAMTotal        *float64
	Nucleos         *float64
	WorkerCPU       *float64
	WorkerMem       *float64
	WorkerLimiteCPU *float64
	WorkerLimiteMem *float64
	CamerasAbertas  *float64
	MTXCPU          *float64
	PathsProntos    *float64
	LinkMbps        *float64
	RedeRX          *float64
	RedeTX          *float64
	DiscoUsado      *float64
	DiscoTotal      *float64
	GPUEmUso        string
	FPSRecebido     *float64
	ResolucaoMax    string
	Servicos        string
	FilaEventos     *float64
	fpsSoma         float64
	fpsN            int
	pxMax           int
}

type Pressao struct {
	WorkerNucleos float64
	LimiteNucleos float64
	LimiteOK      bool
	HostCPU       float64
	HostOK        bool
	RamPct        float64
	RamOK         bool
	DiscoPct      float64
	DiscoOK       bool
}

func EstimarModalidade(nome, titulo string, recursos []Recurso) ModalidadeVista {
	out := ModalidadeVista{
		Nome:     nome,
		Titulo:   titulo,
		Estado:   "aguardando",
		Mensagem: msgAguardando,
		Situacao: "aguardando",
	}
	type candidato struct {
		cap  int
		nome string
		ap   aprendido
	}
	var caps []candidato
	var usados []string
	var ausentes []string
	bloqueia := false
	motivoBloqueio := ""
	conf := "alta"
	amostras := 0
	var desde, ate time.Time
	for _, rec := range recursos {
		ap, ok := aprender(rec.Pontos)
		if !ok || !rec.TetoOK {
			if !rec.TetoOK && ap.Motivo == "" {
				ap.Motivo = "teto"
			}
			ausentes = append(ausentes, rotuloAusente(rec.Nome, ap.Motivo))
			if rec.Obrigatorio {
				bloqueia = true
				if motivoBloqueio == "" {
					motivoBloqueio = ap.Motivo
				}
			}
			continue
		}
		if ap.Base < 0 {
			ausentes = append(ausentes, rec.Nome+" consumo-base negativo")
			if rec.Obrigatorio {
				bloqueia = true
				if motivoBloqueio == "" {
					motivoBloqueio = "base"
				}
			}
			continue
		}
		folga := rec.Teto - ap.Base
		maximo := 0
		if folga > 0 && ap.Slope > 0 {
			maximo = int(math.Floor(folga / ap.Slope))
		}
		caps = append(caps, candidato{cap: maximo, nome: rec.Nome, ap: ap})
		usados = append(usados, rec.Nome)
		amostras += ap.Amostras
		if desde.IsZero() || ap.Desde.Before(desde) {
			desde = ap.Desde
		}
		if ap.Ate.After(ate) {
			ate = ap.Ate
		}
		conf = piorConfianca(conf, ap.Confianca)
	}
	out.Ausentes = ausentes
	if bloqueia || len(caps) == 0 {
		out.Mensagem = mensagemMotivo(motivoBloqueio)
		out.Situacao = situacaoMotivo(motivoBloqueio)
		return out
	}
	if len(ausentes) > 0 {
		conf = piorConfianca(conf, "media")
	}
	escolhido := caps[0]
	for _, item := range caps[1:] {
		if item.cap < escolhido.cap {
			escolhido = item
		}
	}
	out.Cameras = &escolhido.cap
	out.Gargalo = escolhido.nome
	out.Confianca = conf
	out.Amostras = amostras
	out.Recursos = usados
	out.Margem = margemTexto
	out.ConsumoCamera = floatPtr(escolhido.ap.Slope)
	out.ConsumoBase = floatPtr(escolhido.ap.Base)
	out.Ajuste = escolhido.ap.R2
	if escolhido.ap.Atipicos > 0 {
		out.Observacao = "Valores atipicos ficaram fora do ajuste."
	}
	if escolhido.ap.Motivo == "recente" {
		nota := "A estimativa usa so o comportamento recente."
		if out.Observacao == "" {
			out.Observacao = nota
		} else {
			out.Observacao = out.Observacao + " " + nota
		}
	}
	if !desde.IsZero() {
		out.Periodo = desde.UTC().Format(time.RFC3339) + " — " + ate.UTC().Format(time.RFC3339)
	}
	if conf == "baixa" {
		out.Estado = "preliminar"
		out.Situacao = "preliminar"
		out.Mensagem = msgPreliminar
		return out
	}
	out.Estado = "estimado"
	out.Situacao = "calculada"
	out.Mensagem = ""
	return out
}

type aprendido struct {
	Slope     float64
	Base      float64
	R2        float64
	Confianca string
	Amostras  int
	Niveis    int
	Desde     time.Time
	Ate       time.Time
	Motivo    string
	Atipicos  int
}

// aprender ajusta consumo = base + incremental × N com as amostras individuais.
// Quantidade com menos de 3 amostras não entra. Sem duas quantidades válidas não há inclinação.
func aprender(pontos []Ponto) (aprendido, bool) {
	pontos = pontosValidos(pontos)
	if len(pontos) == 0 {
		return aprendido{Motivo: "amostras"}, false
	}
	pontos, atipicos := semAtipicos(pontos)
	if mudou, recente := comportamentoMudou(pontos); mudou {
		if motivoQuantidade(recente) != "" {
			return aprendido{Motivo: "mudanca", Atipicos: atipicos}, false
		}
		ap, ok := ajustar(recente, atipicos)
		if !ok {
			ap.Motivo = "mudanca"
			ap.Atipicos = atipicos
			return ap, false
		}
		ap.Confianca = piorConfianca(ap.Confianca, "media")
		ap.Motivo = "recente"
		ap.Atipicos = atipicos
		return ap, true
	}
	if motivo := motivoQuantidade(pontos); motivo != "" {
		return aprendido{Motivo: motivo, Atipicos: atipicos}, false
	}
	return ajustar(filtrarN(pontos, minAmostrasExibir), atipicos)
}

func ajustar(pontos []Ponto, atipicos int) (aprendido, bool) {
	pontos = filtrarN(pontos, minAmostrasExibir)
	if motivoQuantidade(pontos) != "" {
		return aprendido{Motivo: "coletando", Atipicos: atipicos}, false
	}
	xs, ys, desde, ate, niveis := eixos(pontos)
	slope, base, r2 := ols(xs, ys)
	if slope <= 0 {
		return aprendido{Motivo: "inclinacao", Atipicos: atipicos, R2: r2}, false
	}
	if r2 < r2Minimo {
		return aprendido{Motivo: "ajuste", Atipicos: atipicos, R2: r2}, false
	}
	return aprendido{
		Slope: slope, Base: base, R2: r2,
		Confianca: confiancaDe(niveis, len(pontos), r2),
		Amostras:  len(pontos), Niveis: niveis,
		Desde: desde, Ate: ate, Atipicos: atipicos,
	}, true
}

func confiancaDe(niveis, amostras int, r2 float64) string {
	if niveis >= 3 && amostras >= 12 && r2 >= 0.6 {
		return "alta"
	}
	if niveis >= 2 && amostras >= minTotalExibir && r2 >= 0.5 {
		return "media"
	}
	return "baixa"
}

func ols(xs, ys []float64) (slope, intercept, r2 float64) {
	n := float64(len(xs))
	var sx, sy, sxx, sxy float64
	for i := range xs {
		sx += xs[i]
		sy += ys[i]
		sxx += xs[i] * xs[i]
		sxy += xs[i] * ys[i]
	}
	den := n*sxx - sx*sx
	if den == 0 {
		return 0, 0, 0
	}
	slope = (n*sxy - sx*sy) / den
	intercept = (sy - slope*sx) / n
	var ssTot, ssRes float64
	mean := sy / n
	for i := range xs {
		pred := intercept + slope*xs[i]
		ssRes += (ys[i] - pred) * (ys[i] - pred)
		ssTot += (ys[i] - mean) * (ys[i] - mean)
	}
	if ssTot == 0 {
		return slope, intercept, 1
	}
	return slope, intercept, 1 - ssRes/ssTot
}

func pontosValidos(pontos []Ponto) []Ponto {
	var out []Ponto
	for _, p := range pontos {
		if p.N < 0 || math.IsNaN(p.N) || math.IsInf(p.N, 0) {
			continue
		}
		if math.IsNaN(p.Consumo) || math.IsInf(p.Consumo, 0) {
			continue
		}
		out = append(out, p)
	}
	return out
}

func contagemPorN(pontos []Ponto) map[int]int {
	contagem := map[int]int{}
	for _, p := range pontos {
		contagem[int(math.Round(p.N))]++
	}
	return contagem
}

func filtrarN(pontos []Ponto, minimo int) []Ponto {
	contagem := contagemPorN(pontos)
	var out []Ponto
	for _, p := range pontos {
		if contagem[int(math.Round(p.N))] >= minimo {
			out = append(out, p)
		}
	}
	return out
}

func motivoQuantidade(pontos []Ponto) string {
	contagem := contagemPorN(pontos)
	niveis := 0
	total := 0
	menor := 0
	for _, n := range contagem {
		if n < minAmostrasPorN {
			continue
		}
		niveis++
		total += n
		if menor == 0 || n < menor {
			menor = n
		}
	}
	if niveis < 2 {
		return "variacao"
	}
	if menor < minAmostrasExibir || total < minTotalExibir {
		return "coletando"
	}
	return ""
}

func eixos(pontos []Ponto) (xs, ys []float64, desde, ate time.Time, niveis int) {
	vistos := map[int]bool{}
	for _, p := range pontos {
		xs = append(xs, p.N)
		ys = append(ys, p.Consumo)
		vistos[int(math.Round(p.N))] = true
		if desde.IsZero() || p.Quando.Before(desde) {
			desde = p.Quando
		}
		if p.Quando.After(ate) {
			ate = p.Quando
		}
	}
	return xs, ys, desde, ate, len(vistos)
}

func semAtipicos(pontos []Ponto) ([]Ponto, int) {
	grupos := map[int][]Ponto{}
	var ordem []int
	for _, p := range pontos {
		chave := int(math.Round(p.N))
		if _, ok := grupos[chave]; !ok {
			ordem = append(ordem, chave)
		}
		grupos[chave] = append(grupos[chave], p)
	}
	var out []Ponto
	removidos := 0
	for _, chave := range ordem {
		grupo := grupos[chave]
		if len(grupo) < minAmostrasExibir {
			out = append(out, grupo...)
			continue
		}
		valores := make([]float64, len(grupo))
		for i, p := range grupo {
			valores[i] = p.Consumo
		}
		med := mediana(valores)
		desvios := make([]float64, len(valores))
		for i, v := range valores {
			desvios[i] = math.Abs(v - med)
		}
		limite := 3 * mediana(desvios)
		if limite == 0 {
			limite = math.Max(0.05, math.Abs(med)*0.25)
		}
		for _, p := range grupo {
			if math.Abs(p.Consumo-med) > limite {
				removidos++
				continue
			}
			out = append(out, p)
		}
	}
	return out, removidos
}

func mediana(valores []float64) float64 {
	if len(valores) == 0 {
		return 0
	}
	ord := append([]float64(nil), valores...)
	sort.Float64s(ord)
	meio := len(ord) / 2
	if len(ord)%2 == 1 {
		return ord[meio]
	}
	return (ord[meio-1] + ord[meio]) / 2
}

func comportamentoMudou(pontos []Ponto) (bool, []Ponto) {
	_, _, desde, ate, _ := eixos(pontos)
	if ate.Sub(desde) < spanMinimoMudanca {
		return false, nil
	}
	corte := ate.Add(-janelaRecente)
	var antigo, recente []Ponto
	for _, p := range pontos {
		if p.Quando.Before(corte) {
			antigo = append(antigo, p)
		} else {
			recente = append(recente, p)
		}
	}
	if len(recente) < minAmostrasPorN || len(antigo) < minAmostrasPorN {
		return false, nil
	}
	recenteQ := filtrarN(recente, minAmostrasPorN)
	antigoQ := filtrarN(antigo, minAmostrasPorN)
	if niveisDe(recenteQ) >= 2 {
		if niveisDe(antigoQ) < 2 {
			return true, recenteQ
		}
		sNovo, _, rNovo := olsDe(recenteQ)
		sVelho, _, rVelho := olsDe(antigoQ)
		if rNovo >= r2Minimo && rVelho >= r2Minimo && sVelho > 0 && math.Abs(sNovo-sVelho)/sVelho > 0.40 {
			return true, recenteQ
		}
		return false, nil
	}
	if niveisDe(antigoQ) < 2 {
		return false, nil
	}
	slope, base, r2 := olsDe(antigoQ)
	if r2 < r2Minimo || slope <= 0 {
		return false, nil
	}
	if desvioSistematico(recente, slope, base) {
		return true, recente
	}
	return false, nil
}

func niveisDe(pontos []Ponto) int {
	return len(contagemPorN(pontos))
}

func olsDe(pontos []Ponto) (slope, base, r2 float64) {
	xs, ys, _, _, _ := eixos(pontos)
	if len(xs) < 2 {
		return 0, 0, 0
	}
	return ols(xs, ys)
}

func desvioSistematico(recente []Ponto, slope, base float64) bool {
	if len(recente) < minAmostrasPorN {
		return false
	}
	var soma float64
	sinais := 0
	for _, p := range recente {
		residuo := p.Consumo - (base + slope*p.N)
		soma += residuo
		if residuo > 0 {
			sinais++
		} else if residuo < 0 {
			sinais--
		}
	}
	if sinais != len(recente) && sinais != -len(recente) {
		return false
	}
	medio := soma / float64(len(recente))
	referencia := math.Abs(base + slope*recente[0].N)
	if referencia < 0.05 {
		referencia = 0.05
	}
	return math.Abs(medio) > 0.25*referencia
}

func mensagemMotivo(motivo string) string {
	switch motivo {
	case "variacao":
		return msgVariacao
	case "coletando":
		return msgColetando
	case "inclinacao":
		return "Aguardando medições. A inclinação do consumo não é positiva."
	case "ajuste":
		return "Aguardando medições. A regressão não teve qualidade suficiente."
	case "mudanca":
		return msgMudanca
	case "base":
		return "Aguardando medições. O consumo-base estimado ficou negativo."
	default:
		return msgAguardando
	}
}

func situacaoMotivo(motivo string) string {
	switch motivo {
	case "variacao":
		return "aguardando_variacao"
	case "coletando":
		return "coletando"
	case "mudanca":
		return "mudanca"
	default:
		return "aguardando"
	}
}

func rotuloAusente(nome, motivo string) string {
	if motivo == "" {
		return nome
	}
	return nome + " " + motivo
}

func regimeDe(item Instante) string {
	gpu := item.GPUEmUso
	if gpu != "sim" && gpu != "nao" {
		gpu = "ausente"
	}
	limite := "sem-limite"
	if item.WorkerLimiteCPU != nil && *item.WorkerLimiteCPU > 0 {
		limite = strconv.FormatFloat(*item.WorkerLimiteCPU, 'f', 2, 64)
	}
	fps := "fps-ausente"
	if item.FPSRecebido != nil {
		switch {
		case *item.FPSRecebido < 8:
			fps = "fps-baixo"
		case *item.FPSRecebido < 20:
			fps = "fps-medio"
		default:
			fps = "fps-alto"
		}
	}
	res := item.ResolucaoMax
	if res == "" {
		res = "resolucao-ausente"
	}
	servicos := item.Servicos
	if servicos == "" {
		servicos = "servicos-ausente"
	}
	return strings.Join([]string{gpu, limite, fps, res, servicos}, "|")
}

func serieDoRegimeAtual(serie []Instante) []Instante {
	ultimo := ultimoInstante(serie)
	if ultimo == nil {
		return nil
	}
	alvo := regimeDe(*ultimo)
	var out []Instante
	for _, item := range serie {
		if regimeDe(item) == alvo {
			out = append(out, item)
		}
	}
	return out
}

func AplicarColetaDesatualizada(p *ComercialPainel) {
	if p == nil {
		return
	}
	if p.Mensagem != "" && !strings.Contains(p.Mensagem, msgDesatualizado) {
		p.Mensagem = p.Mensagem + " " + msgDesatualizado
	}
	for i := range p.Modalidades {
		item := &p.Modalidades[i]
		if item.Estado == "estimado" || item.Estado == "preliminar" {
			if !strings.Contains(item.Observacao, msgDesatualizado) {
				if item.Observacao != "" {
					item.Observacao = item.Observacao + " "
				}
				item.Observacao = item.Observacao + msgDesatualizado
			}
			continue
		}
		item.Situacao = "desatualizado"
		if item.Mensagem == "" || item.Mensagem == msgAguardando {
			item.Mensagem = msgDesatualizado
		} else if !strings.Contains(item.Mensagem, msgDesatualizado) {
			item.Mensagem = item.Mensagem + " " + msgDesatualizado
		}
	}
}

func piorConfianca(a, b string) string {
	rank := map[string]int{"baixa": 0, "media": 1, "alta": 2}
	if rank[b] < rank[a] {
		return b
	}
	return a
}

// AlertaExpansao só dispara com várias amostras altas seguidas.
// Um pico isolado não gera recomendação.
func maquinaAlta(p Pressao) bool {
	if p.HostOK && p.HostCPU >= tetoCPUHost {
		return true
	}
	if p.RamOK && p.RamPct >= tetoRAMPct {
		return true
	}
	if p.DiscoOK && p.DiscoPct >= tetoDiscoPct {
		return true
	}
	return false
}

func workerAlto(p Pressao) bool {
	return p.LimiteOK && p.LimiteNucleos > 0 && p.WorkerNucleos >= alertaRazao*p.LimiteNucleos
}

// AlertaExpansao avalia a máquina e o Worker em separado.
// A saturação física não depende do Worker estar ocupado.
func AlertaExpansao(serie []Pressao) string {
	if len(serie) < 3 {
		return ""
	}
	janela := serie
	if len(janela) > 5 {
		janela = janela[len(janela)-5:]
	}
	fisicas := 0
	workers := 0
	for _, p := range janela {
		if maquinaAlta(p) {
			fisicas++
		}
		if workerAlto(p) {
			workers++
		}
	}
	ultima := janela[len(janela)-1]
	fisicaAgora := maquinaAlta(ultima)
	workerAgora := workerAlto(ultima)
	fisicaPersistente := fisicas >= 3 && fisicaAgora
	workerPersistente := workers >= 3 && workerAgora
	switch {
	case fisicaPersistente && workerPersistente:
		return msgAmbos
	case fisicaPersistente:
		return msgVPS
	case workerPersistente:
		return msgWorker
	default:
		return ""
	}
}

func AvaliarServidor(id string, serie []Instante) ServidorComercial {
	srv := ServidorComercial{ID: id}
	analitico := EstimarModalidade("analitico", "Câmeras com analítico", recursosAnalitico(serie))
	if gpuEmUso(serie) {
		analitico.Observacao = "GPU informada pelo worker sem medicao de utilizacao ou VRAM. Fora do calculo."
	}
	aoVivo := EstimarModalidade("ao_vivo", "Câmeras somente ao vivo", recursosAoVivo(serie))
	gravacao := ModalidadeVista{
		Nome: "gravacao", Titulo: "Câmeras com gravação", Estado: "aguardando", Mensagem: msgAguardando,
		Ausentes: []string{"quantidade de cameras em gravacao", "retencao de video", "bitrate"},
	}
	completa := comporCompleta(analitico, aoVivo, gravacao)
	srv.Modalidades = []ModalidadeVista{aoVivo, analitico, gravacao, completa}
	srv.Alerta = alertaDoServidor(serie, analitico)
	return srv
}

func alertaDoServidor(serie []Instante, analitico ModalidadeVista) string {
	var pressao []Pressao
	var nAtual float64
	var nOK bool
	for _, item := range serie {
		p := Pressao{}
		if item.WorkerCPU != nil {
			p.WorkerNucleos = *item.WorkerCPU / 100
		}
		if item.WorkerLimiteCPU != nil && *item.WorkerLimiteCPU > 0 {
			p.LimiteNucleos = *item.WorkerLimiteCPU
			p.LimiteOK = true
		}
		if item.HostCPU != nil {
			p.HostCPU = *item.HostCPU
			p.HostOK = true
		}
		if item.HostRAM != nil && item.RAMTotal != nil && *item.RAMTotal > 0 {
			p.RamPct = *item.HostRAM / *item.RAMTotal * 100
			p.RamOK = true
		}
		if item.DiscoUsado != nil && item.DiscoTotal != nil && *item.DiscoTotal > 0 {
			p.DiscoPct = *item.DiscoUsado / *item.DiscoTotal * 100
			p.DiscoOK = true
		}
		pressao = append(pressao, p)
		if item.CamerasAbertas != nil {
			nAtual = *item.CamerasAbertas
			nOK = true
		}
	}
	if analitico.Estado == "estimado" && analitico.Cameras != nil && nOK && (analitico.Confianca == "media" || analitico.Confianca == "alta") {
		cheio := *analitico.Cameras == 0 || nAtual/float64(*analitico.Cameras) >= alertaRazao
		if cheio {
			if analitico.Gargalo == "cpu_host" {
				return msgVPS
			}
			return msgWorker
		}
	}
	return AlertaExpansao(pressao)
}

func recursosAnalitico(serie []Instante) []Recurso {
	serie = serieDoRegimeAtual(serie)
	var cpuWorker, cpuHost, ram []Ponto
	for _, item := range serie {
		if item.CamerasAbertas == nil {
			continue
		}
		if item.WorkerCPU != nil {
			cpuWorker = append(cpuWorker, Ponto{Quando: item.Quando, N: *item.CamerasAbertas, Consumo: *item.WorkerCPU / 100})
		}
		if item.HostCPU != nil {
			cpuHost = append(cpuHost, Ponto{Quando: item.Quando, N: *item.CamerasAbertas, Consumo: *item.HostCPU})
		}
		if item.WorkerMem != nil {
			ram = append(ram, Ponto{Quando: item.Quando, N: *item.CamerasAbertas, Consumo: *item.WorkerMem})
		}
	}
	nomeCPU := "cpu_worker"
	cpu := cpuWorker
	tetoCPU, tetoCPUOK := tetoCPUWorker(serie)
	if len(cpuWorker) == 0 {
		nomeCPU = "cpu_host"
		cpu = cpuHost
		tetoCPU, tetoCPUOK = tetoCPUHost, len(cpuHost) > 0
	}
	tetoRAM, tetoRAMOK := tetoMemoria(serie)
	return []Recurso{
		{Nome: nomeCPU, Pontos: cpu, Teto: tetoCPU, TetoOK: tetoCPUOK, Obrigatorio: true},
		{Nome: "ram", Pontos: ram, Teto: tetoRAM, TetoOK: tetoRAMOK, Obrigatorio: false},
	}
}

func tetoCPUWorker(serie []Instante) (float64, bool) {
	ultimo := ultimoInstante(serie)
	if ultimo == nil {
		return 0, false
	}
	if ultimo.WorkerLimiteCPU != nil && *ultimo.WorkerLimiteCPU > 0 {
		return tetoLimiteServico * *ultimo.WorkerLimiteCPU, true
	}
	if ultimo.Nucleos != nil && *ultimo.Nucleos > 0 {
		return tetoLimiteServico * *ultimo.Nucleos, true
	}
	return 0, false
}

func tetoMemoria(serie []Instante) (float64, bool) {
	ultimo := ultimoInstante(serie)
	if ultimo == nil {
		return 0, false
	}
	if ultimo.WorkerLimiteMem != nil && *ultimo.WorkerLimiteMem > 0 {
		return tetoLimiteServico * *ultimo.WorkerLimiteMem, true
	}
	if ultimo.RAMTotal != nil && *ultimo.RAMTotal > 0 {
		return tetoRAMHost * *ultimo.RAMTotal, true
	}
	return 0, false
}

func gpuEmUso(serie []Instante) bool {
	for i := len(serie) - 1; i >= 0; i-- {
		if serie[i].GPUEmUso == "sim" {
			return true
		}
		if serie[i].GPUEmUso == "nao" {
			return false
		}
	}
	return false
}

func recursosAoVivo(serie []Instante) []Recurso {
	var cpu, rede []Ponto
	var tetoCPU, tetoRede float64
	var tetoCPUOK, tetoRedeOK bool
	for _, item := range serie {
		if item.PathsProntos == nil {
			continue
		}
		if item.MTXCPU != nil {
			cpu = append(cpu, Ponto{Quando: item.Quando, N: *item.PathsProntos, Consumo: *item.MTXCPU / 100})
		}
		if item.RedeTX != nil && item.LinkMbps != nil && *item.LinkMbps > 0 {
			rede = append(rede, Ponto{Quando: item.Quando, N: *item.PathsProntos, Consumo: *item.RedeTX})
		}
	}
	if ultimo := ultimoInstante(serie); ultimo != nil {
		if ultimo.Nucleos != nil && *ultimo.Nucleos > 0 {
			tetoCPU = tetoLimiteServico * *ultimo.Nucleos
			tetoCPUOK = true
		}
		if ultimo.LinkMbps != nil && *ultimo.LinkMbps > 0 {
			tetoRede = tetoLink * *ultimo.LinkMbps * 125000
			tetoRedeOK = true
		}
	}
	return []Recurso{
		{Nome: "cpu_mediamtx", Pontos: cpu, Teto: tetoCPU, TetoOK: tetoCPUOK, Obrigatorio: true},
		{Nome: "rede", Pontos: rede, Teto: tetoRede, TetoOK: tetoRedeOK, Obrigatorio: true},
	}
}

func comporCompleta(partes ...ModalidadeVista) ModalidadeVista {
	var faltas []string
	var prontas []ModalidadeVista
	for _, parte := range partes {
		if parte.Estado != "estimado" || parte.Cameras == nil {
			faltas = append(faltas, parte.Nome)
			continue
		}
		prontas = append(prontas, parte)
	}
	if len(faltas) > 0 || len(prontas) == 0 {
		return ModalidadeVista{
			Nome: "completa", Titulo: "Operação completa", Estado: "aguardando",
			Mensagem: msgAguardando, Ausentes: faltas,
		}
	}
	return menorModalidade("completa", "Operação completa", prontas...)
}

func menorModalidade(nome, titulo string, partes ...ModalidadeVista) ModalidadeVista {
	out := ModalidadeVista{Nome: nome, Titulo: titulo, Estado: "estimado", Confianca: "alta", Margem: margemTexto}
	menor := -1
	for _, parte := range partes {
		if parte.Estado != "estimado" || parte.Cameras == nil {
			return ModalidadeVista{Nome: nome, Titulo: titulo, Estado: "aguardando", Mensagem: msgAguardando}
		}
		if menor < 0 || *parte.Cameras < menor {
			menor = *parte.Cameras
			out.Gargalo = parte.Gargalo
		}
		out.Amostras += parte.Amostras
		out.Recursos = append(out.Recursos, parte.Recursos...)
		out.Confianca = piorConfianca(out.Confianca, parte.Confianca)
		if parte.Periodo != "" {
			out.Periodo = parte.Periodo
		}
	}
	out.Cameras = &menor
	return out
}

func ultimoInstante(serie []Instante) *Instante {
	if len(serie) == 0 {
		return nil
	}
	ultimo := serie[0]
	for _, item := range serie[1:] {
		if item.Quando.After(ultimo.Quando) {
			ultimo = item
		}
	}
	return &ultimo
}

func Consolidar(servidores []ServidorComercial) []ModalidadeVista {
	if len(servidores) == 0 {
		return modalidadesVazias()
	}
	nomes := []struct{ nome, titulo string }{
		{"ao_vivo", "Câmeras somente ao vivo"},
		{"analitico", "Câmeras com analítico"},
		{"gravacao", "Câmeras com gravação"},
		{"completa", "Operação completa"},
	}
	var out []ModalidadeVista
	for _, nome := range nomes {
		vista := ModalidadeVista{Nome: nome.nome, Titulo: nome.titulo, Estado: "aguardando", Mensagem: msgAguardando, Confianca: "alta"}
		soma := 0
		medidos := 0
		var apertado string
		apertadoN := -1
		for _, srv := range servidores {
			mod := acharModalidade(srv.Modalidades, nome.nome)
			if mod.Estado != "estimado" || mod.Cameras == nil {
				vista.Ausentes = append(vista.Ausentes, srv.ID)
				continue
			}
			medidos++
			soma += *mod.Cameras
			vista.Amostras += mod.Amostras
			vista.Confianca = piorConfianca(vista.Confianca, mod.Confianca)
			vista.Margem = margemTexto
			if apertadoN < 0 || *mod.Cameras < apertadoN {
				apertadoN = *mod.Cameras
				apertado = srv.ID
				vista.Gargalo = mod.Gargalo
				vista.Periodo = mod.Periodo
			}
		}
		if medidos == 0 {
			out = append(out, vista)
			continue
		}
		vista.Estado = "estimado"
		menor := apertadoN
		vista.Cameras = &menor
		vista.Soma = &soma
		vista.Mensagem = ""
		if apertado != "" && len(servidores) > 1 {
			vista.Mensagem = "menor capacidade em " + apertado
		}
		if len(vista.Ausentes) > 0 {
			if vista.Confianca == "alta" {
				vista.Confianca = "media"
			}
		}
		out = append(out, vista)
	}
	return out
}

func acharModalidade(lista []ModalidadeVista, nome string) ModalidadeVista {
	for _, item := range lista {
		if item.Nome == nome {
			return item
		}
	}
	return ModalidadeVista{Nome: nome, Estado: "aguardando", Mensagem: msgAguardando}
}

func ColetaFresca(quando, agora time.Time) (atraso time.Duration, atual bool) {
	if quando.IsZero() || agora.IsZero() {
		return 0, false
	}
	atraso = agora.Sub(quando.UTC())
	if atraso < 0 {
		atraso = 0
	}
	return atraso, atraso <= coletaMaxAtraso
}

func modalidadesVazias() []ModalidadeVista {
	return []ModalidadeVista{
		{Nome: "ao_vivo", Titulo: "Câmeras somente ao vivo", Estado: "aguardando", Mensagem: msgAguardando},
		{Nome: "analitico", Titulo: "Câmeras com analítico", Estado: "aguardando", Mensagem: msgAguardando},
		{Nome: "gravacao", Titulo: "Câmeras com gravação", Estado: "aguardando", Mensagem: msgAguardando},
		{Nome: "completa", Titulo: "Operação completa", Estado: "aguardando", Mensagem: msgAguardando},
	}
}
