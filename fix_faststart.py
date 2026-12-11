#!/usr/bin/env python3
"""
Remuxa todos os vídeos MP4 da pasta organized/ com -movflags +faststart
para que o navegador consiga reproduzir sem baixar o arquivo inteiro.

Uso:
python fix_faststart.py
python fix_faststart.py --dry-run
"""

import os
import subprocess
import argparse
from pathlib import Path

try:
    from config import ORGANIZED_DIR
except ImportError:
    ORGANIZED_DIR = "/Volumes/Backup01/velveton/organized"

def remux_faststart(src: Path, dry_run: bool = False) -> bool:
    tmp = src.with_suffix('.tmp.mp4')
    cmd = [
        'ffmpeg', '-y', '-i', str(src),
        '-c', 'copy', '-movflags', '+faststart',
        str(tmp)
    ]
    print(f"Processando: {src.name}")
    if dry_run:
        print(f"  [DRY-RUN] { ' '.join(cmd) }")
        return True

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(src)
            print(f"  OK → {src.name}")
            return True
        else:
            print(f"  ERRO: {result.stderr[-300:]}")
            if tmp.exists():
                tmp.unlink()
            return False
    except Exception as e:
        print(f"  EXCEÇÃO: {e}")
        if tmp.exists():
            tmp.unlink()
        return False

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--organized', default=ORGANIZED_DIR, help='Pasta organized')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()

    root = Path(args.organized)
    if not root.exists():
        print(f"Pasta não encontrada: {root}")
        return

    mp4s = list(root.rglob('*.mp4'))
    print(f"Encontrados {len(mp4s)} arquivos MP4")

    ok = 0
    for f in mp4s:
        if remux_faststart(f, dry_run=args.dry_run):
            ok += 1

    print(f"\nConcluído: {ok}/{len(mp4s)} remuxados com sucesso")

if __name__ == '__main__':
    main()
