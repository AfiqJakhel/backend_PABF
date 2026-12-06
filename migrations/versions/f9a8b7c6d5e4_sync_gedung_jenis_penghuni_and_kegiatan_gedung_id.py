"""sync_gedung_jenis_penghuni_and_add_kegiatan_gedung_id

Menyelaraskan skema migrasi Alembic terhadap model SQLAlchemy secara NON-DESTRUKTIF & idempoten:
  1. Menambahkan kolom `gedung.jenis_penghuni` (default 'L') apabila belum ada di DB.
  2. Menambahkan kolom `kegiatan.gedung_id` (nullable FK -> gedung.id, ON DELETE SET NULL)
     untuk memisahkan kegiatan per gedung (fasilitator) vs kegiatan global (admin, NULL).
  3. Melakukan backfill `kegiatan.gedung_id` untuk kegiatan eksisting yang dibuat oleh fasilitator
     berdasarkan `gedung.user_id`.

Revision ID: f9a8b7c6d5e4
Revises: 51eab23934a6
Create Date: 2026-12-06 18:25:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'f9a8b7c6d5e4'
down_revision = '51eab23934a6'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Pastikan kolom `gedung.jenis_penghuni` ada (aman untuk DB lama hasil db.create_all())
    gedung_cols = {c['name'] for c in inspector.get_columns('gedung')}
    if 'jenis_penghuni' not in gedung_cols:
        with op.batch_alter_table('gedung', schema=None) as batch_op:
            batch_op.add_column(
                sa.Column('jenis_penghuni', sa.String(length=10), server_default='L', nullable=False)
            )

    # 2. Tambahkan `kegiatan.gedung_id` (NULL = kegiatan global / dibuat Admin)
    kegiatan_cols = {c['name'] for c in inspector.get_columns('kegiatan')}
    if 'gedung_id' not in kegiatan_cols:
        with op.batch_alter_table('kegiatan', schema=None) as batch_op:
            batch_op.add_column(sa.Column('gedung_id', sa.Integer(), nullable=True))
            batch_op.create_index('ix_kegiatan_gedung_id', ['gedung_id'], unique=False)
            batch_op.create_foreign_key(
                'fk_kegiatan_gedung_id', 'gedung', ['gedung_id'], ['id'], ondelete='SET NULL'
            )

        # 3. Backfill kegiatan lama yang dibuat oleh fasilitator (berdasarkan gedung.user_id)
        gedung_t = sa.table('gedung', sa.column('id', sa.Integer), sa.column('user_id', sa.Integer))
        kegiatan_t = sa.table(
            'kegiatan',
            sa.column('gedung_id', sa.Integer),
            sa.column('dibuat_oleh', sa.Integer),
        )
        rows = bind.execute(
            sa.select(gedung_t.c.id, gedung_t.c.user_id).where(gedung_t.c.user_id.isnot(None))
        ).fetchall()
        for gid, uid in rows:
            bind.execute(
                kegiatan_t.update()
                .where(kegiatan_t.c.dibuat_oleh == uid, kegiatan_t.c.gedung_id.is_(None))
                .values(gedung_id=gid)
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    kegiatan_cols = {c['name'] for c in inspector.get_columns('kegiatan')}
    if 'gedung_id' in kegiatan_cols:
        with op.batch_alter_table('kegiatan', schema=None) as batch_op:
            batch_op.drop_constraint('fk_kegiatan_gedung_id', type_='foreignkey')
            batch_op.drop_index('ix_kegiatan_gedung_id')
            batch_op.drop_column('gedung_id')

    gedung_cols = {c['name'] for c in inspector.get_columns('gedung')}
    if 'jenis_penghuni' in gedung_cols:
        with op.batch_alter_table('gedung', schema=None) as batch_op:
            batch_op.drop_column('jenis_penghuni')
