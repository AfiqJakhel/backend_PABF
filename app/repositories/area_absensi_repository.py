"""
Repository untuk AreaAbsensi.
Mengabstraksi kueri database termasuk MySQL/MariaDB Spatial Functions
untuk Point-in-Polygon validation.
Otomatis menyesuaikan parameter `axis-order=long-lat` untuk MySQL 8.0+
(karena default SRID 4326 di MySQL 8.0 adalah lat-long, berbeda dari MariaDB).
"""

from sqlalchemy import text
from app.core.extensions import db
from app.models.area_absensi import AreaAbsensi

_AXIS_ORDER_CACHE: dict[int, bool] = {}


def _needs_mysql8_axis_order() -> bool:
    """Deteksi apakah engine saat ini adalah MySQL >= 8.0 (bukan MariaDB)."""
    try:
        engine = db.engine
        key = id(engine)
        if key in _AXIS_ORDER_CACHE:
            return _AXIS_ORDER_CACHE[key]
        if engine.dialect.name != "mysql":
            _AXIS_ORDER_CACHE[key] = False
            return False
        version_str = str(db.session.execute(text("SELECT VERSION()")).scalar() or "")
        is_mariadb = "mariadb" in version_str.lower()
        major = int(version_str.split(".", 1)[0]) if version_str and version_str[0].isdigit() else 0
        needs = (not is_mariadb) and major >= 8
        _AXIS_ORDER_CACHE[key] = needs
        return needs
    except Exception:
        return False


class AreaAbsensiRepository:
    """Data Access Object untuk tabel area_absensi."""

    @staticmethod
    def get_all(aktif_only: bool = False, gedung_id: int | None = None) -> list[AreaAbsensi]:
        """Ambil semua area absensi, opsional filter aktif dan/atau gedung."""
        query = AreaAbsensi.query
        if aktif_only:
            query = query.filter(AreaAbsensi.is_active.is_(True))
        if gedung_id is not None:
            query = query.filter(AreaAbsensi.gedung_id == gedung_id)
        return query.order_by(AreaAbsensi.created_at.desc()).all()

    @staticmethod
    def get_by_id(area_id: int) -> AreaAbsensi | None:
        """Ambil satu area berdasarkan ID."""
        return db.session.get(AreaAbsensi, area_id)

    @staticmethod
    def create(data: dict) -> AreaAbsensi:
        """Buat area baru dan simpan ke database."""
        area = AreaAbsensi(**data)
        db.session.add(area)
        db.session.commit()
        return area

    @staticmethod
    def update(area: AreaAbsensi, data: dict) -> AreaAbsensi:
        """Update atribut area dan simpan perubahan."""
        for key, value in data.items():
            if hasattr(area, key):
                setattr(area, key, value)
        db.session.commit()
        return area

    @staticmethod
    def delete(area: AreaAbsensi) -> None:
        """Hapus area dari database."""
        db.session.delete(area)
        db.session.commit()

    @staticmethod
    def toggle_active(area: AreaAbsensi) -> AreaAbsensi:
        """Toggle status is_active area."""
        area.is_active = not area.is_active
        db.session.commit()
        return area

    @staticmethod
    def get_by_gedung(gedung_id: int, aktif_only: bool = False) -> list[AreaAbsensi]:
        """Ambil semua area absensi milik gedung tertentu."""
        query = AreaAbsensi.query.filter(AreaAbsensi.gedung_id == gedung_id)
        if aktif_only:
            query = query.filter(AreaAbsensi.is_active.is_(True))
        return query.order_by(AreaAbsensi.created_at.desc()).all()

    @staticmethod
    def find_area_containing_point(
        latitude: float, longitude: float, gedung_id: int | None = None
    ) -> AreaAbsensi | None:
        """
        Cari area absensi aktif yang mengandung titik GPS user menggunakan
        Spatial Function ST_Contains dengan ST_GeomFromText (SRID 4326).
        Urutan koordinat WKT: POINT(longitude latitude).

        Jika `gedung_id` diberikan, mencocokkan polygon milik gedung tersebut
        ATAU polygon global buatan Admin (`gedung_id IS NULL`), dengan prioritas
        polygon spesifik gedung terlebih dahulu.
        """
        lat_f = float(latitude)
        lon_f = float(longitude)
        point_wkt = f"POINT({lon_f} {lat_f})"

        geom_poly = (
            "ST_GeomFromText(polygon_wkt, 4326, 'axis-order=long-lat')"
            if _needs_mysql8_axis_order()
            else "ST_GeomFromText(polygon_wkt, 4326)"
        )
        geom_pt = (
            "ST_GeomFromText(:point_wkt, 4326, 'axis-order=long-lat')"
            if _needs_mysql8_axis_order()
            else "ST_GeomFromText(:point_wkt, 4326)"
        )

        if gedung_id is not None:
            sql = text(f"""
                SELECT id FROM area_absensi
                WHERE is_active = 1
                  AND (gedung_id = :gedung_id OR gedung_id IS NULL)
                  AND ST_Contains({geom_poly}, {geom_pt})
                ORDER BY (gedung_id IS NULL) ASC, id DESC
                LIMIT 1
            """)
            params = {"point_wkt": point_wkt, "gedung_id": int(gedung_id)}
        else:
            sql = text(f"""
                SELECT id FROM area_absensi
                WHERE is_active = 1
                  AND ST_Contains({geom_poly}, {geom_pt})
                ORDER BY (gedung_id IS NULL) ASC, id DESC
                LIMIT 1
            """)
            params = {"point_wkt": point_wkt}

        row = db.session.execute(sql, params).first()
        if row:
            return db.session.get(AreaAbsensi, row[0])
        return None
