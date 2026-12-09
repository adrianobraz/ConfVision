package inframonitor

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type Reading struct {
	Nome    string   `json:"nome"`
	Origem  string   `json:"origem"`
	Valor   *float64 `json:"valor,omitempty"`
	Unidade string   `json:"unidade,omitempty"`
	Texto   string   `json:"texto,omitempty"`
	Motivo  string   `json:"motivo,omitempty"`
}

type Server struct {
	ID   string `json:"id"`
	Nome string `json:"nome"`
}

type Container struct {
	ID        string  `json:"id,omitempty"`
	Nome      string  `json:"nome"`
	Estado    Reading `json:"estado"`
	CPU       Reading `json:"cpu"`
	Memoria   Reading `json:"memoria"`
	LimiteCPU Reading `json:"limite_cpu"`
	LimiteMem Reading `json:"limite_memoria"`
	Uptime    Reading `json:"uptime"`
	Reinicios Reading `json:"reinicios"`
	RedeRX    Reading `json:"rede_rx"`
	RedeTX    Reading `json:"rede_tx"`
	Papel     string  `json:"papel,omitempty"`
}

type Process struct {
	PID       int     `json:"pid,omitempty"`
	Nome      string  `json:"nome"`
	Container string  `json:"container,omitempty"`
	CPU       Reading `json:"cpu"`
	Memoria   Reading `json:"memoria"`
}

type Camera struct {
	VisCameraID int                `json:"vis_camera_id"`
	Campos      map[string]Reading `json:"campos"`
}

type Alert struct {
	Chave   string    `json:"chave"`
	Estado  string    `json:"estado"`
	Nome    string    `json:"nome"`
	Origem  string    `json:"origem"`
	Detalhe string    `json:"detalhe,omitempty"`
	Desde   time.Time `json:"desde"`
}

type Capacity struct {
	CPUMedida      Reading `json:"cpu_medida"`
	CPUConfigurada Reading `json:"cpu_configurada"`
	CPUProjetada   Reading `json:"cpu_projetada"`
	RAMMedida      Reading `json:"ram_medida"`
	RAMConfigurada Reading `json:"ram_configurada"`
	RAMProjetada   Reading `json:"ram_projetada"`
	MargemCPU      Reading `json:"margem_cpu"`
	MargemRAM      Reading `json:"margem_ram"`
}

type Snapshot struct {
	ColetadoEm          time.Time   `json:"coletado_em"`
	Servidor            Server      `json:"servidor"`
	Host                []Reading   `json:"host"`
	Containers          []Container `json:"containers"`
	Servicos            []Container `json:"servicos"`
	Processos           []Process   `json:"processos"`
	Cameras             []Camera    `json:"cameras"`
	Worker              []Reading   `json:"worker"`
	MediaMTX            []Reading   `json:"mediamtx"`
	Redis               []Reading   `json:"redis"`
	Alertas             []Alert     `json:"alertas"`
	Capacidade          Capacity    `json:"capacidade"`
	Coleta              []Reading   `json:"coleta"`
	HistoricoPersistido bool        `json:"historico_persistido"`
}

func Fetch(ctx context.Context, base, secret string) (Snapshot, error) {
	if err := ValidarURL(base); err != nil {
		return Snapshot{}, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimRight(base, "/")+"/api/v1/overview", nil)
	if err != nil {
		return Snapshot{}, err
	}
	req.Header.Set("Authorization", "Bearer "+secret)
	client := &http.Client{Timeout: 8 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return Snapshot{}, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return Snapshot{}, err
	}
	if resp.StatusCode != http.StatusOK {
		return Snapshot{}, fmt.Errorf("monitor http %d", resp.StatusCode)
	}
	var snap Snapshot
	if err := json.Unmarshal(body, &snap); err != nil {
		return Snapshot{}, err
	}
	if snap.Servidor.ID == "" || snap.ColetadoEm.IsZero() {
		return Snapshot{}, fmt.Errorf("resposta sem servidor ou sem horario de coleta")
	}
	return snap, nil
}

// ValidarURL exige HTTPS fora do loopback. Não aceita o IP público do banco.
func ValidarURL(raw string) error {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Host == "" {
		return fmt.Errorf("url do monitor invalida")
	}
	host := u.Hostname()
	if host == "191.96.156.116" || host == "10.2.2.120" {
		return fmt.Errorf("url aponta para o servidor do banco, nao para o monitor")
	}
	if u.Scheme == "https" {
		return nil
	}
	if u.Scheme == "http" && (host == "127.0.0.1" || host == "localhost" || host == "::1") {
		return nil
	}
	return fmt.Errorf("comunicacao entre servidores exige https")
}
