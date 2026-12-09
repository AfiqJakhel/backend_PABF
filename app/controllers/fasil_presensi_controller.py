"""
Controller untuk Monitoring, Verifikasi, Input Manual & Rekapitulasi Presensi.
- Role `fasil`: terkunci ketat pada 1 gedung binaannya (anti-IDOR & anti-spoofing).
- Role `admin`: akses global seluruh gedung dengan filter opsional `?gedung_id=<id>`.
"""

import csv
import io
from datetime import date
from flask import Response, jsonify, request
from sqlalchemy.exc import IntegrityError
from app.core.extensions import db
from app.models.gedung import Gedung
from app.models.kamar import Kamar
from app.models.presensi import Presensi
from app.models.user import User
from app.repositories.fasil_repository import PresensiRepository, _presensi_building_filter
from app.schemas.fasil_schemas import (
    STATUS_PRESENSI_VALID,
    TIPE_SESI_VALID,
    validate_update_presensi_manual,
)
from app.services.fasil_scope_service import (
    get_all_buildings_summary,
    resolve_building_scope,
    validate_presensi_in_building,
    validate_student_in_building,
)
from app.services.fasil_service import PresensiService
from app.utils.timezone import now_wib_naive, today_wib


def _sanitize_csv_cell(val) -> str:
    """Cegah CSV Formula Injection (=, +, -, @, tab, CR) saat dibuka di Excel."""
    if val is None:
        return "-"
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _safe_str(val) -> str:
    return str(val).strip() if val is not None else ""


def get_rekap_sesi():
    """GET /api/fasil/presensi/sesi[?gedung_id=<id>]"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    tipe_sesi = request.args.get("sesi", "").strip().lower()
    tanggal_str = request.args.get("tanggal", "").strip()

    if not tipe_sesi:
        return jsonify({
            "success": False, "message": "'sesi' wajib diisi sebagai query parameter.", "data": None
        }), 400
    if tipe_sesi not in TIPE_SESI_VALID:
        return jsonify({
            "success": False,
            "message": f"'sesi' harus salah satu dari: {', '.join(sorted(TIPE_SESI_VALID))}.",
            "data": None
        }), 400
    if not tanggal_str:
        return jsonify({
            "success": False, "message": "'tanggal' wajib diisi sebagai query parameter.", "data": None
        }), 400

    target_gid = gedung.id if gedung else None
    data, error = PresensiService.get_rekap_sesi(tipe_sesi, tanggal_str, gedung_id=target_gid)
    if error:
        return jsonify({"success": False, "message": error, "data": None}), 400

    label = gedung.nama_gedung if gedung else "Semua Gedung Asrama"
    data["gedung_id"] = target_gid
    data["nama_gedung"] = label
    data["is_admin"] = is_admin
    if is_admin:
        data["daftar_gedung"] = get_all_buildings_summary()

    return jsonify({"success": True, "message": f"Rekap sesi berhasil diambil untuk {label}.", "data": data}), 200


def update_presensi_manual(presensi_id: int):
    """PATCH /api/fasil/presensi/<presensi_id>/status"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    presensi, err_msg, status_code = validate_presensi_in_building(
        presensi_id, None if is_admin else gedung.id
    )
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    errors, parsed = validate_update_presensi_manual(data)
    if errors:
        return jsonify({
            "success": False, "message": "Validasi gagal.", "errors": errors, "data": None
        }), 422

    # Backfill snapshot gedung_id bila record lama kosong
    if presensi.gedung_id is None and presensi.user and presensi.user.kamar_ref:
        presensi.gedung_id = presensi.user.kamar_ref.gedung_id

    result, error = PresensiService.update_status_manual(presensi_id, parsed)
    if error:
        return jsonify({"success": False, "message": error, "data": None}), 404

    return jsonify({
        "success": True, "message": "Status presensi berhasil diperbarui.", "data": result
    }), 200


def input_presensi_manual():
    """POST /api/fasil/presensi/manual"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Body JSON dibutuhkan.", "data": None}), 400

    errors = []
    user_id = data.get("user_id")
    sesi = _safe_str(data.get("sesi")).lower()
    status = _safe_str(data.get("status")).lower()
    keterangan = _safe_str(data.get("keterangan")) or None
    tanggal_str = _safe_str(data.get("tanggal")) or None

    if user_id is None or isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        errors.append("'user_id' wajib diisi dan harus berupa integer positif.")
    if not sesi or sesi not in TIPE_SESI_VALID:
        errors.append(f"'sesi' wajib diisi dan harus salah satu dari: {', '.join(sorted(TIPE_SESI_VALID))}.")
    if not status or status not in STATUS_PRESENSI_VALID:
        errors.append(f"'status' wajib diisi dan harus salah satu dari: {', '.join(sorted(STATUS_PRESENSI_VALID))}.")
    if status in ("izin", "sakit") and not keterangan:
        errors.append("'keterangan' wajib diisi ketika status adalah 'izin' atau 'sakit'.")

    tanggal = None
    if tanggal_str:
        try:
            tanggal = date.fromisoformat(tanggal_str)
        except ValueError:
            errors.append("Format 'tanggal' tidak valid. Gunakan YYYY-MM-DD.")

    if errors:
        return jsonify({
            "success": False, "message": "Validasi gagal.", "errors": errors, "data": None
        }), 422

    student, err_msg, status_code = validate_student_in_building(
        user_id, None if is_admin else gedung.id
    )
    if err_msg:
        return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    tanggal = tanggal or today_wib()
    target_gid = student.kamar_ref.gedung_id if student.kamar_ref else (gedung.id if gedung else None)

    existing = Presensi.query.filter_by(user_id=user_id, tanggal=tanggal, sesi=sesi).first()
    if existing:
        return jsonify({
            "success": False,
            "message": f"Mahasiswa sudah memiliki record presensi untuk sesi '{sesi}' pada tanggal {tanggal.isoformat()}.",
            "data": None
        }), 409

    try:
        presensi = PresensiRepository.create_manual({
            "user_id": user_id,
            "nim": student.nim,
            "tanggal": tanggal,
            "waktu": now_wib_naive(),
            "sesi": sesi,
            "status": status,
            "keterangan": keterangan,
            "gedung_id": target_gid,
        })
    except IntegrityError:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": f"Mahasiswa sudah memiliki record presensi untuk sesi '{sesi}' pada tanggal {tanggal.isoformat()}.",
            "data": None
        }), 409

    return jsonify({
        "success": True, "message": "Presensi manual berhasil diinput.", "data": presensi.to_dict()
    }), 201


def get_rekap_rentang():
    """GET /api/fasil/presensi/rekap[?gedung_id=<id>]"""
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    tgl_mulai = request.args.get("tanggal_mulai", "").strip()
    tgl_selesai = request.args.get("tanggal_selesai", "").strip()
    tipe_sesi = request.args.get("sesi") or None
    user_id = request.args.get("user_id", type=int)
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = min(max(1, request.args.get("per_page", 20, type=int) or 20), 100)
    summary = request.args.get("summary", "false").lower() == "true"

    if not tgl_mulai or not tgl_selesai:
        return jsonify({
            "success": False,
            "message": "'tanggal_mulai' dan 'tanggal_selesai' wajib diisi.",
            "data": None
        }), 400

    target_gid = gedung.id if gedung else None
    if user_id:
        _student, err_msg, status_code = validate_student_in_building(user_id, target_gid)
        if err_msg:
            return jsonify({"success": False, "message": err_msg, "data": None}), status_code

    data, error = PresensiService.get_rekap_rentang(
        tgl_mulai, tgl_selesai, tipe_sesi, user_id, page, per_page, summary, gedung_id=target_gid
    )
    if error:
        return jsonify({"success": False, "message": error, "data": None}), 400

    data["is_admin"] = is_admin
    data["gedung_id"] = target_gid
    data["nama_gedung"] = gedung.nama_gedung if gedung else "Semua Gedung Asrama"
    if is_admin:
        data["daftar_gedung"] = get_all_buildings_summary()

    return jsonify({"success": True, "message": "Rekap presensi berhasil diambil.", "data": data}), 200


def resolve_sesi_time_window(tipe_sesi: str, target_date: date, gedung_id: int | None = None):
    from app.services.sesi_manager import resolve_sesi_info
    info = resolve_sesi_info(tipe_sesi, target_date=target_date, gedung_id=gedung_id)
    return info["waktu_mulai_dt"], info["waktu_selesai_dt"], info["is_aktif"], info["is_ended"]


def get_daftar_verifikasi():
    """
    GET /api/fasil/presensi/verifikasi[?gedung_id=<id>&tanggal=YYYY-MM-DD]
    Pure READ endpoint (tidak lagi melakukan mutasi DB diam-diam saat HTTP GET;
    status 'terlambat' dipertahankan sesuai catatan absen untuk ditinjau manual fasilitator).
    """
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    now = now_wib_naive()
    tanggal_param = request.args.get("tanggal", "").strip()
    if tanggal_param:
        try:
            tanggal_aktif = date.fromisoformat(tanggal_param)
        except ValueError:
            return jsonify({"success": False, "message": "Format 'tanggal' harus YYYY-MM-DD.", "data": None}), 400
    else:
        tanggal_aktif = today_wib()

    tipe_sesi = (request.args.get("sesi", "").strip().lower() or "subuh")
    if tipe_sesi not in TIPE_SESI_VALID:
        return jsonify({
            "success": False,
            "message": f"'sesi' harus salah satu dari: {', '.join(sorted(TIPE_SESI_VALID))}.",
            "data": None
        }), 400

    status_filter = request.args.get("status", "").strip().lower()
    search = request.args.get("search", "").strip()
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = min(max(1, request.args.get("per_page", 50, type=int) or 50), 200)

    target_gid = gedung.id if gedung else None
    waktu_mulai, waktu_selesai, is_active, is_ended = resolve_sesi_time_window(
        tipe_sesi, tanggal_aktif, gedung_id=target_gid
    )

    mahasiswa_query = (
        User.query
        .join(Kamar, User.kamar_id == Kamar.id)
        .filter(User.role == 'mahasiswa')
    )
    if target_gid is not None:
        mahasiswa_query = mahasiswa_query.filter(Kamar.gedung_id == target_gid)

    if search:
        search_like = f"%{search}%"
        mahasiswa_query = mahasiswa_query.filter(
            db.or_(User.nama.ilike(search_like), User.nim.ilike(search_like))
        )

    mahasiswa_list = mahasiswa_query.order_by(Kamar.gedung_id.asc(), Kamar.nomor_kamar.asc(), User.nama.asc()).all()
    gedung_name_map = {g.id: g.nama_gedung for g in Gedung.query.all()}

    mhs_ids = [m.id for m in mahasiswa_list]
    presensi_map = {}
    if mhs_ids:
        records = Presensi.query.filter(
            Presensi.tanggal == tanggal_aktif,
            Presensi.sesi == tipe_sesi,
            Presensi.user_id.in_(mhs_ids),
        ).all()
        presensi_map = {p.user_id: p for p in records}

    items = []
    counts = {
        "all": len(mahasiswa_list),
        "belum_absen": 0,
        "hadir": 0,
        "alfa": 0,
        "terlambat": 0,
        "izin": 0,
        "sakit": 0,
        "luar_zona": 0,
        "dalam_zona": 0,
    }

    for m in mahasiswa_list:
        p = presensi_map.get(m.id)
        kamar_nomor = m.kamar_ref.nomor_kamar if m.kamar_ref else "-"
        m_gedung_id = m.kamar_ref.gedung_id if m.kamar_ref else target_gid
        m_gedung_nama = gedung_name_map.get(m_gedung_id, "Asrama UNAND")

        if p:
            item = p.to_dict()
            item['nama_mahasiswa'] = m.nama
            item['nim'] = m.nim
            item['gedung_id'] = m_gedung_id
            item['gedung'] = m_gedung_nama
            item['kamar'] = kamar_nomor
            item['foto_url'] = f"/uploads/{p.foto_wajah}" if p.foto_wajah else None
            item['has_record'] = True

            current_status = (p.status or "hadir").lower()

            if not p.area_absensi_id and p.latitude is not None:
                counts["luar_zona"] += 1
            elif p.area_absensi_id:
                counts["dalam_zona"] += 1
        else:
            current_status = "alfa" if is_ended else "belum_absen"
            keterangan_default = "Tidak hadir presensi (Alfa otomatis)" if is_ended else "Belum melakukan presensi"
            item = {
                'id': None,
                'user_id': m.id,
                'nim': m.nim,
                'nama_mahasiswa': m.nama,
                'gedung_id': m_gedung_id,
                'gedung': m_gedung_nama,
                'kamar': kamar_nomor,
                'tanggal': tanggal_aktif.isoformat(),
                'waktu': None,
                'sesi': tipe_sesi,
                'latitude': None,
                'longitude': None,
                'accuracy': None,
                'area_absensi_id': None,
                'area_nama': None,
                'location_valid': False,
                'status': current_status,
                'foto_wajah': None,
                'foto_url': None,
                'keterangan': keterangan_default,
                'created_at': None,
                'has_record': False,
            }

        if current_status in counts:
            counts[current_status] += 1

        items.append(item)

    if status_filter and status_filter != "all":
        if status_filter == "luar_zona":
            filtered_items = [it for it in items if it.get('has_record') and not it.get('location_valid')]
        elif status_filter == "dalam_zona":
            filtered_items = [it for it in items if it.get('has_record') and it.get('location_valid')]
        elif status_filter == "belum_absen":
            filtered_items = [it for it in items if it.get('status') == "belum_absen"]
        else:
            filtered_items = [it for it in items if it.get('status') == status_filter]
    else:
        filtered_items = items

    total = len(filtered_items)
    start_idx = (page - 1) * per_page
    paginated_items = filtered_items[start_idx:start_idx + per_page]
    pages = (total + per_page - 1) // per_page if total > 0 else 1
    label = gedung.nama_gedung if gedung else "Semua Gedung Asrama"

    resp_data = {
        "is_admin": is_admin,
        "gedung_id": target_gid,
        "nama_gedung": label,
        "tanggal": tanggal_aktif.isoformat(),
        "sesi": tipe_sesi,
        "server_time": now.isoformat(),
        "waktu_mulai": waktu_mulai.isoformat() if waktu_mulai else None,
        "waktu_selesai": waktu_selesai.isoformat() if waktu_selesai else None,
        "is_active": is_active,
        "is_ended": is_ended,
        "counts": counts,
        "items": paginated_items,
        "total": total,
        "page": page,
        "pages": pages,
        "per_page": per_page,
    }
    if is_admin:
        resp_data["daftar_gedung"] = get_all_buildings_summary()

    return jsonify({
        "success": True,
        "message": f"Daftar verifikasi presensi {label} berhasil diambil.",
        "data": resp_data,
    }), 200


def export_rekap():
    """
    GET /api/fasil/presensi/export[?gedung_id=<id>&mode=summary|detail]
    - Untuk `fasil`: mengabaikan parameter gedung_id (anti-spoofing, selalu gedung binaannya).
    - Untuk `admin`: mengekspor semua gedung atau gedung terpilih via `?gedung_id=<id>`.
    - `mode=summary` (default): ekspor rekap seluruh mahasiswa di gedung (termasuk yang 0 presensi).
    - `mode=detail`: ekspor log detail transaksi presensi per kejadian.
    - Seluruh sel disanitasi dari CSV Formula Injection.
    """
    gedung, _is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    tgl_mulai_str = request.args.get("tanggal_mulai", "").strip()
    tgl_selesai_str = request.args.get("tanggal_selesai", "").strip()
    tipe_sesi = request.args.get("sesi", "").strip() or None
    mode = (request.args.get("mode", "summary").strip().lower() or "summary")

    if mode not in ("summary", "detail"):
        return jsonify({
            "success": False,
            "message": "Parameter 'mode' harus 'summary' atau 'detail'.",
            "data": None
        }), 400

    if not tgl_mulai_str or not tgl_selesai_str:
        return jsonify({
            "success": False,
            "message": "'tanggal_mulai' dan 'tanggal_selesai' wajib diisi.",
            "data": None
        }), 400

    try:
        tgl_mulai = date.fromisoformat(tgl_mulai_str)
        tgl_selesai = date.fromisoformat(tgl_selesai_str)
    except ValueError:
        return jsonify({"success": False, "message": "Format tanggal harus YYYY-MM-DD.", "data": None}), 400

    if tgl_selesai < tgl_mulai:
        return jsonify({
            "success": False,
            "message": "'tanggal_selesai' tidak boleh sebelum 'tanggal_mulai'.",
            "data": None
        }), 400

    output = io.StringIO()
    writer = csv.writer(output)
    label_slug = gedung.nama_gedung.replace(" ", "_").lower() if gedung else "semua_gedung"

    if mode == "summary":
        summary_rows = PresensiRepository.get_rekap_summary(
            tgl_mulai,
            tgl_selesai,
            tipe_sesi,
            gedung_id=gedung.id if gedung else None,
        )
        writer.writerow([
            "NIM", "Nama Mahasiswa", "Gedung", "Kamar",
            "Hadir", "Terlambat", "Izin", "Sakit", "Alfa",
            "Total Sesi", "Persentase (%)", "Periode", "Sesi"
        ])
        periode_str = f"{tgl_mulai_str} s/d {tgl_selesai_str}"
        sesi_label = tipe_sesi if (tipe_sesi and tipe_sesi != "all") else "Semua Sesi"
        for row in summary_rows:
            writer.writerow([
                _sanitize_csv_cell(row["nim"]),
                _sanitize_csv_cell(row["nama"]),
                _sanitize_csv_cell(row["gedung"]),
                _sanitize_csv_cell(row["kamar"]),
                row["hadir"],
                row["terlambat"],
                row["izin"],
                row["sakit"],
                row["alfa"],
                row["total"],
                row["persentase"],
                periode_str,
                _sanitize_csv_cell(sesi_label),
            ])
        filename = f"rekap_presensi_{label_slug}_{tgl_mulai_str}_{tgl_selesai_str}.csv"
    else:
        query = Presensi.query.filter(
            Presensi.tanggal >= tgl_mulai,
            Presensi.tanggal <= tgl_selesai,
        )
        if gedung is not None:
            query = query.filter(_presensi_building_filter(gedung.id))
        if tipe_sesi and tipe_sesi != "all":
            query = query.filter(Presensi.sesi == tipe_sesi)

        records = query.order_by(Presensi.tanggal.desc(), Presensi.waktu.desc()).all()
        gedung_name_map = {g.id: g.nama_gedung for g in Gedung.query.all()}

        writer.writerow([
            "NIM", "Nama Mahasiswa", "Gedung", "Kamar", "Tanggal", "Waktu",
            "Sesi", "Status", "Keterangan", "Lokasi Valid", "Latitude", "Longitude", "Area Polygon"
        ])

        for r in records:
            mhs_nama = r.user.nama if r.user else "-"
            kamar_str = r.user.kamar_ref.nomor_kamar if r.user and r.user.kamar_ref else "-"
            rec_gid = r.gedung_id or (r.user.kamar_ref.gedung_id if r.user and r.user.kamar_ref else None)
            rec_gedung_nama = gedung_name_map.get(rec_gid, gedung.nama_gedung if gedung else "-")
            waktu_str = r.waktu.strftime("%H:%M:%S") if r.waktu else "-"
            lokasi_valid = "Ya" if r.area_absensi_id else "Tidak (Luar Zona)"
            area_str = r.area.nama if r.area else "-"

            writer.writerow([
                _sanitize_csv_cell(r.nim),
                _sanitize_csv_cell(mhs_nama),
                _sanitize_csv_cell(rec_gedung_nama),
                _sanitize_csv_cell(kamar_str),
                r.tanggal.isoformat() if r.tanggal else "-",
                waktu_str,
                _sanitize_csv_cell(r.sesi),
                _sanitize_csv_cell(r.status),
                _sanitize_csv_cell(r.keterangan or "-"),
                lokasi_valid,
                str(r.latitude) if r.latitude is not None else "-",
                str(r.longitude) if r.longitude is not None else "-",
                _sanitize_csv_cell(area_str),
            ])
        filename = f"log_presensi_{label_slug}_{tgl_mulai_str}_{tgl_selesai_str}.csv"

    csv_data = output.getvalue()

    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
