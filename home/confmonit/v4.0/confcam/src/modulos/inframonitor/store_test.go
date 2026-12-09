package inframonitor

import (
	"context"
	"database/sql"
	"os"
	"strings"
	"testing"
	"time"
)

type fakeResult struct{ n int64 }

func (f fakeResult) LastInsertId() (int64, error) { return 0, nil }
func (f fakeResult) RowsAffected() (int64, error) { return f.n, nil }

type fakeDB struct {
	queries []string
}

func (f *fakeDB) ExecContext(_ context.Context, query string, _ ...any) (sql.Result, error) {
	f.queries = append(f.queries, query)
	if strings.Contains(query, "ON CONFLICT (vis_infra_servidor_id, sujeito, nome, coletado_em)") {
		return fakeResult{n: 1}, nil
	}
	return fakeResult{n: 1}, nil
}

func TestSaveNaoDuplicaENaoMexeEmTabelaOperacional(t *testing.T) {
	db := &fakeDB{}
	valor := 10.0
	snap := Snapshot{
		ColetadoEm: time.Date(2026, 11, 23, 22, 0, 0, 0, time.UTC),
		Servidor:   Server{ID: "vps-1", Nome: "vps"},
		Host:       []Reading{{Nome: "cpu_pct", Origem: "medido", Valor: &valor, Unidade: "pct"}},
		Cameras:    []Camera{{VisCameraID: 5, Campos: map[string]Reading{"fps_recebido": {Nome: "fps_recebido", Origem: "medido", Valor: &valor}}}},
		Alertas:    []Alert{{Chave: "cpu", Estado: "alerta", Nome: "cpu", Origem: "calculado", Desde: time.Now().UTC()}},
	}
	if err := (Store{DB: db}).Save(context.Background(), snap); err != nil {
		t.Fatal(err)
	}
	joined := strings.Join(db.queries, "\n")
	if !strings.Contains(joined, "ON CONFLICT (vis_infra_servidor_id, sujeito, nome, coletado_em) DO NOTHING") {
		t.Fatal("sem deduplicacao")
	}
	for _, banned := range []string{"vis_evento", "INTO vis_camera", "UPDATE vis_camera", "FROM vis_camera", "DROP ", "TRUNCATE"} {
		if strings.Contains(joined, banned) {
			t.Fatalf("sql tocou %s", banned)
		}
	}
}

func TestURLNaoApontaParaOBanco(t *testing.T) {
	if err := ValidarURL("http://191.96.156.116:5432"); err == nil {
		t.Fatal("aceitou o postgres publico")
	}
	if err := ValidarURL("http://10.1.1.1:8090"); err == nil {
		t.Fatal("aceitou http fora do loopback")
	}
	if err := ValidarURL("http://127.0.0.1:8090"); err != nil {
		t.Fatal(err)
	}
	if err := ValidarURL("https://monitor.interno:8090"); err != nil {
		t.Fatal(err)
	}
}

func TestProjecaoNaoInventaComPoucosPontos(t *testing.T) {
	if _, ok := ProjectLinear([]float64{1, 2}); ok {
		t.Fatal("projetou com duas amostras")
	}
	v, ok := ProjectLinear([]float64{1, 2, 3})
	if !ok || v < 3.9 || v > 4.1 {
		t.Fatalf("proj=%v ok=%v", v, ok)
	}
}

func TestMigracaoSoCriaVisInfra(t *testing.T) {
	raw, err := os.ReadFile("../../../sql/029_vis_infra.sql")
	if err != nil {
		t.Fatal(err)
	}
	sqlText := strings.ToLower(string(raw))
	for _, name := range []string{
		"vis_infra_servidor", "vis_infra_servico", "vis_infra_amostra",
		"vis_infra_minuto", "vis_infra_5min", "vis_infra_hora",
		"vis_infra_alerta", "vis_infra_config",
	} {
		if !strings.Contains(sqlText, "create table if not exists "+name) {
			t.Fatalf("faltou %s", name)
		}
	}
	for _, banned := range []string{
		"alter table vis_camera", "alter table vis_evento", "drop table", "truncate",
	} {
		if strings.Contains(sqlText, banned) {
			t.Fatalf("migracao contem %s", banned)
		}
	}
	if strings.Contains(sqlText, "references vis_") {
		t.Fatal("fk operacional")
	}
}
