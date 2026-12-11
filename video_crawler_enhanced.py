"""
Crawler Completo de Vídeos + Discovery de URLs
Python + yt-dlp + MySQL

Funcionalidades:
- Download de vídeos individuais ou playlists (YouTube, Xvideos, Porntube, Pornhub, XNXX etc.)
- Discovery automático de URLs a partir de páginas de listagem/categoria/busca de sites adultos
- Fila de pendentes no MySQL
- Metadados completos salvos no banco
- Rate limiting, retries, logging, filtros
- Suporte a proxy
- Evita download de duplicatas (verifica URL já existente em videos e discovered_urls)

AVISO LEGAL IMPORTANTE:
- Este script é para fins educacionais e uso pessoal.
- Baixar conteúdo pode violar Termos de Serviço dos sites.
- No Brasil, cópia privada sem lucro geralmente não é crime, mas pode gerar responsabilidade civil.
- NUNCA use para conteúdo ilegal, especialmente qualquer material envolvendo menores de idade.
- Respeite direitos autorais e use apenas conteúdo que você tem permissão ou para uso privado legítimo.
"""

import os
import json
import time
import argparse
import logging
from datetime import datetime
from typing import Optional, Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

import mysql.connector
from mysql.connector import Error
import yt_dlp
import requests
from bs4 import BeautifulSoup

# Paths locais do disco
try:
    from config import VIDEOS_DIR
except ImportError:
    VIDEOS_DIR = "/Volumes/Backup01/velveton/videos"

# ==================== CONFIGURAÇÃO DE LOGGING ====================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("crawler.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def get_db_config() -> Dict[str, Any]:
    """Lê configuração do MySQL. Prioriza config.py, depois variáveis de ambiente."""
    try:
        from config import DB_CONFIG as cfg
        if cfg.get("password") and cfg.get("password") != "sua_senha":
            return cfg
    except ImportError:
        pass

    return {
        "host": os.environ.get("DB_HOST", "localhost"),
        "user": os.environ.get("DB_USER", "root"),
        "password": os.environ.get("DB_PASSWORD", ""),
        "database": os.environ.get("DB_NAME", "videos_db"),
        "charset": "utf8mb4",
    }


class VideoCrawler:
    def __init__(self, db_config: Dict[str, Any], download_dir: str = VIDEOS_DIR,
                 proxy: Optional[str] = None, delay: float = 1.5):
        self.db_config = db_config
        self.download_dir = download_dir
        self.proxy = proxy
        self.delay = delay
        os.makedirs(download_dir, exist_ok=True)
        self.connection = None
        self.cursor = None
        self._connect_db()
        self._create_tables()

    def _connect_db(self):
        try:
            self.connection = mysql.connector.connect(**self.db_config)
            self.cursor = self.connection.cursor(dictionary=True)
            logger.info("Conectado ao MySQL")
        except Error as e:
            logger.error(f"Erro ao conectar no MySQL: {e}")
            raise

    def _create_tables(self):
        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            id INT AUTO_INCREMENT PRIMARY KEY,
            video_id VARCHAR(150),
            title VARCHAR(500),
            url VARCHAR(1000) UNIQUE,
            source VARCHAR(150),
            extractor VARCHAR(100),
            duration INT,
            duration_string VARCHAR(30),
            uploader VARCHAR(255),
            description TEXT,
            view_count BIGINT,
            like_count BIGINT,
            upload_date VARCHAR(20),
            tags TEXT,
            categories TEXT,
            thumbnail VARCHAR(500),
            file_path VARCHAR(1000),
            file_size BIGINT,
            downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            raw_info JSON,
            INDEX idx_source (source),
            INDEX idx_url (url(255))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """)

        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS discovered_urls (
            id INT AUTO_INCREMENT PRIMARY KEY,
            url VARCHAR(1000) UNIQUE,
            source VARCHAR(150),
            listing_url VARCHAR(1000),
            status ENUM('pending', 'downloading', 'downloaded', 'failed') DEFAULT 'pending',
            discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            processed_at TIMESTAMP NULL,
            error_message TEXT,
            INDEX idx_status (status),
            INDEX idx_source (source)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """)
        self.connection.commit()
        logger.info("Tabelas prontas (videos + discovered_urls)")

    def _get_ydl_opts(self, download: bool = True, flat: bool = False) -> Dict:
        opts = {
            "outtmpl": os.path.join(self.download_dir, "%(title)s [%(id)s].%(ext)s"),
            "format": "best[height<=1080]/best",
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": True,
            "ignoreerrors": True,
            "retries": 3,
            "fragment_retries": 3,
            "sleep_interval": 1,
            "max_sleep_interval": 5,
        }
        if flat:
            opts["extract_flat"] = True
            opts["skip_download"] = True
        if self.proxy:
            opts["proxy"] = self.proxy
        if not download:
            opts["skip_download"] = True
        return opts

    def _url_already_downloaded(self, url: str) -> bool:
        try:
            self.cursor.execute("SELECT id FROM videos WHERE url = %s LIMIT 1", (url[:1000],))
            return self.cursor.fetchone() is not None
        except Error:
            return False

    def _discover_with_bs4(self, listing_url: str, max_videos: int) -> int:
        logger.info(f"Tentando discovery via BeautifulSoup em: {listing_url}")
        count = 0
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        try:
            resp = requests.get(listing_url, headers=headers, timeout=30, proxies={"http": self.proxy, "https": self.proxy} if self.proxy else None)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            selectors = [
                "div.thumb-block a",
                "div.thumb a",
                "a[href*='/video']",
                "div.phimage a",
                "li.pcVideoListItem a",
            ]
            links = set()
            for sel in selectors:
                for a in soup.select(sel):
                    href = a.get("href")
                    if href and ("/video" in href or "viewkey" in href):
                        full = urljoin(listing_url, href)
                        if any(x in full for x in ["/video", "viewkey", "/videos/"]):
                            links.add(full.split("?")[0] if "viewkey" not in full else full)

            for video_url in list(links)[:max_videos]:
                if not self._url_already_downloaded(video_url):
                    self._insert_discovered(video_url, "scraped", listing_url)
                    count += 1

            logger.info(f"BeautifulSoup encontrou {count} URLs novas")
            return count
        except Exception as e:
            logger.error(f"Erro no fallback BeautifulSoup de {listing_url}: {e}")
            return 0

    def discover_from_listing(self, listing_url: str, max_videos: int = 50) -> int:
        logger.info(f"Discovery em: {listing_url}")
        count = 0
        try:
            with yt_dlp.YoutubeDL(self._get_ydl_opts(download=False, flat=True)) as ydl:
                info = ydl.extract_info(listing_url, download=False)
                if not info:
                    raise ValueError("yt-dlp retornou None")
                entries = info.get("entries") or []

                for entry in entries[:max_videos]:
                    if not entry:
                        continue
                    video_url = entry.get("url") or entry.get("webpage_url")
                    if not video_url:
                        continue
                    if video_url.startswith("/"):
                        video_url = urljoin(listing_url, video_url)

                    if self._url_already_downloaded(video_url):
                        continue

                    source = entry.get("extractor") or info.get("extractor") or "unknown"
                    self._insert_discovered(video_url, source, listing_url)
                    count += 1
                    if count >= max_videos:
                        break

            if count > 0:
                logger.info(f"Discovery yt-dlp finalizado: {count} URLs novas")
                return count
            else:
                logger.info("yt-dlp não encontrou entradas novas, tentando fallback...")
                return self._discover_with_bs4(listing_url, max_videos)

        except Exception as e:
            logger.warning(f"yt-dlp falhou em {listing_url}: {e}. Usando fallback BeautifulSoup.")
            return self._discover_with_bs4(listing_url, max_videos)

    def _insert_discovered(self, url: str, source: str, listing_url: str):
        try:
            self.cursor.execute("""
                INSERT IGNORE INTO discovered_urls (url, source, listing_url)
                VALUES (%s, %s, %s)
            """, (url[:1000], source[:150], listing_url[:1000]))
            self.connection.commit()
        except Error as e:
            logger.warning(f"Erro ao inserir URL descoberta: {e}")

    def process_pending(self, limit: int = 10, download: bool = True,
                        min_duration: Optional[int] = None) -> int:
        self.cursor.execute("""
            SELECT id, url, source FROM discovered_urls
            WHERE status = 'pending'
            ORDER BY discovered_at ASC
            LIMIT %s
        """, (limit,))
        pending = self.cursor.fetchall()

        processed = 0
        skipped = 0
        for item in pending:
            url = item["url"]

            if self._url_already_downloaded(url):
                logger.info(f"Pulando duplicata (já baixado): {url[:80]}")
                self.cursor.execute("""
                    UPDATE discovered_urls
                    SET status = 'downloaded', processed_at = NOW()
                    WHERE id = %s
                """, (item["id"],))
                self.connection.commit()
                skipped += 1
                continue

            self.cursor.execute("UPDATE discovered_urls SET status = 'downloading' WHERE id = %s", (item["id"],))
            self.connection.commit()

            success = self.process_url(url, download=download, min_duration=min_duration)
            new_status = "downloaded" if success else "failed"
            self.cursor.execute("""
                UPDATE discovered_urls
                SET status = %s, processed_at = NOW()
                WHERE id = %s
            """, (new_status, item["id"]))
            self.connection.commit()
            processed += 1
            time.sleep(self.delay)

        logger.info(f"Processados {processed} itens | Pulados (duplicatas): {skipped}")
        return processed

    def process_url(self, url: str, download: bool = True,
                    min_duration: Optional[int] = None) -> bool:
        try:
            with yt_dlp.YoutubeDL(self._get_ydl_opts(download=download)) as ydl:
                info = ydl.extract_info(url, download=download)
                if not info:
                    return False

                if "entries" in info and info["entries"]:
                    for entry in info["entries"]:
                        if entry:
                            self._save_video(entry, entry.get("webpage_url") or url)
                    return True

                duration = info.get("duration")
                if min_duration and duration and duration < min_duration:
                    logger.info(f"Pulando {url} - duração {duration}s < {min_duration}s")
                    return False

                self._save_video(info, url)
                return True
        except Exception as e:
            logger.error(f"Erro ao processar {url}: {e}")
            return False

    def _save_video(self, info: Dict, original_url: str):
        try:
            file_path = None
            file_size = None
            if info.get("requested_downloads"):
                file_path = info["requested_downloads"][0].get("filepath")
                if file_path and os.path.exists(file_path):
                    file_size = os.path.getsize(file_path)

            data = {
                "video_id": info.get("id"),
                "title": (info.get("title") or "")[:500],
                "url": original_url[:1000],
                "source": info.get("extractor_key") or info.get("extractor") or "unknown",
                "extractor": info.get("extractor"),
                "duration": info.get("duration"),
                "duration_string": info.get("duration_string"),
                "uploader": info.get("uploader") or info.get("channel"),
                "description": info.get("description"),
                "view_count": info.get("view_count"),
                "like_count": info.get("like_count"),
                "upload_date": info.get("upload_date"),
                "tags": ", ".join(info.get("tags") or []) if info.get("tags") else None,
                "categories": ", ".join(info.get("categories") or []) if info.get("categories") else None,
                "thumbnail": info.get("thumbnail"),
                "file_path": file_path,
                "file_size": file_size,
                "raw_info": json.dumps(yt_dlp.YoutubeDL.sanitize_info(info), ensure_ascii=False, default=str),
            }

            self.cursor.execute("""
                INSERT INTO videos (
                    video_id, title, url, source, extractor, duration, duration_string,
                    uploader, description, view_count, like_count, upload_date,
                    tags, categories, thumbnail, file_path, file_size, raw_info
                ) VALUES (
                    %(video_id)s, %(title)s, %(url)s, %(source)s, %(extractor)s, %(duration)s, %(duration_string)s,
                    %(uploader)s, %(description)s, %(view_count)s, %(like_count)s, %(upload_date)s,
                    %(tags)s, %(categories)s, %(thumbnail)s, %(file_path)s, %(file_size)s, %(raw_info)s
                )
                ON DUPLICATE KEY UPDATE
                    title = VALUES(title),
                    file_path = VALUES(file_path),
                    file_size = VALUES(file_size),
                    view_count = VALUES(view_count),
                    downloaded_at = CURRENT_TIMESTAMP
            """, data)
            self.connection.commit()
            logger.info(f"Salvo: {data['title'][:70]}")
        except Error as e:
            logger.error(f"Erro ao salvar vídeo no banco: {e}")
            self.connection.rollback()

    def get_stats(self) -> Dict:
        self.cursor.execute("SELECT COUNT(*) as total FROM videos")
        total_videos = self.cursor.fetchone()["total"]
        self.cursor.execute("SELECT status, COUNT(*) as cnt FROM discovered_urls GROUP BY status")
        queue = {row["status"]: row["cnt"] for row in self.cursor.fetchall()}
        return {"videos_downloaded": total_videos, "queue": queue}

    def close(self):
        if self.cursor:
            self.cursor.close()
        if self.connection and self.connection.is_connected():
            self.connection.close()
            logger.info("Conexão MySQL fechada")


def main():
    parser = argparse.ArgumentParser(description="Crawler de Vídeos com Discovery")
    parser.add_argument("--discover", help="URL de listagem/categoria/busca para discovery")
    parser.add_argument("--max-discover", type=int, default=30, help="Máximo de URLs a descobrir")
    parser.add_argument("--process", type=int, default=0, help="Processar N URLs pendentes da fila")
    parser.add_argument("--url", help="Processar uma URL específica")
    parser.add_argument("--no-download", action="store_true", help="Só metadados, sem baixar vídeo")
    parser.add_argument("--min-duration", type=int, help="Duração mínima em segundos")
    parser.add_argument("--proxy", help="Proxy (ex: http://user:pass@host:port)")
    parser.add_argument("--stats", action="store_true", help="Mostrar estatísticas")
    args = parser.parse_args()

    DB_CONFIG = get_db_config()

    crawler = VideoCrawler(DB_CONFIG, proxy=args.proxy, delay=2.0)

    try:
        if args.stats:
            print(json.dumps(crawler.get_stats(), indent=2, ensure_ascii=False))

        if args.discover:
            crawler.discover_from_listing(args.discover, max_videos=args.max_discover)

        if args.url:
            crawler.process_url(args.url, download=not args.no_download, min_duration=args.min_duration)

        if args.process > 0:
            crawler.process_pending(limit=args.process, download=not args.no_download,
                                    min_duration=args.min_duration)

        if not any([args.discover, args.url, args.process, args.stats]):
            print("Nenhum comando especificado. Use --help para ver opções.")
            print("\nExemplos:")
            print("  python video_crawler_enhanced.py --discover 'https://www.xvideos.com/?k=exemplo' --max-discover 20")
            print("  python video_crawler_enhanced.py --process 5")
            print("  python video_crawler_enhanced.py --url 'https://www.youtube.com/watch?v=...'")
            print("  python video_crawler_enhanced.py --stats")

    finally:
        crawler.close()


if __name__ == "__main__":
    main()
