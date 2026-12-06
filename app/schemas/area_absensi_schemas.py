"""
Schemas validasi input untuk Area Absensi (admin & fasilitator).
"""

from app.utils.polygon import validate_coordinates, geojson_coords_to_wkt


def _parse_bool(value, field_name: str = "is_active") -> tuple[bool | None, str | None]:
    if isinstance(value, bool):
        return value, None
    if isinstance(value, int) and value in (0, 1):
        return bool(value), None
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "ya"):
            return True, None
        if low in ("false", "0", "no", "tidak"):
            return False, None
    return None, f"'{field_name}' harus berupa boolean (true/false)."


def _parse_optional_gedung_id(raw) -> tuple[int | None, str | None]:
    if raw is None or raw == "":
        return None, None
    if isinstance(raw, bool):
        return None, "'gedung_id' harus berupa integer."
    try:
        gid = int(raw)
        if gid <= 0:
            return None, "'gedung_id' harus bernilai positif."
        return gid, None
    except (ValueError, TypeError):
        return None, "'gedung_id' harus berupa integer."


def validate_buat_area(data: dict) -> tuple[list, dict]:
    """
    Validasi payload untuk membuat area absensi baru.
    Mendukung `gedung_id` opsional (untuk admin; pada endpoint fasil akan ditimpa gedung binaannya).
    """
    errors = []
    parsed = {}

    raw_nama = data.get("nama")
    nama = str(raw_nama).strip() if raw_nama is not None else ""
    if not nama:
        errors.append("'nama' area absensi wajib diisi.")
    elif len(nama) > 100:
        errors.append("'nama' area absensi maksimal 100 karakter.")
    else:
        parsed["nama"] = nama

    raw_desc = data.get("deskripsi")
    parsed["deskripsi"] = str(raw_desc).strip() or None if raw_desc is not None else None

    coordinates = data.get("coordinates")
    if coordinates is None:
        errors.append("'coordinates' polygon wajib disertakan.")
    else:
        valid, coord_err = validate_coordinates(coordinates)
        if not valid:
            errors.append(f"'coordinates' tidak valid: {coord_err}")
        else:
            try:
                parsed["polygon_wkt"] = geojson_coords_to_wkt(coordinates)
            except ValueError as e:
                errors.append(str(e))

    if "is_active" in data and data["is_active"] is not None:
        val_bool, bool_err = _parse_bool(data["is_active"], "is_active")
        if bool_err:
            errors.append(bool_err)
        else:
            parsed["is_active"] = val_bool
    else:
        parsed["is_active"] = True

    if "gedung_id" in data:
        gid, gid_err = _parse_optional_gedung_id(data["gedung_id"])
        if gid_err:
            errors.append(gid_err)
        else:
            parsed["gedung_id"] = gid

    return errors, parsed


def validate_update_area(data: dict) -> tuple[list, dict]:
    """Validasi payload untuk mengupdate area absensi."""
    errors = []
    parsed = {}

    if "nama" in data:
        raw_nama = data.get("nama")
        nama = str(raw_nama).strip() if raw_nama is not None else ""
        if not nama:
            errors.append("'nama' tidak boleh kosong jika disertakan.")
        elif len(nama) > 100:
            errors.append("'nama' maksimal 100 karakter.")
        else:
            parsed["nama"] = nama

    if "deskripsi" in data:
        raw_desc = data.get("deskripsi")
        parsed["deskripsi"] = str(raw_desc).strip() or None if raw_desc is not None else None

    if "coordinates" in data:
        coordinates = data["coordinates"]
        valid, coord_err = validate_coordinates(coordinates)
        if not valid:
            errors.append(f"'coordinates' tidak valid: {coord_err}")
        else:
            try:
                parsed["polygon_wkt"] = geojson_coords_to_wkt(coordinates)
            except ValueError as e:
                errors.append(str(e))

    if "is_active" in data:
        val_bool, bool_err = _parse_bool(data["is_active"], "is_active")
        if bool_err:
            errors.append(bool_err)
        else:
            parsed["is_active"] = val_bool

    if "gedung_id" in data:
        gid, gid_err = _parse_optional_gedung_id(data["gedung_id"])
        if gid_err:
            errors.append(gid_err)
        else:
            parsed["gedung_id"] = gid

    if not parsed and not errors:
        errors.append("Tidak ada field yang dapat diperbarui.")

    return errors, parsed
