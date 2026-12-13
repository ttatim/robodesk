#!/usr/bin/env python3
"""
Compacta a pasta organized/ em um arquivo zip diário em dia/.

Nome: compress-MM-DD-YYYY.zip

Uso:
python compress_video.py
python compress_video.py --dry-run
"""

import os
import zipfile
import argparse
from datetime import datetime
from pathlib import Path

try:
    from config import ORGANIZED_DIR, DIA_DIR
except ImportError:
    ORGANIZED_DIR = "/Volumes/bkp/velveton/organized"
    DIA_DIR = "/Volumes/bkp/velveton/dia"

def create_daily_zip(organized: str, dia: str, dry_run: bool = False) -> str:
    organized_path = Path(organized)
    dia_path = Path(dia)
    dia_path.mkdir(parents=True, exist_ok=True)

    today = datetime.now()
    zip_name = f"compress-{today.month:02d}-{today.day:02d}-{today.year}.zip"
    zip_path = dia_path / zip_name

    print(f"Criando zip: {zip_path}")
    print(f"Fonte: {organized_path}")

    if dry_run:
        print("[DRY-RUN] Não criaria o arquivo.")
        return str(zip_path)

    if not organized_path.exists() or not any(organized_path.iterdir()):
        print("Pasta organized vazia ou inexistente. Nada a compactar.")
        return ""

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(organized_path):
            for file in files:
                file_path = Path(root) / file
                arcname = file_path.relative_to(organized_path)
                print(f"  Adicionando: {arcname}")
                zf.write(file_path, arcname)

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Zip criado com sucesso: {zip_path} ({size_mb:.1f} MB)")
    return str(zip_path)

def main():
    parser = argparse.ArgumentParser(description="Compacta organized/ em zip diário")
    parser.add_argument("--organized", default=ORGANIZED_DIR)
    parser.add_argument("--dia", default=DIA_DIR)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    create_daily_zip(args.organized, args.dia, args.dry_run)

if __name__ == "__main__":
    main()
