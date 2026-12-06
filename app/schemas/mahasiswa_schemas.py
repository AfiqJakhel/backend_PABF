"""
Schemas validasi input untuk Mahasiswa.
Menggunakan validasi magic bytes gambar via file_storage.validate_image_file()
serta menolak nilai non-finite (NaN / Infinity) pada koordinat dan akurasi GPS.
"""

import math
from app.utils.file_storage import validate_image_file


def validate_submit_absensi(form_data, files) -> tuple[list, dict]:
    """
    Validasi payload multipart/form-data untuk submit absensi.

    Fields:
        foto       : file (wajib) — JPEG/PNG/WebP asli (magic bytes), maks 10 MB
        latitude   : float finite, -90..90 (wajib)
        longitude  : float finite, -180..180 (wajib)
        accuracy   : float finite, >= 0 (opsional)
        keterangan : str (opsional, maks 500 karakter)
        sesi       : 'subuh' | 'malam' | 'kegiatan' (opsional)

    Returns:
        (errors: list[str], parsed: dict)
    """
    errors = []
    parsed = {}

    # ── Foto (termasuk verifikasi magic bytes) ───────────────────────────────
    foto = files.get("foto")
    is_valid_img, img_err, detected_mime = validate_image_file(foto)
    if not is_valid_img:
        errors.append(img_err)
    else:
        parsed["foto"] = foto
        parsed["foto_mime"] = detected_mime

    # ── Latitude ─────────────────────────────────────────────────────────────
    lat_raw = form_data.get("latitude", "")
    try:
        latitude = float(lat_raw)
        if not math.isfinite(latitude) or not (-90 <= latitude <= 90):
            errors.append("'latitude' harus berupa angka valid antara -90 dan 90.")
        else:
            parsed["latitude"] = latitude
    except (ValueError, TypeError):
        errors.append("'latitude' wajib diisi dan harus berupa angka desimal.")

    # ── Longitude ────────────────────────────────────────────────────────────
    lon_raw = form_data.get("longitude", "")
    try:
        longitude = float(lon_raw)
        if not math.isfinite(longitude) or not (-180 <= longitude <= 180):
            errors.append("'longitude' harus berupa angka valid antara -180 dan 180.")
        else:
            parsed["longitude"] = longitude
    except (ValueError, TypeError):
        errors.append("'longitude' wajib diisi dan harus berupa angka desimal.")

    # ── Accuracy (opsional) ──────────────────────────────────────────────────
    acc_raw = form_data.get("accuracy")
    if acc_raw is not None and acc_raw != "":
        try:
            accuracy = float(acc_raw)
            if not math.isfinite(accuracy) or accuracy < 0:
                errors.append("'accuracy' harus berupa angka valid dan tidak boleh negatif.")
            else:
                parsed["accuracy"] = accuracy
        except (ValueError, TypeError):
            errors.append("'accuracy' harus berupa angka.")
    else:
        parsed["accuracy"] = None

    # ── Keterangan (opsional) ────────────────────────────────────────────────
    keterangan_raw = form_data.get("keterangan")
    if keterangan_raw:
        parsed["keterangan"] = str(keterangan_raw).strip()[:500] or None
    else:
        parsed["keterangan"] = None

    # ── Sesi (opsional, 'subuh' | 'malam' | 'kegiatan') ─────────────────────
    sesi_raw = form_data.get("sesi")
    if sesi_raw:
        sesi_clean = str(sesi_raw).strip().lower()
        if sesi_clean not in {"subuh", "malam", "kegiatan"}:
            errors.append("'sesi' harus salah satu dari: subuh, malam, atau kegiatan.")
        else:
            parsed["sesi"] = sesi_clean
    else:
        parsed["sesi"] = None

    return errors, parsed
