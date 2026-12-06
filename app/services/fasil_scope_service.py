"""
Centralized Building-Level Scope and Authorization Service for Facilitators & Admins.

Aturan ketat:
  - role == 'fasil' : TERKUNCI pada gedung binaannya (cek tabel fasilitator_gedung + fallback gedung.user_id).
                      Semua query param/body gedung_id dari klien DIABAIKAN (anti-spoofing).
  - role == 'admin' : AKSES GLOBAL ke seluruh gedung asrama, dengan filter opsional `?gedung_id=<id>`.
                      Jika `gedung_id` tidak dipilih pada mode baca, mengembalikan `gedung=None` (agregat semua gedung).
"""

from typing import List, Optional, Tuple
from flask import Response, jsonify, request
from flask_jwt_extended import get_jwt_identity
from app.core.extensions import db
from app.models.area_absensi import AreaAbsensi
from app.models.fasilitator_gedung import FasilitatorGedung
from app.models.gedung import Gedung
from app.models.kamar import Kamar
from app.models.presensi import Presensi
from app.models.sesi_absensi import SesiAbsensi
from app.models.user import User


def get_all_buildings_summary() -> list[dict]:
    """Kembalikan daftar ringkas seluruh gedung (untuk selector dropdown Admin di frontend)."""
    gedungs = Gedung.query.order_by(Gedung.nama_gedung.asc()).all()
    return [
        {
            "id": g.id,
            "nama_gedung": g.nama_gedung,
            "jenis_penghuni": getattr(g, "jenis_penghuni", "L"),
        }
        for g in gedungs
    ]


def get_fasil_building_ids(fasil_id: int) -> List[int]:
    """
    Kembalikan daftar ID gedung binaan fasilitator dari tabel M2M `fasilitator_gedung`
    digabung fallback legacy `gedung.user_id` (sinkron dengan FasilitatorGedungRepository).
    """
    ids = {
        row.gedung_id
        for row in FasilitatorGedung.query.filter_by(fasilitator_id=fasil_id).all()
    }
    for g in Gedung.query.filter_by(user_id=fasil_id).all():
        ids.add(g.id)
    return sorted(ids)


def get_fasil_assigned_building(fasil_id: int) -> Tuple[Optional[Gedung], Optional[str]]:
    """
    Resolve gedung utama milik fasilitator (cek `gedung.user_id` lalu `fasilitator_gedung`).
    Returns: (gedung, error_message)
    """
    fasil = db.session.get(User, fasil_id)
    if not fasil or fasil.role not in ("fasil", "admin"):
        return None, "Pengguna bukan fasilitator atau admin yang valid."

    gedung = Gedung.query.filter_by(user_id=fasil_id).first()
    if not gedung:
        fg = FasilitatorGedung.query.filter_by(fasilitator_id=fasil_id).first()
        if fg:
            gedung = db.session.get(Gedung, fg.gedung_id)

    if not gedung:
        return None, "Fasilitator belum ditugaskan ke gedung asrama manapun. Hubungi administrator."

    return gedung, None


def resolve_building_scope(
    require_building_for_admin: bool = False,
    body_gedung_id=None,
) -> Tuple[Optional[Gedung], bool, Optional[Response], Optional[int]]:
    """
    Resolve cakupan gedung untuk request Fasilitator atau Admin.

    Returns:
        (gedung, is_admin, error_response, status_code)
        - Untuk `fasil`: `gedung` selalu terisi (1 gedung binaan), `is_admin=False`.
        - Untuk `admin`:
            - Jika `gedung_id` diberikan (dari `body_gedung_id`, query param `?gedung_id=`, atau form `gedung_id`):
              mengembalikan `Gedung` tersebut (atau 404/422 jika invalid).
            - Jika tidak diberikan & `require_building_for_admin=False`: `gedung=None` (SEMUA GEDUNG).
            - Jika tidak diberikan & `require_building_for_admin=True`: error 422 agar admin memilih gedung.
    """
    try:
        current_user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, False, jsonify({
            "success": False,
            "message": "Identitas pengguna tidak valid pada token JWT.",
            "data": None,
        }), 401

    user = db.session.get(User, current_user_id)
    if not user or user.role not in ("fasil", "admin"):
        return None, False, jsonify({
            "success": False,
            "message": "Akses ditolak. Endpoint ini hanya untuk Fasilitator atau Admin.",
            "data": None,
        }), 403

    if user.role == "admin":
        raw_gid = body_gedung_id
        if raw_gid is None:
            raw_gid = request.args.get("gedung_id")
        if raw_gid is None and request.form:
            raw_gid = request.form.get("gedung_id")

        if raw_gid is not None and str(raw_gid).strip() not in ("", "all", "semua"):
            if isinstance(raw_gid, bool):
                return None, True, jsonify({
                    "success": False,
                    "message": "'gedung_id' harus berupa integer.",
                    "data": None,
                }), 422
            try:
                gid = int(raw_gid)
            except (ValueError, TypeError):
                return None, True, jsonify({
                    "success": False,
                    "message": "'gedung_id' harus berupa integer yang valid.",
                    "data": None,
                }), 422

            gedung = db.session.get(Gedung, gid)
            if not gedung:
                return None, True, jsonify({
                    "success": False,
                    "message": f"Gedung dengan ID {gid} tidak ditemukan.",
                    "data": None,
                }), 404
            return gedung, True, None, None

        if require_building_for_admin:
            return None, True, jsonify({
                "success": False,
                "message": "Administrator wajib memilih gedung tujuan (gedung_id) untuk operasi ini.",
                "data": None,
            }), 422

        return None, True, None, None

    # Role fasilitator: abaikan input gedung_id dari klien (anti-spoofing)
    gedung, err_msg = get_fasil_assigned_building(current_user_id)
    if err_msg:
        return None, False, jsonify({
            "success": False,
            "message": err_msg,
            "data": None,
        }), 403

    return gedung, False, None, None


def resolve_fasil_building() -> Tuple[Optional[Gedung], Optional[Response], Optional[int]]:
    """Backward-compatible wrapper untuk resolve gedung fasilitator."""
    gedung, _is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=True)
    return gedung, err_resp, code


# ─── IDOR & Scope Validation Helpers ─────────────────────────────────────────

def validate_student_in_building(
    student_id: int, gedung_id: Optional[int]
) -> Tuple[Optional[User], Optional[str], Optional[int]]:
    """
    Validates that the student exists. Jika `gedung_id` diberikan (fasilitator / filter admin),
    memastikan mahasiswa berada pada kamar di dalam gedung tersebut.
    """
    student = User.query.filter_by(id=student_id, role="mahasiswa").first()
    if not student:
        return None, f"Mahasiswa dengan ID {student_id} tidak ditemukan.", 404

    if gedung_id is None:
        return student, None, None

    if not student.kamar_ref:
        return None, f"Mahasiswa {student.nama} belum ditempatkan pada kamar manapun.", 422

    if student.kamar_ref.gedung_id != gedung_id:
        return None, "Akses ditolak: Mahasiswa ini terdaftar di gedung lain (Pelanggaran batas gedung).", 403

    return student, None, None


def validate_kamar_in_building(
    kamar_id: int, gedung_id: Optional[int]
) -> Tuple[Optional[Kamar], Optional[str], Optional[int]]:
    """Validates that the room exists and belongs to `gedung_id` (jika diset)."""
    if gedung_id is None:
        kamar = db.session.get(Kamar, kamar_id)
        if not kamar:
            return None, f"Kamar dengan ID {kamar_id} tidak ditemukan.", 404
        return kamar, None, None

    kamar = Kamar.query.filter_by(id=kamar_id, gedung_id=gedung_id).first()
    if not kamar:
        return None, f"Kamar dengan ID {kamar_id} tidak ditemukan pada gedung binaan Anda.", 404

    return kamar, None, None


def validate_presensi_in_building(
    presensi_id: int, gedung_id: Optional[int]
) -> Tuple[Optional[Presensi], Optional[str], Optional[int]]:
    """
    Validates that the attendance record exists and belongs to `gedung_id` (jika diset).
    Memperbaiki bug AttributeError sebelumnya (`presensi.mahasiswa` -> `presensi.user`).
    """
    presensi = db.session.get(Presensi, presensi_id)
    if not presensi:
        return None, f"Data presensi dengan ID {presensi_id} tidak ditemukan.", 404

    if gedung_id is None:
        return presensi, None, None

    if presensi.gedung_id is not None:
        if presensi.gedung_id != gedung_id:
            return None, "Akses ditolak: Data presensi ini bukan milik gedung binaan Anda.", 403
        return presensi, None, None

    # Fallback ke gedung kamar mahasiswa (relasi backref adalah `user`, bukan `mahasiswa`)
    if presensi.user and presensi.user.kamar_ref:
        if presensi.user.kamar_ref.gedung_id != gedung_id:
            return None, "Akses ditolak: Data presensi ini milik mahasiswa gedung lain.", 403
        return presensi, None, None

    return None, "Akses ditolak: Data presensi tidak memiliki relasi gedung yang valid.", 403


def validate_area_in_building(
    area_id: int, gedung_id: Optional[int]
) -> Tuple[Optional[AreaAbsensi], Optional[str], Optional[int]]:
    """
    Validates that the attendance polygon exists and belongs to `gedung_id`.
    Menutup celah IDOR: jika `gedung_id` diberikan (fasilitator), area global milik Admin
    (`area.gedung_id IS NULL`) DITOLAK dengan HTTP 403!
    """
    area = db.session.get(AreaAbsensi, area_id)
    if not area:
        return None, f"Area absensi dengan ID {area_id} tidak ditemukan.", 404

    if gedung_id is None:
        return area, None, None

    if area.gedung_id is None:
        return None, "Akses ditolak: Area absensi global hanya dapat dikelola oleh Administrator.", 403

    if area.gedung_id != gedung_id:
        return None, "Akses ditolak: Area absensi polygon ini milik gedung lain.", 403

    return area, None, None


def validate_sesi_in_building(
    sesi_id: int, gedung_id: Optional[int], fasil_user_id: Optional[int] = None
) -> Tuple[Optional[SesiAbsensi], Optional[str], Optional[int]]:
    """
    Validates that a session/activity (`kegiatan`) exists and may be accessed/mutated.
    - Admin (`gedung_id is None`): boleh mengelola seluruh kegiatan (global maupun per gedung).
    - Fasilitator (`gedung_id` int): hanya boleh mengelola kegiatan milik gedung binaannya sendiri.
    """
    sesi = db.session.get(SesiAbsensi, sesi_id)
    if not sesi:
        return None, "Sesi absensi tidak ditemukan.", 404

    if gedung_id is None:
        return sesi, None, None

    if sesi.gedung_id is not None:
        if sesi.gedung_id != gedung_id:
            return None, "Akses ditolak: Jadwal kegiatan ini milik gedung lain.", 403
        return sesi, None, None

    # Jika record lama belum punya gedung_id: cek kepemilikan pembuat (tolak global admin)
    if fasil_user_id is not None and sesi.dibuat_oleh == fasil_user_id:
        return sesi, None, None

    return None, "Akses ditolak: Jadwal kegiatan global hanya dapat diubah oleh Administrator.", 403
