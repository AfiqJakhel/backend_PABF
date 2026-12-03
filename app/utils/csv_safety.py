"""Utilitas sanitasi sel CSV untuk mencegah CSV/Formula Injection."""

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value) -> str:
    """Menambahkan prefix kutip tunggal (') jika nilai diawali karakter berbahaya."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_DANGEROUS_PREFIXES):
        return f"'{text}"
    return text
