from datetime import datetime, date
from app.core.extensions import db
from app.utils.timezone import now_utc_naive, now_wib_naive, today_wib


class SesiAbsensi(db.Model):
    """
    Model untuk menyimpan data sesi absensi / kegiatan yang dibuat oleh Fasilitator atau Admin.
    Satu sesi bisa berupa sesi pagi (subuh), malam, atau kegiatan tertentu.
    Tabel database: `kegiatan`.
    `gedung_id = NULL` menandakan kegiatan global (berlaku untuk seluruh gedung asrama).
    """
    __tablename__ = 'kegiatan'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    nama_sesi = db.Column(db.String(100), nullable=False)
    # Tipe sesi: 'subuh', 'malam', 'kegiatan'
    tipe_sesi = db.Column(db.String(20), nullable=False, default='malam')
    tanggal = db.Column(db.Date, nullable=False, default=today_wib, index=True)
    waktu_mulai = db.Column(db.DateTime, nullable=False)
    waktu_selesai = db.Column(db.DateTime, nullable=True)
    # Status sesi: 'aktif', 'ditutup'
    status = db.Column(db.String(20), nullable=False, default='aktif')
    # Gedung pemilik kegiatan (NULL = global seluruh gedung / dibuat Admin)
    gedung_id = db.Column(
        db.Integer,
        db.ForeignKey('gedung.id', name='fk_kegiatan_gedung_id', ondelete='SET NULL'),
        nullable=True,
        index=True
    )
    # ID fasilitator/admin yang membuat sesi
    dibuat_oleh = db.Column(
        db.Integer,
        db.ForeignKey('users.id', ondelete='SET NULL'),
        nullable=True,
        index=True
    )
    keterangan = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=now_utc_naive)
    updated_at = db.Column(db.DateTime, default=now_utc_naive, onupdate=now_utc_naive)

    # Relasi ke user (pembuat sesi) & gedung
    fasilitator = db.relationship(
        'User',
        foreign_keys=[dibuat_oleh],
        backref=db.backref('sesi_dibuat', lazy='dynamic')
    )
    gedung = db.relationship(
        'Gedung',
        foreign_keys=[gedung_id],
        backref=db.backref('daftar_kegiatan', lazy='dynamic')
    )

    def __init__(
        self,
        nama_sesi: str = "",
        tipe_sesi: str = "malam",
        tanggal: date = None,
        waktu_mulai: datetime = None,
        waktu_selesai: datetime = None,
        status: str = "aktif",
        dibuat_oleh: int = None,
        gedung_id: int = None,
        keterangan: str = None,
        **kwargs
    ):
        super().__init__(**kwargs)
        self.nama_sesi = nama_sesi
        self.tipe_sesi = tipe_sesi
        self.tanggal = tanggal or today_wib()
        self.waktu_mulai = waktu_mulai
        self.waktu_selesai = waktu_selesai
        self.status = status
        self.dibuat_oleh = dibuat_oleh
        self.gedung_id = gedung_id
        self.keterangan = keterangan

    @property
    def is_aktif(self) -> bool:
        """Cek apakah sesi masih dalam rentang waktu aktif (WIB) dan belum ditutup."""
        if self.status != 'aktif' or self.waktu_mulai is None:
            return False
        now = now_wib_naive()
        if self.waktu_selesai is not None:
            return self.waktu_mulai <= now <= self.waktu_selesai
        return self.waktu_mulai <= now

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'nama_sesi': self.nama_sesi,
            'tipe_sesi': self.tipe_sesi,
            'tanggal': self.tanggal.isoformat() if self.tanggal else None,
            'waktu_mulai': self.waktu_mulai.isoformat() if self.waktu_mulai else None,
            'waktu_selesai': self.waktu_selesai.isoformat() if self.waktu_selesai else None,
            'status': self.status,
            'is_aktif': self.is_aktif,
            'gedung_id': self.gedung_id,
            'nama_gedung': self.gedung.nama_gedung if self.gedung else 'Semua Gedung (Global)',
            'dibuat_oleh': self.dibuat_oleh,
            'nama_fasilitator': self.fasilitator.nama if self.fasilitator else None,
            'keterangan': self.keterangan,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<Kegiatan {self.nama_sesi} - {self.tanggal} [{self.status}]>"


# Alias Kegiatan untuk kompatibilitas dan kejelasan nama domain
Kegiatan = SesiAbsensi
