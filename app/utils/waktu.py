"""
Utilitas waktu terpusat untuk zona waktu Asia/Jakarta (WIB).
Mengembalikan datetime/date naive-local agar konsisten dengan konvensi kolom
DATETIME/DATE di MySQL pada proyek ini.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    JAKARTA_TZ = ZoneInfo("Asia/Jakarta")
except ZoneInfoNotFoundError:
    JAKARTA_TZ = timezone(timedelta(hours=7))


def now_jakarta() -> datetime:
    """Mengembalikan waktu saat ini di Asia/Jakarta sebagai naive datetime."""
    return datetime.now(JAKARTA_TZ).replace(tzinfo=None)


def today_jakarta() -> date:
    """Mengembalikan tanggal saat ini di Asia/Jakarta."""
    return now_jakarta().date()
