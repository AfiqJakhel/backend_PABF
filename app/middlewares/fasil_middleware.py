from functools import wraps
from flask import jsonify, g
from flask_jwt_extended import verify_jwt_in_request, get_jwt
from app.middlewares.auth_middleware import _load_user_from_jwt


def fasil_required(fn):
    """
    Decorator/Middleware untuk memproteksi endpoint khusus Fasilitator Gedung.
    - Memverifikasi keberadaan token JWT yang valid.
    - Memverifikasi langsung ke database bahwa akun masih ada dan role adalah 'fasil'.
    - Role 'admin' dipisahkan secara tegas ke portal /api/admin/*.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            verify_jwt_in_request()
        except Exception:
            return jsonify({
                "success": False,
                "message": "Token tidak valid atau sudah kadaluarsa. Silakan login kembali.",
                "data": None
            }), 401

        claims = get_jwt()
        role = claims.get("role", "")

        if role != "fasil":
            return jsonify({
                "success": False,
                "message": "Akses ditolak. Endpoint ini khusus untuk Fasilitator Gedung.",
                "data": None
            }), 403

        user = _load_user_from_jwt()
        if not user:
            return jsonify({
                "success": False,
                "message": "Pengguna tidak ditemukan atau sesi tidak valid. Silakan login kembali.",
                "data": None
            }), 401

        if user.role != "fasil":
            return jsonify({
                "success": False,
                "message": "Akses ditolak. Endpoint ini khusus untuk Fasilitator Gedung.",
                "data": None
            }), 403

        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper
