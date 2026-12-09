package inframonitor

import (
	"context"
	"database/sql"
	"time"

	"confvision/src/modulos/visdata"
)

type Painel struct {
	Motivo     string           `json:"motivo,omitempty"`
	ColetadoEm *time.Time       `json:"coletado_em,omitempty"`
	Host       []map[string]any `json:"host"`
	Servicos   []map[string]any `json:"servicos"`
	Clientes   []map[string]any `json:"clientes"`
	Cameras    []map[string]any `json:"cameras"`
	Alertas    []map[string]any `json:"alertas"`
	Capacidade map[string]any   `json:"capacidade"`
	Historico  []map[string]any `json:"historico"`
	Comercial  ComercialPainel  `json:"comercial"`
	Atualizado bool             `json:"atualizado"`
	AtrasoSeg  float64          `json:"atraso_seg,omitempty"`
}

func CarregarPainel(ctx context.Context) Painel {
	out := Painel{
		Host:       []map[string]any{},
		Servicos:   []map[string]any{},
		Clientes:   []map[string]any{},
		Cameras:    []map[string]any{},
		Alertas:    []map[string]any{},
		Historico:  []map[string]any{},
		Capacidade: map[string]any{},
		Comercial:  ComercialPainel{Mensagem: msgAguardando, Modalidades: modalidadesVazias()},
	}
	db, err := visdata.DB()
	if err != nil {
		out.Motivo = "postgres_indisponivel"
		return out
	}
	out.Cameras, out.Clientes = camerasDoCadastro(ctx, db)
	host, quando, err := ultimas(ctx, db, "host")
	if err != nil {
		if schemaAusente(err) {
			out.Motivo = "migracao_nao_aplicada"
			return out
		}
		out.Motivo = "consulta_indisponivel"
		return out
	}
	out.Host = host
	out.ColetadoEm = quando
	if quando != nil {
		atraso, fresca := ColetaFresca(*quando, time.Now())
		out.Atualizado = fresca
		out.AtrasoSeg = atraso.Seconds()
		if !fresca && out.Motivo == "" {
			out.Motivo = "coleta_desatualizada"
		}
	}
	out.Servicos, _ = servicos(ctx, db)
	out.Alertas, _ = alertas(ctx, db)
	out.Historico, _ = historico(ctx, db, "cpu_pct")
	out.Capacidade = capacidade(ctx, db, host)
	aplicarMetricas(ctx, db, out.Cameras)
	out.Comercial = montarComercial(ctx, db)
	if quando != nil && !out.Atualizado {
		AplicarColetaDesatualizada(&out.Comercial)
	}
	for _, srv := range out.Comercial.Servidores {
		if srv.Alerta == "" {
			continue
		}
		out.Alertas = append(out.Alertas, map[string]any{
			"chave": "expansao:" + srv.ID, "estado": "alerta", "nome": "expansao",
			"origem": "calculado", "detalhe": srv.Alerta, "aberto_em": "",
		})
	}
	return out
}

func camerasDoCadastro(ctx context.Context, db *sql.DB) ([]map[string]any, []map[string]any) {
	rows, err := db.QueryContext(ctx, `
SELECT c.id, COALESCE(c.nome, ''), COALESCE(c.id_cliente::text, ''), COALESCE(c.id_franqueado::text, '')
FROM vis_camera c
ORDER BY c.id_cliente, c.id`)
	if err != nil {
		return []map[string]any{}, []map[string]any{}
	}
	defer rows.Close()
	var cameras []map[string]any
	grupos := map[string][]map[string]any{}
	var ordem []string
	for rows.Next() {
		var id int
		var nome, cliente, franqueado string
		if err := rows.Scan(&id, &nome, &cliente, &franqueado); err != nil {
			continue
		}
		item := map[string]any{
			"vis_camera_id": id,
			"nome":          nome,
			"id_cliente":    cliente,
			"id_franqueado": franqueado,
			"metricas":      map[string]any{},
		}
		cameras = append(cameras, item)
		if _, ok := grupos[cliente]; !ok {
			ordem = append(ordem, cliente)
		}
		grupos[cliente] = append(grupos[cliente], item)
	}
	var clientes []map[string]any
	for _, id := range ordem {
		clientes = append(clientes, map[string]any{
			"id_cliente": id,
			"cameras":    grupos[id],
		})
	}
	if cameras == nil {
		cameras = []map[string]any{}
	}
	if clientes == nil {
		clientes = []map[string]any{}
	}
	return cameras, clientes
}

func ultimas(ctx context.Context, db *sql.DB, sujeito string) ([]map[string]any, *time.Time, error) {
	rows, err := db.QueryContext(ctx, `
SELECT nome, origem, valor, unidade, texto, coletado_em
FROM vis_infra_amostra
WHERE sujeito = $1 AND coletado_em = (
    SELECT MAX(coletado_em) FROM vis_infra_amostra WHERE sujeito = $1
)
ORDER BY nome`, sujeito)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	return scanLeituras(rows)
}

func servicos(ctx context.Context, db *sql.DB) ([]map[string]any, error) {
	rows, err := db.QueryContext(ctx, `
SELECT sv.codigo, COALESCE(sv.tipo, ''), a.nome, a.origem, a.valor, a.unidade, a.texto, a.coletado_em
FROM vis_infra_servico sv
JOIN vis_infra_amostra a ON a.vis_infra_servico_id = sv.id
WHERE a.coletado_em = (
    SELECT MAX(a2.coletado_em) FROM vis_infra_amostra a2 WHERE a2.vis_infra_servico_id = sv.id
)
ORDER BY sv.codigo, a.nome`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	type acc struct {
		codigo, tipo string
		campos       []map[string]any
		quando       time.Time
	}
	order := []string{}
	by := map[string]*acc{}
	for rows.Next() {
		var codigo, tipo, nome, origem, unidade, texto string
		var valor sql.NullFloat64
		var quando time.Time
		if err := rows.Scan(&codigo, &tipo, &nome, &origem, &valor, &unidade, &texto, &quando); err != nil {
			return nil, err
		}
		item, ok := by[codigo]
		if !ok {
			item = &acc{codigo: codigo, tipo: tipo}
			by[codigo] = item
			order = append(order, codigo)
		}
		item.quando = quando
		item.campos = append(item.campos, leituraMap(nome, origem, valor, unidade, texto))
	}
	out := []map[string]any{}
	for _, codigo := range order {
		item := by[codigo]
		out = append(out, map[string]any{
			"codigo":      item.codigo,
			"tipo":        item.tipo,
			"coletado_em": item.quando.UTC().Format(time.RFC3339),
			"campos":      item.campos,
		})
	}
	return out, rows.Err()
}

func alertas(ctx context.Context, db *sql.DB) ([]map[string]any, error) {
	rows, err := db.QueryContext(ctx, `
SELECT chave, estado, nome, origem, detalhe, aberto_em, atualizado_em
FROM vis_infra_alerta
ORDER BY atualizado_em DESC
LIMIT 100`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []map[string]any
	for rows.Next() {
		var chave, estado, nome, origem, detalhe string
		var aberto, atualizado time.Time
		if err := rows.Scan(&chave, &estado, &nome, &origem, &detalhe, &aberto, &atualizado); err != nil {
			return nil, err
		}
		out = append(out, map[string]any{
			"chave": chave, "estado": estado, "nome": nome, "origem": origem,
			"detalhe": detalhe, "aberto_em": aberto.UTC().Format(time.RFC3339),
			"atualizado_em": atualizado.UTC().Format(time.RFC3339),
		})
	}
	if out == nil {
		out = []map[string]any{}
	}
	return out, rows.Err()
}

func historico(ctx context.Context, db *sql.DB, nome string) ([]map[string]any, error) {
	rows, err := db.QueryContext(ctx, `
SELECT origem, valor, janela_inicio
FROM vis_infra_hora
WHERE sujeito = 'host' AND nome = $1 AND valor IS NOT NULL
ORDER BY janela_inicio DESC
LIMIT 48`, nome)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []map[string]any
	for rows.Next() {
		var origem string
		var valor float64
		var quando time.Time
		if err := rows.Scan(&origem, &valor, &quando); err != nil {
			return nil, err
		}
		out = append(out, map[string]any{
			"origem": origem, "valor": valor, "janela_inicio": quando.UTC().Format(time.RFC3339),
		})
	}
	if out == nil {
		out = []map[string]any{}
	}
	return out, rows.Err()
}

func capacidade(ctx context.Context, db *sql.DB, host []map[string]any) map[string]any {
	medida := findCampo(host, "cpu_pct")
	ram := findCampo(host, "ram_usada_mb")
	serie := serieHora(ctx, db, "cpu_pct")
	proj, ok := ProjectLinear(serie)
	projetada := map[string]any{"nome": "cpu_projetada", "origem": "indisponivel", "motivo": "amostras insuficientes"}
	if ok {
		projetada = map[string]any{"nome": "cpu_projetada", "origem": "projetado", "valor": proj, "unidade": "pct"}
	}
	return map[string]any{
		"cpu_medida":      medida,
		"ram_medida":      ram,
		"cpu_configurada": map[string]any{"nome": "cpu_configurada", "origem": "indisponivel", "motivo": "cota nao persistida"},
		"cpu_projetada":   projetada,
	}
}

func serieHora(ctx context.Context, db *sql.DB, nome string) []float64 {
	rows, err := db.QueryContext(ctx, `
SELECT valor FROM vis_infra_hora
WHERE sujeito = 'host' AND nome = $1 AND valor IS NOT NULL
ORDER BY janela_inicio ASC
LIMIT 48`, nome)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var out []float64
	for rows.Next() {
		var v float64
		if err := rows.Scan(&v); err == nil {
			out = append(out, v)
		}
	}
	return out
}

func aplicarMetricas(ctx context.Context, db *sql.DB, cameras []map[string]any) {
	rows, err := db.QueryContext(ctx, `
SELECT DISTINCT ON (vis_camera_id, nome)
       vis_camera_id, nome, origem, valor, unidade, texto, coletado_em
FROM vis_infra_amostra
WHERE vis_camera_id IS NOT NULL
ORDER BY vis_camera_id, nome, coletado_em DESC`)
	if err != nil {
		return
	}
	defer rows.Close()
	byID := map[int]map[string]any{}
	for _, cam := range cameras {
		id, _ := cam["vis_camera_id"].(int)
		byID[id] = cam
	}
	for rows.Next() {
		var id int
		var nome, origem, unidade, texto string
		var valor sql.NullFloat64
		var quando time.Time
		if err := rows.Scan(&id, &nome, &origem, &valor, &unidade, &texto, &quando); err != nil {
			return
		}
		cam := byID[id]
		if cam == nil {
			continue
		}
		metricas, _ := cam["metricas"].(map[string]any)
		metricas[nome] = leituraMap(nome, origem, valor, unidade, texto)
		cam["ultima_coleta"] = quando.UTC().Format(time.RFC3339)
	}
}

func scanLeituras(rows *sql.Rows) ([]map[string]any, *time.Time, error) {
	var out []map[string]any
	var quando *time.Time
	for rows.Next() {
		var nome, origem, unidade, texto string
		var valor sql.NullFloat64
		var coletado time.Time
		if err := rows.Scan(&nome, &origem, &valor, &unidade, &texto, &coletado); err != nil {
			return nil, nil, err
		}
		out = append(out, leituraMap(nome, origem, valor, unidade, texto))
		if quando == nil || coletado.After(*quando) {
			t := coletado.UTC()
			quando = &t
		}
	}
	if out == nil {
		out = []map[string]any{}
	}
	return out, quando, rows.Err()
}

func leituraMap(nome, origem string, valor sql.NullFloat64, unidade, texto string) map[string]any {
	item := map[string]any{"nome": nome, "origem": origem, "unidade": unidade}
	if valor.Valid {
		item["valor"] = valor.Float64
	}
	if texto != "" {
		item["texto"] = texto
	}
	return item
}

func findCampo(items []map[string]any, nome string) map[string]any {
	for _, item := range items {
		if item["nome"] == nome {
			return item
		}
	}
	return map[string]any{"nome": nome, "origem": "indisponivel", "motivo": "sem amostra"}
}
