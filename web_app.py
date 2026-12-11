"""
Interface Web - Robodesk
Flask + Bootstrap 5 + Login
Gerencia fontes de discovery, dispara pipeline e evita duplicatas.
"""

import os
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import mysql.connector
from mysql.connector import Error

from video_crawler_enhanced import get_db_config

try:
    from config import SECRET_KEY as CFG_SECRET
except ImportError:
    CFG_SECRET = None

app = Flask(__name__)
app.secret_key = CFG_SECRET or os.environ.get("SECRET_KEY", "troque-esta-chave-secreta-em-producao")

DB_CONFIG = get_db_config()

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"


class User(UserMixin):
    def __init__(self, id, username):
        self.id = id
        self.username = username


def get_db():
    return mysql.connector.connect(**DB_CONFIG)


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(80) UNIQUE NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS listing_sources (
            id INT AUTO_INCREMENT PRIMARY KEY,
            site_name VARCHAR(150) NOT NULL,
            start_url VARCHAR(1000) NOT NULL,
            is_manual BOOLEAN DEFAULT FALSE,
            last_used TIMESTAMP NULL,
            next_check TIMESTAMP NULL,
            status VARCHAR(50) DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY unique_url (start_url(255))
        )
    """)
    try:
        cur.execute("ALTER TABLE videos ADD UNIQUE INDEX idx_unique_url (url(255))")
    except Error:
        pass
    conn.commit()
    cur.close()
    conn.close()


@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT id, username FROM users WHERE id = %s", (user_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row:
        return User(row["id"], row["username"])
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        conn = get_db()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            login_user(User(user["id"], user["username"]))
            return redirect(url_for("dashboard"))
        flash("Usuário ou senha inválidos", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT COUNT(*) as total FROM videos")
    total_videos = cur.fetchone()["total"]
    cur.execute("SELECT status, COUNT(*) as cnt FROM discovered_urls GROUP BY status")
    queue = {r["status"]: r["cnt"] for r in cur.fetchall()}
    cur.execute("SELECT * FROM listing_sources ORDER BY created_at DESC LIMIT 20")
    sources = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("dashboard.html", total_videos=total_videos, queue=queue, sources=sources)


@app.route("/sources", methods=["GET", "POST"])
@login_required
def sources():
    if request.method == "POST":
        site_name = request.form["site_name"].strip()
        start_url = request.form["start_url"].strip()
        is_manual = "is_manual" in request.form
        if site_name and start_url:
            conn = get_db()
            cur = conn.cursor()
            try:
                cur.execute("""
                    INSERT INTO listing_sources (site_name, start_url, is_manual, next_check)
                    VALUES (%s, %s, %s, NOW())
                    ON DUPLICATE KEY UPDATE site_name = VALUES(site_name)
                """, (site_name, start_url, is_manual))
                conn.commit()
                flash("Fonte adicionada com sucesso!", "success")
            except Error as e:
                flash(f"Erro: {e}", "danger")
            finally:
                cur.close()
                conn.close()
        return redirect(url_for("sources"))

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM listing_sources ORDER BY created_at DESC")
    sources = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("sources.html", sources=sources)


@app.route("/sources/delete/<int:sid>")
@login_required
def delete_source(sid):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM listing_sources WHERE id = %s", (sid,))
    conn.commit()
    cur.close()
    conn.close()
    flash("Fonte removida", "info")
    return redirect(url_for("sources"))


@app.route("/run-pipeline")
@login_required
def run_pipeline():
    import subprocess
    subprocess.Popen(["python3", "daily_pipeline.py"], cwd=os.path.dirname(__file__))
    flash("Pipeline iniciado em segundo plano. Verifique os logs.", "success")
    return redirect(url_for("dashboard"))


@app.route("/videos")
@login_required
def videos():
    page = request.args.get("page", 1, type=int)
    per_page = 50
    offset = (page - 1) * per_page
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT COUNT(*) as total FROM videos")
    total = cur.fetchone()["total"]
    cur.execute("""
        SELECT id, title, url, source, duration_string, quality, file_path, downloaded_at
        FROM videos ORDER BY downloaded_at DESC LIMIT %s OFFSET %s
    """, (per_page, offset))
    videos = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("videos.html", videos=videos, page=page, total=total, per_page=per_page)


if __name__ == "__main__":
    init_db()
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id FROM users WHERE username = 'admin'")
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO users (username, password_hash) VALUES (%s, %s)",
            ("admin", generate_password_hash("admin123"))
        )
        conn.commit()
        print("Usuário padrão criado: admin / admin123")
    cur.close()
    conn.close()
    app.run(host="0.0.0.0", port=5000, debug=True)
