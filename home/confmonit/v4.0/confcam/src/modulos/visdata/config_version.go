package visdata

import (
	"sort"
	"strconv"
	"strings"
)

// BuildConfigVersion gera config_version determinístico para vis_camera_sync_ativas.
// gravacao nil = clientes sem include_gravacao (somente analítico + áreas, compatível com versões antigas).
// gravacao non-nil = include_gravacao true (slice vazio permitido); fingerprint inclui flags de gravação.
func BuildConfigVersion(cameras, areas []map[string]any, gravacao []map[string]any) string {
	b := strings.Builder{}
	b.WriteString(strconv.Itoa(len(cameras)))
	b.WriteString("c-")
	b.WriteString(strconv.Itoa(len(areas)))
	b.WriteString("a")
	for _, c := range cameras {
		b.WriteString("-")
		b.WriteString(trimAny(c["id"]))
	}
	if gravacao != nil {
		b.WriteString(gravacaoConfigSuffix(gravacao))
	}
	return b.String()
}

func buildConfigVersion(cameras, areas []map[string]any, gravacao []map[string]any) string {
	return BuildConfigVersion(cameras, areas, gravacao)
}

func gravacaoConfigSuffix(gravacao []map[string]any) string {
	if len(gravacao) == 0 {
		return "-g0"
	}
	items := make([]map[string]any, len(gravacao))
	copy(items, gravacao)
	sort.Slice(items, func(i, j int) bool {
		return cameraIDFromConfigMap(items[i]) < cameraIDFromConfigMap(items[j])
	})
	b := strings.Builder{}
	b.WriteString("-g")
	b.WriteString(strconv.Itoa(len(items)))
	for _, c := range items {
		b.WriteString("-")
		b.WriteString(gravacaoCamConfigToken(c))
	}
	return b.String()
}

func cameraIDFromConfigMap(c map[string]any) int {
	return intVal(c, "id")
}

func gravacaoCamConfigToken(c map[string]any) string {
	parts := []string{
		strconv.Itoa(cameraIDFromConfigMap(c)),
		boolConfigDigit(c, "grava_continua"),
		boolConfigDigit(c, "grava_movimento"),
		boolConfigDigit(c, "grava_timelapse"),
		strings.TrimSpace(trimAny(c["gravacao_status"])),
		trimAny(c["vis_licenca_gravacao_id"]),
		strings.TrimSpace(trimAny(c["worker_id"])),
		trimAny(c["vis_mediamtx_node_id"]),
	}
	return strings.Join(parts, ":")
}

func boolConfigDigit(m map[string]any, key string) string {
	switch v := m[key].(type) {
	case bool:
		if v {
			return "1"
		}
		return "0"
	case string:
		if strings.EqualFold(v, "true") || v == "t" || v == "1" {
			return "1"
		}
		return "0"
	default:
		if intVal(m, key) != 0 {
			return "1"
		}
		return "0"
	}
}