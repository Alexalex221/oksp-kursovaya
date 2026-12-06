"""Обслуживание базы данных.

    python db/manage.py schema        создать схему и таблицы
    python db/manage.py seed small    малое наполнение (сотни выдач)
    python db/manage.py seed work     рабочее наполнение (100 000 выдач)
    python db/manage.py counts        число записей по таблицам
    python db/manage.py files         объём файлов книг в базе
"""

import asyncio
import re
import sys
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
               coalesce(sum(octet_length(data)), 0) AS bytes_in_rows,
               pg_total_relation_size('book_files') AS table_on_disk
        FROM book_files
        """
    )
    return dict(row)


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
        else:
            raise SystemExit(__doc__)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
