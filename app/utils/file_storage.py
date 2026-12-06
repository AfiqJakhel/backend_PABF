"""
Helper untuk validasi (magic bytes), penyimpanan, dan penghapusan foto absensi.

Struktur folder penyimpanan:
    uploads/absensi/{user_id}/absensi_{user_id}_{YYYYMMDD}_{HHMMSS}_{uuid8}.{ext}
"""

import os
import uuid
from flask import current_app
from app.utils.timezone import now_wib_naive

ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
}
MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


def detect_image_mime_from_magic_bytes(header: bytes) -> str | None:
    """Deteksi tipe gambar asli berdasarkan signature biner (magic bytes)."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_image_file(file) -> tuple[bool, str | None, str | None]:
    """
    Validasi file foto:
    - Wajib ada dan tidak kosong
    - Ukuran file <= MAX_FILE_SIZE_BYTES (10 MB)
    - Content-Type header termasuk daftar yang diizinkan
    - Magic bytes cocok dengan JPEG, PNG, atau WebP (mencegah MIME spoofing)

    Returns:
        (is_valid, error_message, detected_mime)
    """
    if not file or not file.filename:
        return False, "File foto wajib diunggah.", None

    content_type = (file.content_type or "").lower().split(";")[0].strip()
    if content_type not in ALLOWED_CONTENT_TYPES:
        return False, (
            f"Format foto tidak didukung: '{content_type}'. "
            "Gunakan JPEG, PNG, atau WebP."
        ), None

    file.seek(0, 2)
    size = file.tell()
    file.seek(0)

    if size == 0:
        return False, "File foto tidak boleh kosong.", None
    if size > MAX_FILE_SIZE_BYTES:
        mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        return False, f"Ukuran foto melebihi batas maksimal {mb} MB.", None

    header = file.read(16)
    file.seek(0)
    detected_mime = detect_image_mime_from_magic_bytes(header)
    if not detected_mime:
        return False, "Isi berkas foto tidak valid atau korup. Unggah gambar JPEG, PNG, atau WebP asli.", None

    normalized_ct = "image/jpeg" if content_type == "image/jpg" else content_type
    if detected_mime != normalized_ct:
        return False, (
            f"Signature berkas ({detected_mime}) tidak sesuai dengan Content-Type ({content_type})."
        ), None

    return True, None, detected_mime


def save_absensi_photo(file, user_id: int, detected_mime: str | None = None) -> str:
    """
    Simpan foto absensi ke direktori upload dengan ekstensi sesuai MIME asli.
    Mengembalikan path relatif dari UPLOAD_FOLDER.
    """
    if detected_mime is None:
        is_valid, err_msg, detected_mime = validate_image_file(file)
        if not is_valid:
            raise ValueError(err_msg or "File foto tidak valid.")

    ext = MIME_TO_EXT.get(detected_mime, ".jpg")
    upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    user_folder = os.path.join(upload_root, "absensi", str(int(user_id)))
    os.makedirs(user_folder, exist_ok=True)

    now = now_wib_naive()
    date_str = now.strftime("%Y%m%d")
    time_str = now.strftime("%H%M%S")
    unique_id = uuid.uuid4().hex[:8]
    filename = f"absensi_{int(user_id)}_{date_str}_{time_str}_{unique_id}{ext}"

    abs_path = os.path.realpath(os.path.join(user_folder, filename))
    if not abs_path.startswith(upload_root + os.sep):
        raise ValueError("Path penyimpanan foto tidak valid.")

    file.seek(0)
    file.save(abs_path)

    return os.path.join("absensi", str(int(user_id)), filename).replace("\\", "/")


def delete_file(relative_path: str) -> None:
    """
    Hapus file dari storage dengan proteksi path traversal (realpath).
    Tidak melempar exception jika file tidak ditemukan.
    """
    if not relative_path:
        return
    try:
        upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
        abs_path = os.path.realpath(os.path.join(upload_root, relative_path))
        if not abs_path.startswith(upload_root + os.sep):
            return
        if os.path.isfile(abs_path):
            os.remove(abs_path)
    except Exception:
        pass
