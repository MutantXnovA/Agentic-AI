"""
Copy the local ReconX SQLite database (schema + all rows) into a hosted Turso (libSQL) database.

Run it yourself, once, before the first deployment uses the hosted database:

    set TURSO_DATABASE_URL=libsql://<your-db>-<your-org>.turso.io      (PowerShell: $env:TURSO_DATABASE_URL="...")
    set TURSO_AUTH_TOKEN=<token from the Turso dashboard>
    python backend/tools/copy_to_turso.py

Options:
    --source PATH   local database file (default: backend/reconx_financial.db)
    --force         copy even if the hosted database already has users (existing rows are replaced)

The hosted database gets exactly the local tables, ids and rows: your administrators keep their
passwords, and the fictional demo users stay deactivated. Abandoned import previews are not copied.
"""
import argparse
import os
import sqlite3
import sys

SKIP_TABLES = {'sqlite_sequence'}
SKIP_ROWS = {'pending_uploads'}
BATCH = 200


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', default=os.path.join(here, '..', 'reconx_financial.db'))
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()

    url = os.environ.get('TURSO_DATABASE_URL', '').strip()
    token = os.environ.get('TURSO_AUTH_TOKEN', '').strip()
    if not url:
        sys.exit('Set TURSO_DATABASE_URL (and TURSO_AUTH_TOKEN) first. See the instructions at the top of this file.')
    if not os.path.exists(args.source):
        sys.exit(f'Local database not found: {args.source}')

    try:
        import libsql
    except ImportError:
        sys.exit('Install the client first:  pip install libsql')

    src = sqlite3.connect(args.source)
    src.row_factory = sqlite3.Row
    dst = libsql.connect(url, auth_token=token)

    # Refuse to overwrite a hosted database that is already in use
    try:
        existing = dst.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    except ValueError:
        existing = 0
    if existing and not args.force:
        sys.exit(f'The hosted database already has {existing} users. Re-run with --force to replace its contents.')

    objects = src.execute("""
        SELECT type, name, sql FROM sqlite_master
        WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'
        ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name
    """).fetchall()
    tables = [o['name'] for o in objects if o['type'] == 'table' and o['name'] not in SKIP_TABLES]

    # Parents before children: a hosted database may not honour PRAGMA foreign_keys = OFF for the
    # whole session, so rows are written in an order that always satisfies the foreign keys.
    deps = {t: {r['table'] for r in src.execute(f'PRAGMA foreign_key_list("{t}")')} - {t} for t in tables}
    ordered, done = [], set()
    while len(ordered) < len(tables):
        ready = [t for t in tables if t not in done and deps[t] <= done | (deps[t] - set(tables))]
        if not ready:  # cycle: fall back to the remaining tables as they are
            ready = [t for t in tables if t not in done]
        for t in sorted(ready):
            ordered.append(t)
            done.add(t)
    tables = ordered

    dst.execute("PRAGMA foreign_keys = OFF")
    if args.force:
        for name in reversed(tables):
            dst.execute(f'DROP TABLE IF EXISTS "{name}"')
    for o in objects:
        if o['name'] in SKIP_TABLES:
            continue
        sql = o['sql']
        if o['type'] == 'table':
            sql = sql.replace('CREATE TABLE ', 'CREATE TABLE IF NOT EXISTS ', 1)
        elif o['type'] == 'index':
            sql = sql.replace('CREATE INDEX ', 'CREATE INDEX IF NOT EXISTS ', 1).replace('CREATE UNIQUE INDEX ', 'CREATE UNIQUE INDEX IF NOT EXISTS ', 1)
        dst.execute(sql)
    dst.commit()

    # Empty the hosted tables children-first, then fill them parents-first
    for name in reversed(tables):
        dst.execute(f'DELETE FROM "{name}"')
    dst.commit()

    total = 0
    for name in tables:
        if name in SKIP_ROWS:
            continue
        cols = [c['name'] for c in src.execute(f'PRAGMA table_info("{name}")')]
        col_list = ', '.join(f'"{c}"' for c in cols)
        marks = ', '.join('?' for _ in cols)
        rows = [tuple(r) for r in src.execute(f'SELECT {col_list} FROM "{name}"')]
        for i in range(0, len(rows), BATCH):
            dst.executemany(f'INSERT INTO "{name}" ({col_list}) VALUES ({marks})', rows[i:i + BATCH])
        dst.commit()
        total += len(rows)
        print(f'  {name:28s} {len(rows):6d} rows')
    dst.execute("PRAGMA foreign_keys = ON")
    dst.commit()

    users = dst.execute("SELECT username, is_active FROM users ORDER BY is_active DESC, id").fetchall()
    print(f'\nCopied {total} rows into the hosted database.')
    print('Active users:', ', '.join(u[0] for u in users if u[1]) or 'none')


if __name__ == '__main__':
    main()
