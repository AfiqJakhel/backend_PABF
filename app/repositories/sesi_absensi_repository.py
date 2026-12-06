"""
Repository untuk SesiAbsensi (`kegiatan`).
Mendukung building-scoping untuk Fasilitator & akses global (+ filter gedung) untuk Admin,
serta menggunakan waktu lokal WIB secara konsisten.
"""

from datetime import date
from app.core.extensions import db
from app.models.sesi_absensi import SesiAbsensi
from app.utils.timezone import now_wib_naive


class SesiAbsensiRepository:
    """Data Access Object untuk tabel `kegiatan`."""

    @staticmethod
    def _apply_scope(query, gedung_id: int | None = None, include_global: bool = False):
        if gedung_id is not None:
            if include_global:
                query = query.filter(
                    db.or_(
                        SesiAbsensi.gedung_id == gedung_id,
                        SesiAbsensi.gedung_id.is_(None),
                    )
                )
            else:
                query = query.filter(SesiAbsensi.gedung_id == gedung_id)
        return query

    @staticmethod
    def get_all(
        page: int = 1,
        per_page: int = 15,
        status: str = None,
        tipe_sesi: str = None,
        tanggal: date = None,
        gedung_id: int | None = None,
        include_global: bool = False,
    ):
        """Ambil daftar sesi dengan filter opsional, scope gedung, dan pagination."""
        page = max(1, int(page or 1))
        per_page = min(max(1, int(per_page or 15)), 100)
        query = SesiAbsensiRepository._apply_scope(
            SesiAbsensi.query, gedung_id=gedung_id, include_global=include_global
        )

        if status:
            query = query.filter(SesiAbsensi.status == status)
        if tipe_sesi:
            query = query.filter(SesiAbsensi.tipe_sesi == tipe_sesi)
        if tanggal:
            query = query.filter(SesiAbsensi.tanggal == tanggal)

        return query.order_by(SesiAbsensi.created_at.desc(), SesiAbsensi.id.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )

    @staticmethod
    def get_aktif(gedung_id: int | None = None, include_global: bool = True):
        """Ambil semua sesi aktif berdasarkan waktu WIB saat ini."""
        now = now_wib_naive()
        query = SesiAbsensiRepository._apply_scope(
            SesiAbsensi.query, gedung_id=gedung_id, include_global=include_global
        )
        return query.filter(
            SesiAbsensi.status == 'aktif',
            SesiAbsensi.waktu_mulai <= now,
            db.or_(
                SesiAbsensi.waktu_selesai.is_(None),
                SesiAbsensi.waktu_selesai >= now,
            ),
        ).order_by(SesiAbsensi.waktu_mulai.asc()).all()

    @staticmethod
    def get_by_id(sesi_id: int) -> SesiAbsensi | None:
        """Ambil sesi berdasarkan ID."""
        return db.session.get(SesiAbsensi, sesi_id)

    @staticmethod
    def create(data: dict) -> SesiAbsensi:
        """Buat sesi baru dan simpan ke database."""
        sesi = SesiAbsensi(**data)
        db.session.add(sesi)
        db.session.commit()
        return sesi

    @staticmethod
    def update(sesi: SesiAbsensi, data: dict) -> SesiAbsensi:
        """Update atribut sesi dan simpan perubahan."""
        for key, value in data.items():
            if hasattr(sesi, key):
                setattr(sesi, key, value)
        db.session.commit()
        return sesi

    @staticmethod
    def delete(sesi: SesiAbsensi) -> None:
        """Hapus sesi dari database."""
        db.session.delete(sesi)
        db.session.commit()
