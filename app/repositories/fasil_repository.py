"""
Repository untuk Presensi (operasi Fasilitator & Administrator).
(Catatan: IzinRepository legacy telah dibersihkan; seluruh modul izin memakai `izin_repository.py`.)
"""

from datetime import date
from sqlalchemy import func
from app.core.extensions import db
from app.models.gedung import Gedung
from app.models.kamar import Kamar
from app.models.presensi import Presensi
from app.models.user import User


def _presensi_building_filter(gedung_id: int):
    """
    Cegah kebocoran histori lintas gedung bila mahasiswa pindah gedung:
    gunakan snapshot `Presensi.gedung_id` jika terisi, dan fallback ke kamar user
    hanya untuk record lama yang `Presensi.gedung_id IS NULL`.
    """
    return db.or_(
        Presensi.gedung_id == gedung_id,
        db.and_(
            Presensi.gedung_id.is_(None),
            Presensi.user.has(User.kamar_ref.has(Kamar.gedung_id == gedung_id)),
        ),
    )


class PresensiRepository:
    """Data Access Object untuk tabel presensi."""

    @staticmethod
    def get_by_sesi(tipe_sesi: str, tanggal: date, gedung_id: int | None = None) -> list[Presensi]:
        query = Presensi.query.filter(Presensi.sesi == tipe_sesi, Presensi.tanggal == tanggal)
        if gedung_id is not None:
            query = query.filter(_presensi_building_filter(gedung_id))
        return query.all()

    @staticmethod
    def get_mahasiswa_belum_absen(tipe_sesi: str, tanggal: date, gedung_id: int | None = None) -> list[User]:
        presensi_sub = db.session.query(Presensi.user_id).filter(
            Presensi.sesi == tipe_sesi,
            Presensi.tanggal == tanggal,
        )
        if gedung_id is not None:
            presensi_sub = presensi_sub.filter(_presensi_building_filter(gedung_id))
        sudah_absen_ids = presensi_sub.subquery()

        query = User.query.filter(
            User.role == 'mahasiswa',
            ~User.id.in_(sudah_absen_ids),
        )
        if gedung_id is not None:
            query = query.filter(User.kamar_ref.has(Kamar.gedung_id == gedung_id))

        return query.order_by(User.nama.asc()).all()

    @staticmethod
    def get_by_id(presensi_id: int) -> Presensi | None:
        return db.session.get(Presensi, presensi_id)

    @staticmethod
    def get_rekap(
        tanggal_mulai: date,
        tanggal_selesai: date,
        tipe_sesi: str = None,
        user_id: int = None,
        page: int = 1,
        per_page: int = 20,
        gedung_id: int | None = None,
    ):
        page = max(1, int(page or 1))
        per_page = min(max(1, int(per_page or 20)), 100)
        query = Presensi.query.filter(
            Presensi.tanggal >= tanggal_mulai,
            Presensi.tanggal <= tanggal_selesai,
        )
        if gedung_id is not None:
            query = query.filter(_presensi_building_filter(gedung_id))
        if tipe_sesi and tipe_sesi != 'all':
            query = query.filter(Presensi.sesi == tipe_sesi)
        if user_id:
            query = query.filter(Presensi.user_id == user_id)

        return query.order_by(Presensi.tanggal.desc(), Presensi.waktu.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )

    @staticmethod
    def get_rekap_summary(
        tanggal_mulai: date,
        tanggal_selesai: date,
        tipe_sesi: str = None,
        gedung_id: int | None = None,
    ) -> list[dict]:
        mhs_query = (
            db.session.query(
                User.nim,
                User.nama,
                Gedung.nama_gedung,
                Kamar.nomor_kamar,
            )
            .outerjoin(Kamar, User.kamar_id == Kamar.id)
            .outerjoin(Gedung, Kamar.gedung_id == Gedung.id)
            .filter(User.role == 'mahasiswa')
        )
        if gedung_id is not None:
            mhs_query = mhs_query.filter(Kamar.gedung_id == gedung_id)

        summary: dict = {}
        for nim, nama, nama_gedung, nomor_kamar in mhs_query.all():
            summary[nim] = {
                'nim': nim,
                'nama': nama,
                'gedung': nama_gedung or '-',
                'kamar': nomor_kamar or '-',
                'hadir': 0,
                'terlambat': 0,
                'alfa': 0,
                'izin': 0,
                'sakit': 0,
            }

        query = (
            db.session.query(
                User.nim,
                Presensi.status,
                func.count(Presensi.id).label('jumlah'),
            )
            .join(Presensi, User.id == Presensi.user_id)
            .outerjoin(Kamar, User.kamar_id == Kamar.id)
            .filter(
                Presensi.tanggal >= tanggal_mulai,
                Presensi.tanggal <= tanggal_selesai,
                User.role == 'mahasiswa',
            )
        )
        if gedung_id is not None:
            query = query.filter(_presensi_building_filter(gedung_id))
        if tipe_sesi and tipe_sesi != 'all':
            query = query.filter(Presensi.sesi == tipe_sesi)

        for nim, status, jumlah in query.group_by(User.nim, Presensi.status).all():
            if nim in summary and status in summary[nim]:
                summary[nim][status] = jumlah

        result = []
        for data in summary.values():
            data['total'] = sum(data[k] for k in ('hadir', 'terlambat', 'alfa', 'izin', 'sakit'))
            data['persentase'] = round(
                ((data['hadir'] + data['terlambat']) / data['total']) * 100, 2
            ) if data['total'] else 0
            result.append(data)

        return sorted(result, key=lambda x: x['nama'])

    @staticmethod
    def update_status(presensi: Presensi, status: str, keterangan: str = None) -> Presensi:
        presensi.status = status
        if keterangan is not None:
            presensi.keterangan = keterangan
        db.session.commit()
        return presensi

    @staticmethod
    def create_manual(data: dict) -> Presensi:
        presensi = Presensi(**data)
        db.session.add(presensi)
        db.session.commit()
        return presensi
