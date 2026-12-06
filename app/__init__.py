import os
from flask import Flask, jsonify, send_file
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from config import DevelopmentConfig
from .core.extensions import db, jwt, cors, migrate
from .models import (
    User, Gedung, Kamar, Presensi, Izin, SesiAbsensi, AreaAbsensi,
    SesiPresensi, IzinDokumen, FasilitatorGedung
)
from .routes import auth_bp, fasil_bp, mahasiswa_bp, admin_bp, izin_bp, sesi_bp


def create_app(config_class=DevelopmentConfig):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Initialize extensions with app
    db.init_app(app)
    jwt.init_app(app)
    cors_origins = app.config.get('CORS_ORIGINS', '*')
    cors.init_app(
        app,
        resources={
            r"/api/*": {"origins": cors_origins},
            r"/uploads/*": {"origins": cors_origins},
        },
    )
    migrate.init_app(app, db)

    # Register blueprints
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(fasil_bp, url_prefix='/api/fasil')
    app.register_blueprint(mahasiswa_bp, url_prefix='/api/mahasiswa')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(izin_bp, url_prefix='/api/izin')
    app.register_blueprint(sesi_bp, url_prefix='/api/sesi')

    # Protected endpoint untuk foto bukti kehadiran mahasiswa (wajib JWT + otorisasi)
    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename):
        try:
            verify_jwt_in_request()
        except Exception:
            return jsonify({
                "success": False,
                "message": "Token tidak valid atau sudah kadaluarsa. Silakan login kembali.",
                "data": None,
            }), 401

        try:
            current_uid = int(get_jwt_identity())
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Identitas pengguna tidak valid.", "data": None}), 401

        current_user = db.session.get(User, current_uid)
        if not current_user:
            return jsonify({"success": False, "message": "Pengguna tidak ditemukan.", "data": None}), 401

        normalized = filename.replace("\\", "/").lstrip("/")
        parts = normalized.split("/")

        # Validasi kepemilikan / cakupan gedung untuk foto absensi: absensi/<user_id>/<file>
        if len(parts) >= 3 and parts[0] == "absensi":
            try:
                owner_id = int(parts[1])
            except ValueError:
                return jsonify({"success": False, "message": "Berkas tidak ditemukan.", "data": None}), 404

            if current_user.role == "mahasiswa":
                if current_user.id != owner_id:
                    return jsonify({"success": False, "message": "Akses ditolak: Anda hanya dapat melihat foto milik sendiri.", "data": None}), 403
            elif current_user.role == "fasil":
                from .services.fasil_scope_service import get_fasil_building_ids
                owner = db.session.get(User, owner_id)
                owner_gedung_id = owner.kamar_ref.gedung_id if (owner and owner.kamar_ref) else None
                allowed_gedung_ids = get_fasil_building_ids(current_user.id)
                if not owner_gedung_id or owner_gedung_id not in allowed_gedung_ids:
                    return jsonify({"success": False, "message": "Akses ditolak: Foto ini bukan milik mahasiswa gedung binaan Anda.", "data": None}), 403
            else:
                return jsonify({"success": False, "message": "Akses ditolak.", "data": None}), 403
        else:
            return jsonify({"success": False, "message": "Akses ditolak.", "data": None}), 403

        upload_root = os.path.realpath(app.config['UPLOAD_FOLDER'])
        abs_path = os.path.realpath(os.path.join(upload_root, normalized))
        if not abs_path.startswith(upload_root + os.sep) or not os.path.isfile(abs_path):
            return jsonify({"success": False, "message": "Berkas tidak ditemukan.", "data": None}), 404

        resp = send_file(abs_path, conditional=True)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "private, max-age=300"
        return resp

    # Standard JSON error handler untuk payload terlalu besar
    @app.errorhandler(413)
    def handle_request_entity_too_large(_err):
        return jsonify({
            "success": False,
            "message": "Ukuran berkas yang diunggah melebihi batas maksimal server (16 MB).",
            "data": None,
        }), 413

    # Root route for API health check
    @app.route('/')
    def index():
        return {"status": "success", "message": "SIMAS Asrama UNAND API is running."}

    return app
