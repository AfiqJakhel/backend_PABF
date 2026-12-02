import os
from flask import Blueprint, jsonify, current_app, send_from_directory
from flask_jwt_extended import jwt_required, get_jwt_identity, get_jwt
from app.core.extensions import db
from app.models.presensi import Presensi
from app.services.fasil_scope_service import get_fasil_assigned_building

presensi_bp = Blueprint("presensi", __name__)


@presensi_bp.route("/<int:presensi_id>/foto", methods=["GET"])
@jwt_required()
def get_presensi_foto(presensi_id: int):
    """Mengunduh foto wajah presensi secara privat dengan object-level authorization."""
    presensi = db.session.get(Presensi, presensi_id)
    if not presensi or not presensi.foto_wajah:
        return jsonify({"success": False, "message": "Foto presensi tidak ditemukan.", "data": None}), 404

    user_id = int(get_jwt_identity())
    role = get_jwt().get("role", "")

    authorized = False
    if role == "admin":
        authorized = True
    elif role == "mahasiswa" and presensi.user_id == user_id:
        authorized = True
    elif role == "fasil":
        gedung, _ = get_fasil_assigned_building(user_id)
        if gedung and presensi.gedung_id == gedung.id:
            authorized = True

    if not authorized:
        return jsonify({"success": False, "message": "Foto presensi tidak ditemukan.", "data": None}), 404

    folder = current_app.config.get("ABSENSI_UPLOAD_FOLDER")
    rel_path = presensi.foto_wajah.lstrip("/\\")
    if rel_path.startswith("absensi/"):
        rel_path = rel_path[len("absensi/"):]
    abs_path = os.path.realpath(os.path.join(folder, rel_path)) if folder else ""
    if not folder or not abs_path.startswith(os.path.realpath(folder)) or not os.path.isfile(abs_path):
        return jsonify({"success": False, "message": "File foto tidak ditemukan.", "data": None}), 404

    response = send_from_directory(os.path.dirname(abs_path), os.path.basename(abs_path))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
