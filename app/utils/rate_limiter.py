"""
Rate limiter berbasis database untuk endpoint sensitif seperti login.
Mencatat jumlah percobaan gagal per key (misal IP + NIM) dalam jendela waktu tertentu
agar bertahan saat restart dan bekerja untuk banyak worker.
"""

import time
from app.core.extensions import db
from app.models.security import LoginRateLimit


class DatabaseRateLimiter:
    def is_rate_limited(self, key: str, max_attempts: int, window_seconds: int) -> bool:
        """Mengecek apakah key telah melebihi max_attempts dalam window_seconds terakhir."""
        cutoff = time.time() - window_seconds
        LoginRateLimit.query.filter(
            LoginRateLimit.rate_key == key,
            LoginRateLimit.attempted_at <= cutoff,
        ).delete(synchronize_session=False)
        db.session.commit()

        count = LoginRateLimit.query.filter(
            LoginRateLimit.rate_key == key,
            LoginRateLimit.attempted_at > cutoff,
        ).count()
        return count >= max_attempts

    def record_attempt(self, key: str, window_seconds: int = 900) -> None:
        """Mencatat satu percobaan (misalnya login gagal)."""
        now = time.time()
        db.session.add(LoginRateLimit(rate_key=key, attempted_at=now))
        db.session.commit()

    def clear(self, key: str) -> None:
        """Menghapus riwayat percobaan jika login berhasil."""
        LoginRateLimit.query.filter_by(rate_key=key).delete(synchronize_session=False)
        db.session.commit()

    def clear_all(self) -> None:
        """Menghapus seluruh riwayat percobaan (khusus kebutuhan testing)."""
        LoginRateLimit.query.delete(synchronize_session=False)
        db.session.commit()


# Singleton instance
login_rate_limiter = DatabaseRateLimiter()
