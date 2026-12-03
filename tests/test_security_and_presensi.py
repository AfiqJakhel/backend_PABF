import io
import os
import tempfile
import pytest

from app import create_app
from app.core.extensions import db
from app.models.user import User
from app.models.presensi import Presensi
from app.utils.csv_safety import sanitize_csv_cell
from app.utils.rate_limiter import login_rate_limiter
from config import TestingConfig


@pytest.fixture
def sec_app():
    temp_dir = tempfile.mkdtemp()

    class SecTestConfig(TestingConfig):
        IZIN_UPLOAD_FOLDER = os.path.join(temp_dir, "izin")
        ABSENSI_UPLOAD_FOLDER = os.path.join(temp_dir, "absensi")
        LOGIN_RATE_LIMIT_ATTEMPTS = 5
        LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60

    app = create_app(SecTestConfig)
    with app.app_context():
        db.create_all()
        u1 = User(nim="mhs_sec1", nama="Mhs 1", role="mahasiswa")
        u1.set_password("pass123")
        u2 = User(nim="mhs_sec2", nama="Mhs 2", role="mahasiswa")
        u2.set_password("pass123")
        u3 = User(nim="mhs_must", nama="Mhs Must", role="mahasiswa", must_change_password=True)
        u3.set_password("pass123")
        db.session.add_all([u1, u2, u3])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def sec_client(sec_app):
    return sec_app.test_client()


def test_csv_injection_sanitized():
    assert sanitize_csv_cell("=CMD()") == "'=CMD()"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-1") == "'-1"
    assert sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert sanitize_csv_cell("Normal") == "Normal"
    assert sanitize_csv_cell(None) == ""


def test_rate_limit_cannot_be_bypassed_by_xff(sec_client, sec_app):
    with sec_app.app_context():
        login_rate_limiter.clear_all()
    for i in range(5):
        res = sec_client.post(
            "/api/auth/login",
            json={"nim": "mhs_sec1", "password": "wrong"},
            headers={"X-Forwarded-For": f"10.0.0.{i+1}"},
        )
        assert res.status_code == 401
    res6 = sec_client.post(
        "/api/auth/login",
        json={"nim": "mhs_sec1", "password": "wrong"},
        headers={"X-Forwarded-For": "10.0.0.99"},
    )
    assert res6.status_code == 429


def test_logout_revokes_token(sec_client):
    login_res = sec_client.post("/api/auth/login", json={"nim": "mhs_sec1", "password": "pass123"})
    assert login_res.status_code == 200
    token = login_res.get_json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me_before = sec_client.get("/api/auth/me", headers=headers)
    assert me_before.status_code == 200

    logout_res = sec_client.post("/api/auth/logout", headers=headers)
    assert logout_res.status_code == 200

    me_after = sec_client.get("/api/auth/me", headers=headers)
    assert me_after.status_code == 401


def test_must_change_password_blocks_other_endpoints(sec_client):
    login_res = sec_client.post("/api/auth/login", json={"nim": "mhs_must", "password": "pass123"})
    token = login_res.get_json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    blocked = sec_client.get("/api/auth/me", headers=headers)
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "PASSWORD_WAJIB_DIGANTI"

    change_res = sec_client.post(
        "/api/auth/ganti-password",
        json={"password_lama": "pass123", "password_baru": "newpass123"},
        headers=headers,
    )
    assert change_res.status_code == 200

    me_ok = sec_client.get("/api/auth/me", headers=headers)
    assert me_ok.status_code == 200


def test_presensi_foto_requires_auth_and_owner(sec_client, sec_app):
    with sec_app.app_context():
        u1 = User.query.filter_by(nim="mhs_sec1").first()
        p = Presensi(user_id=u1.id, nim=u1.nim, sesi="subuh", foto_wajah="1/test.jpg")
        db.session.add(p)
        db.session.commit()
        pid = p.id

    no_auth = sec_client.get(f"/api/presensi/{pid}/foto")
    assert no_auth.status_code == 401

    login_u2 = sec_client.post("/api/auth/login", json={"nim": "mhs_sec2", "password": "pass123"})
    t2 = login_u2.get_json()["data"]["access_token"]
    other = sec_client.get(f"/api/presensi/{pid}/foto", headers={"Authorization": f"Bearer {t2}"})
    assert other.status_code == 404


def test_fake_image_and_low_gps_accuracy_rejected(sec_client):
    login_res = sec_client.post("/api/auth/login", json={"nim": "mhs_sec1", "password": "pass123"})
    token = login_res.get_json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res_fake = sec_client.post(
        "/api/mahasiswa/presensi/absen",
        headers=headers,
        data={
            "foto": (io.BytesIO(b"not-an-image"), "test.jpg", "image/jpeg"),
            "latitude": "-0.9147",
            "longitude": "100.4583",
            "accuracy": "10",
        },
        content_type="multipart/form-data",
    )
    assert res_fake.status_code == 422

    # Valid JPEG header, but accuracy too low (200m > 50m)
    res_acc = sec_client.post(
        "/api/mahasiswa/presensi/absen",
        headers=headers,
        data={
            "foto": (io.BytesIO(b"\xFF\xD8\xFF\xE0\x00\x10JFIF"), "test.jpg", "image/jpeg"),
            "latitude": "-0.9147",
            "longitude": "100.4583",
            "accuracy": "200",
        },
        content_type="multipart/form-data",
    )
    assert res_acc.status_code == 422
    body_acc = res_acc.get_json()
    assert body_acc.get("code") == "GPS_ACCURACY_LOW" or (body_acc.get("data") or {}).get("code") == "GPS_ACCURACY_LOW"
