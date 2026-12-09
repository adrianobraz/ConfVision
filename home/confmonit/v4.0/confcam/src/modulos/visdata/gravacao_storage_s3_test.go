package visdata

import "testing"

func contaTeste() gravacaoS3Conta {
	return gravacaoS3Conta{
		Endpoint: "https://usc1.contabostorage.com",
		Bucket:   "confvision",
		Tenant:   "tenant-teste",
		Access:   "access-teste",
		Secret:   "secret-teste",
	}
}

func TestAplicarContaS3_PreencheLinhaVazia(t *testing.T) {
	row := map[string]any{"id": 4, "s3_access_key": "", "s3_secret_key": nil}
	out, changed := aplicarContaS3SeChavesVazias(row, contaTeste())
	if !changed {
		t.Fatal("linha vazia deveria ser preenchida")
	}
	if strVal(out, "s3_endpoint") != "https://usc1.contabostorage.com" ||
		strVal(out, "s3_bucket") != "confvision" ||
		strVal(out, "s3_tenant_id") != "tenant-teste" ||
		strVal(out, "s3_access_key") != "access-teste" ||
		strVal(out, "s3_secret_key") != "secret-teste" {
		t.Fatalf("campos: %#v", out)
	}
	if strVal(row, "s3_access_key") != "" {
		t.Fatal("a linha original nao deve ser alterada")
	}
}

func TestAplicarContaS3_NaoSubstituiChaveExistente(t *testing.T) {
	row := map[string]any{
		"id":            5,
		"s3_endpoint":   "https://ja-configurado.example",
		"s3_bucket":     "outro",
		"s3_tenant_id":  "tenant-real",
		"s3_access_key": "chave-real",
		"s3_secret_key": "segredo-real",
	}
	out, changed := aplicarContaS3SeChavesVazias(row, contaTeste())
	if changed {
		t.Fatal("linha com as duas chaves nao deve mudar")
	}
	if strVal(out, "s3_access_key") != "chave-real" || strVal(out, "s3_endpoint") != "https://ja-configurado.example" {
		t.Fatalf("valores originais alterados: %#v", out)
	}
}

func TestAplicarContaS3_PreencheSoOCampoVazio(t *testing.T) {
	row := map[string]any{
		"id":            4,
		"s3_endpoint":   "https://endpoint-proprio.example",
		"s3_bucket":     "",
		"s3_access_key": "",
		"s3_secret_key": "segredo-ja-salvo",
	}
	out, changed := aplicarContaS3SeChavesVazias(row, contaTeste())
	if !changed {
		t.Fatal("faltava access key")
	}
	if strVal(out, "s3_endpoint") != "https://endpoint-proprio.example" {
		t.Fatalf("endpoint proprio foi trocado: %q", strVal(out, "s3_endpoint"))
	}
	if strVal(out, "s3_secret_key") != "segredo-ja-salvo" {
		t.Fatalf("secret proprio foi trocado: %q", strVal(out, "s3_secret_key"))
	}
	if strVal(out, "s3_access_key") != "access-teste" || strVal(out, "s3_bucket") != "confvision" {
		t.Fatalf("campos vazios nao preenchidos: %#v", out)
	}
}

func TestAplicarContaS3_SemChaveSalvaNaoGrava(t *testing.T) {
	row := map[string]any{"id": 4}
	semSecret := contaTeste()
	semSecret.Secret = ""
	if _, changed := aplicarContaS3SeChavesVazias(row, semSecret); changed {
		t.Fatal("sem as duas chaves na configuracao nao deve preencher")
	}
	if !contaTeste().pronta() || semSecret.pronta() {
		t.Fatal("pronta() deveria exigir access e secret")
	}
}
