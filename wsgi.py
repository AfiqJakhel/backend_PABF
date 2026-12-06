"""Production WSGI entrypoint untuk SIMAS UNAND Backend.

Cara menjalankan di Windows / lintas-platform:
    python wsgi.py
atau melalui CLI Waitress:
    waitress-serve --host=0.0.0.0 --port=5000 --threads=4 wsgi:app
"""

from app.core.wsgi import app, serve_production

if __name__ == "__main__":
    serve_production()
