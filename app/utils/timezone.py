"""
Helper zona waktu terpusat untuk SIMAS Asrama UNAND.
- Menggunakan WIB (UTC+7) secara eksplisit agar konsisten di server lokal maupun Linux UTC.
- Menggunakan datetime.now(timezone.utc) untuk menggantikan datetime.utcnow() yang deprecated di Python 3.13.
"""

from datetime import date, datetime, timedelta, timezone

WIB_TZ = timezone(timedelta(hours=7))


def now_wib_naive() -> datetime:
    """Waktu lokal WIB (UTC+7) sebagai naive datetime untuk kolom jadwal & presensi."""
    return datetime.now(WIB_TZ).replace(tzinfo=None)


def today_wib() -> date:
    """Tanggal saat ini pada zona waktu WIB (UTC+7)."""
    return datetime.now(WIB_TZ).date()


def now_utc_naive() -> datetime:
    """Waktu UTC saat ini sebagai naive datetime (pengganti datetime.utcnow())."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
