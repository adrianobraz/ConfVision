# Sobe infraestrutura do Stress Lab (sem worker e sem carga)
Set-Location (Split-Path $PSScriptRoot -Parent)
docker compose up -d stress-postgres stress-redis stress-minio stress-minio-init stress-mediamtx stress-api
Write-Host "API/painel: http://localhost:58080"
Write-Host "Worker: docker compose --profile worker up confvision-worker-stress"
Write-Host "Metricas: docker compose --profile metrics up -d stress-collector"