#!/usr/bin/env python3
"""
Remove marcas d'água / logos de vídeos usando FFmpeg (filtro delogo ou blur).

Funciona melhor quando a marca está em posição fixa.

Uso:
python remove_watermark.py
python remove_watermark.py --dry-run
python remove_watermark.py --region 1600:980:300:80
"""

import os
import subprocess
import argparse
from pathlib import Path

try:
    from config import ORGANIZED_DIR
except ImportError:
    ORGANIZED_DIR = "/Volumes/Backup01/velveton/organized"

COMMON_REGIONS = [
    "1600:980:300:90",
    "1500:950:400:120",
    "10:10:200:60",
    "800:500:320:80",
]

def run_ffmpeg(cmd, dry_run=False):
    if dry_run:
        print("  [DRY-RUN]", " ".join(cmd))
        return True
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            print("  ERRO FFmpeg:", result.stderr[-400:])
            return False
        return True
    except Exception as e:
        print("  EXCEÇÃO:", e)
        return False

def remove_watermark(src: Path, region: str, method: str = "delogo", dry_run: bool = False) -> bool:
    tmp = src.with_suffix('.nowm.tmp.mp4')
    x, y, w, h = region.split(":")

    if method == "delogo":
        vf = f"delogo=x={x}:y={y}:w={w}:h={h}:show=0"
    else:
        vf = f"boxblur=10:1, crop={w}:{h}:{x}:{y}, overlay={x}:{y}"

    cmd = [
        "ffmpeg", "-y", "-i", str(src),
        "-vf", vf,
        "-c:a", "copy",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-movflags", "+faststart",
        str(tmp)
    ]

    print(f"Processando: {src.name}  |  região {region}")
    if not run_ffmpeg(cmd, dry_run):
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return False

    if not dry_run and tmp.exists() and tmp.stat().st_size > 1024:
        tmp.replace(src)
        print("  → OK")
        return True
    return dry_run

def main():
    parser = argparse.ArgumentParser(description="Remove marcas d'água de vídeos")
    parser.add_argument("--organized", default=ORGANIZED_DIR, help="Pasta raiz organized")
    parser.add_argument("--region", help="Região fixa x:y:w:h (ex: 1600:980:300:80)")
    parser.add_argument("--method", choices=["delogo", "blur"], default="delogo")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, help="Limitar quantidade de arquivos")
    args = parser.parse_args()

    root = Path(args.organized)
    if not root.exists():
        print(f"Pasta não encontrada: {root}")
        return

    files = list(root.rglob("*.mp4"))
    if args.limit:
        files = files[:args.limit]

    print(f"Encontrados {len(files)} arquivos MP4")

    regions = [args.region] if args.region else COMMON_REGIONS
    ok = 0

    for f in files:
        success = False
        for region in regions:
            if remove_watermark(f, region, method=args.method, dry_run=args.dry_run):
                success = True
                break
        if success:
            ok += 1

    print(f"\nConcluído: {ok}/{len(files)} arquivos processados")

if __name__ == "__main__":
    main()
