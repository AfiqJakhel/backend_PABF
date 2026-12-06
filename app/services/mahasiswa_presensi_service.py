"""
Service Layer untuk absensi self-service mahasiswa.
Business logic:
  1. Cek sesi absensi aktif (WIB) — ter-scope ke gedung mahasiswa + kegiatan global admin
  2. Cek duplikat absensi (plus tangani IntegrityError race condition sebagai DUPLICATE_ATTENDANCE)
  3. Point-in-Polygon validation via Spatial ST_Contains (termasuk area global admin):
     - Di dalam area: area_absensi_id terisi, location_valid = True
     - Di luar area / akurasi GPS > 50m: tetap diterima (HTTP 201) dengan location_valid = False
       dan keterangan penanda untuk verifikasi manual fasilitator (sesuai keputusan desain)
  4. Simpan foto selfie (sudah tervalidasi magic bytes)
  5. Simpan record presensi (dengan rollback hapus foto bila gagal)
"""

from sqlalchemy.exc import IntegrityError
from config import Config
from app.core.extensions import db
from app.models.sesi_absensi import SesiAbsensi
from app.models.user import User
from app.repositories.area_absensi_repository import AreaAbsensiRepository
from app.repositories.mahasiswa_presensi_repository import MahasiswaPresensiRepository
from app.services.sesi_manager import resolve_sesi_info
from app.utils.file_storage import delete_file, save_absensi_photo
from app.utils.timezone import now_wib_naive, today_wib


class MahasiswaPresensiService:
    """Business logic untuk submit absensi mahasiswa (selfie + GPS)."""

    @staticmethod
    def _kegiatan_scope_filter(student_gedung_id: int | None):
        if student_gedung_id is not None:
            return db.or_(
                SesiAbsensi.gedung_id == student_gedung_id,
                SesiAbsensi.gedung_id.is_(None),
            )
        return SesiAbsensi.gedung_id.is_(None)

    @staticmethod
    def resolve_kegiatan_hari_ini(student_gedung_id: int | None, tanggal_hari_ini, now):
        """
        Memilih jadwal kegiatan hari ini untuk mahasiswa (gabungan kegiatan gedungnya +
        kegiatan global Admin `gedung_id IS NULL`).
        Prioritas:
          1. Kegiatan yang sedang aktif berlangsung sekarang (terbaru dulu)
          2. Kegiatan hari ini yang akan datang (terdekat dulu)
          3. Fallback kegiatan yang sudah berakhir / ditutup hari ini
        Sehingga kegiatan global Admin yang aktif tidak pernah tertutup oleh kegiatan gedung yang ditutup.
        """
        candidates = (
            SesiAbsensi.query.filter(
                SesiAbsensi.tipe_sesi == "kegiatan",
                SesiAbsensi.tanggal == tanggal_hari_ini,
                MahasiswaPresensiService._kegiatan_scope_filter(student_gedung_id),
            )
            .order_by(SesiAbsensi.created_at.desc())
            .all()
        )
        if not candidates:
            return None

        active_now = []
        upcoming = []
        others = []
        for k in candidates:
            if k.status == "aktif" and k.waktu_mulai:
                if k.waktu_mulai <= now and (k.waktu_selesai is None or now <= k.waktu_selesai):
                    active_now.append(k)
                    continue
                if now < k.waktu_mulai:
                    upcoming.append(k)
                    continue
            others.append(k)

        if active_now:
            return active_now[0]
        if upcoming:
            upcoming.sort(key=lambda item: item.waktu_mulai)
            return upcoming[0]
        return others[0]

    @staticmethod
    def submit_absensi(user_id: int, nim: str, parsed: dict) -> tuple:
        """
        Proses submit absensi mahasiswa.
        Returns: (result_dict, error_dict) — error_dict adalah None jika sukses.
        """
        latitude = parsed["latitude"]
        longitude = parsed["longitude"]
        accuracy = parsed.get("accuracy")
        user_keterangan = parsed.get("keterangan")

        now = now_wib_naive()
        tanggal_hari_ini = today_wib()

        student = db.session.get(User, user_id)
        student_gedung_id = None
        student_gedung_nama = "gedung Anda"
        if student and student.kamar_ref and student.kamar_ref.gedung:
            student_gedung_id = student.kamar_ref.gedung_id
            student_gedung_nama = student.kamar_ref.gedung.nama_gedung

        requested_sesi = parsed.get("sesi")
        is_late_submission = False

        # ── 1. Cek sesi absensi aktif & waktu server (WIB) ───────────────────
        if requested_sesi == "kegiatan":
            sesi_kegiatan = MahasiswaPresensiService.resolve_kegiatan_hari_ini(
                student_gedung_id, tanggal_hari_ini, now
            )

            if not sesi_kegiatan:
                return None, {
                    "message": "Tidak dapat mengambil presensi. Tidak ada kegiatan yang dijadwalkan hari ini.",
                    "code": "NO_ACTIVE_SESSION",
                    "location_valid": False,
                }

            if sesi_kegiatan.status == 'ditutup':
                return None, {
                    "message": f"Kegiatan '{sesi_kegiatan.nama_sesi}' telah ditutup oleh pengelola.",
                    "code": "SESSION_CLOSED",
                    "location_valid": False,
                }

            if sesi_kegiatan.waktu_mulai and now < sesi_kegiatan.waktu_mulai:
                jam_mulai_str = sesi_kegiatan.waktu_mulai.strftime("%H:%M")
                return None, {
                    "message": f"Kegiatan '{sesi_kegiatan.nama_sesi}' belum dimulai. Presensi dibuka pukul {jam_mulai_str} WIB.",
                    "code": "SESSION_NOT_STARTED",
                    "location_valid": False,
                }

            if sesi_kegiatan.waktu_selesai and now > sesi_kegiatan.waktu_selesai:
                jam_selesai_str = sesi_kegiatan.waktu_selesai.strftime("%H:%M")
                return None, {
                    "message": f"Kegiatan '{sesi_kegiatan.nama_sesi}' telah berakhir pada pukul {jam_selesai_str} WIB.",
                    "code": "SESSION_ENDED",
                    "location_valid": False,
                }

            tipe_sesi = "kegiatan"
            sesi_info = {
                "tipe_sesi": "kegiatan",
                "nama_sesi": sesi_kegiatan.nama_sesi,
                "waktu_mulai_dt": sesi_kegiatan.waktu_mulai,
                "waktu_selesai_dt": sesi_kegiatan.waktu_selesai,
                "is_aktif": True,
            }
        elif requested_sesi:
            sesi_info = resolve_sesi_info(
                requested_sesi,
                target_date=tanggal_hari_ini,
                current_time=now,
                gedung_id=student_gedung_id,
            )
            if not sesi_info["is_aktif"]:
                if sesi_info.get("is_ended") and not sesi_info.get("is_forced_closed"):
                    is_late_submission = True
                else:
                    return None, {
                        "message": (
                            f"Sesi {sesi_info['nama_sesi']} sedang tidak aktif. "
                            f"{sesi_info['pesan_status']} (Batas waktu: {sesi_info['jam_mulai']} - {sesi_info['jam_selesai']} WIB)"
                        ),
                        "code": "SESSION_NOT_ACTIVE",
                        "location_valid": False,
                    }
            tipe_sesi = requested_sesi
        else:
            subuh_info = resolve_sesi_info("subuh", target_date=tanggal_hari_ini, current_time=now, gedung_id=student_gedung_id)
            malam_info = resolve_sesi_info("malam", target_date=tanggal_hari_ini, current_time=now, gedung_id=student_gedung_id)
            if subuh_info["is_aktif"]:
                sesi_info = subuh_info
                tipe_sesi = "subuh"
            elif malam_info["is_aktif"]:
                sesi_info = malam_info
                tipe_sesi = "malam"
            elif subuh_info.get("is_ended") and not subuh_info.get("is_forced_closed") and not MahasiswaPresensiRepository.get_by_user_tanggal_sesi(user_id, tanggal_hari_ini, "subuh"):
                sesi_info = subuh_info
                tipe_sesi = "subuh"
                is_late_submission = True
            elif malam_info.get("is_ended") and not malam_info.get("is_forced_closed") and not MahasiswaPresensiRepository.get_by_user_tanggal_sesi(user_id, tanggal_hari_ini, "malam"):
                sesi_info = malam_info
                tipe_sesi = "malam"
                is_late_submission = True
            else:
                return None, {
                    "message": (
                        f"Tidak ada sesi absensi yang aktif saat ini. "
                        f"Jadwal Subuh: {subuh_info['jam_mulai']} - {subuh_info['jam_selesai']} WIB | "
                        f"Jadwal Malam: {malam_info['jam_mulai']} - {malam_info['jam_selesai']} WIB."
                    ),
                    "code": "NO_ACTIVE_SESSION",
                    "location_valid": False,
                }

        # ── 2. Cek duplikat absensi ──────────────────────────────────────────
        existing = MahasiswaPresensiRepository.get_by_user_tanggal_sesi(
            user_id, tanggal_hari_ini, tipe_sesi
        )
        if existing:
            return None, {
                "message": (
                    f"Anda sudah melakukan absensi untuk sesi '{tipe_sesi.capitalize()}' "
                    f"pada tanggal {tanggal_hari_ini.isoformat()}."
                ),
                "code": "DUPLICATE_ATTENDANCE",
                "location_valid": True,
            }

        # ── 3. Point-in-Polygon validation (flagging, tidak menolak di luar area) ──
        area = AreaAbsensiRepository.find_area_containing_point(
            latitude, longitude, gedung_id=student_gedung_id
        )
        area_id = area.id if area else None
        area_nama = area.nama if area else "Di Luar Area Gedung"
        location_valid = area is not None

        keterangan_items = []
        if tipe_sesi == "kegiatan":
            act_name = sesi_info.get("nama_sesi", "Kegiatan Asrama")
            if user_keterangan:
                if act_name.lower() in user_keterangan.lower():
                    keterangan_items.append(user_keterangan)
                else:
                    keterangan_items.append(f"Kegiatan: {act_name} | {user_keterangan}")
            else:
                keterangan_items.append(f"Kegiatan: {act_name}")
        elif user_keterangan:
            keterangan_items.append(user_keterangan)

        if not area:
            keterangan_items.append("Di luar area absensi gedung")

        max_accuracy = Config.MAX_GPS_ACCURACY_METERS
        if accuracy is not None and accuracy > max_accuracy:
            keterangan_items.append(f"Akurasi GPS +/- {accuracy:.0f}m")

        # ── 4. Simpan foto selfie ────────────────────────────────────────────
        try:
            foto_path = save_absensi_photo(
                parsed["foto"], user_id, detected_mime=parsed.get("foto_mime")
            )
        except Exception:
            return None, {
                "message": "Gagal menyimpan foto absensi. Coba lagi.",
                "code": "PHOTO_SAVE_ERROR",
                "location_valid": location_valid,
            }

        # ── 5. Tentukan status absensi (WIB) ─────────────────────────────────
        now = now_wib_naive()
        status = "hadir"
        waktu_mulai_dt = sesi_info.get("waktu_mulai_dt")
        waktu_selesai_dt = sesi_info.get("waktu_selesai_dt")

        is_past_deadline = is_late_submission or (waktu_selesai_dt is not None and now > waktu_selesai_dt)
        is_past_start_tolerance = (
            tipe_sesi != "kegiatan"
            and waktu_mulai_dt is not None
            and (now - waktu_mulai_dt).total_seconds() > 15 * 60
        )

        if is_past_deadline:
            status = "terlambat"
            keterangan_items.append("Presensi susulan (melewati batas akhir sesi)")
        elif is_past_start_tolerance:
            status = "terlambat"
            keterangan_items.append("Presensi terlambat (melewati toleransi 15 menit awal sesi)")

        final_keterangan = " | ".join(keterangan_items) if keterangan_items else None

        # ── 6. Simpan record presensi (handle concurrent duplicate cleanly) ──
        try:
            presensi = MahasiswaPresensiRepository.create_from_selfie({
                "user_id": user_id,
                "nim": nim,
                "tanggal": tanggal_hari_ini,
                "waktu": now,
                "sesi": tipe_sesi,
                "latitude": latitude,
                "longitude": longitude,
                "accuracy": accuracy,
                "status": status,
                "foto_wajah": foto_path,
                "area_absensi_id": area_id,
                "keterangan": final_keterangan,
                "gedung_id": student_gedung_id,
            })
        except IntegrityError:
            db.session.rollback()
            delete_file(foto_path)
            return None, {
                "message": (
                    f"Anda sudah melakukan absensi untuk sesi '{tipe_sesi.capitalize()}' "
                    f"pada tanggal {tanggal_hari_ini.isoformat()}."
                ),
                "code": "DUPLICATE_ATTENDANCE",
                "location_valid": location_valid,
            }
        except Exception:
            db.session.rollback()
            delete_file(foto_path)
            return None, {
                "message": "Gagal menyimpan data absensi. Coba lagi.",
                "code": "DB_ERROR",
                "location_valid": location_valid,
            }

        return {
            "id": presensi.id,
            "sesi": tipe_sesi,
            "status": status,
            "area_nama": area_nama,
            "location_valid": location_valid,
            "keterangan": final_keterangan,
            "waktu": presensi.waktu.isoformat(),
            "foto_wajah": foto_path,
        }, None
