package visdata

import "testing"

func analiticoStub(ids ...int) []map[string]any {
	out := make([]map[string]any, 0, len(ids))
	for _, id := range ids {
		out = append(out, map[string]any{"id": id})
	}
	return out
}

func gravCam(id int, opts ...map[string]any) map[string]any {
	m := map[string]any{"id": id}
	for _, o := range opts {
		for k, v := range o {
			m[k] = v
		}
	}
	return m
}

func TestBuildConfigVersion_GravaMovimentoAlteraVersao(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	base := []map[string]any{gravCam(10, map[string]any{"grava_movimento": true, "gravacao_status": "ativa"})}
	v1 := BuildConfigVersion(cams, areas, base)
	changed := append([]map[string]any{}, gravCam(10, map[string]any{
		"grava_movimento": false, "grava_continua": true, "gravacao_status": "ativa",
	}))
	v2 := BuildConfigVersion(cams, areas, changed)
	if v1 == v2 {
		t.Fatalf("grava_movimento -> continua deveria mudar versao: %q == %q", v1, v2)
	}
}

func TestBuildConfigVersion_GravaContinuaAlteraVersao(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	g1 := []map[string]any{gravCam(5, map[string]any{"grava_continua": true})}
	g2 := []map[string]any{gravCam(5, map[string]any{"grava_continua": false, "grava_movimento": true})}
	if BuildConfigVersion(cams, areas, g1) == BuildConfigVersion(cams, areas, g2) {
		t.Fatal("alteracao grava_continua deveria mudar versao")
	}
}

func TestBuildConfigVersion_GravaTimelapseAlteraVersao(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	g1 := []map[string]any{gravCam(7, map[string]any{"grava_timelapse": true})}
	g2 := []map[string]any{gravCam(7, map[string]any{"grava_timelapse": false, "grava_movimento": true})}
	if BuildConfigVersion(cams, areas, g1) == BuildConfigVersion(cams, areas, g2) {
		t.Fatal("alteracao grava_timelapse deveria mudar versao")
	}
}

func TestBuildConfigVersion_LicencaAlteraVersao(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	g1 := []map[string]any{gravCam(20, map[string]any{
		"grava_movimento": true, "vis_licenca_gravacao_id": 100, "gravacao_status": "ativa",
	})}
	g2 := []map[string]any{gravCam(20, map[string]any{
		"grava_movimento": true, "vis_licenca_gravacao_id": 101, "gravacao_status": "ativa",
	})}
	if BuildConfigVersion(cams, areas, g1) == BuildConfigVersion(cams, areas, g2) {
		t.Fatal("troca de licenca deveria mudar versao")
	}
}

func TestBuildConfigVersion_OrdemGravacaoIrrelevante(t *testing.T) {
	cams := analiticoStub(1, 2)
	areas := []map[string]any{{"id": 9}}
	gA := []map[string]any{
		gravCam(3, map[string]any{"grava_continua": true}),
		gravCam(1, map[string]any{"grava_movimento": true}),
	}
	gB := []map[string]any{
		gravCam(1, map[string]any{"grava_movimento": true}),
		gravCam(3, map[string]any{"grava_continua": true}),
	}
	if BuildConfigVersion(cams, areas, gA) != BuildConfigVersion(cams, areas, gB) {
		t.Fatal("ordem da listagem nao deve alterar config_version")
	}
}

func TestBuildConfigVersion_CampoIrrelevanteNaoAltera(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	g1 := []map[string]any{gravCam(4, map[string]any{
		"grava_movimento": true, "nome": "Camera A", "gravacao_status": "ativa",
	})}
	g2 := []map[string]any{gravCam(4, map[string]any{
		"grava_movimento": true, "nome": "Camera B", "gravacao_status": "ativa",
	})}
	if BuildConfigVersion(cams, areas, g1) != BuildConfigVersion(cams, areas, g2) {
		t.Fatal("campo nome nao deve entrar no versionamento")
	}
}

func TestBuildConfigVersion_SemGravacaoNilCompativel(t *testing.T) {
	cams := analiticoStub(7, 8)
	areas := []map[string]any{{"id": 1}}
	v := BuildConfigVersion(cams, areas, nil)
	want := "2c-1a-7-8"
	if v != want {
		t.Fatalf("sem gravacao (nil): got %q want %q", v, want)
	}
}

func TestBuildConfigVersion_GravacaoVaziaComInclude(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	vNil := BuildConfigVersion(cams, areas, nil)
	vEmpty := BuildConfigVersion(cams, areas, []map[string]any{})
	if vNil == vEmpty || vEmpty != "1c-0a-1-g0" {
		t.Fatalf("gravacao vazia com include deve ter sufixo -g0: nil=%q empty=%q", vNil, vEmpty)
	}
}

func TestBuildConfigVersion_ClienteAntigoSinceVersionAnalitico(t *testing.T) {
	cams := analiticoStub(10, 11)
	areas := []map[string]any{}
	legacy := BuildConfigVersion(cams, areas, nil)
	// Cliente envia since_version legado sem ter gravacao no hash; analitico inalterado.
	withGrav := BuildConfigVersion(cams, areas, []map[string]any{
		gravCam(99, map[string]any{"grava_movimento": true}),
	})
	if legacy == withGrav {
		t.Fatal("nova gravacao deve mudar versao para clientes com include_gravacao")
	}
	// Cliente sem include_gravacao ainda ve mesma versao analitica se nada mudou no analitico.
	again := BuildConfigVersion(cams, areas, nil)
	if legacy != again {
		t.Fatal("cliente legado sem include_gravacao deve manter versao analitica")
	}
}

func TestBuildConfigVersion_FluxoModalidades(t *testing.T) {
	cams := analiticoStub(30)
	areas := []map[string]any{}

	versions := make(map[string]string)

	step := func(name string, grav []map[string]any) {
		versions[name] = BuildConfigVersion(cams, areas, grav)
	}

	step("sem_gravacao", []map[string]any{})
	step("movimento", []map[string]any{gravCam(43, map[string]any{
		"grava_movimento": true, "gravacao_status": "ativa", "vis_licenca_gravacao_id": 500,
	})})
	step("continua", []map[string]any{gravCam(43, map[string]any{
		"grava_continua": true, "grava_movimento": false, "gravacao_status": "ativa", "vis_licenca_gravacao_id": 500,
	})})
	step("timelapse", []map[string]any{gravCam(43, map[string]any{
		"grava_timelapse": true, "gravacao_status": "ativa", "vis_licenca_gravacao_id": 600,
	})})
	step("desativada", []map[string]any{})

	prev := ""
	for _, name := range []string{"sem_gravacao", "movimento", "continua", "timelapse", "desativada"} {
		v := versions[name]
		if v == "" {
			t.Fatalf("versao vazia em %s", name)
		}
		if v == prev && prev != "" && name != "desativada" {
			// desativada pode coincidir com sem_gravacao se ambos g0 com mesmos tokens vazios
		}
		prev = v
	}
	if versions["sem_gravacao"] == versions["movimento"] {
		t.Fatal("ativar movimento deve mudar versao")
	}
	if versions["movimento"] == versions["continua"] {
		t.Fatal("trocar para continua deve mudar versao")
	}
	if versions["continua"] == versions["timelapse"] {
		t.Fatal("trocar para timelapse deve mudar versao")
	}
	if versions["timelapse"] == versions["desativada"] {
		t.Fatal("desativar deve mudar versao em relacao ao timelapse ativo")
	}
}

func TestBuildConfigVersion_WorkerIDAlteraVersao(t *testing.T) {
	cams := analiticoStub(1)
	areas := []map[string]any{}
	g1 := []map[string]any{gravCam(46, map[string]any{"grava_movimento": true, "worker_id": ""})}
	g2 := []map[string]any{gravCam(46, map[string]any{"grava_movimento": true, "worker_id": "worker-vps1"})}
	if BuildConfigVersion(cams, areas, g1) == BuildConfigVersion(cams, areas, g2) {
		t.Fatal("worker_id deve afetar elegibilidade e versao")
	}
}