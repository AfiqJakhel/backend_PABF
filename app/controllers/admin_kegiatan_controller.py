"""
Controller khusus Administrator untuk Manajemen Kegiatan Global Asrama.
Semua endpoint diproteksi `admin_required` pada admin_routes.py.

Aturan domain:
  - Setiap kegiatan yang dibuat Admin selalu memiliki `tipe_sesi = 'kegiatan'`
    dan `gedung_id = None` (GLOBAL) sehingga otomatis masuk dan dapat diabsen
    oleh seluruh mahasiswa di semua 6 gedung asrama tanpa batasan per gedung.
"""

from datetime import date
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity
from sqlalchemy import func

from app.core.extensions import db
from app.models.presensi import Presensi
from app.models.sesi_absensi import SesiAbsensi
from app.repositories.sesi_absensi_repository import SesiAbsensiRepository
from app.schemas.fasil_schemas import validate_buat_sesi, validate_update_sesi
from app.services.fasil_service import SesiAbsensiService
from app.utils.timezone import now_wib_naive


def _serialize_global_kegiatan(sesi: SesiAbsensi, hadir_by_date: dict | None = None) -> dict:
    payload = sesi.to_dict()
    payload["cakupan"] = "global"
    payload["nama_gedung"] = "Seluruh Gedung Asrama (Global)"
    if hadir_by_date is not None and sesi.tanggal:
        payload["total_hadir"] = int(hadir_by_date.get(sesi.tanggal, 0))
    else:
        payload["total_hadir"] = 0
    return payload


def get_daftar_kegiatan_admin():
    """GET /api/admin/kegiatan — Daftar kegiatan global buatan Admin (gedung_id IS NULL)."""
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = min(max(1, request.args.get("per_page", 50, type=int) or 50), 100)
    status = request.args.get("status")
    tanggal_str = request.args.get("tanggal")

    query = SesiAbsensi.query.filter(
        SesiAbsensi.tipe_sesi == "kegiatan",
        SesiAbsensi.gedung_id.is_(None),
    )

    if status:
        query = query.filter(SesiAbsensi.status == status)

    if tanggal_str:
        try:
            parsed_date = date.fromisoformat(tanggal_str)
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Format tanggal tidak valid. Gunakan YYYY-MM-DD.",
                "data": None,
            }), 400
        query = query.filter(SesiAbsensi.tanggal == parsed_date)

    pagination = query.order_by(
        SesiAbsensi.tanggal.desc(), SesiAbsensi.waktu_mulai.desc()
    ).paginate(page=page, per_page=per_page, error_out=False)

    # Hitung total peserta presensi sesi kegiatan per tanggal lintas seluruh gedung
    dates = {s.tanggal for s in pagination.items if s.tanggal}
    hadir_by_date = {}
    if dates:
        rows = (
            db.session.query(Presensi.tanggal, func.count(Presensi.id))
            .filter(
                Presensi.sesi == "kegiatan",
                Presensi.tanggal.in_(dates),
                Presensi.status.in_(["hadir", "terlambat"]),
            )
            .group_by(Presensi.tanggal)
            .all()
        )
        hadir_by_date = {row[0]: int(row[1]) for row in rows}

    return jsonify({
        "success": True,
        "message": "Daftar kegiatan global berhasil diambil.",
        "data": {
            "items": [_serialize_global_kegiatan(s, hadir_by_date) for s in pagination.items],
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
            "per_page": pagination.per_page,
            "server_time": now_wib_naive().isoformat(),
        },
    }), 200


def buat_kegiatan_admin():
    """POST /api/admin/kegiatan — Buat kegiatan global baru untuk seluruh mahasiswa semua gedung."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    # Paksa tipe_sesi = 'kegiatan' dan gedung_id = None (Global)
    payload = dict(data)
    payload["tipe_sesi"] = "kegiatan"
    payload.pop("gedung_id", None)

    errors, parsed = validate_buat_sesi(payload)
    if errors:
        return jsonify({
            "success": False,
            "message": errors[0],
            "errors": errors,
            "data": None,
        }), 422

    parsed["tipe_sesi"] = "kegiatan"
    parsed["gedung_id"] = None

    admin_id = int(get_jwt_identity())
    sesi_data = SesiAbsensiService.buat_sesi(parsed, admin_id)
    sesi_data["cakupan"] = "global"
    sesi_data["nama_gedung"] = "Seluruh Gedung Asrama (Global)"
    sesi_data["total_hadir"] = 0

    return jsonify({
        "success": True,
        "message": "Kegiatan global berhasil dibuat dan otomatis berlaku untuk seluruh mahasiswa semua gedung.",
        "data": sesi_data,
    }), 201


def get_detail_kegiatan_admin(kegiatan_id: int):
    """GET /api/admin/kegiatan/<kegiatan_id> — Detail kegiatan global."""
    sesi = SesiAbsensiRepository.get_by_id(kegiatan_id)
    if not sesi or sesi.tipe_sesi != "kegiatan" or sesi.gedung_id is not None:
        return jsonify({"success": False, "message": "Kegiatan global tidak ditemukan.", "data": None}), 404

    hadir_count = (
        db.session.query(func.count(Presensi.id))
        .filter(
            Presensi.sesi == "kegiatan",
            Presensi.tanggal == sesi.tanggal,
            Presensi.status.in_(["hadir", "terlambat"]),
        )
        .scalar()
        or 0
    )

    return jsonify({
        "success": True,
        "message": "Detail kegiatan global berhasil diambil.",
        "data": _serialize_global_kegiatan(sesi, {sesi.tanggal: hadir_count}),
    }), 200


def update_kegiatan_admin(kegiatan_id: int):
    """PUT /api/admin/kegiatan/<kegiatan_id> — Perbarui kegiatan global."""
    sesi = SesiAbsensiRepository.get_by_id(kegiatan_id)
    if not sesi or sesi.tipe_sesi != "kegiatan" or sesi.gedung_id is not None:
        return jsonify({"success": False, "message": "Kegiatan global tidak ditemukan.", "data": None}), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    payload = dict(data)
    payload.pop("gedung_id", None)

    errors, parsed = validate_update_sesi(payload)
    if errors:
        return jsonify({
            "success": False,
            "message": errors[0],
            "errors": errors,
            "data": None,
        }), 422

    eff_mulai = parsed.get("waktu_mulai", sesi.waktu_mulai)
    eff_selesai = parsed.get("waktu_selesai", sesi.waktu_selesai)
    if eff_mulai and eff_selesai and eff_selesai <= eff_mulai:
        return jsonify({
            "success": False,
            "message": "'waktu_selesai' harus lebih besar dari 'waktu_mulai'.",
            "data": None,
        }), 422

    parsed["gedung_id"] = None
    updated = SesiAbsensiRepository.update(sesi, parsed)
    return jsonify({
        "success": True,
        "message": "Kegiatan global berhasil diperbarui.",
        "data": _serialize_global_kegiatan(updated),
    }), 200


def tutup_kegiatan_admin(kegiatan_id: int):
    """PATCH /api/admin/kegiatan/<kegiatan_id>/tutup — Tutup kegiatan global secara manual."""
    sesi = SesiAbsensiRepository.get_by_id(kegiatan_id)
    if not sesi or sesi.tipe_sesi != "kegiatan" or sesi.gedung_id is not None:
        return jsonify({"success": False, "message": "Kegiatan global tidak ditemukan.", "data": None}), 404

    if sesi.status == "ditutup":
        return jsonify({"success": False, "message": "Kegiatan ini sudah ditutup sebelumnya.", "data": None}), 409

    updated = SesiAbsensiRepository.update(sesi, {"status": "ditutup"})
    return jsonify({
        "success": True,
        "message": "Kegiatan global berhasil ditutup.",
        "data": _serialize_global_kegiatan(updated),
    }), 200


def hapus_kegiatan_admin(kegiatan_id: int):
    """DELETE /api/admin/kegiatan/<kegiatan_id> — Hapus kegiatan global."""
    sesi = SesiAbsensiRepository.get_by_id(kegiatan_id)
    if not sesi or sesi.tipe_sesi != "kegiatan" or sesi.gedung_id is not None:
        return jsonify({"success": False, "message": "Kegiatan global tidak ditemukan.", "data": None}), 404

    SesiAbsensiRepository.delete(sesi)
    return jsonify({
        "success": True,
        "message": "Kegiatan global berhasil dihapus.",
        "data": None,
    }), 200
