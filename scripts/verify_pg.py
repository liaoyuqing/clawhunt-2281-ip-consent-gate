"""迁移后核对：表、索引、版本号，全部从环境变量取连接参数（不含任何口令字面量）。"""

import os
import sys

import psycopg


def connect():
    return psycopg.connect(
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        user=os.environ.get("PG_USER", "postgres"),
        password=os.environ["PG_PASSWORD"],
        dbname=os.environ.get("PG_DATABASE", "ip_consents_2281"),
    )


def main() -> int:
    with connect() as conn:
        tables = sorted(
            r[0]
            for r in conn.execute(
                "select tablename from pg_tables where schemaname = 'public'"
            ).fetchall()
        )
        indexes = [
            r[0]
            for r in conn.execute(
                "select indexname from pg_indexes where tablename = 'ip_consents' order by indexname"
            ).fetchall()
        ]
        version = conn.execute("select version_num from alembic_version").fetchone()[0]
        cols = conn.execute(
            "select column_name, data_type from information_schema.columns "
            "where table_name = 'ip_consents' order by ordinal_position"
        ).fetchall()
        server_version = conn.execute("show server_version").fetchone()[0]
    print("POSTGRES_VERSION:", server_version)
    print("ALEMBIC_VERSION:", version)
    print("TABLES:", tables)
    print("IP_CONSENTS_INDEXES:", indexes)
    print("IP_CONSENTS_COLUMNS:", [(c[0], c[1]) for c in cols])
    expected = {"alembic_version", "ip_artifacts", "ip_consents", "ip_projects"}
    missing = expected - set(tables)
    if missing:
        print("MISSING_TABLES:", sorted(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())