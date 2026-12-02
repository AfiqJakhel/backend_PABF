"""
Script migrasi manual untuk memindahkan foto absensi lama dari
`uploads/absensi/` ke `private_uploads/absensi/` dan memperbarui kolom `foto_wajah`.
Jalankan secara manual hanya setelah backup:
    python scripts/pindah_foto_absensi.py
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.core.extensions import db
from app.models.presensi import Presensi


def main():
    app = create_app()
    with app.app_context():
        old_root = app.config["UPLOAD_FOLDER"]
        new_root = app.config["ABSENSI_UPLOAD_FOLDER"]
        records = Presensi.query.filter(Presensi.foto_wajah.isnot(None)).all()
        moved = 0
        for p in records:
            rel = p.foto_wajah.lstrip("/\\")
            old_path = os.path.join(old_root, rel)
            new_rel = rel[len("absensi/"):] if rel.startswith("absensi/") else rel
            new_path = os.path.join(new_root, new_rel)
            if os.path.isfile(old_path):
                os.makedirs(os.path.dirname(new_path), exist_ok=True)
                shutil.move(old_path, new_path)
                p.foto_wajah = new_rel.replace("\\", "/")
                moved += 1
        db.session.commit()
        print(f"Selesai memindahkan {moved} file foto absensi.")


if __name__ == "__main__":
    main()
