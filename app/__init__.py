import os
from flask import Flask, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
from config import DevelopmentConfig, ProductionConfig, TestingConfig
from .core.extensions import db, jwt, cors, migrate
from .models import (
    User, Gedung, Kamar, Presensi, Izin, SesiAbsensi, AreaAbsensi,
    SesiPresensi, IzinDokumen, FasilitatorGedung, TokenBlocklist, LoginRateLimit
)
from .routes import auth_bp, fasil_bp, mahasiswa_bp, admin_bp, izin_bp, sesi_bp, presensi_bp


def _resolve_config_class(config_class):
    if config_class is not None:
        return config_class
    env_name = (os.getenv("APP_CONFIG") or os.getenv("FLASK_ENV") or "production").lower()
    if env_name == "development":
        return DevelopmentConfig
    if env_name == "testing":
        return TestingConfig
    return ProductionConfig


def create_app(config_class=None):
    config_cls = _resolve_config_class(config_class)
    config_cls.validate()

    app = Flask(__name__)
    app.config.from_object(config_cls)

    proxy_count = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
    if proxy_count > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=proxy_count, x_proto=proxy_count, x_host=proxy_count
        )

    # Initialize extensions with app
    db.init_app(app)
    jwt.init_app(app)

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        jti = jwt_payload.get("jti")
        if not jti:
            return True
        return db.session.query(TokenBlocklist.id).filter_by(jti=jti).first() is not None

    raw_origins = os.getenv(
        "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    )
    cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    cors.init_app(
        app,
        supports_credentials=True,
        resources={
            r"/api/*": {"origins": cors_origins},
            r"/uploads/*": {"origins": cors_origins},
        },
    )
    migrate.init_app(app, db)

    @app.before_request
    def enforce_must_change_password():
        from flask import request, jsonify
        from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
        if request.endpoint in ("auth.ganti_password", "auth.logout", "auth.login", "index", None):
            return None
        try:
            verify_jwt_in_request(optional=True)
            uid = get_jwt_identity()
            if uid:
                u = db.session.get(User, int(uid))
                if u and u.must_change_password:
                    return jsonify({
                        "success": False,
                        "message": "Anda wajib mengganti password terlebih dahulu.",
                        "code": "PASSWORD_WAJIB_DIGANTI",
                        "data": None,
                    }), 403
        except Exception:
            pass
        return None

    # Register blueprints
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(fasil_bp, url_prefix='/api/fasil')
    app.register_blueprint(mahasiswa_bp, url_prefix='/api/mahasiswa')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(izin_bp, url_prefix='/api/izin')
    app.register_blueprint(sesi_bp, url_prefix='/api/sesi')
    app.register_blueprint(presensi_bp, url_prefix='/api/presensi')

    # Root route for API health check
    @app.route('/')
    def index():
        return {"status": "success", "message": "Hello!"}

    return app
