"""
Controller khusus Administrator untuk Manajemen Fasilitator & Penugasan Gedung Asrama.
Semua endpoint diproteksi `admin_required` pada admin_routes.py.

Sinkronisasi penugasan gedung dilakukan secara atomik pada dua sumber data:
  1. `gedung.user_id` (relasi 1-to-1 aktif untuk operasional gedung)
  2. `fasilitator_gedung` (tabel relasi penugasan untuk modul perizinan & scope)
"""

from flask import jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.core.extensions import db
from app.models.fasilitator_gedung import FasilitatorGedung
from app.models.gedung import Gedung
from app.models.kamar import Kamar
from app.models.user import User


def _clean_str(val) -> str:
    return val.strip() if isinstance(val, str) else ""


def _parse_optional_gedung_id(raw_val):
    """Parse gedung_id opsional. Mengembalikan (parsed_int_or_none, error_message)."""
    if raw_val is None or raw_val == "":
        return None, None
    if isinstance(raw_val, bool):
        return None, "gedung_id harus berupa angka ID gedung yang valid."
    try:
        gid = int(raw_val)
        if gid <= 0:
            raise ValueError()
        return gid, None
    except (TypeError, ValueError):
        return None, "gedung_id harus berupa angka ID gedung yang valid."


def _get_fasil_gedung(fasil_id: int) -> Gedung | None:
    """Resolve gedung binaan aktif milik fasilitator (cek gedung.user_id lalu fasilitator_gedung)."""
    gedung = Gedung.query.filter_by(user_id=fasil_id).first()
    if gedung:
        return gedung
    link = FasilitatorGedung.query.filter_by(fasilitator_id=fasil_id).first()
    if link:
        return db.session.get(Gedung, link.gedung_id)
    return None


def _serialize_fasilitator(user: User) -> dict:
    gedung = _get_fasil_gedung(user.id)
    return {
        "id": user.id,
        "nim": user.nim,
        "nama": user.nama,
        "nama_panggilan": user.nama_panggilan,
        "email": user.email,
        "asal": user.asal,
        "jekel": user.jekel,
        "role": user.role,
        "gedung_id": gedung.id if gedung else None,
        "nama_gedung": gedung.nama_gedung if gedung else None,
        "jenis_penghuni": gedung.jenis_penghuni if gedung else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
    }


def _assign_fasilitator_to_gedung(
    fasil: User, target_gedung_id: int | None, force_reassign: bool = False
) -> tuple[str | None, int | None]:
    """
    Menyinkronkan penugasan fasilitator pada `gedung.user_id` & `fasilitator_gedung`.
    Mengembalikan (error_message, http_status) jika gagal, atau (None, None) jika sukses.
    """
    # Jika melepas penugasan gedung
    if target_gedung_id is None:
        Gedung.query.filter_by(user_id=fasil.id).update({"user_id": None}, synchronize_session=False)
        FasilitatorGedung.query.filter_by(fasilitator_id=fasil.id).delete(synchronize_session=False)
        return None, None

    gedung = db.session.get(Gedung, target_gedung_id)
    if not gedung:
        return f"Gedung dengan ID {target_gedung_id} tidak ditemukan.", 404

    # Cek apakah gedung target sudah dipegang fasilitator lain
    current_owner_id = gedung.user_id
    if not current_owner_id:
        existing_link = FasilitatorGedung.query.filter_by(gedung_id=gedung.id).first()
        if existing_link:
            current_owner_id = existing_link.fasilitator_id

    if current_owner_id and current_owner_id != fasil.id:
        if not force_reassign:
            owner_user = db.session.get(User, current_owner_id)
            owner_name = owner_user.nama if owner_user else f"ID {current_owner_id}"
            return (
                f"{gedung.nama_gedung} saat ini sudah dikelola oleh {owner_name}. "
                "Aktifkan opsi pindahkan penugasan jika ingin menggantinya."
            ), 409
        # Kosongkan link lama pada gedung target
        FasilitatorGedung.query.filter_by(gedung_id=gedung.id).delete(synchronize_session=False)

    # Lepas gedung lama yang sebelumnya dipegang fasilitator ini (1 fasilitator = 1 gedung)
    Gedung.query.filter(Gedung.user_id == fasil.id, Gedung.id != gedung.id).update(
        {"user_id": None}, synchronize_session=False
    )
    FasilitatorGedung.query.filter_by(fasilitator_id=fasil.id).delete(synchronize_session=False)

    # Pasang penugasan baru secara sinkron
    gedung.user_id = fasil.id
    db.session.add(FasilitatorGedung(fasilitator_id=fasil.id, gedung_id=gedung.id))
    return None, None


def get_daftar_gedung():
    """GET /api/admin/gedung — Daftar seluruh gedung asrama beserta fasilitator & statistik dasar."""
    gedung_list = Gedung.query.order_by(Gedung.id.asc()).all()

    kamar_counts = dict(
        db.session.query(Kamar.gedung_id, func.count(Kamar.id)).group_by(Kamar.gedung_id).all()
    )
    mhs_counts = dict(
        db.session.query(Kamar.gedung_id, func.count(User.id))
        .join(User, User.kamar_id == Kamar.id)
        .filter(User.role == "mahasiswa")
        .group_by(Kamar.gedung_id)
        .all()
    )

    items = []
    for g in gedung_list:
        fasil_user = g.fasil
        if not fasil_user:
            link = FasilitatorGedung.query.filter_by(gedung_id=g.id).first()
            if link:
                fasil_user = db.session.get(User, link.fasilitator_id)

        items.append({
            "id": g.id,
            "nama_gedung": g.nama_gedung,
            "jenis_penghuni": g.jenis_penghuni,
            "total_kamar": int(kamar_counts.get(g.id, 0)),
            "total_penghuni": int(mhs_counts.get(g.id, 0)),
            "fasilitator": {
                "id": fasil_user.id,
                "nim": fasil_user.nim,
                "nama": fasil_user.nama,
                "email": fasil_user.email,
            } if fasil_user else None,
        })

    return jsonify({
        "success": True,
        "message": "Daftar gedung asrama berhasil diambil.",
        "data": {
            "total": len(items),
            "items": items,
        },
    }), 200


def get_daftar_fasilitator():
    """GET /api/admin/fasilitator — Daftar seluruh fasilitator asrama (dengan filter opsional)."""
    search = _clean_str(request.args.get("search"))
    gedung_id_param = request.args.get("gedung_id")

    query = User.query.filter_by(role="fasil")
    if search:
        like_q = f"%{search}%"
        query = query.filter(
            db.or_(
                User.nama.ilike(like_q),
                User.nim.ilike(like_q),
                User.email.ilike(like_q),
                User.nama_panggilan.ilike(like_q),
            )
        )

    users = query.order_by(User.id.asc()).all()
    items = [_serialize_fasilitator(u) for u in users]

    if gedung_id_param == "unassigned":
        items = [item for item in items if item["gedung_id"] is None]
    elif gedung_id_param:
        gid, err = _parse_optional_gedung_id(gedung_id_param)
        if err:
            return jsonify({"success": False, "message": err, "data": None}), 400
        items = [item for item in items if item["gedung_id"] == gid]

    return jsonify({
        "success": True,
        "message": "Daftar fasilitator berhasil diambil.",
        "data": {
            "total": len(items),
            "items": items,
        },
    }), 200


def tambah_fasilitator():
    """POST /api/admin/fasilitator — Tambah akun fasilitator baru dan (opsional) tugaskan ke gedung."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    nim = _clean_str(data.get("nim"))
    nama = _clean_str(data.get("nama"))
    password = _clean_str(data.get("password"))
    nama_panggilan = _clean_str(data.get("nama_panggilan")) or None
    email = _clean_str(data.get("email")).lower() or None
    asal = _clean_str(data.get("asal")) or None
    jekel = _clean_str(data.get("jekel")).upper() or None
    force_reassign = bool(data.get("force_reassign", False))

    if not nim:
        return jsonify({"success": False, "message": "Username / NIM fasilitator wajib diisi.", "data": None}), 422
    if len(nim) > 20:
        return jsonify({"success": False, "message": "Username / NIM maksimal 20 karakter.", "data": None}), 422
    if not nama:
        return jsonify({"success": False, "message": "Nama lengkap fasilitator wajib diisi.", "data": None}), 422
    if not password or len(password) < 6:
        return jsonify({"success": False, "message": "Kata sandi wajib diisi minimal 6 karakter.", "data": None}), 422
    if jekel and jekel not in ("L", "P"):
        return jsonify({"success": False, "message": "Jenis kelamin harus 'L' atau 'P'.", "data": None}), 422

    gedung_id, err = _parse_optional_gedung_id(data.get("gedung_id"))
    if err:
        return jsonify({"success": False, "message": err, "data": None}), 422

    if User.query.filter_by(nim=nim).first():
        return jsonify({"success": False, "message": f"Username / NIM '{nim}' sudah terdaftar.", "data": None}), 409
    if email and User.query.filter_by(email=email).first():
        return jsonify({"success": False, "message": f"Email '{email}' sudah digunakan pengguna lain.", "data": None}), 409

    try:
        fasil = User(
            nim=nim,
            nama=nama,
            nama_panggilan=nama_panggilan,
            email=email,
            asal=asal,
            jekel=jekel,
            role="fasil",  # Dipaksa 'fasil' di server (anti privilege escalation)
        )
        fasil.set_password(password)
        db.session.add(fasil)
        db.session.flush()

        if gedung_id is not None:
            assign_err, status_code = _assign_fasilitator_to_gedung(
                fasil, gedung_id, force_reassign=force_reassign
            )
            if assign_err:
                db.session.rollback()
                return jsonify({"success": False, "message": assign_err, "data": None}), status_code

        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Fasilitator '{fasil.nama}' berhasil ditambahkan.",
            "data": _serialize_fasilitator(fasil),
        }), 201
    except IntegrityError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Data fasilitator duplikat (NIM atau email sudah ada).", "data": None}), 409


def update_fasilitator(fasil_id: int):
    """PUT /api/admin/fasilitator/<fasil_id> — Perbarui data, password, atau penugasan gedung fasilitator."""
    fasil = db.session.get(User, fasil_id)
    if not fasil or fasil.role != "fasil":
        return jsonify({"success": False, "message": "Akun fasilitator tidak ditemukan.", "data": None}), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    if "nama" in data:
        nama = _clean_str(data.get("nama"))
        if not nama:
            return jsonify({"success": False, "message": "Nama fasilitator tidak boleh kosong.", "data": None}), 422
        fasil.nama = nama

    if "nim" in data:
        nim = _clean_str(data.get("nim"))
        if not nim or len(nim) > 20:
            return jsonify({"success": False, "message": "Username / NIM wajib diisi (maks 20 karakter).", "data": None}), 422
        if nim != fasil.nim:
            if User.query.filter(User.nim == nim, User.id != fasil.id).first():
                return jsonify({"success": False, "message": f"Username / NIM '{nim}' sudah digunakan.", "data": None}), 409
            fasil.nim = nim

    if "nama_panggilan" in data:
        fasil.nama_panggilan = _clean_str(data.get("nama_panggilan")) or None

    if "asal" in data:
        fasil.asal = _clean_str(data.get("asal")) or None

    if "jekel" in data:
        jekel = _clean_str(data.get("jekel")).upper() or None
        if jekel and jekel not in ("L", "P"):
            return jsonify({"success": False, "message": "Jenis kelamin harus 'L' atau 'P'.", "data": None}), 422
        fasil.jekel = jekel

    if "email" in data:
        email = _clean_str(data.get("email")).lower() or None
        if email and User.query.filter(User.email == email, User.id != fasil.id).first():
            return jsonify({"success": False, "message": f"Email '{email}' sudah digunakan pengguna lain.", "data": None}), 409
        fasil.email = email

    if "password" in data and data.get("password") not in (None, ""):
        new_pwd = _clean_str(data.get("password"))
        if len(new_pwd) < 6:
            return jsonify({"success": False, "message": "Kata sandi baru minimal 6 karakter.", "data": None}), 422
        fasil.set_password(new_pwd)

    try:
        if "gedung_id" in data:
            gedung_id, err = _parse_optional_gedung_id(data.get("gedung_id"))
            if err:
                db.session.rollback()
                return jsonify({"success": False, "message": err, "data": None}), 422
            force_reassign = bool(data.get("force_reassign", False))
            assign_err, status_code = _assign_fasilitator_to_gedung(
                fasil, gedung_id, force_reassign=force_reassign
            )
            if assign_err:
                db.session.rollback()
                return jsonify({"success": False, "message": assign_err, "data": None}), status_code

        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Data fasilitator '{fasil.nama}' berhasil diperbarui.",
            "data": _serialize_fasilitator(fasil),
        }), 200
    except IntegrityError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Gagal memperbarui data karena konflik unik.", "data": None}), 409


def hapus_fasilitator(fasil_id: int):
    """DELETE /api/admin/fasilitator/<fasil_id> — Hapus akun fasilitator dan lepas penugasan gedungnya."""
    fasil = db.session.get(User, fasil_id)
    if not fasil or fasil.role != "fasil":
        return jsonify({"success": False, "message": "Akun fasilitator tidak ditemukan.", "data": None}), 404

    nama_fasil = fasil.nama
    # Lepas penugasan gedung secara eksplisit agar konsisten di MySQL & SQLite
    Gedung.query.filter_by(user_id=fasil.id).update({"user_id": None}, synchronize_session=False)
    FasilitatorGedung.query.filter_by(fasilitator_id=fasil.id).delete(synchronize_session=False)
    db.session.delete(fasil)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": f"Fasilitator '{nama_fasil}' berhasil dihapus dan penugasan gedungnya telah dikosongkan.",
        "data": None,
    }), 200
