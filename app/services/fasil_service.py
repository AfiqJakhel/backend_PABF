"""
Service Layer untuk Fasilitator & Administrator:
  - Manajemen Sesi Absensi / Jadwal Kegiatan (scoped per gedung / global admin)
  - Monitoring & Rekapitulasi Presensi
(Catatan: IzinService legacy yang tidak terpakai telah dibersihkan; seluruh modul izin
menggunakan `app.services.izin_service.IzinService` yang atomic & terproteksi object-level.)
"""

from datetime import date
from app.repositories.fasil_repository import PresensiRepository
from app.repositories.sesi_absensi_repository import SesiAbsensiRepository


class SesiAbsensiService:
    """Business logic untuk pengelolaan sesi absensi / jadwal kegiatan."""

    @staticmethod
    def buat_sesi(parsed_data: dict, creator_id: int) -> dict:
        parsed_data['dibuat_oleh'] = creator_id
        if 'waktu_mulai' in parsed_data and 'tanggal' not in parsed_data:
            parsed_data['tanggal'] = parsed_data['waktu_mulai'].date()
        sesi = SesiAbsensiRepository.create(parsed_data)
        return sesi.to_dict()

    @staticmethod
    def get_daftar_sesi(
        page: int,
        per_page: int,
        status: str = None,
        tipe_sesi: str = None,
        tanggal_str: str = None,
        gedung_id: int | None = None,
        include_global: bool = False,
    ) -> dict:
        tanggal = None
        if tanggal_str:
            try:
                tanggal = date.fromisoformat(tanggal_str)
            except ValueError:
                return {"error": "Format 'tanggal' tidak valid. Gunakan YYYY-MM-DD."}

        pagination = SesiAbsensiRepository.get_all(
            page=page,
            per_page=per_page,
            status=status,
            tipe_sesi=tipe_sesi,
            tanggal=tanggal,
            gedung_id=gedung_id,
            include_global=include_global,
        )
        return {
            "items": [s.to_dict() for s in pagination.items],
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
            "per_page": pagination.per_page,
        }

    @staticmethod
    def get_sesi_aktif(gedung_id: int | None = None, include_global: bool = True) -> list:
        sesi_list = SesiAbsensiRepository.get_aktif(gedung_id=gedung_id, include_global=include_global)
        return [s.to_dict() for s in sesi_list]

    @staticmethod
    def get_sesi_by_id(sesi_id: int) -> dict | None:
        sesi = SesiAbsensiRepository.get_by_id(sesi_id)
        return sesi.to_dict() if sesi else None


class PresensiService:
    """Business logic untuk monitoring dan rekapitulasi presensi."""

    @staticmethod
    def get_rekap_sesi(tipe_sesi: str, tanggal_str: str, gedung_id: int | None = None) -> tuple:
        try:
            tanggal = date.fromisoformat(tanggal_str)
        except (ValueError, TypeError):
            return None, "Format 'tanggal' tidak valid. Gunakan YYYY-MM-DD."

        sudah = PresensiRepository.get_by_sesi(tipe_sesi, tanggal, gedung_id=gedung_id)
        belum = PresensiRepository.get_mahasiswa_belum_absen(tipe_sesi, tanggal, gedung_id=gedung_id)

        return {
            "tanggal": tanggal_str,
            "sesi": tipe_sesi,
            "total_sudah_absen": len(sudah),
            "total_belum_absen": len(belum),
            "sudah_absen": [p.to_dict() for p in sudah],
            "belum_absen": [
                {"user_id": u.id, "nim": u.nim, "nama": u.nama, "kamar_id": u.kamar_id}
                for u in belum
            ],
        }, None

    @staticmethod
    def update_status_manual(presensi_id: int, parsed_data: dict) -> tuple:
        presensi = PresensiRepository.get_by_id(presensi_id)
        if not presensi:
            return None, "Record presensi tidak ditemukan."

        updated = PresensiRepository.update_status(
            presensi,
            status=parsed_data["status"],
            keterangan=parsed_data.get("keterangan"),
        )
        return updated.to_dict(), None

    @staticmethod
    def get_rekap_rentang(
        tanggal_mulai_str: str,
        tanggal_selesai_str: str,
        tipe_sesi: str = None,
        user_id: int = None,
        page: int = 1,
        per_page: int = 20,
        summary: bool = False,
        gedung_id: int | None = None,
    ) -> tuple:
        try:
            tgl_mulai = date.fromisoformat(tanggal_mulai_str)
            tgl_selesai = date.fromisoformat(tanggal_selesai_str)
        except (ValueError, TypeError):
            return None, "Format tanggal tidak valid. Gunakan YYYY-MM-DD."

        if tgl_selesai < tgl_mulai:
            return None, "'tanggal_selesai' tidak boleh sebelum 'tanggal_mulai'."

        if summary:
            data = PresensiRepository.get_rekap_summary(tgl_mulai, tgl_selesai, tipe_sesi, gedung_id=gedung_id)
            return {
                "tanggal_mulai": tanggal_mulai_str,
                "tanggal_selesai": tanggal_selesai_str,
                "sesi": tipe_sesi or "semua",
                "summary": data,
                "total_mahasiswa": len(data),
            }, None

        pagination = PresensiRepository.get_rekap(
            tgl_mulai, tgl_selesai, tipe_sesi, user_id, page, per_page, gedung_id=gedung_id
        )
        return {
            "tanggal_mulai": tanggal_mulai_str,
            "tanggal_selesai": tanggal_selesai_str,
            "items": [p.to_dict() for p in pagination.items],
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
            "per_page": pagination.per_page,
        }, None
