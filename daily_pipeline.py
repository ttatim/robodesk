"""
Pipeline Completo - Robodesk (Raspberry Pi 3B)

Sequência:
1. Discovery + Download → /Volumes/bkp/velveton/videos
2. fix_faststart.py nos vídeos baixados
3. remove_watermark.py nos vídeos
4. video_quality_organizer.py → organized/
5. compress_video.py → dia/compress-MM-DD-YYYY.zip
6. send_videos.py → root@pornvelvet.com e limpeza local

Uso:
python daily_pipeline.py
"""

import argparse
import logging
import sys
import subprocess
from pathlib import Path
import mysql.connector

from video_crawler_enhanced import VideoCrawler, get_db_config
from video_quality_organizer import VideoOrganizer

try:
    from config import VIDEOS_DIR, ORGANIZED_DIR, DIA_DIR
except ImportError:
    VIDEOS_DIR = "/Volumes/bkp/velveton/videos"
    ORGANIZED_DIR = "/Volumes/bkp/velveton/organized"
    DIA_DIR = "/Volumes/bkp/velveton/dia"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("pipeline.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def load_listing_urls(filepath: str) -> list:
    path = Path(filepath)
    if not path.exists():
        logger.error(f"Arquivo de listagens não encontrado: {filepath}")
        return []
    urls = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def get_sources_from_db(db_config):
    try:
        conn = mysql.connector.connect(**db_config)
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT id, site_name, start_url, is_manual
            FROM listing_sources
            WHERE status = 'active'
              AND (is_manual = TRUE OR next_check IS NULL OR next_check <= NOW())
            ORDER BY is_manual DESC, created_at ASC
        """)
        sources = cur.fetchall()
        cur.close()
        conn.close()
        return sources
    except Exception as e:
        logger.warning(f"Não foi possível ler fontes do banco: {e}")
        return []


def mark_source_used(db_config, source_id):
    try:
        conn = mysql.connector.connect(**db_config)
        cur = conn.cursor()
        cur.execute("""
            UPDATE listing_sources
            SET last_used = NOW(),
                next_check = DATE_ADD(NOW(), INTERVAL 3 MONTH),
                is_manual = FALSE
            WHERE id = %s
        """, (source_id,))
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        logger.warning(f"Erro ao marcar fonte {source_id}: {e}")


def run_external_script(script_name: str, extra_args: list = None):
    cmd = [sys.executable, script_name]
    if extra_args:
        cmd.extend(extra_args)
    logger.info(f"Executando: {' '.join(cmd)}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=14400)
        if result.returncode == 0:
            logger.info(f"{script_name} concluído com sucesso")
            if result.stdout:
                logger.info(result.stdout[-800:])
        else:
            logger.error(f"{script_name} falhou (código {result.returncode})")
            logger.error(result.stderr[-800:] if result.stderr else "sem stderr")
            return False
    except Exception as e:
        logger.error(f"Erro ao executar {script_name}: {e}")
        return False
    return True


def run_pipeline(
    db_config: dict,
    listing_urls: list,
    max_discover_per_url: int = 30,
    download_limit: int = 100,  # menor para RPi 3B
    organized_root: str = ORGANIZED_DIR,
    proxy: str = None,
    dry_run_organize: bool = False,
    max_concurrent: int = 2,  # conservador para RPi 3B
):
    logger.info("=" * 60)
    logger.info("INICIANDO PIPELINE COMPLETO (RPi)")
    logger.info("=" * 60)

    # 1. DISCOVERY + DOWNLOAD
    logger.info("--- ETAPA 1: Discovery de URLs ---")
    db_sources = get_sources_from_db(db_config)
    if db_sources:
        listing_urls = [s["start_url"] for s in db_sources]

    crawler = VideoCrawler(db_config, download_dir=VIDEOS_DIR, proxy=proxy, delay=2.0, max_concurrent=max_concurrent)
    total_discovered = 0
    try:
        for url in listing_urls:
            logger.info(f"Discovery em: {url}")
            count = crawler.discover_from_listing(url, max_videos=max_discover_per_url)
            total_discovered += count
            for s in db_sources:
                if s["start_url"] == url:
                    mark_source_used(db_config, s["id"])
                    break
        logger.info(f"Discovery finalizado. URLs novas: {total_discovered}")
    except Exception as e:
        logger.error(f"Erro na discovery: {e}")
    finally:
        crawler.close()

    logger.info("--- ETAPA 2: Download dos vídeos ---")
    crawler = VideoCrawler(db_config, download_dir=VIDEOS_DIR, proxy=proxy, delay=1.5, max_concurrent=max_concurrent)
    try:
        processed = crawler.process_pending(limit=download_limit, download=True, concurrent=True)
        logger.info(f"Download finalizado. Processados: {processed}")
    except Exception as e:
        logger.error(f"Erro no download: {e}")
    finally:
        crawler.close()

    # 2. FASTSTART nos vídeos baixados (antes de organizar)
    logger.info("--- ETAPA 3: Remux faststart em videos/ ---")
    run_external_script("fix_faststart.py", ["--organized", VIDEOS_DIR])

    # 3. REMOÇÃO DE WATERMARK nos vídeos
    logger.info("--- ETAPA 4: Remoção de marcas d'água em videos/ ---")
    run_external_script("remove_watermark.py", ["--organized", VIDEOS_DIR])

    # 4. ORGANIZAÇÃO POR QUALIDADE
    logger.info("--- ETAPA 5: Organização por qualidade ---")
    organizer = VideoOrganizer(db_config, organized_root=organized_root, dry_run=dry_run_organize)
    try:
        # Tenta do banco primeiro, depois da pasta se necessário
        moved = organizer.organize_all()
        if moved == 0:
            logger.info("Nenhum no banco, tentando da pasta videos/")
            organizer.organize_from_folder(VIDEOS_DIR)
        logger.info(f"Organização finalizada.")
    except Exception as e:
        logger.error(f"Erro na organização: {e}")
    finally:
        organizer.close()

    # 5. COMPACTAÇÃO
    logger.info("--- ETAPA 6: Compactação em zip diário ---")
    run_external_script("compress_video.py")

    # 6. ENVIO + LIMPEZA
    logger.info("--- ETAPA 7: Envio remoto e limpeza ---")
    run_external_script("send_videos.py")

    logger.info("=" * 60)
    logger.info("PIPELINE CONCLUÍDO")
    logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Pipeline completo RPi: Download → Faststart → Watermark → Organize → Compress → Send")
    parser.add_argument("--listings", default="discovery_urls_exemplo.txt")
    parser.add_argument("--max-discover", type=int, default=20)
    parser.add_argument("--download-limit", type=int, default=50)
    parser.add_argument("--organized-root", default=ORGANIZED_DIR)
    parser.add_argument("--proxy")
    parser.add_argument("--dry-run-organize", action="store_true")
    parser.add_argument("--concurrent", type=int, default=2)
    args = parser.parse_args()

    DB_CONFIG = get_db_config()

    listing_urls = load_listing_urls(args.listings)
    if not listing_urls and not get_sources_from_db(DB_CONFIG):
        logger.error("Nenhuma URL de listagem encontrada.")
        sys.exit(1)

    run_pipeline(
        db_config=DB_CONFIG,
        listing_urls=listing_urls,
        max_discover_per_url=args.max_discover,
        download_limit=args.download_limit,
        organized_root=args.organized_root,
        proxy=args.proxy,
        dry_run_organize=args.dry_run_organize,
        max_concurrent=args.concurrent,
    )


if __name__ == "__main__":
    main()
