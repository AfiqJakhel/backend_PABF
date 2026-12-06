"""
Schemas validasi input untuk fitur Fasilitator & Admin.
Seluruh pembacaan string aman terhadap nilai None / tipe non-string.
"""

from datetime import datetime
from app.utils.timezone import now_wib_naive

TIPE_SESI_VALID = {"subuh", "malam", "kegiatan"}
STATUS_SESI_VALID = {"aktif", "ditutup"}
STATUS_PRESENSI_VALID = {"hadir", "terlambat", "alfa", "izin", "sakit"}


def _safe_str(value, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _parse_datetime(value: str, field_name: str) -> tuple:
    """Parse string ISO-8601 menjadi naive datetime WIB."""
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            from app.utils.timezone import WIB_TZ
            dt = dt.astimezone(WIB_TZ).replace(tzinfo=None)
        return dt, None
    except (ValueError, TypeError):
        return None, f"Format '{field_name}' tidak valid. Gunakan format ISO-8601 (contoh: '2026-08-17T20:00:00')."


def validate_buat_sesi(data: dict) -> tuple:
    """Validasi payload untuk membuat sesi absensi / jadwal kegiatan baru."""
    errors = []
    parsed = {}

    nama_sesi = _safe_str(data.get("nama_sesi"))
    if not nama_sesi:
        errors.append("'nama_sesi' wajib diisi.")
    elif len(nama_sesi) > 100:
        errors.append("'nama_sesi' maksimal 100 karakter.")
    else:
        parsed["nama_sesi"] = nama_sesi

    tipe_sesi = _safe_str(data.get("tipe_sesi"), "kegiatan").lower() or "kegiatan"
    if tipe_sesi not in TIPE_SESI_VALID:
        errors.append(f"'tipe_sesi' harus salah satu dari: {', '.join(sorted(TIPE_SESI_VALID))}.")
    else:
        parsed["tipe_sesi"] = tipe_sesi

    waktu_mulai_str = _safe_str(data.get("waktu_mulai"))
    tanggal_str = _safe_str(data.get("tanggal"))
    jam_mulai_str = _safe_str(data.get("jam_mulai"))

    if not waktu_mulai_str and tanggal_str and jam_mulai_str:
        waktu_mulai_str = f"{tanggal_str}T{jam_mulai_str}:00"

    if not waktu_mulai_str:
        errors.append("'waktu_mulai' wajib diisi.")
    else:
        dt, err = _parse_datetime(waktu_mulai_str, "waktu_mulai")
        if err:
            errors.append(err)
        else:
            if dt <= now_wib_naive():
                errors.append("Jadwal tidak dapat dibuat karena waktu yang dipilih sudah berlalu.")
            else:
                parsed["waktu_mulai"] = dt
                parsed["tanggal"] = dt.date()

    waktu_selesai_str = _safe_str(data.get("waktu_selesai"))
    if waktu_selesai_str:
        dt_end, err = _parse_datetime(waktu_selesai_str, "waktu_selesai")
        if err:
            errors.append(err)
        else:
            parsed["waktu_selesai"] = dt_end
            if "waktu_mulai" in parsed and dt_end <= parsed["waktu_mulai"]:
                errors.append("'waktu_selesai' harus lebih besar dari 'waktu_mulai'.")
    else:
        parsed["waktu_selesai"] = None

    ket = _safe_str(data.get("keterangan"))
    parsed["keterangan"] = ket or None

    # Opsional gedung_id (hanya diproses bagi role admin; untuk fasil ditimpa gedung binaannya)
    if "gedung_id" in data:
        raw_gid = data.get("gedung_id")
        if raw_gid is None or raw_gid == "":
            parsed["gedung_id"] = None
        elif isinstance(raw_gid, bool):
            errors.append("'gedung_id' harus berupa integer.")
        else:
            try:
                gid = int(raw_gid)
                if gid <= 0:
                    errors.append("'gedung_id' harus bernilai positif.")
                else:
                    parsed["gedung_id"] = gid
            except (ValueError, TypeError):
                errors.append("'gedung_id' harus berupa integer.")

    return errors, parsed


def validate_update_sesi(data: dict) -> tuple:
    """Validasi payload untuk memperbarui atau menutup sesi absensi."""
    errors = []
    parsed = {}

    if "status" in data:
        status = _safe_str(data.get("status")).lower()
        if status not in STATUS_SESI_VALID:
            errors.append(f"'status' harus salah satu dari: {', '.join(sorted(STATUS_SESI_VALID))}.")
        else:
            parsed["status"] = status

    if "nama_sesi" in data:
        nama_sesi = _safe_str(data.get("nama_sesi"))
        if not nama_sesi:
            errors.append("'nama_sesi' tidak boleh kosong jika disertakan.")
        elif len(nama_sesi) > 100:
            errors.append("'nama_sesi' maksimal 100 karakter.")
        else:
            parsed["nama_sesi"] = nama_sesi

    waktu_mulai_str = _safe_str(data.get("waktu_mulai"))
    tanggal_str = _safe_str(data.get("tanggal"))
    jam_mulai_str = _safe_str(data.get("jam_mulai"))
    if not waktu_mulai_str and tanggal_str and jam_mulai_str:
        waktu_mulai_str = f"{tanggal_str}T{jam_mulai_str}:00"

    if waktu_mulai_str:
        dt, err = _parse_datetime(waktu_mulai_str, "waktu_mulai")
        if err:
            errors.append(err)
        else:
            if dt <= now_wib_naive():
                errors.append("Jadwal tidak dapat diubah ke waktu yang sudah berlalu.")
            else:
                parsed["waktu_mulai"] = dt
                parsed["tanggal"] = dt.date()

    if "waktu_selesai" in data:
        ws_str = _safe_str(data.get("waktu_selesai"))
        if ws_str:
            dt_end, err = _parse_datetime(ws_str, "waktu_selesai")
            if err:
                errors.append(err)
            else:
                parsed["waktu_selesai"] = dt_end
        else:
            parsed["waktu_selesai"] = None

    if (
        "waktu_mulai" in parsed
        and parsed.get("waktu_selesai") is not None
        and parsed["waktu_selesai"] <= parsed["waktu_mulai"]
    ):
        errors.append("'waktu_selesai' harus lebih besar dari 'waktu_mulai'.")

    if "keterangan" in data:
        ket = _safe_str(data.get("keterangan"))
        parsed["keterangan"] = ket or None

    if "gedung_id" in data:
        raw_gid = data.get("gedung_id")
        if raw_gid is None or raw_gid == "":
            parsed["gedung_id"] = None
        elif isinstance(raw_gid, bool):
            errors.append("'gedung_id' harus berupa integer.")
        else:
            try:
                gid = int(raw_gid)
                if gid <= 0:
                    errors.append("'gedung_id' harus bernilai positif.")
                else:
                    parsed["gedung_id"] = gid
            except (ValueError, TypeError):
                errors.append("'gedung_id' harus berupa integer.")

    if not parsed and not errors:
        errors.append("Tidak ada field yang dapat diperbarui. Sertakan setidaknya satu field.")

    return errors, parsed


def validate_update_presensi_manual(data: dict) -> tuple:
    """Validasi payload untuk mengubah status presensi mahasiswa secara manual."""
    errors = []
    parsed = {}

    status = _safe_str(data.get("status")).lower()
    if not status:
        errors.append("'status' wajib diisi.")
    elif status not in STATUS_PRESENSI_VALID:
        errors.append(f"'status' harus salah satu dari: {', '.join(sorted(STATUS_PRESENSI_VALID))}.")
    else:
        parsed["status"] = status

    keterangan = _safe_str(data.get("keterangan"))
    if status in ("izin", "sakit") and not keterangan:
        errors.append("'keterangan' wajib diisi ketika status adalah 'izin' atau 'sakit'.")
    else:
        parsed["keterangan"] = keterangan or None

    return errors, parsed
