package visdata

import (
	"context"
	"database/sql"
	"fmt"
	"strconv"
	"strings"
	"time"

	"confvision/src/config"
)

func maskSecret(s string) string {
	if len(s) <= 4 {
		return "****"
	}
	return s[:2] + strings.Repeat("*", len(s)-4) + s[len(s)-2:]
}

func ListGravacaoStorageByFranqueado(ctx context.Context, idFranqueado, status string, mask bool) ([]map[string]any, error) {
	db, err := DB()
	if err != nil {
		return nil, err
	}
	q := `SELECT id, created_at, id_franqueado, s3_endpoint, s3_bucket, s3_tenant_id,
        s3_access_key, s3_secret_key, segmento_minutos, status, provisionado_em, cancelado_em, observacao
FROM vis_gravacao_storage WHERE id_franqueado = $1`
	args := []any{idFranqueado}
	if status != "" {
		q += " AND status = $2"
		args = append(args, status)
	}
	q += " ORDER BY created_at DESC"
	rows, err := db.QueryContext(ctx, q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var id, segMin int
		var created, prov, cancel sql.NullTime
		var idFra, endpoint, bucket, tenant, access, secret, st, obs sql.NullString
		if err := rows.Scan(&id, &created, &idFra, &endpoint, &bucket, &tenant, &access, &secret, &segMin, &st, &prov, &cancel, &obs); err != nil {
			return nil, err
		}
		acc := access.String
		sec := secret.String
		if mask {
			acc = maskSecret(acc)
			sec = maskSecret(sec)
		}
		out = append(out, map[string]any{
			"id": id, "created_at": nullTime(created), "id_franqueado": nullStr(idFra),
			"s3_endpoint": nullStr(endpoint), "s3_bucket": nullStr(bucket),
			"s3_tenant_id": nullStr(tenant), "s3_access_key": acc, "s3_secret_key": sec,
			"segmento_minutos": segMin, "status": nullStr(st),
			"provisionado_em": nullTime(prov), "cancelado_em": nullTime(cancel),
			"observacao": nullStr(obs),
		})
	}
	return out, nil
}

func CreateGravacaoStorage(ctx context.Context, input map[string]any) (map[string]any, error) {
	db, err := DB()
	if err != nil {
		return nil, err
	}
	var id int
	var created time.Time
	seg := intVal(input, "segmento_minutos")
	if seg <= 0 {
		seg = 5
	}
	err = db.QueryRowContext(ctx, `
INSERT INTO vis_gravacao_storage (
    id_franqueado, s3_endpoint, s3_bucket, s3_tenant_id, s3_access_key, s3_secret_key,
    segmento_minutos, status, provisionado_em, observacao
) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,NOW(),$9) RETURNING id, created_at`,
		strVal(input, "id_franqueado"), strVal(input, "s3_endpoint"), strVal(input, "s3_bucket"),
		strVal(input, "s3_tenant_id"), strVal(input, "s3_access_key"), strVal(input, "s3_secret_key"),
		seg, firstNonEmpty(strVal(input, "status"), "ativo"), strVal(input, "observacao"),
	).Scan(&id, &created)
	if err != nil {
		return nil, err
	}
	return map[string]any{"id": id, "created_at": created.UTC().Format(time.RFC3339)}, nil
}

func UpdateGravacaoStorage(ctx context.Context, id int, input map[string]any) (map[string]any, error) {
	db, err := DB()
	if err != nil {
		return nil, err
	}
	_, err = db.ExecContext(ctx, `
UPDATE vis_gravacao_storage SET
    s3_endpoint = COALESCE(NULLIF($2,''), s3_endpoint),
    s3_bucket = COALESCE(NULLIF($3,''), s3_bucket),
    s3_tenant_id = COALESCE(NULLIF($4,''), s3_tenant_id),
    s3_access_key = COALESCE(NULLIF($5,''), s3_access_key),
    s3_secret_key = COALESCE(NULLIF($6,''), s3_secret_key),
    segmento_minutos = COALESCE(NULLIF($7,0), segmento_minutos),
    status = COALESCE(NULLIF($8,''), status),
    observacao = COALESCE(NULLIF($9,''), observacao)
WHERE id = $1`,
		id, strVal(input, "s3_endpoint"), strVal(input, "s3_bucket"), strVal(input, "s3_tenant_id"),
		strVal(input, "s3_access_key"), strVal(input, "s3_secret_key"), intVal(input, "segmento_minutos"),
		strVal(input, "status"), strVal(input, "observacao"))
	if err != nil {
		return nil, err
	}
	return map[string]any{"id": id}, nil
}

func PostGravacaoSegmento(ctx context.Context, input map[string]any) (map[string]any, error) {
	cameraID := intVal(input, "vis_camera_id")
	if cameraID < 1 {
		return nil, fmt.Errorf("vis_camera_id obrigatorio")
	}
	cam, err := GetCameraByID(ctx, cameraID)
	if err != nil {
		return nil, err
	}
	idFranqueado := strVal(input, "id_franqueado")
	if idFranqueado == "" {
		idFranqueado = strVal(cam, "id_franqueado")
	}
	idCliente := strVal(input, "id_cliente")
	if idCliente == "" {
		idCliente = strVal(cam, "id_cliente")
	}
	if strings.TrimSpace(idFranqueado) == "" {
		return nil, fmt.Errorf("id_franqueado obrigatorio")
	}

	db, err := DB()
	if err != nil {
		return nil, err
	}
	storageID := intVal(input, "vis_gravacao_storage_id")
	if storageID <= 0 {
		storageID, err = activeGravacaoStorageID(ctx, db, idFranqueado)
		if err != nil {
			return nil, err
		}
	} else if err := assertGravacaoStorageForFranqueado(ctx, db, storageID, idFranqueado); err != nil {
		return nil, err
	}

	if err := VerificarPausaGravacao(ctx, cameraID, idFranqueado); err != nil {
		return nil, err
	}

	expiraEm := expiraEmForGravacaoSegmento(input, intVal(cam, "retencao_dias"))

	var id int
	err = db.QueryRowContext(ctx, `
INSERT INTO vis_gravacao_segmento (
    vis_camera_id, vis_gravacao_storage_id, id_franqueado, id_cliente,
    inicio_em, fim_em, duracao_seg, s3_key, s3_url, tamanho_bytes, status, uploaded_em, expira_em, tipo
) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,NOW(),$12,$13) RETURNING id`,
		cameraID, storageID, idFranqueado, idCliente,
		parseTimeInput(input, "inicio_em"), parseTimeInput(input, "fim_em"),
		intVal(input, "duracao_seg"), strVal(input, "s3_key"), strVal(input, "s3_url"),
		intVal(input, "tamanho_bytes"), firstNonEmpty(strVal(input, "status"), "ok"),
		expiraEm, strVal(input, "tipo"),
	).Scan(&id)
	if err != nil {
		return nil, err
	}
	return map[string]any{"id": id}, nil
}

func activeGravacaoStorageID(ctx context.Context, db *sql.DB, idFranqueado string) (int, error) {
	idFranqueado = strings.TrimSpace(idFranqueado)
	if idFranqueado == "" {
		return 0, fmt.Errorf("id_franqueado obrigatorio")
	}
	var id int
	err := db.QueryRowContext(ctx, `
SELECT id FROM vis_gravacao_storage
WHERE id_franqueado = $1 AND status = 'ativo'
ORDER BY created_at DESC
LIMIT 1`, idFranqueado).Scan(&id)
	if err == sql.ErrNoRows {
		return 0, fmt.Errorf("storage de gravacao ativo nao encontrado para o franqueado")
	}
	if err != nil {
		return 0, err
	}
	if id < 1 {
		return 0, fmt.Errorf("storage de gravacao ativo nao encontrado para o franqueado")
	}
	return id, nil
}

func assertGravacaoStorageForFranqueado(ctx context.Context, db *sql.DB, storageID int, idFranqueado string) error {
	if storageID < 1 {
		return fmt.Errorf("vis_gravacao_storage_id invalido")
	}
	var owner, status sql.NullString
	err := db.QueryRowContext(ctx, `
SELECT id_franqueado, status FROM vis_gravacao_storage WHERE id = $1`, storageID).Scan(&owner, &status)
	if err == sql.ErrNoRows {
		return fmt.Errorf("storage de gravacao nao encontrado")
	}
	if err != nil {
		return err
	}
	if strings.TrimSpace(owner.String) != strings.TrimSpace(idFranqueado) {
		return fmt.Errorf("storage de gravacao nao pertence ao franqueado da camera")
	}
	if strings.TrimSpace(status.String) != "ativo" {
		return fmt.Errorf("storage de gravacao nao esta ativo")
	}
	return nil
}

// expiraEmForGravacaoSegmento espelha Xano 2240: retencao_dias a partir de inicio_em quando expira_em nao enviado.
func expiraEmForGravacaoSegmento(input map[string]any, retencaoDias int) any {
	if exp := parseTimeInput(input, "expira_em"); exp != nil {
		return exp
	}
	if retencaoDias <= 0 {
		return nil
	}
	inicio, ok := parseTimeInput(input, "inicio_em").(time.Time)
	if !ok || inicio.IsZero() {
		return nil
	}
	return inicio.UTC().Add(time.Duration(retencaoDias) * 24 * time.Hour)
}

func ListGravacaoSegmentos(ctx context.Context, idFranqueado string, cameraID, page int, de, ate string) (map[string]any, error) {
	if page <= 0 {
		page = 1
	}
	pageSize := 50
	offset := (page - 1) * pageSize
	db, err := DB()
	if err != nil {
		return nil, err
	}
	where := "WHERE 1=1"
	args := []any{}
	n := 1
	if cameraID > 0 {
		where += fmt.Sprintf(" AND vis_camera_id = $%d", n)
		args = append(args, cameraID)
		n++
	} else if idFranqueado != "" {
		where += fmt.Sprintf(" AND id_franqueado = $%d", n)
		args = append(args, idFranqueado)
		n++
	}
	if de != "" {
		where += fmt.Sprintf(" AND inicio_em >= $%d", n)
		args = append(args, de)
		n++
	}
	if ate != "" {
		where += fmt.Sprintf(" AND inicio_em <= $%d", n)
		args = append(args, ate)
		n++
	}
	var total int
	if err := db.QueryRowContext(ctx, "SELECT COUNT(*) FROM vis_gravacao_segmento "+where, args...).Scan(&total); err != nil {
		return nil, err
	}
	q := fmt.Sprintf(`
SELECT id, created_at, vis_camera_id, id_franqueado, id_cliente, inicio_em, fim_em,
       duracao_seg, s3_key, s3_url, tamanho_bytes, status, tipo
FROM vis_gravacao_segmento %s ORDER BY inicio_em DESC LIMIT %d OFFSET %d`, where, pageSize, offset)
	rows, err := db.QueryContext(ctx, q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []map[string]any{}
	for rows.Next() {
		var id, camID, dur, size int
		var created, inicio, fim sql.NullTime
		var idFra, idCli, s3key, s3url, st, tipo sql.NullString
		if err := rows.Scan(&id, &created, &camID, &idFra, &idCli, &inicio, &fim, &dur, &s3key, &s3url, &size, &st, &tipo); err != nil {
			return nil, err
		}
		items = append(items, map[string]any{
			"id": id, "created_at": nullTime(created), "vis_camera_id": camID,
			"id_franqueado": nullStr(idFra), "id_cliente": nullStr(idCli),
			"inicio_em": nullTime(inicio), "fim_em": nullTime(fim), "duracao_seg": dur,
			"s3_key": nullStr(s3key), "s3_url": nullStr(s3url), "tamanho_bytes": size,
			"status": nullStr(st), "tipo": nullStr(tipo),
		})
	}
	return map[string]any{"dados": map[string]any{
		"items": items, "itemsReceived": len(items), "curPage": page,
		"nextPage": page + 1, "totalItems": total,
	}}, nil
}

func parseIntQuery(s string) int {
	i, _ := strconv.Atoi(strings.TrimSpace(s))
	return i
}

// gravacaoS3Conta é a conta Contabo já carregada no processo (CONTABO_S3_*).
type gravacaoS3Conta struct {
	Endpoint string
	Bucket   string
	Tenant   string
	Access   string
	Secret   string
}

func contaContaboGravacao() gravacaoS3Conta {
	return gravacaoS3Conta{
		Endpoint: strings.TrimSpace(config.ContaboS3Endpoint),
		Bucket:   strings.TrimSpace(config.ContaboS3Bucket),
		Tenant:   strings.TrimSpace(config.ContaboS3TenantId),
		Access:   strings.TrimSpace(config.ContaboS3AccessKey),
		Secret:   strings.TrimSpace(config.ContaboS3SecretKey),
	}
}

func (c gravacaoS3Conta) pronta() bool {
	return c.Access != "" && c.Secret != ""
}

// aplicarContaS3SeChavesVazias copia a conta salva só para campos em branco,
// e só quando a linha ainda não tem as duas chaves. Uma linha já preenchida não muda.
func aplicarContaS3SeChavesVazias(row map[string]any, conta gravacaoS3Conta) (map[string]any, bool) {
	if row == nil || !conta.pronta() {
		return row, false
	}
	if strings.TrimSpace(strVal(row, "s3_access_key")) != "" && strings.TrimSpace(strVal(row, "s3_secret_key")) != "" {
		return row, false
	}
	out := make(map[string]any, len(row)+5)
	for k, v := range row {
		out[k] = v
	}
	changed := false
	set := func(key, salvo string) {
		if strings.TrimSpace(strVal(out, key)) != "" || strings.TrimSpace(salvo) == "" {
			return
		}
		out[key] = strings.TrimSpace(salvo)
		changed = true
	}
	set("s3_endpoint", conta.Endpoint)
	set("s3_bucket", conta.Bucket)
	set("s3_tenant_id", conta.Tenant)
	set("s3_access_key", conta.Access)
	set("s3_secret_key", conta.Secret)
	return out, changed
}

// completarStorageS3SeVazio grava no Postgres os campos S3 em branco da linha ativa.
func completarStorageS3SeVazio(ctx context.Context, row map[string]any) (map[string]any, error) {
	filled, changed := aplicarContaS3SeChavesVazias(row, contaContaboGravacao())
	if !changed {
		return row, nil
	}
	id := intVal(filled, "id")
	if id < 1 {
		return row, nil
	}
	db, err := DB()
	if err != nil || db == nil {
		return row, nil
	}
	_, err = db.ExecContext(ctx, `
UPDATE vis_gravacao_storage SET
    s3_endpoint = CASE WHEN s3_endpoint IS NULL OR btrim(s3_endpoint) = '' THEN $2 ELSE s3_endpoint END,
    s3_bucket = CASE WHEN s3_bucket IS NULL OR btrim(s3_bucket) = '' THEN $3 ELSE s3_bucket END,
    s3_tenant_id = CASE WHEN s3_tenant_id IS NULL OR btrim(s3_tenant_id) = '' THEN $4 ELSE s3_tenant_id END,
    s3_access_key = CASE WHEN s3_access_key IS NULL OR btrim(s3_access_key) = '' THEN $5 ELSE s3_access_key END,
    s3_secret_key = CASE WHEN s3_secret_key IS NULL OR btrim(s3_secret_key) = '' THEN $6 ELSE s3_secret_key END
WHERE id = $1
  AND (s3_access_key IS NULL OR btrim(s3_access_key) = '' OR s3_secret_key IS NULL OR btrim(s3_secret_key) = '')`,
		id,
		strVal(filled, "s3_endpoint"),
		strVal(filled, "s3_bucket"),
		strVal(filled, "s3_tenant_id"),
		strVal(filled, "s3_access_key"),
		strVal(filled, "s3_secret_key"),
	)
	if err != nil {
		return row, err
	}
	return filled, nil
}
