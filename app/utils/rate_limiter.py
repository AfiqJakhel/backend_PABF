"""
In-memory, thread-safe rate limiter untuk endpoint sensitif seperti login.
- Menggunakan time.monotonic() agar kebal terhadap perubahan jam sistem.
- Membersihkan key kadaluarsa (eviction) untuk mencegah kebocoran memori (unbounded dict growth).
"""

import time
from threading import Lock


class SimpleRateLimiter:
    def __init__(self, max_keys: int = 10000):
        self._lock = Lock()
        self._max_keys = max_keys
        # key -> (list[float], last_window_seconds)
        self._attempts: dict[str, list[float]] = {}

    def _evict_if_needed(self, now: float, window_seconds: int) -> None:
        """Bersihkan key kosong/kadaluarsa saat ukuran dictionary membesar."""
        if len(self._attempts) < self._max_keys:
            return
        cutoff = now - window_seconds
        expired_keys = [
            k for k, ts_list in self._attempts.items()
            if not any(t > cutoff for t in ts_list)
        ]
        for k in expired_keys:
            self._attempts.pop(k, None)

        # Jika masih penuh (mis. serangan flood IP acak), buang entri tertua
        while len(self._attempts) >= self._max_keys:
            oldest_key = next(iter(self._attempts))
            self._attempts.pop(oldest_key, None)

    def is_rate_limited(self, key: str, max_attempts: int, window_seconds: int) -> bool:
        """Mengecek apakah key telah melebihi max_attempts dalam window_seconds terakhir."""
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            timestamps = self._attempts.get(key)
            if not timestamps:
                return False
            valid_timestamps = [t for t in timestamps if t > cutoff]
            if not valid_timestamps:
                self._attempts.pop(key, None)
                return False
            self._attempts[key] = valid_timestamps
            return len(valid_timestamps) >= max_attempts

    def record_attempt(self, key: str, window_seconds: int = 900) -> None:
        """Mencatat satu percobaan gagal (misalnya login gagal)."""
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            self._evict_if_needed(now, window_seconds)
            timestamps = self._attempts.get(key, [])
            valid_timestamps = [t for t in timestamps if t > cutoff]
            valid_timestamps.append(now)
            self._attempts[key] = valid_timestamps

    def clear(self, key: str) -> None:
        """Menghapus riwayat percobaan jika login berhasil."""
        with self._lock:
            self._attempts.pop(key, None)


# Singleton instance
login_rate_limiter = SimpleRateLimiter()
