"""Gunicorn settings for robocore-web (spec 22.2): one worker, four threads,
the port from the config table ([web] port, default 8080). Plain HTTP on
the home network for now; HTTPS later is two settings here plus
[web] https yes (spec 22.3).

    .venv/bin/gunicorn -c web/gunicorn_conf.py web.app:app
"""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _port() -> int:
    try:
        con = sqlite3.connect(ROOT / "data" / "robocore.db")
        row = con.execute("SELECT value FROM config WHERE topic = 'web' AND field = 'port'").fetchone()
        con.close()
        return int(row[0]) if row else 8080
    except Exception:
        return 8080


bind = f"0.0.0.0:{_port()}"
workers = 1
worker_class = "gthread"
threads = 4
timeout = 30
chdir = str(ROOT)
accesslog = str(ROOT / "logs" / "web.log")
errorlog = str(ROOT / "logs" / "web.log")
# no query strings in the access log (nothing secret goes there, but keep it short)
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(B)s %(L)ss'
