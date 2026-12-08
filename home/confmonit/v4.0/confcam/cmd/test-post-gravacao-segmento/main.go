// Diagnóstico Fase 4M.14 — executa cenários em PostGravacaoSegmento (Postgres direto).
// Uso: na pasta confcam, com .env apontando ao Postgres de produção:
//
//	go run ./cmd/test-post-gravacao-segmento/
package main

import (
	"context"
	"fmt"
	"os"
	"strings"
	"time"

	"confvision/src/config"
	"confvision/src/modulos/visdata"

	"github.com/joho/godotenv"
)

const (
	testCameraID  = 44
	testFranqueado = "2025110907532033239020391"
	keyPrefix     = "diag/4m14-test-"
)

func main() {
	_ = godotenv.Load()
	config.ConfigurarApp()
	if !config.VisPostgresEnabled {
		fmt.Fprintln(os.Stderr, "POSTGRES desabilitado no .env (ConexaoPostgres vazio)")
		os.Exit(1)
	}
	ctx := context.Background()
	fail := 0
	var inserted []int

	cleanup := func() {
		db, err := visdata.DB()
		if err != nil {
			return
		}
		_, _ = db.ExecContext(ctx, `DELETE FROM vis_gravacao_segmento WHERE s3_key LIKE $1`, keyPrefix+"%")
	}
	defer cleanup()

	run := func(name string, fn func() error) {
		if err := fn(); err != nil {
			fmt.Printf("FAIL %s: %v\n", name, err)
			fail++
			return
		}
		fmt.Printf("OK   %s\n", name)
	}

	now := time.Now().UTC()
	base := map[string]any{
		"vis_camera_id": testCameraID,
		"inicio_em":     now.Format(time.RFC3339),
		"fim_em":        now.Add(time.Minute).Format(time.RFC3339),
		"duracao_seg":   60,
		"s3_key":        keyPrefix + "valid-5",
		"s3_url":        "https://example.invalid/test.mp4",
		"tamanho_bytes": 1234,
		"status":        "disponivel",
		"tipo":          "movimento",
	}

	run("camera_inexistente", func() error {
		_, err := visdata.PostGravacaoSegmento(ctx, map[string]any{
			"vis_camera_id": 999999991,
			"s3_key":        keyPrefix + "noop",
			"inicio_em":     now.Format(time.RFC3339),
		})
		if err == nil || !strings.Contains(err.Error(), "camera nao encontrada") {
			return fmt.Errorf("esperado camera nao encontrada, got %v", err)
		}
		return nil
	})

	run("franqueado_sem_storage_ativo", func() error {
		_, err := visdata.PostGravacaoSegmento(ctx, map[string]any{
			"vis_camera_id": testCameraID,
			"id_franqueado": "0000000000000000000000",
			"s3_key":        keyPrefix + "noop",
			"inicio_em":     now.Format(time.RFC3339),
		})
		if err == nil || !strings.Contains(err.Error(), "storage de gravacao ativo nao encontrado") {
			return fmt.Errorf("esperado storage ausente, got %v", err)
		}
		return nil
	})

	run("storage_outro_franqueado", func() error {
		db, err := visdata.DB()
		if err != nil {
			return err
		}
		var otherID int
		err = db.QueryRowContext(ctx, `
SELECT id FROM vis_gravacao_storage
WHERE id_franqueado <> $1 AND status = 'ativo'
ORDER BY id ASC LIMIT 1`, testFranqueado).Scan(&otherID)
		if err != nil {
			return fmt.Errorf("nenhum storage de outro franqueado no banco para o teste: %w", err)
		}
		_, err = visdata.PostGravacaoSegmento(ctx, map[string]any{
			"vis_camera_id":           testCameraID,
			"vis_gravacao_storage_id": otherID,
			"s3_key":                  keyPrefix + "noop",
			"inicio_em":               now.Format(time.RFC3339),
		})
		if err == nil || !strings.Contains(err.Error(), "nao pertence ao franqueado") {
			return fmt.Errorf("esperado rejeicao cross-franqueado, got %v", err)
		}
		return nil
	})

	run("storage_id_valido_5", func() error {
		p := copyMap(base)
		p["vis_gravacao_storage_id"] = 5
		p["s3_key"] = keyPrefix + "explicit-5"
		out, err := visdata.PostGravacaoSegmento(ctx, p)
		if err != nil {
			return err
		}
		id, _ := out["id"].(int)
		inserted = append(inserted, id)
		return verifyRow(ctx, id, 5)
	})

	run("storage_id_nulo", func() error {
		p := copyMap(base)
		p["vis_gravacao_storage_id"] = nil
		p["s3_key"] = keyPrefix + "null-storage"
		out, err := visdata.PostGravacaoSegmento(ctx, p)
		if err != nil {
			return err
		}
		id, _ := out["id"].(int)
		inserted = append(inserted, id)
		return verifyRow(ctx, id, 5)
	})

	run("storage_id_zero", func() error {
		p := copyMap(base)
		p["vis_gravacao_storage_id"] = 0
		p["s3_key"] = keyPrefix + "zero-storage"
		out, err := visdata.PostGravacaoSegmento(ctx, p)
		if err != nil {
			return err
		}
		id, _ := out["id"].(int)
		inserted = append(inserted, id)
		return verifyRow(ctx, id, 5)
	})

	run("expira_em_retencao", func() error {
		inicio := time.Date(2026, 6, 1, 10, 0, 0, 0, time.UTC)
		p := copyMap(base)
		p["vis_gravacao_storage_id"] = 5
		p["inicio_em"] = inicio.Format(time.RFC3339)
		p["fim_em"] = inicio.Add(2 * time.Minute).Format(time.RFC3339)
		p["s3_key"] = keyPrefix + "expira"
		out, err := visdata.PostGravacaoSegmento(ctx, p)
		if err != nil {
			return err
		}
		id, _ := out["id"].(int)
		inserted = append(inserted, id)
		db, err := visdata.DB()
		if err != nil {
			return err
		}
		var expira time.Time
		var retDays int
		err = db.QueryRowContext(ctx, `
SELECT s.expira_em, COALESCE(c.retencao_dias, 0)
FROM vis_gravacao_segmento s
JOIN vis_camera c ON c.id = s.vis_camera_id
WHERE s.id = $1`, id).Scan(&expira, &retDays)
		if err != nil {
			return err
		}
		if retDays < 1 {
			return fmt.Errorf("camera 44 sem retencao_dias para validar expira_em")
		}
		want := inicio.UTC().Add(time.Duration(retDays) * 24 * time.Hour)
		if !expira.UTC().Equal(want) {
			return fmt.Errorf("expira_em %v != %v", expira.UTC(), want)
		}
		return nil
	})

	fmt.Printf("\ninserted test ids (serao removidos): %v\n", inserted)
	if fail > 0 {
		os.Exit(1)
	}
}

func copyMap(m map[string]any) map[string]any {
	out := make(map[string]any, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func verifyRow(ctx context.Context, segID, wantStorage int) error {
	db, err := visdata.DB()
	if err != nil {
		return err
	}
	var storageID int
	var idFra string
	err = db.QueryRowContext(ctx, `
SELECT vis_gravacao_storage_id, COALESCE(id_franqueado,'')
FROM vis_gravacao_segmento WHERE id = $1`, segID).Scan(&storageID, &idFra)
	if err != nil {
		return err
	}
	if storageID != wantStorage {
		return fmt.Errorf("storage_id=%d want %d", storageID, wantStorage)
	}
	if idFra != testFranqueado {
		return fmt.Errorf("id_franqueado=%q", idFra)
	}
	return nil
}