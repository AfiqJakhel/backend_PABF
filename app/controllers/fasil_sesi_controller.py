"""
Controller untuk Manajemen Sesi Absensi / Jadwal Kegiatan.
- Role `fasil`: terkunci ketat pada gedung binaannya (anti-IDOR lintas gedung).
  Kegiatan global buatan Admin dapat dilihat tetapi TIDAK dapat diubah/ditutup/dihapus oleh fasilitator.
- Role `admin`: akses global seluruh gedung; dapat membuat kegiatan global (`gedung_id=None`)
  maupun kegiatan khusus gedung tertentu (`gedung_id=<id>`).
"""

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity
from app.core.extensions import db
from app.models.gedung import Gedung
from app.repositories.sesi_absensi_repository import SesiAbsensiRepository
from app.schemas.fasil_schemas import validate_buat_sesi, validate_update_sesi
from app.services.fasil_scope_service import (
    get_all_buildings_summary,
    resolve_building_scope,
    validate_sesi_in_building,
)
from app.services.fasil_service import SesiAbsensiService
from app.utils.timezone import now_wib_naive


def buat_sesi():
    """POST /api/fasil/sesi — Buat sesi absensi / jadwal kegiatan baru."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    errors, parsed = validate_buat_sesi(data)
    if errors:
        return jsonify({
            "success": False,
            "message": errors[0],
            "errors": errors,
            "data": None
        }), 422

    if is_admin:
        target_gid = parsed.get("gedung_id", gedung.id if gedung else None)
        if target_gid is not None and not db.session.get(Gedung, target_gid):
            return jsonify({
                "success": False,
                "message": f"Gedung dengan ID {target_gid} tidak ditemukan.",
                "data": None
            }), 404
        parsed["gedung_id"] = target_gid
    else:
        # Anti-spoofing: fasilitator selalu terkunci ke gedung binaannya
        parsed["gedung_id"] = gedung.id

    creator_id = int(get_jwt_identity())
    sesi_data = SesiAbsensiService.buat_sesi(parsed, creator_id)
    return jsonify({
        "success": True,
        "message": "Jadwal kegiatan berhasil dibuat.",
        "data": sesi_data
    }), 201


def get_daftar_sesi():
    """GET /api/fasil/sesi — Daftar jadwal kegiatan/sesi (scoped per gedung untuk fasil, global untuk admin)."""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = min(max(1, request.args.get("per_page", 15, type=int) or 15), 50)
    status = request.args.get("status")
    tipe_sesi = request.args.get("tipe_sesi")
    tanggal = request.args.get("tanggal")

    target_gid = gedung.id if gedung else None
    result = SesiAbsensiService.get_daftar_sesi(
        page, per_page, status, tipe_sesi, tanggal,
        gedung_id=target_gid,
        include_global=not is_admin,  # Fasil dapat melihat kegiatan gedungnya + kegiatan global admin
    )

    if "error" in result:
        return jsonify({"success": False, "message": result["error"], "data": None}), 400

    result["server_time"] = now_wib_naive().isoformat()
    result["is_admin"] = is_admin
    result["gedung_id"] = target_gid
    result["nama_gedung"] = gedung.nama_gedung if gedung else "Semua Gedung Asrama"
    if is_admin:
        result["daftar_gedung"] = get_all_buildings_summary()
    return jsonify({"success": True, "message": "Daftar sesi berhasil diambil.", "data": result}), 200


def get_sesi_aktif():
    """GET /api/fasil/sesi/aktif — Ambil sesi aktif saat ini (WIB, scoped)."""
    gedung, _is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    target_gid = gedung.id if gedung else None
    data = SesiAbsensiService.get_sesi_aktif(gedung_id=target_gid, include_global=True)
    return jsonify({
        "success": True,
        "message": f"Ditemukan {len(data)} sesi aktif.",
        "data": data
    }), 200


def get_detail_sesi(sesi_id: int):
    """GET /api/fasil/sesi/<sesi_id> — Detail satu sesi (dengan anti-IDOR gedung)."""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    sesi = SesiAbsensiRepository.get_by_id(sesi_id)
    if not sesi:
        return jsonify({"success": False, "message": "Sesi tidak ditemukan.", "data": None}), 404

    if not is_admin and sesi.gedung_id is not None and sesi.gedung_id != gedung.id:
        return jsonify({"success": False, "message": "Akses ditolak: Jadwal kegiatan ini milik gedung lain.", "data": None}), 403

    return jsonify({"success": True, "message": "Detail sesi berhasil diambil.", "data": sesi.to_dict()}), 200


def update_sesi(sesi_id: int):
    """PUT /api/fasil/sesi/<sesi_id> — Update sesi (anti-IDOR gedung)."""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    current_uid = int(get_jwt_identity())
    sesi, err_msg, status_code = validate_sesi_in_building(
        sesi_id, None if is_admin else gedung.id, fasil_user_id=current_uid
    )
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    errors, parsed = validate_update_sesi(data)
    if errors:
        return jsonify({
            "success": False,
            "message": errors[0],
            "errors": errors,
            "data": None
        }), 422

    # Cek relasi waktu_selesai terhadap waktu_mulai eksisting jika salah satu saja yang diubah
    eff_mulai = parsed.get("waktu_mulai", sesi.waktu_mulai)
    eff_selesai = parsed.get("waktu_selesai", sesi.waktu_selesai)
    if eff_mulai and eff_selesai and eff_selesai <= eff_mulai:
        return jsonify({
            "success": False,
            "message": "'waktu_selesai' harus lebih besar dari 'waktu_mulai'.",
            "data": None
        }), 422

    if not is_admin:
        parsed.pop("gedung_id", None)
    elif "gedung_id" in parsed and parsed["gedung_id"] is not None:
        if not db.session.get(Gedung, parsed["gedung_id"]):
            return jsonify({
                "success": False,
                "message": f"Gedung dengan ID {parsed['gedung_id']} tidak ditemukan.",
                "data": None
            }), 404

    updated = SesiAbsensiRepository.update(sesi, parsed)
    return jsonify({"success": True, "message": "Sesi berhasil diperbarui.", "data": updated.to_dict()}), 200


def tutup_sesi(sesi_id: int):
    """PATCH /api/fasil/sesi/<sesi_id>/tutup — Tutup sesi secara manual (anti-IDOR gedung)."""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    current_uid = int(get_jwt_identity())
    sesi, err_msg, status_code = validate_sesi_in_building(
        sesi_id, None if is_admin else gedung.id, fasil_user_id=current_uid
    )
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    if sesi.status == 'ditutup':
        return jsonify({"success": False, "message": "Sesi ini sudah ditutup sebelumnya.", "data": None}), 409

    updated = SesiAbsensiRepository.update(sesi, {"status": "ditutup"})
    return jsonify({"success": True, "message": "Sesi berhasil ditutup.", "data": updated.to_dict()}), 200


def hapus_sesi(sesi_id: int):
    """DELETE /api/fasil/sesi/<sesi_id> — Hapus jadwal kegiatan (anti-IDOR gedung)."""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    current_uid = int(get_jwt_identity())
    sesi, err_msg, status_code = validate_sesi_in_building(
        sesi_id, None if is_admin else gedung.id, fasil_user_id=current_uid
    )
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    SesiAbsensiRepository.delete(sesi)
    return jsonify({"success": True, "message": "Jadwal kegiatan berhasil dihapus.", "data": None}), 200
