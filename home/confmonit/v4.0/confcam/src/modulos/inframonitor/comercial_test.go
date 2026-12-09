package inframonitor

import (
	"strings"
	"testing"
	"time"
)

func f(v float64) *float64 { return &v }

func serieN(n float64, consumoDocker float64, repeticoes int, inicio time.Time) []Instante {
	var out []Instante
	for i := 0; i < repeticoes; i++ {
		out = append(out, Instante{
			Quando:          inicio.Add(time.Duration(i) * time.Minute),
			CamerasAbertas:  f(n),
			WorkerCPU:       f(consumoDocker),
			WorkerLimiteCPU: f(2),
			Nucleos:         f(4),
			HostCPU:         f(30),
			GPUEmUso:        "nao",
		})
	}
	return out
}

func TestSemVariacaoFicaAguardando(t *testing.T) {
	srv := AvaliarServidor("vps-1", serieN(4, 80, 8, time.Now()))
	analitico := acharModalidade(srv.Modalidades, "analitico")
	if analitico.Estado != "aguardando" || analitico.Cameras != nil {
		t.Fatalf("%+v", analitico)
	}
	if srv.Alerta != "" {
		t.Fatalf("alerta com um unico N: %s", srv.Alerta)
	}
}

func TestAprendeConsumoENaoUsaGPUAusente(t *testing.T) {
	inicio := time.Date(2026, 11, 24, 0, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 50, 4, inicio), serieN(4, 80, 4, inicio.Add(time.Hour))...)
	srv := AvaliarServidor("vps-1", serie)
	analitico := acharModalidade(srv.Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Cameras == nil || *analitico.Cameras < 5 {
		t.Fatalf("%+v", analitico)
	}
	for _, nome := range analitico.Recursos {
		if nome == "gpu" {
			t.Fatal("gpu entrou sem uso")
		}
	}
	if srv.Alerta != "" {
		t.Fatalf("ociosa nao alerta: %s", srv.Alerta)
	}
}

func TestAnaliticoPertoDoLimiteAvisaExpansao(t *testing.T) {
	inicio := time.Date(2026, 11, 24, 0, 0, 0, 0, time.UTC)
	baixa := serieN(2, 40, 4, inicio)
	alta := serieN(6, 160, 4, inicio.Add(time.Hour))
	srv := AvaliarServidor("worker-vps1", append(baixa, alta...))
	if srv.Alerta != msgWorker {
		t.Fatalf("alerta=%q", srv.Alerta)
	}
}

func TestPicoIsoladoNaoRecomendaExpansao(t *testing.T) {
	serie := []Pressao{
		{WorkerNucleos: 0.4, LimiteNucleos: 2, LimiteOK: true, HostCPU: 20, HostOK: true},
		{WorkerNucleos: 1.9, LimiteNucleos: 2, LimiteOK: true, HostCPU: 30, HostOK: true},
		{WorkerNucleos: 0.4, LimiteNucleos: 2, LimiteOK: true, HostCPU: 20, HostOK: true},
	}
	if AlertaExpansao(serie) != "" {
		t.Fatal("pico isolado gerou alerta")
	}
}

func TestWorkerNoLimiteComFolgaNaVPS(t *testing.T) {
	serie := []Pressao{
		{WorkerNucleos: 1.8, LimiteNucleos: 2, LimiteOK: true, HostCPU: 35, HostOK: true},
		{WorkerNucleos: 1.85, LimiteNucleos: 2, LimiteOK: true, HostCPU: 36, HostOK: true},
		{WorkerNucleos: 1.9, LimiteNucleos: 2, LimiteOK: true, HostCPU: 34, HostOK: true},
	}
	if AlertaExpansao(serie) != msgWorker {
		t.Fatalf("%q", AlertaExpansao(serie))
	}
}

func TestHostSaturadoRecomendaOutroServidor(t *testing.T) {
	serie := []Pressao{
		{WorkerNucleos: 0.4, LimiteNucleos: 2, LimiteOK: true, HostCPU: 82, HostOK: true},
		{WorkerNucleos: 0.5, LimiteNucleos: 2, LimiteOK: true, HostCPU: 88, HostOK: true},
		{WorkerNucleos: 0.4, LimiteNucleos: 2, LimiteOK: true, HostCPU: 90, HostOK: true},
	}
	if AlertaExpansao(serie) != msgVPS {
		t.Fatalf("%q", AlertaExpansao(serie))
	}
}

func TestAmbosSaturados(t *testing.T) {
	serie := []Pressao{
		{WorkerNucleos: 1.8, LimiteNucleos: 2, LimiteOK: true, HostCPU: 82, HostOK: true},
		{WorkerNucleos: 1.85, LimiteNucleos: 2, LimiteOK: true, HostCPU: 88, HostOK: true},
		{WorkerNucleos: 1.9, LimiteNucleos: 2, LimiteOK: true, HostCPU: 90, HostOK: true},
	}
	if AlertaExpansao(serie) != msgAmbos {
		t.Fatalf("%q", AlertaExpansao(serie))
	}
}

func TestDiscoSaturadoComWorkerFolgad(t *testing.T) {
	serie := []Pressao{
		{WorkerNucleos: 0.3, LimiteNucleos: 2, LimiteOK: true, HostCPU: 20, HostOK: true, DiscoPct: 91, DiscoOK: true},
		{WorkerNucleos: 0.3, LimiteNucleos: 2, LimiteOK: true, HostCPU: 22, HostOK: true, DiscoPct: 92, DiscoOK: true},
		{WorkerNucleos: 0.4, LimiteNucleos: 2, LimiteOK: true, HostCPU: 21, HostOK: true, DiscoPct: 93, DiscoOK: true},
	}
	if AlertaExpansao(serie) != msgVPS {
		t.Fatalf("%q", AlertaExpansao(serie))
	}
}

func TestDiscoERedeEscolhemOMenorGargalo(t *testing.T) {
	inicio := time.Now()
	var disco, rede []Ponto
	for i := 0; i < 4; i++ {
		disco = append(disco, Ponto{Quando: inicio.Add(time.Duration(i) * time.Minute), N: 2, Consumo: 20})
		rede = append(rede, Ponto{Quando: inicio.Add(time.Duration(i) * time.Minute), N: 2, Consumo: 30})
	}
	for i := 0; i < 4; i++ {
		disco = append(disco, Ponto{Quando: inicio.Add(time.Hour + time.Duration(i)*time.Minute), N: 4, Consumo: 30})
		rede = append(rede, Ponto{Quando: inicio.Add(time.Hour + time.Duration(i)*time.Minute), N: 4, Consumo: 50})
	}
	vista := EstimarModalidade("gravacao", "Câmeras com gravação", []Recurso{
		{Nome: "disco", Pontos: disco, Teto: 200, TetoOK: true, Obrigatorio: true},
		{Nome: "rede", Pontos: rede, Teto: 40, TetoOK: true, Obrigatorio: true},
	})
	if vista.Estado != "estimado" || vista.Gargalo != "rede" || vista.Cameras == nil || *vista.Cameras > 4 {
		t.Fatalf("%+v", vista)
	}
}

func TestRedeSemMedicaoNaoViraZero(t *testing.T) {
	srv := AvaliarServidor("vps-1", []Instante{{
		Quando: time.Now(), PathsProntos: f(10), MTXCPU: f(20), Nucleos: f(4),
	}})
	aoVivo := acharModalidade(srv.Modalidades, "ao_vivo")
	if aoVivo.Estado != "aguardando" || aoVivo.Cameras != nil {
		t.Fatalf("%+v", aoVivo)
	}
	if !strings.Contains(strings.Join(aoVivo.Ausentes, " "), "rede") {
		t.Fatalf("ausentes=%v", aoVivo.Ausentes)
	}
}

func TestServidorOciosoNaoEscondeOSaturado(t *testing.T) {
	inicio := time.Date(2026, 11, 24, 0, 0, 0, 0, time.UTC)
	ocioso := AvaliarServidor("vps-ociosa", append(serieN(2, 40, 4, inicio), serieN(4, 60, 4, inicio.Add(time.Hour))...))
	cheio := AvaliarServidor("vps-cheia", append(serieN(2, 80, 4, inicio), serieN(4, 120, 4, inicio.Add(time.Hour))...))
	junto := Consolidar([]ServidorComercial{ocioso, cheio})
	analitico := acharModalidade(junto, "analitico")
	menorCheio := acharModalidade(cheio.Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Cameras == nil || menorCheio.Cameras == nil {
		t.Fatalf("consolidado=%+v cheio=%+v", analitico, menorCheio)
	}
	if *analitico.Cameras != *menorCheio.Cameras {
		t.Fatalf("soma escondeu o menor: consolidado=%d menor=%d", *analitico.Cameras, *menorCheio.Cameras)
	}
	if analitico.Soma == nil || *analitico.Soma <= *analitico.Cameras {
		t.Fatalf("soma=%v cameras=%d", analitico.Soma, *analitico.Cameras)
	}
	if !strings.Contains(analitico.Mensagem, "vps-cheia") {
		t.Fatalf("consolidado escondeu o servidor apertado: %+v", analitico)
	}
}

func TestConsumoBaseNegativoNaoInflaCapacidade(t *testing.T) {
	inicio := time.Date(2026, 11, 24, 0, 0, 0, 0, time.UTC)
	var pontos []Ponto
	for i := 0; i < 4; i++ {
		pontos = append(pontos, Ponto{Quando: inicio.Add(time.Duration(i) * time.Minute), N: 4, Consumo: 0.4})
	}
	for i := 0; i < 4; i++ {
		pontos = append(pontos, Ponto{Quando: inicio.Add(time.Hour + time.Duration(i)*time.Minute), N: 8, Consumo: 1.2})
	}
	vista := EstimarModalidade("analitico", "Câmeras com analítico", []Recurso{{
		Nome: "cpu_worker", Pontos: pontos, Teto: 1.6, TetoOK: true, Obrigatorio: true,
	}})
	if vista.Estado != "aguardando" || vista.Cameras != nil {
		t.Fatalf("%+v", vista)
	}
	if !strings.Contains(strings.Join(vista.Ausentes, " "), "consumo-base negativo") {
		t.Fatalf("ausentes=%v", vista.Ausentes)
	}
}

func TestGPUInformadaSemMedicaoNaoAumentaCapacidade(t *testing.T) {
	inicio := time.Date(2026, 11, 24, 0, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 50, 4, inicio), serieN(4, 80, 4, inicio.Add(time.Hour))...)
	sem := AvaliarServidor("cpu", serie)
	for i := range serie {
		serie[i].GPUEmUso = "sim"
	}
	com := AvaliarServidor("cuda", serie)
	a := acharModalidade(sem.Modalidades, "analitico")
	b := acharModalidade(com.Modalidades, "analitico")
	if a.Cameras == nil || b.Cameras == nil || *a.Cameras != *b.Cameras {
		t.Fatalf("sem=%+v com=%+v", a, b)
	}
	if b.Observacao == "" {
		t.Fatal("faltou avisar que a GPU ficou de fora")
	}
	for _, nome := range b.Recursos {
		if nome == "gpu" {
			t.Fatal("gpu entrou na conta sem utilizacao")
		}
	}
}

func TestGravacaoSemRetencaoAguarda(t *testing.T) {
	srv := AvaliarServidor("vps-1", serieN(4, 80, 8, time.Now()))
	gravacao := acharModalidade(srv.Modalidades, "gravacao")
	completa := acharModalidade(srv.Modalidades, "completa")
	if gravacao.Estado != "aguardando" || gravacao.Cameras != nil {
		t.Fatalf("%+v", gravacao)
	}
	if !strings.Contains(strings.Join(gravacao.Ausentes, " "), "retencao") {
		t.Fatalf("ausentes=%v", gravacao.Ausentes)
	}
	if completa.Estado != "aguardando" || completa.Cameras != nil {
		t.Fatalf("completa virou numero: %+v", completa)
	}
	if !strings.Contains(strings.Join(completa.Ausentes, " "), "gravacao") {
		t.Fatalf("ausentes=%v", completa.Ausentes)
	}
}

func TestColetaAntigaNaoPareceAtual(t *testing.T) {
	agora := time.Date(2026, 11, 28, 19, 40, 0, 0, time.UTC)
	antiga := agora.Add(-3 * time.Minute)
	atraso, atual := ColetaFresca(antiga, agora)
	if atual || atraso < 2*time.Minute {
		t.Fatalf("atraso=%s atual=%v", atraso, atual)
	}
	_, atual = ColetaFresca(agora.Add(-20*time.Second), agora)
	if !atual {
		t.Fatal("amostra recente foi marcada como antiga")
	}
}

func TestUmEnderecoNaoViraVariosMonitores(t *testing.T) {
	t.Setenv("MONITOR_BASE_URLS", "")
	t.Setenv("MONITOR_BASE_URL", "https://monitor.interno")
	lista := enderecosMonitor()
	if len(lista) != 1 || lista[0] != "https://monitor.interno" {
		t.Fatalf("%v", lista)
	}
	t.Setenv("MONITOR_BASE_URLS", "https://a.interno, https://b.interno")
	lista = enderecosMonitor()
	if len(lista) != 2 {
		t.Fatalf("%v", lista)
	}
}

func TestDadosInsuficientesNoConsolidado(t *testing.T) {
	vazio := Consolidar(nil)
	if len(vazio) != 4 {
		t.Fatalf("%d", len(vazio))
	}
	for _, item := range vazio {
		if item.Estado != "aguardando" || item.Cameras != nil || item.Mensagem != msgAguardando {
			t.Fatalf("%+v", item)
		}
	}
}

func TestUmUnicoNComAmostraSoltaNaoAprende(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 34, 0, 0, time.UTC)
	serie := append(serieN(10, 90, 48, inicio), serieN(8, 70, 1, inicio.Add(2*time.Hour))...)
	srv := AvaliarServidor("worker-vps1", serie)
	analitico := acharModalidade(srv.Modalidades, "analitico")
	if analitico.Estado != "aguardando" || analitico.Cameras != nil {
		t.Fatalf("%+v", analitico)
	}
}

func TestLinkMbpsRejeitaValorInvalido(t *testing.T) {
	for _, texto := range []string{"", "0", "-10", "abc", "NaN", "Inf"} {
		if interpretarLinkMbps(texto) != nil {
			t.Fatalf("aceitou %q", texto)
		}
	}
	ok := interpretarLinkMbps(" 1000 ")
	if ok == nil || *ok != 1000 {
		t.Fatalf("%v", ok)
	}
}

func TestTodasAsAmostrasComDezCamerasNaoTemInclinacao(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	srv := AvaliarServidor("worker-vps1", serieN(10, 90, 48, inicio))
	analitico := acharModalidade(srv.Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Situacao != "aguardando_variacao" {
		t.Fatalf("%+v", analitico)
	}
	if !strings.Contains(analitico.Mensagem, "constante") {
		t.Fatalf("mensagem=%s", analitico.Mensagem)
	}
}

func TestDuasQuantidadesComPoucasAmostrasNaoPublicamNumero(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(4, 50, 3, inicio), serieN(8, 80, 3, inicio.Add(time.Hour))...)
	srv := AvaliarServidor("worker-vps1", serie)
	analitico := acharModalidade(srv.Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Situacao != "coletando" {
		t.Fatalf("%+v", analitico)
	}
}

func TestDuasQuantidadesComAmostrasSuficientes(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 50, 4, inicio), serieN(6, 90, 4, inicio.Add(time.Hour))...)
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Cameras == nil || analitico.ConsumoCamera == nil || analitico.ConsumoBase == nil {
		t.Fatalf("%+v", analitico)
	}
	if analitico.Confianca == "alta" {
		t.Fatal("duas quantidades nao podem ter confianca alta")
	}
}

func TestTresQuantidadesPodemTerConfiancaAlta(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := serieN(2, 40, 4, inicio)
	serie = append(serie, serieN(4, 60, 4, inicio.Add(time.Hour))...)
	serie = append(serie, serieN(6, 80, 4, inicio.Add(2*time.Hour))...)
	for i := range serie {
		n := *serie[i].CamerasAbertas
		serie[i].WorkerMem = f(300 + 50*n)
		serie[i].WorkerLimiteMem = f(2000)
	}
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Confianca != "alta" || analitico.Cameras == nil {
		t.Fatalf("%+v", analitico)
	}
}

func TestConsumoLinear(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 40, 4, inicio), serieN(6, 80, 4, inicio.Add(time.Hour))...)
	ap, ok := aprender(recursosAnalitico(serie)[0].Pontos)
	if !ok || mathAbs(ap.Slope-0.1) > 0.001 || mathAbs(ap.Base-0.2) > 0.001 || ap.R2 < 0.99 {
		t.Fatalf("%+v ok=%v", ap, ok)
	}
}

func TestConsumoComRuidoAindaEstima(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	var serie []Instante
	for i, consumo := range []float64{48, 52, 49, 51} {
		item := serieN(2, consumo, 1, inicio.Add(time.Duration(i)*time.Minute))[0]
		serie = append(serie, item)
	}
	for i, consumo := range []float64{78, 82, 79, 81} {
		item := serieN(6, consumo, 1, inicio.Add(time.Hour+time.Duration(i)*time.Minute))[0]
		serie = append(serie, item)
	}
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Cameras == nil || analitico.Ajuste < 0.9 {
		t.Fatalf("%+v", analitico)
	}
}

func TestRuidoSemRetaNaoViraCapacidade(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	var serie []Instante
	for i, consumo := range []float64{20, 150, 30, 140} {
		serie = append(serie, serieN(2, consumo, 1, inicio.Add(time.Duration(i)*time.Minute))[0])
	}
	for i, consumo := range []float64{25, 145, 35, 155} {
		serie = append(serie, serieN(6, consumo, 1, inicio.Add(time.Hour+time.Duration(i)*time.Minute))[0])
	}
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Estado == "estimado" {
		t.Fatalf("%+v", analitico)
	}
}

func TestPicoIsoladoNaoInclinaOAjuste(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	limpo := append(serieN(2, 50, 4, inicio), serieN(4, 80, 4, inicio.Add(time.Hour))...)
	comPico := append(limpo, serieN(4, 400, 1, inicio.Add(2*time.Hour))...)
	a := acharModalidade(AvaliarServidor("a", limpo).Modalidades, "analitico")
	b := acharModalidade(AvaliarServidor("b", comPico).Modalidades, "analitico")
	if a.Cameras == nil || b.Cameras == nil || *a.Cameras != *b.Cameras {
		t.Fatalf("limpo=%+v pico=%+v", a, b)
	}
}

func TestInclinacaoZeroNaoCalcula(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 50, 4, inicio), serieN(6, 50, 4, inicio.Add(time.Hour))...)
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Cameras != nil || !strings.Contains(analitico.Mensagem, "não é positiva") {
		t.Fatalf("%+v", analitico)
	}
}

func TestInclinacaoNegativaNaoCalcula(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 100, 4, inicio), serieN(6, 40, 4, inicio.Add(time.Hour))...)
	analitico := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	if analitico.Cameras != nil || !strings.Contains(analitico.Mensagem, "não é positiva") {
		t.Fatalf("%+v", analitico)
	}
}

func TestMudancaDePerfilNaoMisturaAmostras(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 10, 0, 0, 0, time.UTC)
	alta := append(serieN(2, 40, 4, inicio), serieN(8, 160, 4, inicio.Add(time.Hour))...)
	for i := range alta {
		alta[i].ResolucaoMax = "1920x1080"
	}
	baixa := serieN(4, 40, 6, inicio.Add(3*time.Hour))
	for i := range baixa {
		baixa[i].ResolucaoMax = "640x480"
	}
	analitico := acharModalidade(AvaliarServidor("worker-vps1", append(alta, baixa...)).Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Situacao != "aguardando_variacao" {
		t.Fatalf("%+v", analitico)
	}
}

func TestMudancaDeServicosNaoMisturaAmostras(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 10, 0, 0, 0, time.UTC)
	comGravacao := append(serieN(2, 40, 4, inicio), serieN(8, 160, 4, inicio.Add(time.Hour))...)
	for i := range comGravacao {
		comGravacao[i].Servicos = "analitico,gravacao"
	}
	sem := serieN(4, 40, 6, inicio.Add(3*time.Hour))
	for i := range sem {
		sem[i].Servicos = "analitico"
	}
	analitico := acharModalidade(AvaliarServidor("worker-vps1", append(comGravacao, sem...)).Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Situacao != "aguardando_variacao" {
		t.Fatalf("%+v", analitico)
	}
}

func TestHistoricoAntigoNaoDefineACapacidadeAtual(t *testing.T) {
	inicio := time.Date(2026, 11, 27, 0, 0, 0, 0, time.UTC)
	antigo := append(serieN(2, 40, 4, inicio), serieN(6, 80, 4, inicio.Add(time.Hour))...)
	recente := serieN(10, 40, 6, inicio.Add(20*time.Hour))
	analitico := acharModalidade(AvaliarServidor("worker-vps1", append(antigo, recente...)).Modalidades, "analitico")
	if analitico.Cameras != nil || analitico.Situacao != "mudanca" {
		t.Fatalf("%+v", analitico)
	}
}

func TestMudancaDeComportamentoUsaSoOPeriodoRecente(t *testing.T) {
	inicio := time.Date(2026, 11, 27, 0, 0, 0, 0, time.UTC)
	antigo := append(serieN(2, 50, 4, inicio), serieN(6, 130, 4, inicio.Add(time.Hour))...)
	recente := append(serieN(2, 80, 4, inicio.Add(20*time.Hour)), serieN(6, 100, 4, inicio.Add(21*time.Hour))...)
	analitico := acharModalidade(AvaliarServidor("worker-vps1", append(antigo, recente...)).Modalidades, "analitico")
	if analitico.Estado != "estimado" || analitico.Cameras == nil || *analitico.Cameras < 14 {
		t.Fatalf("%+v", analitico)
	}
	if !strings.Contains(analitico.Observacao, "recente") {
		t.Fatalf("observacao=%s", analitico.Observacao)
	}
}

func TestDadoAusenteNaoViraZero(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	serie := append(serieN(2, 50, 4, inicio), serieN(6, 90, 4, inicio.Add(time.Hour))...)
	serie = append(serie, Instante{Quando: inicio.Add(3 * time.Hour), WorkerCPU: f(10), WorkerLimiteCPU: f(2), Nucleos: f(4), GPUEmUso: "nao"})
	com := acharModalidade(AvaliarServidor("worker-vps1", serie).Modalidades, "analitico")
	semBuraco := acharModalidade(AvaliarServidor("worker-vps1", serie[:len(serie)-1]).Modalidades, "analitico")
	if com.Cameras == nil || semBuraco.Cameras == nil || *com.Cameras != *semBuraco.Cameras {
		t.Fatalf("com=%+v sem=%+v", com, semBuraco)
	}
}

func TestNovasAmostrasAtualizamAEstimativa(t *testing.T) {
	inicio := time.Date(2026, 11, 28, 19, 0, 0, 0, time.UTC)
	soUma := serieN(10, 90, 8, inicio)
	antes := acharModalidade(AvaliarServidor("worker-vps1", soUma).Modalidades, "analitico")
	if antes.Cameras != nil {
		t.Fatalf("antes=%+v", antes)
	}
	depois := acharModalidade(AvaliarServidor("worker-vps1", append(soUma, serieN(4, 50, 4, inicio.Add(time.Hour))...)).Modalidades, "analitico")
	if depois.Estado != "estimado" || depois.Cameras == nil {
		t.Fatalf("depois=%+v", depois)
	}
}

func TestColetaDesatualizadaNaoApagaOMotivo(t *testing.T) {
	painel := ComercialPainel{
		Mensagem: msgVariacao,
		Modalidades: []ModalidadeVista{{
			Nome: "analitico", Estado: "aguardando", Situacao: "aguardando_variacao", Mensagem: msgVariacao,
		}},
	}
	AplicarColetaDesatualizada(&painel)
	if !strings.Contains(painel.Mensagem, "constante") || !strings.Contains(painel.Mensagem, "desatualizados") {
		t.Fatalf("%s", painel.Mensagem)
	}
	if painel.Modalidades[0].Situacao != "desatualizado" {
		t.Fatalf("%+v", painel.Modalidades[0])
	}
}

func mathAbs(v float64) float64 {
	if v < 0 {
		return -v
	}
	return v
}
