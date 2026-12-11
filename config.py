"""
Configuração centralizada do projeto Robodesk (adaptado de Robozinhos).
Edite os valores abaixo com os dados reais do seu MySQL.
"""

DB_CONFIG = {
    "host": "localhost",
    "user": "seu_usuario",
    "password": "sua_senha",
    "database": "videos_db",
    "charset": "utf8mb4",
}

# Opcional: chave secreta para a interface web
SECRET_KEY = "troque-esta-chave-secreta-em-producao"

# Paths locais do disco de backup
BASE_PATH = "/Volumes/Backup01/velveton"
VIDEOS_DIR = f"{BASE_PATH}/videos"
ORGANIZED_DIR = f"{BASE_PATH}/organized"
