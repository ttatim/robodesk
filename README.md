# Robodesk - Crawler de Vídeos Local

Versão adaptada do Robozinhos para rodar no disco local `/Volumes/Backup01/velveton`.

- Downloads vão para `/Volumes/Backup01/velveton/videos`
- Organização por qualidade em `/Volumes/Backup01/velveton/organized`

## Requisitos

- Python 3.8+
- MySQL / MariaDB local
- FFmpeg / ffprobe no PATH

## Instalação

```bash
git clone git@github.com:ttatim/robodesk.git
cd robodesk
pip install --user -r requirements.txt
```

Edite `config.py` com suas credenciais MySQL e confirme os paths (BASE_PATH, VIDEOS_DIR, ORGANIZED_DIR).

Crie o banco:

```sql
CREATE DATABASE videos_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

As pastas `videos` e `organized` já devem existir em `/Volumes/Backup01/velveton`.

## Uso

Pipeline completo (recomendado):

```bash
python daily_pipeline.py
```

Outros scripts usam os paths locais por padrão:
- `video_crawler_enhanced.py` baixa em `videos/`
- `video_quality_organizer.py` move para `organized/4K/`, `FullHD/`, etc.
- `remove_watermark.py` e `fix_faststart.py` processam a pasta organized

Interface web:

```bash
python web_app.py
```

Login padrão: admin / admin123

## Aviso Legal

Uso pessoal e educacional. Respeite direitos autorais e termos dos sites. Nunca use para conteúdo ilegal, especialmente envolvendo menores.
