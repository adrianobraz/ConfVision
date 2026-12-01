# Para todo o lab e encerra publishers externos (execute publish_streams stop com Ctrl+C antes)
Set-Location (Split-Path $PSScriptRoot -Parent)
docker compose --profile worker --profile metrics down
docker compose down
Write-Host "Verifique processos ffmpeg locais: Get-Process ffmpeg -ErrorAction SilentlyContinue"