"""准备 PostgreSQL 16 测试库（连接参数全部来自环境变量 PG_HOST / PG_PORT / PG_USER / PG_PASSWORD）。"""

import os
import sys

import psycopg

DB = os.environ.get("PG_DATABASE", "ip_consents_2281")
MAINTENANCE = os.environ.get("PG_MAINTENANCE_DB", "postgres")


def connect(dbname: str):
    return psycopg.connect(
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        user=os.environ.get("PG_USER", "postgres"),
        password=os.environ["PG_PASSWORD"],
        dbname=dbname,
        autocommit=True,
    )


def main() -> int:
    with connect(MAINTENANCE) as conn:
        exists = conn.execute("select 1 from pg_database where datname = %s", (DB,)).fetchone()
        if not exists:
            conn.execute(f'create database "{DB}"')
            print(f"created database {DB}")
        else:
            print(f"database {DB} already exists")
    with connect(DB) as conn:
        version = conn.execute("show server_version").fetchone()[0]
        print(f"connected {DB} server_version={version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())