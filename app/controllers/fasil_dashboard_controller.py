"""
Controller untuk Summary Dashboard Fasilitator & Administrator Berbasis Data Riil.
- Role `fasil`: seluruh metrik terkunci ketat pada gedung binaannya.
- Role `admin`: akses global seluruh gedung asrama, atau terfilter via `?gedung_id=<id>`.
"""

from flask import jsonify
from app.core.extensions import db
from app.models.gedung import Gedung
from app.models.izin import Izin
from app.models.kamar import Kamar
from app.models.presensi import Presensi
from app.models.sesi_absensi import Kegiatan
from app.models.user import User
from app.services.fasil_scope_service import (
    get_all_buildings_summary,
    resolve_building_scope,
)
from app.utils.timezone import now_wib_naive, today_wib


def _scope_kegiatan_query(query, gedung_id):
    if gedung_id is not None:
        return query.filter(
            db.or_(Kegiatan.gedung_id == gedung_id, Kegiatan.gedung_id.is_(None))
        )
    return query


def get_dashboard_summary():
    """
    GET /api/fasil/dashboard/summary[?gedung_id=<id>]
    Mengambil data agregat komprehensif untuk halaman dashboard fasilitator/admin.
    """
    gedung, is_admin, err_resp, code = resolve_building_scope(require_building_for_admin=False)
    if err_resp:
        return err_resp, code

    today = today_wib()
    now = now_wib_naive()
    target_gedung_id = gedung.id if gedung else None

    # 1. Mahasiswa Binaan (1 gedung atau seluruh gedung jika admin global)
    mhs_query = User.query.join(Kamar, User.kamar_id == Kamar.id).filter(User.role == 'mahasiswa')
    if target_gedung_id is not None:
        mhs_query = mhs_query.filter(Kamar.gedung_id == target_gedung_id)
    mhs_list = mhs_query.all()
    total_mhs = len(mhs_list)
    mhs_ids = [m.id for m in mhs_list]

    # 2. Distribusi Kamar & Lantai
    kamar_query = Kamar.query
    if target_gedung_id is not None:
        kamar_query = kamar_query.filter(Kamar.gedung_id == target_gedung_id)
    kamar_list = kamar_query.order_by(Kamar.gedung_id.asc(), Kamar.lantai.asc(), Kamar.nomor_kamar.asc()).all()

    gedung_name_map = {g.id: g.nama_gedung for g in Gedung.query.all()}
    lantai_dict = {}
    for k in kamar_list:
        lt = k.lantai
        if lt not in lantai_dict:
            lantai_dict[lt] = {
                'lantai': lt,
                'total_kamar': 0,
                'total_penghuni': 0,
                'kamar': []
            }
        penghuni_count = k.penghuni.count() if hasattr(k.penghuni, 'count') else len(k.penghuni)
        lantai_dict[lt]['total_kamar'] += 1
        lantai_dict[lt]['total_penghuni'] += penghuni_count
        lantai_dict[lt]['kamar'].append({
            'id': k.id,
            'gedung_id': k.gedung_id,
            'nama_gedung': gedung_name_map.get(k.gedung_id, '-'),
            'nomor_kamar': k.nomor_kamar,
            'total_penghuni': penghuni_count
        })
    distribusi_lantai = [lantai_dict[lt] for lt in sorted(lantai_dict.keys())]

    # 3. Izin Pending & Izin Aktif Hari Ini
    pending_izin_items = []
    total_pending_izin = 0
    total_izin_aktif_hari_ini = 0

    if mhs_ids:
        pending_query = (
            Izin.query
            .filter(Izin.user_id.in_(mhs_ids), Izin.status == 'pending')
            .order_by(Izin.created_at.desc(), Izin.id.desc())
        )
        total_pending_izin = pending_query.count()
        for p in pending_query.limit(5).all():
            mhs_ref = p.pemohon
            kamar_ref = mhs_ref.kamar_ref if mhs_ref else None
            pending_izin_items.append({
                'id': p.id,
                'nim': mhs_ref.nim if mhs_ref else '-',
                'nama': mhs_ref.nama if mhs_ref else '-',
                'nama_gedung': gedung_name_map.get(kamar_ref.gedung_id, '-') if kamar_ref else '-',
                'nomor_kamar': kamar_ref.nomor_kamar if kamar_ref else '-',
                'lantai': kamar_ref.lantai if kamar_ref else 1,
                'jenis': p.jenis,
                'tanggal_mulai': p.tanggal_mulai.isoformat() if p.tanggal_mulai else None,
                'tanggal_selesai': p.tanggal_selesai.isoformat() if p.tanggal_selesai else None,
                'alasan': p.alasan,
                'created_at': p.created_at.isoformat() if p.created_at else None
            })

        total_izin_aktif_hari_ini = Izin.query.filter(
            Izin.user_id.in_(mhs_ids),
            Izin.status == 'approved',
            Izin.tanggal_mulai <= today,
            Izin.tanggal_selesai >= today
        ).count()

    # 4. Sesi Presensi Aktif & Agenda Hari Ini (query kolom SQL valid, bukan @property is_aktif!)
    sesi_aktif = (
        _scope_kegiatan_query(Kegiatan.query, target_gedung_id)
        .filter(
            Kegiatan.status == 'aktif',
            Kegiatan.waktu_mulai <= now,
            db.or_(Kegiatan.waktu_selesai.is_(None), Kegiatan.waktu_selesai >= now),
        )
        .order_by(Kegiatan.waktu_mulai.asc())
        .first()
    )
    sesi_aktif_data = None
    if sesi_aktif:
        sudah_absen = 0
        if mhs_ids:
            sudah_absen = Presensi.query.filter(
                Presensi.user_id.in_(mhs_ids),
                Presensi.tanggal == (sesi_aktif.tanggal or today),
                Presensi.sesi == (sesi_aktif.tipe_sesi or sesi_aktif.nama_sesi)
            ).count()
        sesi_aktif_data = {
            'id': sesi_aktif.id,
            'nama_sesi': sesi_aktif.nama_sesi,
            'tipe_sesi': sesi_aktif.tipe_sesi,
            'gedung_id': sesi_aktif.gedung_id,
            'nama_gedung': sesi_aktif.gedung.nama_gedung if sesi_aktif.gedung else 'Semua Gedung (Global)',
            'tanggal': sesi_aktif.tanggal.isoformat() if sesi_aktif.tanggal else None,
            'waktu_mulai': sesi_aktif.waktu_mulai.isoformat() if sesi_aktif.waktu_mulai else None,
            'waktu_selesai': sesi_aktif.waktu_selesai.isoformat() if sesi_aktif.waktu_selesai else None,
            'status': sesi_aktif.status,
            'is_aktif': True,
            'sudah_absen': sudah_absen,
            'belum_absen': max(0, total_mhs - sudah_absen),
        }

    # Sesi hari ini (scoped)
    sesi_hari_ini_raw = (
        _scope_kegiatan_query(Kegiatan.query, target_gedung_id)
        .filter(Kegiatan.tanggal == today)
        .order_by(Kegiatan.waktu_mulai.asc())
        .all()
    )
    sesi_hari_ini_list = [
        {
            'id': s.id,
            'nama_sesi': s.nama_sesi,
            'tipe_sesi': s.tipe_sesi,
            'gedung_id': s.gedung_id,
            'nama_gedung': s.gedung.nama_gedung if s.gedung else 'Semua Gedung (Global)',
            'tanggal': s.tanggal.isoformat() if s.tanggal else None,
            'waktu_mulai': s.waktu_mulai.isoformat() if s.waktu_mulai else None,
            'waktu_selesai': s.waktu_selesai.isoformat() if s.waktu_selesai else None,
            'status': s.status,
            'is_aktif': bool(s.is_aktif)
        }
        for s in sesi_hari_ini_raw
    ]

    # Kegiatan terbaru (5 item, scoped)
    kegiatan_terbaru_raw = (
        _scope_kegiatan_query(Kegiatan.query, target_gedung_id)
        .order_by(Kegiatan.tanggal.desc(), Kegiatan.id.desc())
        .limit(5)
        .all()
    )
    kegiatan_terbaru_list = [
        {
            'id': k.id,
            'nama_sesi': k.nama_sesi,
            'tipe_sesi': k.tipe_sesi,
            'gedung_id': k.gedung_id,
            'nama_gedung': k.gedung.nama_gedung if k.gedung else 'Semua Gedung (Global)',
            'tanggal': k.tanggal.isoformat() if k.tanggal else None,
            'waktu_mulai': k.waktu_mulai.isoformat() if k.waktu_mulai else None,
            'waktu_selesai': k.waktu_selesai.isoformat() if k.waktu_selesai else None,
            'status': k.status,
            'is_aktif': bool(k.is_aktif),
            'keterangan': k.keterangan
        }
        for k in kegiatan_terbaru_raw
    ]

    rata_penghuni = round(total_mhs / len(kamar_list), 1) if kamar_list else 0
    all_gedung_list = get_all_buildings_summary() if is_admin else []
    nama_gedung_display = gedung.nama_gedung if gedung else f"Semua Gedung Asrama ({len(all_gedung_list)} Gedung)"

    return jsonify({
        "success": True,
        "message": "Data summary dashboard berhasil dimuat.",
        "data": {
            "is_admin": is_admin,
            "is_global_scope": is_admin and gedung is None,
            "daftar_gedung": all_gedung_list,
            "gedung": {
                "id": gedung.id if gedung else None,
                "nama_gedung": nama_gedung_display,
                "total_kamar": len(kamar_list),
                "total_mahasiswa": total_mhs,
                "rata_penghuni_per_kamar": rata_penghuni,
                "distribusi_lantai": distribusi_lantai
            },
            "kpi": {
                "total_mahasiswa": total_mhs,
                "total_kamar": len(kamar_list),
                "total_pending_izin": total_pending_izin,
                "total_izin_aktif_hari_ini": total_izin_aktif_hari_ini,
            },
            "izin_pending": {
                "total": total_pending_izin,
                "items": pending_izin_items
            },
            "sesi": {
                "sesi_aktif": sesi_aktif_data,
                "sesi_hari_ini": sesi_hari_ini_list,
                "kegiatan_terbaru": kegiatan_terbaru_list
            },
            "tanggal_hari_ini": today.isoformat()
        }
    }), 200
