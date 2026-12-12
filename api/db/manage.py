"""Обслуживание базы данных.

    python db/manage.py schema        создать схему и таблицы
    python db/manage.py seed small    малое наполнение (сотни выдач)
    python db/manage.py seed work     рабочее наполнение (100 000 выдач)
    python db/manage.py counts        число записей по таблицам
    python db/manage.py files         объём файлов книг в базе и в хранилище
    python db/manage.py move-files    перенести файлы книг из базы в хранилище
"""

import asyncio
import hashlib
import re
import sys
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import storage  # noqa: E402
from app.config import settings  # noqa: E402
from db import seed  # noqa: E402

TABLES = ["accounts", "readers", "books", "copies", "loans", "book_files"]


def schema_name() -> str:
    name = settings.db_schema
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise SystemExit(f"недопустимое имя схемы: {name!r}")
    return name


async def connect() -> asyncpg.Connection:
    dsn = settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(dsn, server_settings={"search_path": schema_name()})


async def apply_schema(conn: asyncpg.Connection) -> None:
    sql = (Path(__file__).parent / "schema.sql").read_text()
    await conn.execute(sql.replace(":schema", schema_name()))


async def counts(conn: asyncpg.Connection) -> dict[str, int]:
    return {t: await conn.fetchval(f"SELECT count(*) FROM {t}") for t in TABLES}


async def file_volume(conn: asyncpg.Connection) -> dict[str, int]:
    row = await conn.fetchrow(
        """
        SELECT count(*) FILTER (WHERE kind = 'cover') AS covers,
               count(*) FILTER (WHERE kind = 'scan') AS scans,
               coalesce(sum(size), 0) AS declared_bytes,
               pg_total_relation_size('book_files') AS table_on_disk
        FROM book_files
        """
    )
    storage.ensure_bucket()
    objects, stored = storage.volume()
    return {**dict(row), "bucket_objects": objects, "bucket_bytes": stored}


async def move_files(conn: asyncpg.Connection) -> int:
    has_data = await conn.fetchval(
        """
        SELECT EXISTS (SELECT 1 FROM information_schema.columns
                       WHERE table_schema = $1 AND table_name = 'book_files' AND column_name = 'data')
        """,
        schema_name(),
    )
    if not has_data:
        return 0
    storage.ensure_bucket()
    rows = await conn.fetch("SELECT book_id, kind, content_type, sha256, data FROM book_files")
    async with conn.transaction():
        await conn.execute("ALTER TABLE book_files ADD COLUMN object_key text")
        for r in rows:
            key = storage.object_key(r["book_id"], r["kind"], r["sha256"])
            storage.put(key, r["data"], r["content_type"])
            if hashlib.sha256(storage.read(key)).hexdigest() != r["sha256"]:
                raise SystemExit(f"контрольная сумма не сходится: книга {r['book_id']}, {r['kind']}")
            await conn.execute(
                "UPDATE book_files SET object_key = $1 WHERE book_id = $2 AND kind = $3",
                key, r["book_id"], r["kind"],
            )
        await conn.execute("ALTER TABLE book_files ALTER COLUMN object_key SET NOT NULL, DROP COLUMN data")
    await conn.execute("VACUUM FULL book_files")
    return len(rows)


async def main(argv: list[str]) -> None:
    if not argv:
        raise SystemExit(__doc__)
    conn = await connect()
    try:
        if argv[0] == "schema":
            await apply_schema(conn)
            print(f"схема {schema_name()} готова")
        elif argv[0] == "seed" and len(argv) == 2 and argv[1] in seed.SIZES:
            await seed.load(conn, argv[1])
            for table, n in (await counts(conn)).items():
                print(f"{table:<10}{n:>10}")
        elif argv[0] == "counts":
            for table, n in (await counts(conn)).items():
                print(f"{table:<10}{n:>10}")
        elif argv[0] == "files":
            for name, n in (await file_volume(conn)).items():
                print(f"{name:<16}{n:>14}")
        elif argv[0] == "move-files":
            print(f"перенесено файлов: {await move_files(conn)}")
        else:
            raise SystemExit(__doc__)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
