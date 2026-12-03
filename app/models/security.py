from datetime import datetime, timezone
from app.core.extensions import db


class TokenBlocklist(db.Model):
    """Menyimpan JTI token JWT yang sudah dicabut (logout)."""
    __tablename__ = "token_blocklist"

    id = db.Column(db.Integer, primary_key=True)
    jti = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class LoginRateLimit(db.Model):
    """Menyimpan percobaan login gagal per key (IP + NIM) di database."""
    __tablename__ = "login_rate_limits"

    id = db.Column(db.Integer, primary_key=True)
    rate_key = db.Column(db.String(128), nullable=False, index=True)
    attempted_at = db.Column(db.Float, nullable=False, index=True)
