package inframonitor

import (
	"context"
	"database/sql"
	"math"
	"sort"
	"strconv"
	"strings"
	"time"
)

func montarComercial(ctx context.Context, db *sql.DB) ComercialPainel {
	serie, err := lerSerieComercial(ctx, db)
	if err != nil || len(serie) == 0 {
		return ComercialPainel{Mensagem: msgAguardando, Modalidades: modalidadesVazias()}
	}
	ids := make([]string, 0, len(serie))
	for id := range serie {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	var servidores []ServidorComercial
	for _, id := range ids {
		lista := serie[id]
		sort.Slice(lista, func(i, j int) bool { return lista[i].Quando.Before(lista[j].Quando) })
		servidores = append(servidores, AvaliarServidor(id, lista))
	}
	if link := lerLinkConfigurado(ctx, db); link != nil {
		for id, lista := range serie {
			for i := range lista {
				if lista[i].LinkMbps == nil {
					lista[i].LinkMbps = link
				}
			}
			serie[id] = lista
		}
		servidores = nil
		for _, id := range ids {
			lista := serie[id]
			servidores = append(servidores, AvaliarServidor(id, lista))
		}
	}
	modalidades := Consolidar(servidores)
	msg := ""
	escopo := msgUmMonitor
	if len(servidores) > 1 {
		escopo = "Capacidade consolidada pelo servidor mais apertado."
	}
	for _, srv := range servidores {
		if srv.Alerta != "" {
			msg = srv.ID + ": " + srv.Alerta
			break
		}
	}
	if msg == "" {
		msg = mensagemPainel(modalidades)
	}
	return ComercialPainel{
		Mensagem: msg, Escopo: escopo, Monitores: len(servidores),
		Modalidades: modalidades, Servidores: servidores,
	}
}

func lerLinkConfigurado(ctx context.Context, db *sql.DB) *float64 {
	var texto string
	err := db.QueryRowContext(ctx, `SELECT valor FROM vis_infra_config WHERE chave = 'link_mbps'`).Scan(&texto)
	if err != nil {
		return nil
	}
	return interpretarLinkMbps(texto)
}

func interpretarLinkMbps(texto string) *float64 {
	n, err := strconv.ParseFloat(strings.TrimSpace(texto), 64)
	if err != nil || n <= 0 || math.IsNaN(n) || math.IsInf(n, 0) {
		return nil
	}
	return &n
}

func lerSerieComercial(ctx context.Context, db *sql.DB) (map[string][]Instante, error) {
	rows, err := db.QueryContext(ctx, `
SELECT s.codigo, a.coletado_em, a.sujeito, a.nome, a.valor, COALESCE(a.texto, ''), COALESCE(sv.tipo, '')
FROM vis_infra_amostra a
JOIN vis_infra_servidor s ON s.id = a.vis_infra_servidor_id
LEFT JOIN vis_infra_servico sv ON sv.id = a.vis_infra_servico_id
WHERE a.coletado_em > NOW() - INTERVAL '48 hours'
  AND a.nome IN (
    'cpu_pct', 'ram_usada_mb', 'ram_total_mb', 'cpu_nucleos',
    'cameras_abertas', 'paths_prontos', 'link_mbps',
    'rede_rx_bps', 'rede_tx_bps', 'disco_usado_mb', 'disco_total_mb',
    'cpu', 'memoria', 'limite_cpu', 'limite_memoria',
    'gpu_em_uso', 'fps_recebido', 'resolucao', 'fila_eventos'
  )`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	type chave struct {
		servidor string
		quando   time.Time
	}
	acc := map[chave]*Instante{}
	for rows.Next() {
		var servidor, sujeito, nome, texto, tipo string
		var quando time.Time
		var valor sql.NullFloat64
		if err := rows.Scan(&servidor, &quando, &sujeito, &nome, &valor, &texto, &tipo); err != nil {
			return nil, err
		}
		k := chave{servidor: servidor, quando: quando.UTC()}
		item := acc[k]
		if item == nil {
			item = &Instante{Quando: k.quando}
			acc[k] = item
		}
		aplicarLeitura(item, sujeito, nome, tipo, valor, texto)
	}
	for _, item := range acc {
		finalizarInstante(item)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	out := map[string][]Instante{}
	for k, item := range acc {
		out[k.servidor] = append(out[k.servidor], *item)
	}
	return out, nil
}

func aplicarLeitura(item *Instante, sujeito, nome, tipo string, valor sql.NullFloat64, texto string) {
	switch {
	case sujeito == "host" && nome == "cpu_pct" && valor.Valid:
		item.HostCPU = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "ram_usada_mb" && valor.Valid:
		item.HostRAM = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "ram_total_mb" && valor.Valid:
		item.RAMTotal = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "cpu_nucleos" && valor.Valid:
		item.Nucleos = floatPtr(valor.Float64)
	case sujeito == "worker" && nome == "cameras_abertas" && valor.Valid:
		item.CamerasAbertas = floatPtr(valor.Float64)
	case sujeito == "worker" && nome == "gpu_em_uso":
		item.GPUEmUso = texto
	case sujeito == "mediamtx" && nome == "paths_prontos" && valor.Valid:
		item.PathsProntos = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "link_mbps" && valor.Valid:
		item.LinkMbps = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "rede_rx_bps" && valor.Valid:
		item.RedeRX = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "rede_tx_bps" && valor.Valid:
		item.RedeTX = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "disco_usado_mb" && valor.Valid:
		item.DiscoUsado = floatPtr(valor.Float64)
	case sujeito == "host" && nome == "disco_total_mb" && valor.Valid:
		item.DiscoTotal = floatPtr(valor.Float64)
	case tipo == "worker" && nome == "cpu" && valor.Valid:
		item.WorkerCPU = floatPtr(valor.Float64)
	case tipo == "worker" && nome == "memoria" && valor.Valid:
		item.WorkerMem = floatPtr(valor.Float64)
	case tipo == "worker" && nome == "limite_cpu" && valor.Valid:
		item.WorkerLimiteCPU = floatPtr(valor.Float64)
	case tipo == "worker" && nome == "limite_memoria" && valor.Valid:
		item.WorkerLimiteMem = floatPtr(valor.Float64)
	case tipo == "mediamtx" && nome == "cpu" && valor.Valid:
		item.MTXCPU = floatPtr(valor.Float64)
	case strings.HasPrefix(sujeito, "camera:") && nome == "fps_recebido" && valor.Valid:
		item.fpsSoma += valor.Float64
		item.fpsN++
	case strings.HasPrefix(sujeito, "camera:") && nome == "resolucao" && texto != "":
		item.anotarResolucao(texto)
	case sujeito == "worker" && nome == "fila_eventos" && valor.Valid:
		item.FilaEventos = floatPtr(valor.Float64)
	}
}

func finalizarInstante(item *Instante) {
	if item.fpsN > 0 {
		media := item.fpsSoma / float64(item.fpsN)
		item.FPSRecebido = &media
	}
}

func (item *Instante) anotarResolucao(texto string) {
	w, h, ok := parseResolucao(texto)
	if !ok {
		return
	}
	area := w * h
	if area <= item.pxMax {
		return
	}
	item.pxMax = area
	item.ResolucaoMax = strconv.Itoa(w) + "x" + strconv.Itoa(h)
}

func parseResolucao(texto string) (int, int, bool) {
	partes := strings.Split(strings.TrimSpace(texto), "x")
	if len(partes) != 2 {
		return 0, 0, false
	}
	w, errW := strconv.Atoi(partes[0])
	h, errH := strconv.Atoi(partes[1])
	if errW != nil || errH != nil || w <= 0 || h <= 0 {
		return 0, 0, false
	}
	return w, h, true
}

func mensagemPainel(mods []ModalidadeVista) string {
	for _, item := range mods {
		if item.Estado == "estimado" {
			return msgCalculada
		}
	}
	for _, item := range mods {
		if item.Nome == "analitico" && item.Mensagem != "" {
			return item.Mensagem
		}
	}
	for _, item := range mods {
		if item.Mensagem != "" {
			return item.Mensagem
		}
	}
	return msgAguardando
}

func floatPtr(v float64) *float64 {
	return &v
}
