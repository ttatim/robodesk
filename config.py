"""
Configuração centralizada do projeto Robodesk.
Edite os valores abaixo com os dados reais do seu MySQL.
"""

DB_CONFIG = {
    "host": "69.6.251.13",
    "user": "seu_usuario",
    "password": "sua_senha",
    "database": "videos_db",
    "charset": "utf8mb4",
}

SECRET_KEY = "troque-esta-chave-secreta-em-producao"

# Paths locais (Raspberry Pi / disco)
BASE_PATH = "/Volumes/bkp/velveton"
VIDEOS_DIR = f"{BASE_PATH}/videos"
ORGANIZED_DIR = f"{BASE_PATH}/organized"
DIA_DIR = f"{BASE_PATH}/dia"

# Destino remoto para envio
REMOTE_HOST = "root@pornvelvet.com"
REMOTE_PATH = "/home/velvetclub/public_html/organized/novos"
