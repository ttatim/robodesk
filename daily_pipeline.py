"""
Pipeline Diário Completo - Robodesk
Encadeia automaticamente:
1. Discovery de URLs (páginas de categoria/busca)
2. Download dos vídeos da fila (limite 500/dia) para /Volumes/Backup01/velveton/videos
   - Downloads simultâneos de fontes diferentes (ex: xnxx + xvideos + pornhub)
3. Análise de qualidade + organização em pastas
4. Remux com faststart
5. Remoção de marcas d'água / logos

Uso típico (cron diário):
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
    from config import VIDEOS_DIR, ORGANIZED_DIR
except ImportError:
    VIDEOS_DIR = "/Volumes/Backup01/velveton/videos"
    ORGANIZED_DIR = "/Volumes/Backup01/velveton/organized"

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
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        if result.returncode == 0:
            logger.info(f"{script_name} concluído com sucesso")
            if result.stdout:
                logger.info(result.stdout[-500:])
        else:
            logger.error(f"{script_name} falhou (código {result.returncode})")
            logger.error(result.stderr[-500:] if result.stderr else "sem stderr")
    except Exception as e:
        logger.error(f"Erro ao executar {script_name}: {e}")


def run_pipeline(
    db_config: dict,
    listing_urls: list,
    max_discover_per_url: int = 30,
    download_limit: int = 500,
    organized_root: str = ORGANIZED_DIR,
    proxy: str = None,
    dry_run_organize: bool = False,
    max_concurrent: int = 3,
):
    logger.info("=" * 60)
    logger.info("INICIANDO PIPELINE DIÁRIO")
    logger.info("=" * 60)

    logger.info("--- ETAPA 1: Discovery de URLs ---")
    db_sources = get_sources_from_db(db_config)
    if db_sources:
        logger.info(f"Encontradas {len(db_sources)} fontes no banco (incluindo manuais)")
        listing_urls = [s["start_url"] for s in db_sources]
    else:
        logger.info("Nenhuma fonte no banco, usando arquivo de listagem")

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
        logger.info(f"Discovery finalizado. Total de URLs novas na fila: {total_discovered}")
    except Exception as e:
        logger.error(f"Erro na etapa de discovery: {e}")
    finally:
        crawler.close()

    logger.info("--- ETAPA 2: Download dos vídeos da fila (paralelo por fonte) ---")
    crawler = VideoCrawler(db_config, download_dir=VIDEOS_DIR, proxy=proxy, delay=1.5, max_concurrent=max_concurrent)
    try:
        processed = crawler.process_pending(limit=download_limit, download=True, concurrent=True)
        logger.info(f"Download finalizado. Vídeos processados: {processed}")
    except Exception as e:
        logger.error(f"Erro na etapa de download: {e}")
    finally:
        crawler.close()

    logger.info("--- ETAPA 3: Análise de qualidade e organização ---")
    organizer = VideoOrganizer(db_config, organized_root=organized_root, dry_run=dry_run_organize)
    try:
        moved = organizer.organize_all()
        logger.info(f"Organização finalizada. Vídeos movidos: {moved}")
    except Exception as e:
        logger.error(f"Erro na etapa de organização: {e}")
    finally:
        organizer.close()

    logger.info("--- ETAPA 4: Remux com faststart ---")
    run_external_script("fix_faststart.py", ["--organized", organized_root])

    logger.info("--- ETAPA 5: Remoção de marcas d'água ---")
    run_external_script("remove_watermark.py", ["--organized", organized_root])

    logger.info("=" * 60)
    logger.info("PIPELINE CONCLUÍDO")
    logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Pipeline diário completo: Discovery → Download → Organização → Faststart → Watermark")
    parser.add_argument("--listings", default="discovery_urls_exemplo.txt",
                        help="Arquivo com URLs de listagem/categoria (uma por linha)")
    parser.add_argument("--max-discover", type=int, default=30,
                        help="Máximo de vídeos a descobrir por URL de listagem")
    parser.add_argument("--download-limit", type=int, default=500,
                        help="Máximo de vídeos a baixar da fila por execução (padrão 500/dia)")
    parser.add_argument("--organized-root", default=ORGANIZED_DIR,
                        help="Pasta raiz onde os vídeos serão organizados")
    parser.add_argument("--proxy", help="Proxy (opcional)")
    parser.add_argument("--dry-run-organize", action="store_true",
                        help="Simular a etapa de organização (não move arquivos)")
    parser.add_argument("--concurrent", type=int, default=3,
                        help="Número de downloads simultâneos de fontes diferentes (padrão 3)")
    args = parser.parse_args()

    DB_CONFIG = get_db_config()

    listing_urls = load_listing_urls(args.listings)
    if not listing_urls and not get_sources_from_db(DB_CONFIG):
        logger.error("Nenhuma URL de listagem encontrada. Encerrando.")
        sys.exit(1)

    logger.info(f"Carregadas {len(listing_urls)} URLs de listagem (arquivo)")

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
