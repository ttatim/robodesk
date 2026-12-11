"""
Robô Organizador de Qualidade de Vídeos
Analisa os vídeos baixados (via ffprobe), classifica por qualidade
(HD, Full HD, 4K) e organiza em pastas por qualidade + categoria.

Agora também consegue organizar arquivos diretamente da pasta videos/
mesmo que ainda não estejam registrados no banco.

Uso:
python video_quality_organizer.py --organize
python video_quality_organizer.py --organize --from-folder /Volumes/Backup01/velveton/videos
"""

import os
import shutil
import subprocess
import json
import re
import argparse
import logging
from pathlib import Path
from typing import Optional, Tuple, Dict

import mysql.connector
from mysql.connector import Error

from video_crawler_enhanced import get_db_config

try:
    from config import ORGANIZED_DIR, VIDEOS_DIR
except ImportError:
    ORGANIZED_DIR = "/Volumes/Backup01/velveton/organized"
    VIDEOS_DIR = "/Volumes/Backup01/velveton/videos"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("organizer.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

QUALITY_THRESHOLDS = {
    "4K": 2160,
    "FullHD": 1080,
    "HD": 720,
}

MIN_FILE_SIZE = 1024 * 100

def is_valid_video(file_path: str) -> bool:
    if not os.path.exists(file_path):
        return False
    if os.path.getsize(file_path) < MIN_FILE_SIZE:
        logger.warning(f"Arquivo muito pequeno: {file_path}")
        return False
    try:
        cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=codec_type",
            "-of", "json",
            file_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            return False
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        return any(s.get("codec_type") == "video" for s in streams)
    except Exception:
        return False

def get_video_resolution(file_path: str) -> Optional[Tuple[int, int]]:
    try:
        cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "json",
            file_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            logger.warning(f"ffprobe falhou para {file_path}: {result.stderr}")
            return None
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        if not streams:
            return None
        width = int(streams[0].get("width", 0))
        height = int(streams[0].get("height", 0))
        if width > 0 and height > 0:
            return width, height
    except Exception as e:
        logger.error(f"Erro ao analisar {file_path}: {e}")
    return None

def classify_quality(height: int) -> str:
    if height >= QUALITY_THRESHOLDS["4K"]:
        return "4K"
    elif height >= QUALITY_THRESHOLDS["FullHD"]:
        return "FullHD"
    elif height >= QUALITY_THRESHOLDS["HD"]:
        return "HD"
    else:
        return "SD"

def sanitize_folder_name(name: str) -> str:
    if not name:
        return "Sem_Categoria"
    name = name.split(",")[0].strip()
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = name.strip() or "Sem_Categoria"
    return name[:80]

def get_category(categories: Optional[str], tags: Optional[str]) -> str:
    source = categories or tags or ""
    return sanitize_folder_name(source)

def remux_faststart(src_path: str) -> Optional[str]:
    src = Path(src_path)
    tmp = src.with_suffix('.faststart.tmp.mp4')
    cmd = [
        'ffmpeg', '-y', '-i', str(src),
        '-c', 'copy', '-movflags', '+faststart',
        str(tmp)
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1024:
            return str(tmp)
        else:
            logger.warning(f"Remux falhou: {result.stderr[-200:]}")
            if tmp.exists():
                tmp.unlink()
    except Exception as e:
        logger.error(f"Erro no remux: {e}")
        if tmp.exists():
            tmp.unlink()
    return None

class VideoOrganizer:
    def __init__(self, db_config: Dict, organized_root: str = ORGANIZED_DIR, dry_run: bool = False, delete_invalid: bool = False):
        self.db_config = db_config
        self.organized_root = Path(organized_root)
        self.dry_run = dry_run
        self.delete_invalid = delete_invalid
        self.connection = None
        self.cursor = None
        self._connect()
        self._ensure_quality_column()

    def _connect(self):
        try:
            self.connection = mysql.connector.connect(**self.db_config)
            self.cursor = self.connection.cursor(dictionary=True)
            logger.info("Conectado ao MySQL")
        except Error as e:
            logger.error(f"Erro MySQL: {e}")
            raise

    def _ensure_quality_column(self):
        try:
            self.cursor.execute("SHOW COLUMNS FROM videos LIKE 'quality'")
            if not self.cursor.fetchone():
                self.cursor.execute("ALTER TABLE videos ADD COLUMN quality VARCHAR(20) NULL")
                self.cursor.execute("ALTER TABLE videos ADD COLUMN organized_path VARCHAR(1000) NULL")
                self.connection.commit()
                logger.info("Colunas quality e organized_path adicionadas")
        except Error as e:
            logger.warning(f"Não foi possível adicionar colunas (pode já existir): {e}")

    def organize_all(self, limit: Optional[int] = None):
        query = """
            SELECT id, file_path, categories, tags, title
            FROM videos
            WHERE file_path IS NOT NULL
              AND file_path != ''
              AND (organized_path IS NULL OR organized_path = '')
            ORDER BY id
        """
        if limit:
            query += f" LIMIT {int(limit)}"

        self.cursor.execute(query)
        videos = self.cursor.fetchall()
        logger.info(f"Encontrados {len(videos)} vídeos no banco para organizar")

        moved = 0
        invalid = 0
        for video in videos:
            result = self._process_one(video)
            if result == "moved":
                moved += 1
            elif result == "invalid":
                invalid += 1

        logger.info(f"Organização do banco concluída. Movidos: {moved} | Inválidos: {invalid} | Total: {len(videos)}")
        return moved

    def organize_from_folder(self, folder: str, limit: Optional[int] = None):
        """Organiza arquivos de vídeo diretamente de uma pasta (ex: videos/)."""
        folder_path = Path(folder)
        if not folder_path.exists():
            logger.error(f"Pasta não encontrada: {folder}")
            return 0

        video_exts = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".flv"}
        files = [f for f in folder_path.iterdir() if f.is_file() and f.suffix.lower() in video_exts]

        if limit:
            files = files[:limit]

        logger.info(f"Encontrados {len(files)} arquivos de vídeo em {folder}")

        moved = 0
        invalid = 0
        for file_path in files:
            result = self._process_file_direct(str(file_path))
            if result == "moved":
                moved += 1
            elif result == "invalid":
                invalid += 1

        logger.info(f"Organização da pasta concluída. Movidos: {moved} | Inválidos: {invalid} | Total: {len(files)}")
        return moved

    def _process_file_direct(self, file_path: str) -> str:
        """Processa um arquivo diretamente (sem depender de registro no banco)."""
        if not os.path.exists(file_path):
            return "missing"

        if not is_valid_video(file_path):
            logger.warning(f"Arquivo inválido ou corrompido: {file_path}")
            if self.delete_invalid:
                os.remove(file_path)
            return "invalid"

        resolution = get_video_resolution(file_path)
        if not resolution:
            logger.warning(f"Não foi possível obter resolução de {file_path}")
            return "invalid"

        width, height = resolution
        quality = classify_quality(height)
        category = "Sem_Categoria"  # sem metadados do banco

        dest_dir = self.organized_root / quality / category
        dest_file = dest_dir / Path(file_path).name

        logger.info(f"{Path(file_path).name[:50]}... | {width}x{height} → {quality}/{category}")

        if self.dry_run:
            logger.info(f"[DRY-RUN] Moveria para: {dest_file}")
            return "moved"

        dest_dir.mkdir(parents=True, exist_ok=True)

        remuxed = remux_faststart(file_path)
        source_to_move = remuxed if remuxed else file_path

        try:
            shutil.move(source_to_move, dest_file)
            if remuxed and os.path.exists(file_path):
                os.remove(file_path)
            logger.info(f"Movido com sucesso: {dest_file}")
            return "moved"
        except Exception as e:
            logger.error(f"Erro ao mover {file_path}: {e}")
            if remuxed and os.path.exists(remuxed):
                os.remove(remuxed)
            return "error"

    def _process_one(self, video: Dict) -> str:
        file_path = video["file_path"]
        if not os.path.exists(file_path):
            logger.warning(f"Arquivo não encontrado: {file_path}")
            return "missing"

        if not is_valid_video(file_path):
            logger.warning(f"Arquivo inválido ou corrompido: {file_path}")
            self._mark_invalid(video["id"], file_path)
            return "invalid"

        resolution = get_video_resolution(file_path)
        if not resolution:
            logger.warning(f"Não foi possível obter resolução de {file_path}")
            self._mark_invalid(video["id"], file_path)
            return "invalid"

        width, height = resolution
        quality = classify_quality(height)
        category = get_category(video.get("categories"), video.get("tags"))

        dest_dir = self.organized_root / quality / category
        dest_file = dest_dir / Path(file_path).name

        logger.info(f"{video['title'][:50]}... | {width}x{height} → {quality}/{category}")

        if self.dry_run:
            logger.info(f"[DRY-RUN] Moveria para: {dest_file}")
            return "moved"

        dest_dir.mkdir(parents=True, exist_ok=True)

        remuxed = remux_faststart(file_path)
        source_to_move = remuxed if remuxed else file_path

        try:
            shutil.move(source_to_move, dest_file)
            if remuxed and os.path.exists(file_path):
                os.remove(file_path)

            self.cursor.execute("""
                UPDATE videos
                SET quality = %s,
                    organized_path = %s,
                    file_path = %s
                WHERE id = %s
            """, (quality, str(dest_file), str(dest_file), video["id"]))
            self.connection.commit()
            logger.info(f"Movido com sucesso (faststart): {dest_file}")
            return "moved"
        except Exception as e:
            logger.error(f"Erro ao mover {file_path}: {e}")
            self.connection.rollback()
            if remuxed and os.path.exists(remuxed):
                os.remove(remuxed)
            return "error"

    def _mark_invalid(self, video_id: int, file_path: str):
        try:
            self.cursor.execute("""
                UPDATE videos
                SET quality = 'INVALID',
                    organized_path = 'invalid'
                WHERE id = %s
            """, (video_id,))
            self.connection.commit()
            if self.delete_invalid and os.path.exists(file_path):
                os.remove(file_path)
                logger.info(f"Arquivo inválido removido: {file_path}")
        except Exception as e:
            logger.error(f"Erro ao marcar inválido: {e}")

    def close(self):
        if self.cursor:
            self.cursor.close()
        if self.connection and self.connection.is_connected():
            self.connection.close()


def main():
    parser = argparse.ArgumentParser(description="Organizador de qualidade de vídeos")
    parser.add_argument("--organize", action="store_true", help="Organizar vídeos do banco")
    parser.add_argument("--from-folder", help="Organizar arquivos diretamente desta pasta (ex: videos/)")
    parser.add_argument("--dry-run", action="store_true", help="Simular sem mover arquivos")
    parser.add_argument("--delete-invalid", action="store_true", help="Apagar arquivos inválidos/corrompidos")
    parser.add_argument("--limit", type=int, help="Limitar quantidade de vídeos")
    parser.add_argument("--organized-root", default=ORGANIZED_DIR, help="Pasta raiz de organização")
    args = parser.parse_args()

    DB_CONFIG = get_db_config()

    if not args.organize and not args.from_folder:
        parser.print_help()
        return

    organizer = VideoOrganizer(
        DB_CONFIG,
        organized_root=args.organized_root,
        dry_run=args.dry_run,
        delete_invalid=args.delete_invalid
    )
    try:
        if args.from_folder:
            organizer.organize_from_folder(args.from_folder, limit=args.limit)
        else:
            organizer.organize_all(limit=args.limit)
    finally:
        organizer.close()


if __name__ == "__main__":
    main()
