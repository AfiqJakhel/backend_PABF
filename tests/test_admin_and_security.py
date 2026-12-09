import io
import os
import shutil
import tempfile
from datetime import datetime, time, timedelta

import pytest
from werkzeug.datastructures import FileStorage

from app import create_app
from app.core.extensions import db
from app.models import (
    FasilitatorGedung,
    Gedung,
    Izin,
    IzinDokumen,
    Kamar,
    Kegiatan,
    Presensi,
    SesiPresensi,
    User,
)
from app.utils.file_storage import validate_image_file
from app.utils.polygon import geojson_coords_to_wkt, validate_coordinates
from app.utils.rate_limiter import login_rate_limiter
from app.utils.timezone import now_wib_naive, today_wib
from config import TestingConfig


@pytest.fixture(scope="module")
def app_ctx():
    temp_dir = tempfile.mkdtemp()

    class SecurityTestingConfig(TestingConfig):
        UPLOAD_FOLDER = os.path.join(temp_dir, "uploads")
        IZIN_UPLOAD_FOLDER = os.path.join(temp_dir, "private_izin")
        LOGIN_RATE_LIMIT_ATTEMPTS = 50
        LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60

    app = create_app(SecurityTestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture(scope="function")
def env(app_ctx):
    login_rate_limiter._attempts.clear()
    with app_ctx.app_context():
        Presensi.query.delete()
        Kegiatan.query.delete()
        IzinDokumen.query.delete()
        Izin.query.delete()
        FasilitatorGedung.query.delete()
        SesiPresensi.query.delete()
        User.query.delete()
        Kamar.query.delete()
        Gedung.query.delete()
        db.session.commit()

        db.session.add_all([
            SesiPresensi(kode="subuh", nama="Subuh", jam_mulai=time(4, 30), jam_selesai=time(6, 0)),
            SesiPresensi(kode="malam", nama="Malam", jam_mulai=time(19, 0), jam_selesai=time(21, 0)),
        ])

        admin = User(nim="admin", nama="Admin Asrama", role="admin")
        admin.set_password("admin123")
        fasil_a = User(nim="fasil_a", nama="Fasilitator A", role="fasil")
        fasil_a.set_password("fasil123")
        fasil_b = User(nim="fasil_b", nama="Fasilitator B", role="fasil")
        fasil_b.set_password("fasil123")
        db.session.add_all([admin, fasil_a, fasil_b])
        db.session.flush()

        gedung_a = Gedung(nama_gedung="Gedung A", jenis_penghuni="L", user_id=fasil_a.id)
        gedung_b = Gedung(nama_gedung="Gedung B", jenis_penghuni="P", user_id=fasil_b.id)
        gedung_c = Gedung(nama_gedung="Gedung C", jenis_penghuni="L", user_id=None)
        db.session.add_all([gedung_a, gedung_b, gedung_c])
        db.session.flush()

        db.session.add_all([
            FasilitatorGedung(fasilitator_id=fasil_a.id, gedung_id=gedung_a.id),
            FasilitatorGedung(fasilitator_id=fasil_b.id, gedung_id=gedung_b.id),
        ])

        kamar_a = Kamar(gedung_id=gedung_a.id, nomor_kamar="101", lantai=1)
        kamar_b = Kamar(gedung_id=gedung_b.id, nomor_kamar="201", lantai=2)
        db.session.add_all([kamar_a, kamar_b])
        db.session.flush()

        mhs_a = User(
            nim="2211521001",
            nama="Mahasiswa A",
            role="mahasiswa",
            jekel="L",
            kamar_id=kamar_a.id,
        )
        mhs_a.set_password("mhs123")

        mhs_b = User(
            nim="2211522001",
            nama="=CMD|' /C calc'!A0",
            role="mahasiswa",
            jekel="P",
            kamar_id=kamar_b.id,
        )
        mhs_b.set_password("mhs123")

        mhs_tanpa_kamar = User(
            nim="2211529999",
            nama="Mahasiswa Baru Tanpa Kamar",
            role="mahasiswa",
            jekel="L",
            kamar_id=None,
        )
        mhs_tanpa_kamar.set_password("mhs123")

        db.session.add_all([mhs_a, mhs_b, mhs_tanpa_kamar])
        db.session.commit()

        client = app_ctx.test_client()

        def login(nim, pwd):
            r = client.post("/api/auth/login", json={"nim": nim, "password": pwd})
            assert r.status_code == 200, r.get_json()
            return r.get_json()["data"]["access_token"]

        yield {
            "app": app_ctx,
            "client": client,
            "login": login,
            "tokens": {
                "admin": login("admin", "admin123"),
                "fasil_a": login("fasil_a", "fasil123"),
                "fasil_b": login("fasil_b", "fasil123"),
                "mhs_a": login("2211521001", "mhs123"),
                "mhs_b": login("2211522001", "mhs123"),
                "mhs_no_room": login("2211529999", "mhs123"),
            },
            "ids": {
                "admin": admin.id,
                "fasil_a": fasil_a.id,
                "fasil_b": fasil_b.id,
                "gedung_a": gedung_a.id,
                "gedung_b": gedung_b.id,
                "gedung_c": gedung_c.id,
                "kamar_a": kamar_a.id,
                "kamar_b": kamar_b.id,
                "mhs_a": mhs_a.id,
                "mhs_b": mhs_b.id,
            },
        }


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_strict_separation_admin_blocked_from_fasil_and_fasil_blocked_from_admin(env):
    client = env["client"]
    admin_hdr = _auth(env["tokens"]["admin"])
    fasil_hdr = _auth(env["tokens"]["fasil_a"])
    today_str = today_wib().isoformat()

    # Admin dilarang masuk ke seluruh modul Fasilitator & Izin -> semua 403
    for endpoint in [
        "/api/fasil/dashboard/summary",
        "/api/fasil/gedung-saya",
        "/api/fasil/mahasiswa",
        "/api/fasil/presensi/verifikasi?sesi=subuh",
        f"/api/fasil/presensi/rekap?summary=true&tanggal_mulai={today_str}&tanggal_selesai={today_str}",
        "/api/fasil/sesi",
        "/api/fasil/polygon",
        "/api/izin/review",
    ]:
        res = client.get(endpoint, headers=admin_hdr)
        assert res.status_code == 403, f"Admin seharusnya 403 di {endpoint}, dapat {res.status_code}"

    # Fasil dilarang masuk ke seluruh modul Admin -> semua 403
    for endpoint in [
        "/api/admin/gedung",
        "/api/admin/fasilitator",
        "/api/admin/kegiatan",
    ]:
        res = client.get(endpoint, headers=fasil_hdr)
        assert res.status_code == 403, f"Fasil seharusnya 403 di {endpoint}, dapat {res.status_code}"

    # Dashboard fasilitator tetap 200 (tidak crash 500) untuk fasil_a
    res_f = client.get("/api/fasil/dashboard/summary", headers=fasil_hdr)
    assert res_f.status_code == 200, res_f.get_json()
    assert res_f.get_json()["data"]["gedung"]["id"] == env["ids"]["gedung_a"]


def test_admin_manajemen_fasilitator_crud_and_building_assignment(env):
    client = env["client"]
    admin_hdr = _auth(env["tokens"]["admin"])
    ids = env["ids"]

    # 1. GET daftar gedung
    res_g = client.get("/api/admin/gedung", headers=admin_hdr)
    assert res_g.status_code == 200
    assert res_g.get_json()["data"]["total"] == 3

    # 2. POST tambah fasilitator baru dan tugaskan ke Gedung C yang kosong
    res_create = client.post(
        "/api/admin/fasilitator",
        json={
            "nim": "fasil_c",
            "nama": "Fasilitator C",
            "password": "password123",
            "email": "fasilc@unand.ac.id",
            "jekel": "L",
            "gedung_id": ids["gedung_c"],
            "role": "admin",  # Harus diabaikan dan dipaksa 'fasil' oleh server
        },
        headers=admin_hdr,
    )
    assert res_create.status_code == 201, res_create.get_json()
    created = res_create.get_json()["data"]
    assert created["role"] == "fasil"
    assert created["gedung_id"] == ids["gedung_c"]
    fasil_c_id = created["id"]

    # Verifikasi sinkronisasi gedung.user_id dan fasilitator_gedung + login langsung berfungsi
    token_c = env["login"]("fasil_c", "password123")
    res_dash_c = client.get("/api/fasil/dashboard/summary", headers=_auth(token_c))
    assert res_dash_c.status_code == 200
    assert res_dash_c.get_json()["data"]["gedung"]["id"] == ids["gedung_c"]

    # 3. Cek konflik penugasan ke Gedung A tanpa force_reassign -> 409
    res_conflict = client.put(
        f"/api/admin/fasilitator/{fasil_c_id}",
        json={"gedung_id": ids["gedung_a"]},
        headers=admin_hdr,
    )
    assert res_conflict.status_code == 409

    # 4. Update profil, reset password, dan pindah gedung dengan force_reassign=True
    res_update = client.put(
        f"/api/admin/fasilitator/{fasil_c_id}",
        json={
            "nama": "Fasilitator C Updated",
            "password": "newpassword456",
            "gedung_id": ids["gedung_a"],
            "force_reassign": True,
        },
        headers=admin_hdr,
    )
    assert res_update.status_code == 200
    assert res_update.get_json()["data"]["gedung_id"] == ids["gedung_a"]
    # Password baru langsung berlaku
    env["login"]("fasil_c", "newpassword456")

    # 5. Delete fasilitator -> gedung_a.user_id kembali kosong
    res_del = client.delete(f"/api/admin/fasilitator/{fasil_c_id}", headers=admin_hdr)
    assert res_del.status_code == 200
    gedung_a_after = db.session.get(Gedung, ids["gedung_a"])
    assert gedung_a_after.user_id is None


def test_admin_kegiatan_global_visible_to_all_students_without_building_limit(env):
    client = env["client"]
    tokens = env["tokens"]
    ids = env["ids"]

    # Fasil A sempat membuat kegiatan gedung A hari ini yang sudah ditutup
    now = now_wib_naive()
    kegiatan_lama_a = Kegiatan(
        nama_sesi="Kegiatan Internal Gedung A (Ditutup)",
        tipe_sesi="kegiatan",
        tanggal=today_wib(),
        waktu_mulai=now - timedelta(hours=2),
        waktu_selesai=now - timedelta(hours=1),
        status="ditutup",
        gedung_id=ids["gedung_a"],
        dibuat_oleh=ids["fasil_a"],
    )
    db.session.add(kegiatan_lama_a)
    db.session.commit()

    # Admin membuat kegiatan GLOBAL (mencoba menyisipkan gedung_id pun harus diabaikan -> tetap None)
    start_dt = now + timedelta(minutes=15)
    res_create = client.post(
        "/api/admin/kegiatan",
        json={
            "nama_sesi": "Apel Akbar Seluruh Asrama UNAND",
            "tanggal": today_wib().isoformat(),
            "waktu_mulai": start_dt.isoformat(),
            "gedung_id": ids["gedung_a"],  # Harus dipaksa None oleh server
            "keterangan": "Wajib hadir di lapangan utama untuk semua gedung.",
        },
        headers=_auth(tokens["admin"]),
    )
    assert res_create.status_code == 201, res_create.get_json()
    keg_data = res_create.get_json()["data"]
    assert keg_data["gedung_id"] is None
    assert keg_data["cakupan"] == "global"
    keg_id = keg_data["id"]

    # Simulasikan jam kegiatan sudah dimulai (aktif berlangsung sekarang)
    keg_obj = db.session.get(Kegiatan, keg_id)
    keg_obj.waktu_mulai = now - timedelta(minutes=5)
    db.session.commit()

    # SELURUH mahasiswa (Gedung A, Gedung B, bahkan tanpa kamar) wajib melihat & dapat mengaksesnya!
    for role_key in ("mhs_a", "mhs_b", "mhs_no_room"):
        res_keg = client.get("/api/mahasiswa/presensi/kegiatan", headers=_auth(tokens[role_key]))
        assert res_keg.status_code == 200
        items = res_keg.get_json()["data"]["items"]
        global_items = [it for it in items if it["id"] == keg_id]
        assert len(global_items) == 1, f"{role_key} tidak menerima kegiatan global Admin!"
        assert global_items[0]["cakupan"] == "global"
        assert global_items[0]["lokasi"] == "Seluruh Asrama UNAND"
        assert global_items[0]["is_aktif"] is True

        # Pada sesi-hari-ini, kegiatan global yang sedang aktif tidak boleh tertimpa kegiatan gedung A yang ditutup
        res_sesi = client.get("/api/mahasiswa/presensi/sesi", headers=_auth(tokens[role_key]))
        assert res_sesi.status_code == 200
        kegiatan_slot = next(
            s for s in res_sesi.get_json()["data"]["sesi_list"] if s["tipe_sesi"] == "kegiatan"
        )
        assert kegiatan_slot["nama_sesi"] == "Apel Akbar Seluruh Asrama UNAND"
        assert kegiatan_slot["is_aktif"] is True
        assert kegiatan_slot["cakupan"] == "global"

    # Fasilitator bisa melihat kegiatan global di daftar jadwalnya tetapi DILARANG edit/tutup/hapus (403)
    res_fasil_list = client.get("/api/fasil/sesi?tipe_sesi=kegiatan", headers=_auth(tokens["fasil_b"]))
    assert res_fasil_list.status_code == 200
    assert any(it["id"] == keg_id for it in res_fasil_list.get_json()["data"]["items"])
    assert (
        client.put(
            f"/api/fasil/sesi/{keg_id}",
            json={"nama_sesi": "Coba Ubah"},
            headers=_auth(tokens["fasil_b"]),
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/fasil/sesi/{keg_id}", headers=_auth(tokens["fasil_b"])).status_code
        == 403
    )

    # Admin bisa menutup & menghapus kegiatan global tersebut
    assert (
        client.patch(f"/api/admin/kegiatan/{keg_id}/tutup", headers=_auth(tokens["admin"])).status_code
        == 200
    )
    assert (
        client.delete(f"/api/admin/kegiatan/{keg_id}", headers=_auth(tokens["admin"])).status_code
        == 200
    )


def test_fasil_sesi_idor_blocked(env):
    client = env["client"]
    tokens = env["tokens"]
    ids = env["ids"]

    besok = (today_wib() + timedelta(days=2)).isoformat()
    res_create = client.post(
        "/api/fasil/sesi",
        json={
            "nama_sesi": "Kajian Khusus Gedung A",
            "tipe_sesi": "kegiatan",
            "tanggal": besok,
            "jam_mulai": "19:30",
        },
        headers=_auth(tokens["fasil_a"]),
    )
    assert res_create.status_code == 201, res_create.get_json()
    sesi_id = res_create.get_json()["data"]["id"]
    assert res_create.get_json()["data"]["gedung_id"] == ids["gedung_a"]

    # Fasil B dilarang mengakses/mengubah/menutup/menghapus kegiatan Gedung A -> semua 403
    assert client.get(f"/api/fasil/sesi/{sesi_id}", headers=_auth(tokens["fasil_b"])).status_code == 403
    assert (
        client.put(
            f"/api/fasil/sesi/{sesi_id}",
            json={"nama_sesi": "Dibajak Fasil B"},
            headers=_auth(tokens["fasil_b"]),
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/api/fasil/sesi/{sesi_id}/tutup", headers=_auth(tokens["fasil_b"])).status_code
        == 403
    )
    assert (
        client.delete(f"/api/fasil/sesi/{sesi_id}", headers=_auth(tokens["fasil_b"])).status_code
        == 403
    )


def test_fasil_import_csv_blocks_admin_and_fasil_overwrite(env):
    client = env["client"]
    tokens = env["tokens"]

    csv_content = (
        "NIM,Nama Panjang,Nama Panggilan,Jenis Kelamin,Email,Asal Daerah\n"
        "admin,Hacked Admin,Hack,L,hack@example.com,Padang\n"
        "fasil_b,Hacked Fasil,Hack,L,hack2@example.com,Padang\n"
        "2211521099,Mahasiswa Baru A,Baru,L,baru@example.com,Bukittinggi\n"
    ).encode("utf-8")

    res = client.post(
        "/api/fasil/mahasiswa/import-csv",
        data={"file": (io.BytesIO(csv_content), "import.csv")},
        content_type="multipart/form-data",
        headers=_auth(tokens["fasil_a"]),
    )
    assert res.status_code == 200, res.get_json()
    payload = res.get_json()["data"]
    assert payload["berhasil_dibuat"] == 1
    assert payload["gagal_count"] == 2

    admin_user = User.query.filter_by(nim="admin").first()
    fasil_b_user = User.query.filter_by(nim="fasil_b").first()
    assert admin_user.role == "admin" and admin_user.nama == "Admin Asrama"
    assert admin_user.check_password("admin123")
    assert fasil_b_user.role == "fasil" and fasil_b_user.nama == "Fasilitator B"


def test_uploads_endpoint_rbac_and_building_scope(env):
    client = env["client"]
    tokens = env["tokens"]
    ids = env["ids"]
    app = env["app"]

    photo_dir = os.path.join(app.config["UPLOAD_FOLDER"], "absensi", str(ids["mhs_a"]))
    os.makedirs(photo_dir, exist_ok=True)
    photo_path = os.path.join(photo_dir, "selfie_test.jpg")
    with open(photo_path, "wb") as f:
        f.write(b"\xff\xd8\xff\xe0" + b"\x00" * 32)

    url = f"/uploads/absensi/{ids['mhs_a']}/selfie_test.jpg"

    assert client.get(url).status_code == 401
    assert client.get(url, headers=_auth(tokens["mhs_b"])).status_code == 403
    assert client.get(url, headers=_auth(tokens["fasil_b"])).status_code == 403
    # Admin juga tidak lagi memiliki akses ke foto presensi (domain fasilitator) -> 403
    assert client.get(url, headers=_auth(tokens["admin"])).status_code == 403
    # Pemilik sendiri & fasil gedung yang sama -> 200 + nosniff
    res_own = client.get(url, headers=_auth(tokens["mhs_a"]))
    assert res_own.status_code == 200
    assert res_own.headers.get("X-Content-Type-Options") == "nosniff"
    assert client.get(url, headers=_auth(tokens["fasil_a"])).status_code == 200
    # Path traversal -> ditolak
    res_trav = client.get("/uploads/absensi/../config.py", headers=_auth(tokens["fasil_a"]))
    assert res_trav.status_code in (400, 403, 404)


def test_magic_bytes_validation_and_polygon_triangle():
    fake_jpg = FileStorage(
        stream=io.BytesIO(b"<html><script>alert(1)</script></html>"),
        filename="selfie.jpg",
        content_type="image/jpeg",
    )
    ok, _, mime = validate_image_file(fake_jpg)
    assert ok is False and mime is None

    real_jpg = FileStorage(
        stream=io.BytesIO(b"\xff\xd8\xff\xe0" + b"\x11" * 16),
        filename="selfie.jpg",
        content_type="image/jpeg",
    )
    ok2, err2, mime2 = validate_image_file(real_jpg)
    assert ok2 is True and err2 is None and mime2 == "image/jpeg"

    wkt = geojson_coords_to_wkt(
        [[[100.458, -0.914], [100.459, -0.914], [100.4585, -0.915]]]
    )
    assert wkt.startswith("POLYGON((") and wkt.endswith("))")
    assert len(wkt.split(",")) == 4

    ok_bool, _ = validate_coordinates(
        [[[True, -0.914], [100.459, -0.914], [100.4585, -0.915]]]
    )
    assert ok_bool is False
    with pytest.raises(ValueError):
        geojson_coords_to_wkt([[[True, -0.914], [100.459, -0.914], [100.4585, -0.915]]])


def test_csv_formula_injection_sanitized(env):
    client = env["client"]
    fasil_b_hdr = _auth(env["tokens"]["fasil_b"])
    ids = env["ids"]

    p = Presensi(
        user_id=ids["mhs_b"],
        nim="2211522001",
        gedung_id=ids["gedung_b"],
        tanggal=today_wib(),
        waktu=now_wib_naive(),
        sesi="subuh",
        status="hadir",
    )
    db.session.add(p)
    db.session.commit()

    today_str = today_wib().isoformat()
    res = client.get(
        f"/api/fasil/presensi/export?tanggal_mulai={today_str}&tanggal_selesai={today_str}",
        headers=fasil_b_hdr,
    )
    assert res.status_code == 200
    csv_text = res.data.decode("utf-8-sig")
    assert "'=CMD|" in csv_text

    res_detail = client.get(
        f"/api/fasil/presensi/export?tanggal_mulai={today_str}&tanggal_selesai={today_str}&mode=detail",
        headers=fasil_b_hdr,
    )
    assert res_detail.status_code == 200
    assert "'=CMD|" in res_detail.data.decode("utf-8-sig")


def test_export_csv_summary_includes_all_building_students_and_modes(env):
    client = env["client"]
    fasil_a_hdr = _auth(env["tokens"]["fasil_a"])
    ids = env["ids"]
    today_d = today_wib()
    today_str = today_d.isoformat()

    mhs_zero = User(
        nim="2211521099",
        nama="Mahasiswa Belum Absen",
        role="mahasiswa",
        jekel="L",
        kamar_id=ids["kamar_a"],
    )
    mhs_zero.set_password("mhs123")
    db.session.add(mhs_zero)

    temp_presensi = Presensi(
        user_id=ids["mhs_a"],
        nim="2211521001",
        gedung_id=ids["gedung_a"],
        tanggal=today_d,
        waktu=now_wib_naive(),
        sesi="malam",
        status="hadir",
    )
    db.session.add(temp_presensi)
    db.session.commit()

    try:
        # 1. Default mode=summary includes ALL students in Gedung A (including 0 attendance)
        res_summary = client.get(
            f"/api/fasil/presensi/export?tanggal_mulai={today_str}&tanggal_selesai={today_str}",
            headers=fasil_a_hdr,
        )
        assert res_summary.status_code == 200
        summary_csv = res_summary.data.decode("utf-8")
        assert "Hadir,Terlambat,Izin,Sakit,Alfa,Total Sesi,Persentase (%)" in summary_csv
        assert "2211521001" in summary_csv
        assert "2211521099,Mahasiswa Belum Absen" in summary_csv
        assert "2211522001" not in summary_csv

        # 2. mode=detail exports per-transaction audit rows (excludes 0-attendance student)
        res_detail = client.get(
            f"/api/fasil/presensi/export?tanggal_mulai={today_str}&tanggal_selesai={today_str}&mode=detail",
            headers=fasil_a_hdr,
        )
        assert res_detail.status_code == 200
        detail_csv = res_detail.data.decode("utf-8")
        assert "Area Polygon" in detail_csv
        assert "2211521001" in detail_csv
        assert "2211521099" not in detail_csv

        # 3. Invalid mode returns HTTP 400
        res_invalid = client.get(
            f"/api/fasil/presensi/export?tanggal_mulai={today_str}&tanggal_selesai={today_str}&mode=invalid",
            headers=fasil_a_hdr,
        )
        assert res_invalid.status_code == 400
    finally:
        db.session.delete(temp_presensi)
        db.session.delete(mhs_zero)
        db.session.commit()


def test_verifikasi_get_does_not_mutate_terlambat_to_alfa(env):
    client = env["client"]
    ids = env["ids"]

    p = Presensi(
        user_id=ids["mhs_a"],
        nim="2211521001",
        gedung_id=ids["gedung_a"],
        tanggal=today_wib(),
        waktu=now_wib_naive(),
        sesi="subuh",
        status="terlambat",
    )
    db.session.add(p)
    db.session.commit()

    res = client.get(
        "/api/fasil/presensi/verifikasi?sesi=subuh",
        headers=_auth(env["tokens"]["fasil_a"]),
    )
    assert res.status_code == 200

    db.session.expire_all()
    refreshed = db.session.get(Presensi, p.id)
    assert refreshed.status == "terlambat"
