package inframonitor

import (
	"context"
	"log"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"confvision/src/modulos/visdata"
)

// Start consulta o monitor e grava no Postgres já usado pelo ConfCam.
// Sem MONITOR_BASE_URL o portal segue sem este ciclo.
func Start() {
	enderecos := enderecosMonitor()
	secret := os.Getenv("MONITOR_API_SECRET")
	if len(enderecos) == 0 || secret == "" {
		log.Printf("inframonitor: desligado")
		return
	}
	sec := 10
	if raw := os.Getenv("MONITOR_POLL_SEC"); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil && n >= 5 {
			sec = n
		}
	}
	every := time.Duration(sec) * time.Second
	iniciados := 0
	for _, base := range enderecos {
		if err := ValidarURL(base); err != nil {
			log.Printf("inframonitor: endereco ignorado: %v", err)
			continue
		}
		iniciados++
		go loop(base, secret, every)
	}
	if iniciados == 0 {
		log.Printf("inframonitor: desligado")
		return
	}
	log.Printf("inframonitor: %d monitor(es) configurado(s)", iniciados)
}

// enderecosMonitor aceita um endereço ou uma lista.
// Com um único MONITOR_BASE_URL a coleta continua sendo de um servidor.
func enderecosMonitor() []string {
	if raw := strings.TrimSpace(os.Getenv("MONITOR_BASE_URLS")); raw != "" {
		var out []string
		vistos := map[string]bool{}
		for _, parte := range strings.Split(raw, ",") {
			parte = strings.TrimSpace(parte)
			if parte == "" || vistos[parte] {
				continue
			}
			vistos[parte] = true
			out = append(out, parte)
		}
		if len(out) > 0 {
			return out
		}
	}
	if base := strings.TrimSpace(os.Getenv("MONITOR_BASE_URL")); base != "" {
		return []string{base}
	}
	return nil
}

func loop(base, secret string, every time.Duration) {
	log.Printf("inframonitor: consulta a cada %s", every)
	tick := time.NewTicker(every)
	defer tick.Stop()
	poll(base, secret)
	for range tick.C {
		poll(base, secret)
	}
}

var schemaLog sync.Once

func poll(base, secret string) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("inframonitor: falha interna isolada")
		}
	}()
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	snap, err := Fetch(ctx, base, secret)
	if err != nil {
		log.Printf("inframonitor: consulta falhou: %v", err)
		return
	}
	db, err := visdata.DB()
	if err != nil {
		log.Printf("inframonitor: postgres indisponivel")
		return
	}
	if err := (Store{DB: db}).Save(ctx, snap); err != nil {
		if schemaAusente(err) {
			schemaLog.Do(func() {
				log.Printf("inframonitor: tabelas vis_infra_ ausentes; migracao 029 nao aplicada")
			})
			return
		}
		log.Printf("inframonitor: gravacao falhou: %v", err)
	}
}
