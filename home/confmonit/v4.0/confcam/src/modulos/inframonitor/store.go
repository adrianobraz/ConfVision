package inframonitor

import (
	"context"
	"database/sql"
	"strings"
	"time"
)

type execDB interface {
	ExecContext(ctx context.Context, query string, args ...any) (sql.Result, error)
}

type Store struct {
	DB execDB
}

func (s Store) Save(ctx context.Context, snap Snapshot) error {
	if s.DB == nil {
		return sql.ErrConnDone
	}
	if _, err := s.DB.ExecContext(ctx, `
INSERT INTO vis_infra_servidor (codigo, nome)
VALUES ($1, $2)
ON CONFLICT (codigo) DO UPDATE SET nome = EXCLUDED.nome, updated_at = NOW()`,
		snap.Servidor.ID, snap.Servidor.Nome); err != nil {
		return err
	}
	for _, item := range snap.Containers {
		if err := s.upsertServico(ctx, snap.Servidor.ID, item); err != nil {
			return err
		}
		if err := s.saveContainer(ctx, snap, item); err != nil {
			return err
		}
	}
	if err := s.saveReadings(ctx, snap, "host", "", nil, snap.Host); err != nil {
		return err
	}
	if err := s.saveReadings(ctx, snap, "worker", "", nil, snap.Worker); err != nil {
		return err
	}
	if err := s.saveReadings(ctx, snap, "mediamtx", "mediamtx", nil, snap.MediaMTX); err != nil {
		return err
	}
	if err := s.saveReadings(ctx, snap, "redis", "redis", nil, snap.Redis); err != nil {
		return err
	}
	for _, cam := range snap.Cameras {
		if cam.VisCameraID <= 0 {
			continue
		}
		id := cam.VisCameraID
		sujeito := "camera:" + itoa(id)
		var readings []Reading
		for _, reading := range cam.Campos {
			readings = append(readings, reading)
		}
		if err := s.saveReadings(ctx, snap, sujeito, "", &id, readings); err != nil {
			return err
		}
	}
	for _, al := range snap.Alertas {
		if err := s.saveAlert(ctx, snap, al); err != nil {
			return err
		}
	}
	return s.retention(ctx, snap.ColetadoEm)
}

func (s Store) upsertServico(ctx context.Context, servidor string, item Container) error {
	codigo := item.Nome
	if codigo == "" {
		codigo = item.ID
	}
	_, err := s.DB.ExecContext(ctx, `
INSERT INTO vis_infra_servico (vis_infra_servidor_id, codigo, nome, tipo)
SELECT id, $2, $3, $4 FROM vis_infra_servidor WHERE codigo = $1
ON CONFLICT (vis_infra_servidor_id, codigo)
DO UPDATE SET nome = EXCLUDED.nome, tipo = EXCLUDED.tipo, updated_at = NOW()`,
		servidor, codigo, item.Nome, item.Papel)
	return err
}

func (s Store) saveContainer(ctx context.Context, snap Snapshot, item Container) error {
	sujeito := "container:" + item.Nome
	readings := []Reading{item.Estado, item.CPU, item.Memoria, item.LimiteCPU, item.LimiteMem, item.Uptime, item.Reinicios, item.RedeRX, item.RedeTX}
	return s.saveReadings(ctx, snap, sujeito, item.Nome, nil, readings)
}

func (s Store) saveReadings(ctx context.Context, snap Snapshot, sujeito, servico string, cameraID *int, readings []Reading) error {
	for _, reading := range readings {
		if reading.Nome == "" {
			continue
		}
		inserted, err := s.insertAmostra(ctx, snap, sujeito, servico, cameraID, reading)
		if err != nil {
			return err
		}
		if inserted && reading.Valor != nil && (reading.Origem == "medido" || reading.Origem == "calculado") {
			if err := s.rollup(ctx, snap, sujeito, servico, cameraID, reading); err != nil {
				return err
			}
		}
	}
	return nil
}

func (s Store) insertAmostra(ctx context.Context, snap Snapshot, sujeito, servico string, cameraID *int, reading Reading) (bool, error) {
	res, err := s.DB.ExecContext(ctx, `
INSERT INTO vis_infra_amostra (
    vis_infra_servidor_id, vis_infra_servico_id, vis_camera_id,
    sujeito, nome, origem, valor, unidade, texto, coletado_em
)
SELECT s.id,
       (SELECT sv.id FROM vis_infra_servico sv
         WHERE sv.vis_infra_servidor_id = s.id AND sv.codigo = $2),
       $3, $4, $5, $6, $7, $8, $9, $10
FROM vis_infra_servidor s
WHERE s.codigo = $1
ON CONFLICT (vis_infra_servidor_id, sujeito, nome, coletado_em) DO NOTHING`,
		snap.Servidor.ID, nullString(servico), cameraID, sujeito, reading.Nome, reading.Origem,
		reading.Valor, reading.Unidade, textOf(reading), snap.ColetadoEm.UTC())
	if err != nil {
		return false, err
	}
	n, _ := res.RowsAffected()
	return n > 0, nil
}

func (s Store) rollup(ctx context.Context, snap Snapshot, sujeito, servico string, cameraID *int, reading Reading) error {
	when := snap.ColetadoEm.UTC()
	windows := []struct {
		table string
		start time.Time
	}{
		{"vis_infra_minuto", when.Truncate(time.Minute)},
		{"vis_infra_5min", when.Truncate(5 * time.Minute)},
		{"vis_infra_hora", when.Truncate(time.Hour)},
	}
	for _, w := range windows {
		q := `
INSERT INTO ` + w.table + ` (
    vis_infra_servidor_id, vis_infra_servico_id, vis_camera_id,
    sujeito, nome, origem, valor, unidade, amostras, janela_inicio
)
SELECT s.id,
       (SELECT sv.id FROM vis_infra_servico sv
         WHERE sv.vis_infra_servidor_id = s.id AND sv.codigo = $2),
       $3, $4, $5, 'calculado', $6, $7, 1, $8
FROM vis_infra_servidor s
WHERE s.codigo = $1
ON CONFLICT (vis_infra_servidor_id, sujeito, nome, janela_inicio)
DO UPDATE SET
    amostras = ` + w.table + `.amostras + 1,
    valor = CASE
        WHEN ` + w.table + `.valor IS NULL THEN EXCLUDED.valor
        ELSE ((` + w.table + `.valor * ` + w.table + `.amostras) + EXCLUDED.valor) / (` + w.table + `.amostras + 1)
    END`
		if _, err := s.DB.ExecContext(ctx, q,
			snap.Servidor.ID, nullString(servico), cameraID, sujeito, reading.Nome,
			reading.Valor, reading.Unidade, w.start); err != nil {
			return err
		}
	}
	return nil
}

func (s Store) saveAlert(ctx context.Context, snap Snapshot, al Alert) error {
	_, err := s.DB.ExecContext(ctx, `
INSERT INTO vis_infra_alerta (
    vis_infra_servidor_id, chave, estado, nome, origem, detalhe, aberto_em, atualizado_em, recuperado_em
)
SELECT id, $2, $3, $4, $5, $6, $7::timestamptz, $7::timestamptz,
       CASE WHEN $3 = 'recuperacao' THEN $7::timestamptz ELSE NULL::timestamptz END
FROM vis_infra_servidor WHERE codigo = $1
ON CONFLICT (vis_infra_servidor_id, chave) DO UPDATE SET
    estado = EXCLUDED.estado,
    nome = EXCLUDED.nome,
    origem = EXCLUDED.origem,
    detalhe = EXCLUDED.detalhe,
    atualizado_em = EXCLUDED.atualizado_em,
    recuperado_em = CASE WHEN EXCLUDED.estado = 'recuperacao' THEN EXCLUDED.atualizado_em ELSE NULL END,
    aberto_em = CASE
        WHEN vis_infra_alerta.estado IN ('recuperacao') AND EXCLUDED.estado IN ('suspeita', 'alerta') THEN EXCLUDED.aberto_em
        ELSE vis_infra_alerta.aberto_em
    END`,
		snap.Servidor.ID, al.Chave, al.Estado, al.Nome, emptyOrigem(al.Origem), al.Detalhe, al.Desde.UTC())
	return err
}

func (s Store) retention(ctx context.Context, now time.Time) error {
	cuts := []struct {
		table string
		col   string
		age   time.Duration
	}{
		{"vis_infra_amostra", "coletado_em", 48 * time.Hour},
		{"vis_infra_minuto", "janela_inicio", 14 * 24 * time.Hour},
		{"vis_infra_5min", "janela_inicio", 90 * 24 * time.Hour},
		{"vis_infra_hora", "janela_inicio", 365 * 24 * time.Hour},
	}
	for _, cut := range cuts {
		q := "DELETE FROM " + cut.table + " WHERE " + cut.col + " < $1"
		if _, err := s.DB.ExecContext(ctx, q, now.UTC().Add(-cut.age)); err != nil {
			return err
		}
	}
	return nil
}

func nullString(v string) any {
	if strings.TrimSpace(v) == "" {
		return ""
	}
	return v
}

func textOf(r Reading) string {
	if r.Texto != "" {
		return r.Texto
	}
	return r.Motivo
}

func emptyOrigem(v string) string {
	if v == "" {
		return "calculado"
	}
	return v
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	var b [16]byte
	i := len(b)
	neg := n < 0
	if neg {
		n = -n
	}
	for n > 0 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	if neg {
		i--
		b[i] = '-'
	}
	return string(b[i:])
}

func schemaAusente(err error) bool {
	if err == nil {
		return false
	}
	msg := strings.ToLower(err.Error())
	return strings.Contains(msg, "vis_infra_") && (strings.Contains(msg, "does not exist") || strings.Contains(msg, "nao existe") || strings.Contains(msg, "não existe") || strings.Contains(msg, "42p01"))
}
