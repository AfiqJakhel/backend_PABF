import os
import sys
import warnings

# Pastikan direktori root backend berada pada sys.path saat dijalankan langsung
_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from app import create_app
from config import ProductionConfig


def _check_production_secrets(flask_app) -> None:
    """Beri peringatan jika secret key default masih dipakai di mode produksi."""
    insecure_defaults = {
        "asrama-unand-secret-key-2026",
        "asrama-unand-jwt-secret-key-2026",
        "ganti_dengan_kunci_rahasia_jwt_minimal_32_karakter",
    }
    if flask_app.config.get("SECRET_KEY") in insecure_defaults:
        warnings.warn(
            "SECRET_KEY masih menggunakan nilai default! Segera set SECRET_KEY yang kuat di .env.",
            RuntimeWarning,
            stacklevel=2,
        )
    if flask_app.config.get("JWT_SECRET_KEY") in insecure_defaults:
        warnings.warn(
            "JWT_SECRET_KEY masih menggunakan nilai default! Segera set JWT_SECRET_KEY yang kuat di .env.",
            RuntimeWarning,
            stacklevel=2,
        )


def create_wsgi_app():
    flask_app = create_app(ProductionConfig)
    _check_production_secrets(flask_app)
    return flask_app


app = create_wsgi_app()


def serve_production() -> None:
    from waitress import serve

    host = os.getenv("WSGI_HOST", os.getenv("FLASK_HOST", "0.0.0.0"))
    port = int(os.getenv("WSGI_PORT", os.getenv("FLASK_PORT", "5000")))
    threads = int(os.getenv("WSGI_THREADS", "4"))
    print(
        f"[*] Melayani Flask via Waitress Production WSGI di http://{host}:{port} "
        f"(threads={threads}, debug={app.debug})"
    )
    serve(app, host=host, port=port, threads=threads)


if __name__ == "__main__":
    serve_production()
