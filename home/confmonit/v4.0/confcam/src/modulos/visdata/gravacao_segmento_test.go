package visdata

import (
	"testing"
	"time"
)

func TestExpiraEmForGravacaoSegmento_Explicit(t *testing.T) {
	exp := time.Date(2026, 2, 1, 12, 0, 0, 0, time.UTC)
	input := map[string]any{
		"expira_em": exp.Format(time.RFC3339),
		"inicio_em": time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC).Format(time.RFC3339),
	}
	got, ok := expiraEmForGravacaoSegmento(input, 7).(time.Time)
	if !ok || !got.Equal(exp) {
		t.Fatalf("expira explicita: got %v want %v", got, exp)
	}
}

func TestExpiraEmForGravacaoSegmento_Retencao(t *testing.T) {
	inicio := time.Date(2026, 1, 10, 8, 30, 0, 0, time.UTC)
	input := map[string]any{"inicio_em": inicio.Format(time.RFC3339)}
	got, ok := expiraEmForGravacaoSegmento(input, 7).(time.Time)
	if !ok {
		t.Fatal("esperado time.Time")
	}
	want := inicio.Add(7 * 24 * time.Hour)
	if !got.Equal(want) {
		t.Fatalf("expira retencao: got %v want %v", got, want)
	}
}

func TestExpiraEmForGravacaoSegmento_SemRetencao(t *testing.T) {
	input := map[string]any{
		"inicio_em": time.Date(2026, 1, 10, 8, 30, 0, 0, time.UTC).Format(time.RFC3339),
	}
	if expiraEmForGravacaoSegmento(input, 0) != nil {
		t.Fatal("sem retencao deveria retornar nil")
	}
}