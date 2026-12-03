"""
Service Layer untuk absensi self-service mahasiswa.
Business logic:
  1. Catat akurasi GPS
  2. Cek sesi absensi aktif
  3. Cek duplikat absensi
  4. Point-in-Polygon validation via MySQL ST_Contains:
     - Jika berada di dalam area: dicatat dengan area_absensi_id dan location_valid = True
     - Jika berada di luar area (jarak jauh): tetap dicatat dan disimpan berhasil (area_absensi_id = None, location_valid = False, keterangan = 'Di luar area absensi')
  5. Simpan foto
  6. Simpan record presensi
"""

from datetime import date, datetime, timedelta
from app.utils.waktu import now_jakarta, today_jakarta, JAKARTA_TZ

from config import Config
from app.repositories.area_absensi_repository import AreaAbsensiRepository
from app.repositories.mahasiswa_presensi_repository import MahasiswaPresensiRepository
from app.repositories.sesi_absensi_repository import SesiAbsensiRepository
from app.utils.file_storage import save_absensi_photo, delete_file


class MahasiswaPresensiService:
    """Business logic untuk submit absensi mahasiswa (selfie + GPS)."""

    @staticmethod
    def submit_absensi(user_id: int, nim: str, parsed: dict) -> tuple:
        """
        Proses submit absensi mahasiswa.

        Args:
            user_id : ID user dari JWT
            nim     : NIM mahasiswa
            parsed  : dict dari validate_submit_absensi(), berisi:
                      foto, latitude, longitude, accuracy, keterangan

        Returns:
            (result_dict, error_dict)  — error_dict adalah None jika sukses.
        """
        latitude = parsed["latitude"]
        longitude = parsed["longitude"]
        accuracy = parsed.get("accuracy")
        user_keterangan = parsed.get("keterangan")

        # ── 1. Cek sesi absensi aktif & waktu server ─────────────────────────
        from app.services.sesi_manager import resolve_sesi_info
        # Validasi akurasi GPS
        max_accuracy = Config.MAX_GPS_ACCURACY_METERS
        if accuracy is None or accuracy > max_accuracy:
            return None, {
                "message": f"Akurasi GPS terlalu rendah ({accuracy:.0f}m). Maksimal {max_accuracy:.0f}m.",
                "code": "GPS_ACCURACY_LOW",
                "location_valid": False,
            }

        now = now_jakarta()
        tanggal_hari_ini = today_jakarta()

        # Validasi anti-replay client_captured_at (toleransi 2 menit)
        client_captured_at = parsed.get("client_captured_at")
        if client_captured_at:
            try:
                parsed_dt = datetime.fromisoformat(client_captured_at.replace("Z", "+00:00"))
                if parsed_dt.tzinfo is not None:
                    parsed_dt = parsed_dt.astimezone(JAKARTA_TZ).replace(tzinfo=None)
                if abs((now - parsed_dt).total_seconds()) > 120:
                    return None, {
                        "message": "Waktu pengambilan foto tidak sinkron dengan server (toleransi 2 menit).",
                        "code": "CLIENT_TIME_INVALID",
                        "location_valid": False,
                    }
            except ValueError:
                return None, {
                    "message": "Format client_captured_at tidak valid (harus ISO 8601).",
                    "code": "CLIENT_TIME_INVALID",
                    "location_valid": False,
                }

        requested_sesi = parsed.get("sesi")
        is_late_submission = False

        if requested_sesi == "kegiatan":
            from app.models.user import User
            from app.models.sesi_absensi import SesiAbsensi
            student = User.query.get(user_id)
            fasil_id = None
            student_gedung_nama = "gedung Anda"
            if student and student.kamar_ref and student.kamar_ref.gedung:
                fasil_id = student.kamar_ref.gedung.user_id
                student_gedung_nama = student.kamar_ref.gedung.nama_gedung

            sesi_kegiatan = None
            if fasil_id:
                sesi_kegiatan = SesiAbsensi.query.filter(
                    SesiAbsensi.tipe_sesi == 'kegiatan',
                    SesiAbsensi.tanggal == tanggal_hari_ini,
                    SesiAbsensi.dibuat_oleh == fasil_id
                ).order_by(SesiAbsensi.created_at.desc()).first()

            if not sesi_kegiatan:
                return None, {
                    "message": f"Tidak dapat mengambil presensi. Tidak ada kegiatan yang dijadwalkan oleh Fasilitator di {student_gedung_nama} hari ini.",
                    "code": "NO_ACTIVE_SESSION",
                    "location_valid": False,
                }

            if sesi_kegiatan.status == 'ditutup':
                return None, {
                    "message": f"Kegiatan '{sesi_kegiatan.nama_sesi}' telah ditutup oleh Fasilitator.",
                    "code": "SESSION_CLOSED",
                    "location_valid": False,
                }

            if now < sesi_kegiatan.waktu_mulai:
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
            sesi_info = resolve_sesi_info(requested_sesi, target_date=tanggal_hari_ini, current_time=now)
            if not sesi_info["is_aktif"]:
                # Jika sesi telah lewat batas waktu pada hari ini, izinkan presensi susulan dengan status terlambat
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
            # Fallback jika client tidak mengirim field sesi: cari sesi yang aktif atau sesi lewat batas hari ini
            subuh_info = resolve_sesi_info("subuh", target_date=tanggal_hari_ini, current_time=now)
            malam_info = resolve_sesi_info("malam", target_date=tanggal_hari_ini, current_time=now)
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

        # ── 3. Resolusi Gedung Mahasiswa & Point-in-Polygon validation ───────
        from app.models.user import User
        student = db.session.get(User, user_id)
        student_gedung_id = student.kamar_ref.gedung_id if (student and student.kamar_ref) else None
        if not student_gedung_id:
            return None, {
                "message": "Kamar atau gedung asrama Anda belum ditentukan. Hubungi fasilitator.",
                "code": "KAMAR_BELUM_DITENTUKAN",
                "location_valid": False,
            }

        # Validasi GPS khusus terhadap polygon gedung binaan mahasiswa
        area = AreaAbsensiRepository.find_area_containing_point(
            latitude, longitude, gedung_id=student_gedung_id
        )
        if not area:
            return None, {
                "message": "Anda berada di luar area absensi gedung asrama.",
                "code": "OUT_OF_GEOFENCE",
                "location_valid": False,
            }
        area_id = area.id
        area_nama = area.nama
        location_valid = True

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

        final_keterangan = " | ".join(keterangan_items) if keterangan_items else None

        # ── 4. Simpan foto ──────────────────────────────────────────────────
        foto_path = None
        try:
            foto_path = save_absensi_photo(parsed["foto"], user_id)
        except Exception:
            return None, {
                "message": "Gagal menyimpan foto absensi. Coba lagi.",
                "code": "PHOTO_SAVE_ERROR",
                "location_valid": location_valid,
            }

        # ── 5. Tentukan status absensi ───────────────────────────────────────
        now = datetime.now()
        status = "hadir"
        waktu_mulai_dt = sesi_info.get("waktu_mulai_dt")
        waktu_selesai_dt = sesi_info.get("waktu_selesai_dt")

        # Jika sesi lewat batas waktu selesai atau lewat toleransi 15 menit (untuk sesi harian wajib), tandai terlambat
        is_past_deadline = is_late_submission or (waktu_selesai_dt and now > waktu_selesai_dt)
        is_past_start_tolerance = (
            tipe_sesi != "kegiatan"
            and waktu_mulai_dt
            and (now - waktu_mulai_dt).total_seconds() > 15 * 60
        )

        if is_past_deadline or is_past_start_tolerance:
            status = "terlambat"
            if not any("terlambat" in k.lower() for k in keterangan_items):
                keterangan_items.append("Presensi terlambat (melewati batas sesi)")
                final_keterangan = " | ".join(keterangan_items)

        # ── 6. Simpan record presensi ────────────────────────────────────────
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
                "sesi_absensi_id": sesi_kegiatan.id if tipe_sesi == "kegiatan" and sesi_kegiatan else None,
            })
        except Exception:
            # Rollback: hapus foto yang sudah tersimpan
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
            "foto_url": f"/api/presensi/{presensi.id}/foto" if foto_path else None,
        }, None
