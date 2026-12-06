"""
Controller untuk Manajemen Polygon Area Absensi.
- Role `fasil`: hanya berhak mengelola polygon gedung binaannya sendiri.
  Area milik gedung lain maupun area global Admin (`gedung_id IS NULL`) ditolak 403 (Anti-IDOR).
- Role `admin`: akses global seluruh gedung (+ filter opsional `?gedung_id=<id>`),
  serta dapat membuat/mengubah polygon global (`gedung_id=None`) maupun per gedung tertentu.
"""

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity
from app.core.extensions import db
from app.models.gedung import Gedung
from app.repositories.area_absensi_repository import AreaAbsensiRepository
from app.schemas.area_absensi_schemas import validate_buat_area, validate_update_area
from app.services.fasil_scope_service import (
    get_all_buildings_summary,
    resolve_building_scope,
    validate_area_in_building,
)


def get_polygon_fasil():
    """GET /api/fasil/polygon[?gedung_id=<id>]"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    aktif_only = request.args.get("aktif", "").lower() == "true"
    if gedung is not None:
        areas = AreaAbsensiRepository.get_by_gedung(gedung.id, aktif_only=aktif_only)
        label = gedung.nama_gedung
    else:
        areas = AreaAbsensiRepository.get_all(aktif_only=aktif_only)
        label = "Semua Gedung Asrama"

    resp_data = {
        "is_admin": is_admin,
        "gedung_id": gedung.id if gedung else None,
        "nama_gedung": label,
        "areas": [a.to_dict() for a in areas],
    }
    if is_admin:
        resp_data["daftar_gedung"] = get_all_buildings_summary()

    return jsonify({
        "success": True,
        "message": f"Daftar area polygon {label} berhasil dimuat.",
        "data": resp_data,
    }), 200


def buat_polygon_fasil():
    """POST /api/fasil/polygon"""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    errors, parsed = validate_buat_area(data)
    if errors:
        return jsonify({
            "success": False, "message": "Validasi gagal.",
            "errors": errors, "data": None,
        }), 422

    creator_id = int(get_jwt_identity())
    parsed["dibuat_oleh"] = creator_id

    if is_admin:
        target_gid = parsed.get("gedung_id", gedung.id if gedung else None)
        if target_gid is not None and not db.session.get(Gedung, target_gid):
            return jsonify({
                "success": False,
                "message": f"Gedung dengan ID {target_gid} tidak ditemukan.",
                "data": None,
            }), 404
        parsed["gedung_id"] = target_gid
        label = db.session.get(Gedung, target_gid).nama_gedung if target_gid else "Semua Gedung (Global)"
    else:
        parsed["gedung_id"] = gedung.id
        label = gedung.nama_gedung

    area = AreaAbsensiRepository.create(parsed)

    return jsonify({
        "success": True,
        "message": f"Area polygon '{area.nama}' untuk {label} berhasil dibuat.",
        "data": area.to_dict(),
    }), 201


def update_polygon_fasil(area_id: int):
    """PUT /api/fasil/polygon/<area_id>"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    area, err_msg, status_code = validate_area_in_building(area_id, None if is_admin else gedung.id)
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    errors, parsed = validate_update_area(data)
    if errors:
        return jsonify({
            "success": False, "message": "Validasi gagal.",
            "errors": errors, "data": None,
        }), 422

    if not is_admin:
        parsed.pop("gedung_id", None)
    elif "gedung_id" in parsed and parsed["gedung_id"] is not None:
        if not db.session.get(Gedung, parsed["gedung_id"]):
            return jsonify({
                "success": False,
                "message": f"Gedung dengan ID {parsed['gedung_id']} tidak ditemukan.",
                "data": None,
            }), 404

    updated = AreaAbsensiRepository.update(area, parsed)

    return jsonify({
        "success": True,
        "message": f"Area polygon '{updated.nama}' berhasil diperbarui.",
        "data": updated.to_dict(),
    }), 200


def hapus_polygon_fasil(area_id: int):
    """DELETE /api/fasil/polygon/<area_id>"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    area, err_msg, status_code = validate_area_in_building(area_id, None if is_admin else gedung.id)
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    nama_area = area.nama
    label = area.gedung.nama_gedung if area.gedung else "Global"
    AreaAbsensiRepository.delete(area)

    return jsonify({
        "success": True,
        "message": f"Area polygon '{nama_area}' ({label}) berhasil dihapus.",
        "data": None,
    }), 200


def toggle_active_polygon_fasil(area_id: int):
    """PATCH /api/fasil/polygon/<area_id>/toggle"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    area, err_msg, status_code = validate_area_in_building(area_id, None if is_admin else gedung.id)
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    updated = AreaAbsensiRepository.toggle_active(area)

    return jsonify({
        "success": True,
        "message": f"Status area polygon '{updated.nama}' berhasil diubah menjadi {'Aktif' if updated.is_active else 'Nonaktif'}.",
        "data": updated.to_dict(),
    }), 200
