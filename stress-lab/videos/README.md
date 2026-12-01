# Vídeos de teste

Coloque aqui **um ou mais MP4 licenciados** com pessoas caminhando (ex.: material corporativo autorizado ou datasets públicos de detecção de pedestres).

**Não commitar** arquivos grandes. Nomes sugeridos:

- `pedestrians_720p.mp4`

Download manual (exemplo — verifique licença antes):

- [IEEE PETS dataset](http://www.cvg.reading.ac.uk/PETS2009/) (acesso conforme termos)
- Gravações próprias da Maleta VETTI em ambiente de demonstração (autorização explícita)

Uso:

```bash
python scripts/publish_streams.py --video videos/pedestrians_720p.mp4 --count 50
```