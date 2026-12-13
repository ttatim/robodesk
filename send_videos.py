#!/usr/bin/env python3
"""
Envia o arquivo zip diário para o servidor remoto e, após sucesso,
limpa a pasta organized/ e o zip local.

Usa rsync (preferido) ou scp.
Assume que a chave SSH já está configurada para root@pornvelvet.com.

Uso:
python send_videos.py
python send_videos.py --dry-run
"""

import os
import shutil
import subprocess
import argparse
from pathlib import Path
from datetime import datetime

try:
    from config import ORGANIZED_DIR, DIA_DIR, REMOTE_HOST, REMOTE_PATH
except ImportError:
    ORGANIZED_DIR = "/Volumes/bkp/velveton/organized"
    DIA_DIR = "/Volumes/bkp/velveton/dia"
    REMOTE_HOST = "root@pornvelvet.com"
    REMOTE_PATH = "/home/velvetclub/public_html/organized/novos"

def find_today_zip(dia_dir: str) -> Path:
    today = datetime.now()
    zip_name = f"compress-{today.month:02d}-{today.day:02d}-{today.year}.zip"
    return Path(dia_dir) / zip_name

def send_file(zip_path: Path, dry_run: bool = False) -> bool:
    if not zip_path.exists():
        print(f"Arquivo não encontrado: {zip_path}")
        return False

    remote_dest = f"{REMOTE_HOST}:{REMOTE_PATH}/"
    cmd = ["rsync", "-avz", "--progress", str(zip_path), remote_dest]

    print(f"Enviando {zip_path.name} para {remote_dest}")
    if dry_run:
        print("[DRY-RUN]", " ".join(cmd))
        return True

    try:
        result = subprocess.run(cmd, timeout=3600)
        if result.returncode == 0:
            print("Envio concluído com sucesso.")
            return True
        else:
            print(f"rsync falhou com código {result.returncode}")
            return False
    except Exception as e:
        print(f"Erro no envio: {e}")
        return False

def cleanup(organized: str, zip_path: Path, dry_run: bool = False):
    print("Iniciando limpeza local...")
    if dry_run:
        print(f"[DRY-RUN] Removeria conteúdo de {organized} e {zip_path}")
        return

    # Limpa organized/
    org = Path(organized)
    if org.exists():
        for item in org.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        print(f"Pasta {organized} limpa.")

    # Remove o zip
    if zip_path.exists():
        zip_path.unlink()
        print(f"Arquivo {zip_path} removido.")

def main():
    parser = argparse.ArgumentParser(description="Envia zip diário e limpa local")
    parser.add_argument("--organized", default=ORGANIZED_DIR)
    parser.add_argument("--dia", default=DIA_DIR)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    zip_path = find_today_zip(args.dia)
    if send_file(zip_path, args.dry_run):
        cleanup(args.organized, zip_path, args.dry_run)
    else:
        print("Envio falhou. Limpeza não realizada.")

if __name__ == "__main__":
    main()
