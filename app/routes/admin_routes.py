"""
Routes khusus Administrator — Hanya 2 Modul Inti:
  1. Manajemen Fasilitator & Penugasan Gedung (/api/admin/gedung, /api/admin/fasilitator*)
  2. Manajemen Kegiatan Global (/api/admin/kegiatan*) — berlaku untuk seluruh mahasiswa semua gedung

Semua route diproteksi `admin_required` (role = admin, verifikasi langsung ke DB).
Prefix Blueprint: /api/admin
"""

from flask import Blueprint
from app.middlewares.auth_middleware import admin_required

from app.controllers.admin_fasilitator_controller import (
    get_daftar_gedung,
    get_daftar_fasilitator,
    tambah_fasilitator,
    update_fasilitator,
    hapus_fasilitator,
)
from app.controllers.admin_kegiatan_controller import (
    get_daftar_kegiatan_admin,
    buat_kegiatan_admin,
    get_detail_kegiatan_admin,
    update_kegiatan_admin,
    tutup_kegiatan_admin,
    hapus_kegiatan_admin,
)

admin_bp = Blueprint("admin", __name__)

# ─── 1. Manajemen Fasilitator & Daftar Gedung ────────────────────────────────

admin_bp.add_url_rule(
    "/gedung",
    view_func=admin_required(get_daftar_gedung),
    methods=["GET"],
    endpoint="get_daftar_gedung",
)

admin_bp.add_url_rule(
    "/fasilitator",
    view_func=admin_required(get_daftar_fasilitator),
    methods=["GET"],
    endpoint="get_daftar_fasilitator",
)

admin_bp.add_url_rule(
    "/fasilitator",
    view_func=admin_required(tambah_fasilitator),
    methods=["POST"],
    endpoint="tambah_fasilitator",
)

admin_bp.add_url_rule(
    "/fasilitator/<int:fasil_id>",
    view_func=admin_required(update_fasilitator),
    methods=["PUT"],
    endpoint="update_fasilitator",
)

admin_bp.add_url_rule(
    "/fasilitator/<int:fasil_id>",
    view_func=admin_required(hapus_fasilitator),
    methods=["DELETE"],
    endpoint="hapus_fasilitator",
)

# ─── 2. Manajemen Kegiatan Global (Seluruh Mahasiswa Semua Gedung) ───────────

admin_bp.add_url_rule(
    "/kegiatan",
    view_func=admin_required(get_daftar_kegiatan_admin),
    methods=["GET"],
    endpoint="get_daftar_kegiatan_admin",
)

admin_bp.add_url_rule(
    "/kegiatan",
    view_func=admin_required(buat_kegiatan_admin),
    methods=["POST"],
    endpoint="buat_kegiatan_admin",
)

admin_bp.add_url_rule(
    "/kegiatan/<int:kegiatan_id>",
    view_func=admin_required(get_detail_kegiatan_admin),
    methods=["GET"],
    endpoint="get_detail_kegiatan_admin",
)

admin_bp.add_url_rule(
    "/kegiatan/<int:kegiatan_id>",
    view_func=admin_required(update_kegiatan_admin),
    methods=["PUT"],
    endpoint="update_kegiatan_admin",
)

admin_bp.add_url_rule(
    "/kegiatan/<int:kegiatan_id>/tutup",
    view_func=admin_required(tutup_kegiatan_admin),
    methods=["PATCH"],
    endpoint="tutup_kegiatan_admin",
)

admin_bp.add_url_rule(
    "/kegiatan/<int:kegiatan_id>",
    view_func=admin_required(hapus_kegiatan_admin),
    methods=["DELETE"],
    endpoint="hapus_kegiatan_admin",
)
