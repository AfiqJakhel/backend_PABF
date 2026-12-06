"""
Utility functions untuk konversi dan validasi koordinat polygon.

Konvensi koordinat:
  - GeoJSON  : [longitude, latitude]  (X, Y)
  - WKT      : POLYGON((longitude latitude, ...))
  - Leaflet  : LatLng(latitude, longitude)
"""

import math


def _is_valid_number(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def geojson_coords_to_wkt(coordinates: list) -> str:
    """
    Konversi GeoJSON polygon coordinates ke WKT POLYGON string.
    Menutup exterior ring secara otomatis apabila titik awal != titik akhir
    sebelum memvalidasi minimal 4 koordinat (3 titik unik + titik penutup).
    """
    if not coordinates or not coordinates[0]:
        raise ValueError("Koordinat polygon tidak boleh kosong.")

    exterior_ring = []
    for pt in coordinates[0]:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise ValueError("Setiap titik polygon harus berupa pasangan [longitude, latitude].")
        if not _is_valid_number(pt[0]) or not _is_valid_number(pt[1]):
            raise ValueError("Koordinat polygon harus berupa angka valid (bukan boolean/NaN).")
        exterior_ring.append([float(pt[0]), float(pt[1])])

    if len(exterior_ring) < 3:
        raise ValueError("Polygon harus memiliki minimal 3 titik unik.")

    # Tutup ring terlebih dahulu jika titik pertama != titik terakhir
    if exterior_ring[0] != exterior_ring[-1]:
        exterior_ring = exterior_ring + [exterior_ring[0]]

    unique_points = {(pt[0], pt[1]) for pt in exterior_ring[:-1]}
    if len(unique_points) < 3 or len(exterior_ring) < 4:
        raise ValueError(
            "Polygon harus memiliki minimal 3 titik unik "
            "(4 koordinat termasuk titik penutup)."
        )

    points = ", ".join(f"{lon} {lat}" for lon, lat in exterior_ring)
    return f"POLYGON(({points}))"


def wkt_to_geojson_coords(wkt: str) -> list:
    """Konversi WKT POLYGON string ke GeoJSON coordinates [[[lon, lat], ...]]."""
    try:
        start = wkt.index("((") + 2
        end = wkt.rindex("))")
        inner = wkt[start:end]

        coords = []
        for pair in inner.split(","):
            parts = pair.strip().split()
            if len(parts) >= 2:
                coords.append([float(parts[0]), float(parts[1])])

        return [coords]
    except Exception:
        return [[]]


def validate_coordinates(coordinates: list) -> tuple[bool, str | None]:
    """Validasi format GeoJSON polygon coordinates (minimal 3 titik unik, bukan bool/NaN)."""
    if not isinstance(coordinates, list) or len(coordinates) == 0:
        return False, "Koordinat harus berupa array GeoJSON yang valid."

    ring = coordinates[0]
    if not isinstance(ring, list) or len(ring) < 3:
        return False, "Polygon harus memiliki minimal 3 titik."

    unique_points = set()
    for point in ring:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            return False, "Setiap titik harus berupa [longitude, latitude]."
        lon, lat = point[0], point[1]
        if not _is_valid_number(lon) or not _is_valid_number(lat):
            return False, "Koordinat harus berupa angka valid (bukan boolean/NaN)."
        if not (-180 <= lon <= 180):
            return False, f"Longitude harus antara -180 dan 180. Diterima: {lon}"
        if not (-90 <= lat <= 90):
            return False, f"Latitude harus antara -90 dan 90. Diterima: {lat}"
        unique_points.add((float(lon), float(lat)))

    if len(unique_points) < 3:
        return False, "Polygon harus memiliki minimal 3 titik koordinat unik."

    return True, None
