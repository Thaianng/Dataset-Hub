# SQLite and Cloudflare D1

What is particular to SQLite, and to D1 as a hosted SQLite. Read this whenever the engine is one of them, because Postgres habits fail quietly here: types are not enforced, foreign keys may be off, ALTER TABLE is limited, and D1 has no interactive transactions.

SQLite statements marked "observed" were run on SQLite 3.53 through Node's `node:sqlite`. D1 behaviour and wrangler commands are from Cloudflare's documentation as remembered, were not run here, and change over time: confirm with `npx wrangler d1 --help` and the current D1 docs before relying on a flag or a number.

## Contents

- Which SQLite is this
- Types: affinity and STRICT
- Keys: rowid, AUTOINCREMENT, WITHOUT ROWID
- Foreign keys
- What ALTER TABLE can do
- Reading the schema
- Transactions in plain SQLite
- D1: statements, batch and transactions
- D1: limits and costs that shape queries
- D1: local and remote commands
- A dry-run script

## Which SQLite is this

```sql
SELECT sqlite_version();
```

Run it on the target, D1 included, because the version decides what SQL exists. From the SQLite release history: upsert 3.24, `RENAME COLUMN` 3.25, generated columns 3.31, `DROP COLUMN` and `RETURNING` 3.35, `STRICT` tables 3.37, the `->>` JSON operator and `unixepoch()` 3.38. A local tool can be newer than production: 3.53 accepted `ALTER TABLE ... ADD CONSTRAINT ... CHECK` and `ALTER COLUMN ... SET NOT NULL` (observed), which older versions reject as syntax errors.

Compile options differ too. `DELETE ... LIMIT` and `UPDATE ... LIMIT` were syntax errors on a standard build (observed), so write `WHERE id IN (SELECT id ... LIMIT n)`.

## Types: affinity and STRICT

A declared column type is an affinity, a preference for how to store a value, and not a check. Observed on an ordinary table with `n INTEGER, t TEXT, created INTEGER NOT NULL`:

| Inserted | Stored |
|---|---|
| `'12'` into `n` | integer 12 |
| `'twelve'` into `n` | text `'twelve'`, no error |
| `34` into `t` | text `'34'` |
| `'2026-11-17'` into `created` | text `'2026-11-17'`, no error |

Then `max(n)` returned `'twelve'` and `sum(n)` silently skipped it. One wrong write poisons sorting and comparisons for that column, since text and integers do not compare as equals.

Defences:

- New tables: declare them `STRICT`. Observed: `cannot store TEXT value in INTEGER column` for `'twelve'`, while `'12'` was still converted to 12. Allowed types in a STRICT table are INTEGER, REAL, TEXT, BLOB and ANY; `DATETIME` and `BOOLEAN` were rejected at CREATE (`unknown datatype`). Columns can still be added later with ALTER (observed).
- Existing tables: `CHECK (typeof(created) = 'integer')` on new columns, and validation at the application boundary.
- Audit before trusting a column: `SELECT typeof(created), count(*) FROM t GROUP BY 1;`.

Conventions, since SQLite has no date, boolean or decimal type:

- Instants: INTEGER epoch. Pick seconds or milliseconds once for the whole schema and put the unit in a comment; mixing them is a bug that no query reports. `unixepoch()` gives seconds.
- Calendar days: TEXT `YYYY-MM-DD`, zero-padded, computed in the product's time zone by the application.
- Booleans: INTEGER 0 or 1 (`TRUE` and `FALSE` are just 1 and 0, observed).
- Money: INTEGER minor units.
- JSON: TEXT with `CHECK (json_valid(col))`.

`LIKE` is case-insensitive for ASCII by default and `=` is case-sensitive. A unique index on `email` does not stop `A@x.test` next to `a@x.test`; index `lower(email)` and compare with `lower(?)`, or declare the column `COLLATE NOCASE`.

## Keys: rowid, AUTOINCREMENT, WITHOUT ROWID

- `id INTEGER PRIMARY KEY` is the table's rowid. Lookups by it are the fastest access there is, and every other index stores it as its last column.
- Without `AUTOINCREMENT`, a new row gets the largest existing id plus one. Observed: after deleting the row with the highest id, the next insert reused that id. If ids leave the database (URLs, queue messages, logs, another table without a foreign key), a reused id can make an old reference point at a new row. `AUTOINCREMENT` prevents reuse (observed: the next id was 4, not 3) for a small cost per insert.
- A table with another kind of primary key (`PRIMARY KEY (user_id, day)`) is still a rowid table: the key is a separate unique index named `sqlite_autoindex_<table>_1`, and NULLs are allowed in its columns unless each is declared NOT NULL (observed: two rows with a NULL key column were accepted).
- `WITHOUT ROWID` stores the rows in the primary key's own B-tree. Good for tables that are always read by that key and have small rows: one lookup where a rowid table needs two. Observed plan: `SEARCH kv USING PRIMARY KEY (user_id=? AND day>?)`. Not for tables with large text or blob values, and there is no `rowid` column to fall back on.

## Foreign keys

Enforcement is per connection.

- Plain SQLite: off by default in the library and the `sqlite3` shell. `PRAGMA foreign_keys = ON;` after opening every connection. Some drivers turn it on for you (Node's `node:sqlite` did, observed), so ask: `PRAGMA foreign_keys;`.
- D1: enforced. You cannot rely on switching it off for a migration; the tool D1 documents is `PRAGMA defer_foreign_keys = ON`, which postpones the violation check to the end of the transaction.
- `PRAGMA foreign_keys = OFF` inside a transaction did nothing (observed: still 1). In plain SQLite set it before `BEGIN`.
- `PRAGMA foreign_key_check;` lists rows whose parent is missing (observed output: table, rowid, parent, constraint index). Run it after any migration done with enforcement off or deferred, and once on any database that has ever run with enforcement off.
- Index the child column. Observed: the plan of a parent delete showed `SCAN` on the one child table whose foreign key column had no index.
- `DROP TABLE` on a parent with enforcement on deletes its rows first, and ON DELETE CASCADE and SET NULL act on the children, also under `defer_foreign_keys` (observed). This is the main danger of a table rebuild on D1: see The SQLite table rebuild in `migrations.md` in this folder.

## What ALTER TABLE can do

| Works | Notes |
|---|---|
| `RENAME TO` | Indexes and triggers follow (observed) |
| `RENAME COLUMN a TO b` | Indexes, partial index conditions and views are rewritten (observed) |
| `ADD COLUMN` | Appended last. No UNIQUE or PRIMARY KEY, no non-constant default, NOT NULL only with a non-NULL default, REFERENCES only with a NULL default, generated only as VIRTUAL (all observed) |
| `DROP COLUMN` | Not a key column, not one named by an index. Rewrites the rows |

Everything else is a table rebuild: changing a type, a default, a collation, NOT NULL, a CHECK or a foreign key on an existing column, reordering columns, changing the primary key. The recipe and its traps are in `migrations.md` in this folder.

A partial workaround worth knowing: a rule that ALTER cannot add as a constraint can sometimes be added as an index. Uniqueness is `CREATE UNIQUE INDEX`, and "at most one flagged row per owner" is a partial unique index. Both fail to create while existing rows break the rule, which is the check you want.

## Reading the schema

```sql
SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY tbl_name, type;     -- everything, as written
SELECT name, type, "notnull", dflt_value, pk FROM pragma_table_info('orders');   -- columns
SELECT name, "unique", origin, partial FROM pragma_index_list('orders');         -- indexes; origin c = CREATE INDEX, u = UNIQUE, pk = primary key
SELECT name FROM pragma_index_info('orders_user');                               -- an index's columns, in order
SELECT "table", "from", "to", on_delete FROM pragma_foreign_key_list('orders');  -- foreign keys
```

All of these ran as shown (observed). `sqlite_schema` is called `sqlite_master` in older versions. Generated columns appear in `pragma_table_xinfo`, not `table_info`.

## Transactions in plain SQLite

- One writer at a time for the whole database file. Readers do not block the writer in WAL mode (`PRAGMA journal_mode = WAL;`, persistent once set), and that is the mode to use for a server process.
- Set `PRAGMA busy_timeout = 5000;` on every connection, or a second writer fails at once with `SQLITE_BUSY`.
- Start a transaction that will write with `BEGIN IMMEDIATE`. A plain `BEGIN` takes the write lock only at the first write; if another writer got in between, the upgrade fails and the busy timeout does not help, because waiting could deadlock.
- Keep write transactions short and free of network calls: everything else that writes is waiting.
- DDL is transactional. Observed: a migration that failed on its third statement inside `BEGIN`, after `ROLLBACK`, left neither its `ADD COLUMN` nor its `CREATE TABLE`.
- `SAVEPOINT name` and `RELEASE name` nest inside a transaction.

## D1: statements, batch and transactions

D1 is SQLite behind an API. The differences that change how code is written:

- **No interactive transactions.** `BEGIN`, `COMMIT` and `SAVEPOINT` are not accepted as SQL. There is no way to read, decide in code, and write inside one transaction.
- **`db.batch([stmt1, stmt2, ...])` is the transaction.** The prepared statements run in order as one transaction; if one fails, the batch is rolled back. One round trip. Use it for writes that must happen together (delete the children and the parent; insert a row and trim old ones).
- **A decision between two statements has to live in SQL.** Statement 2 cannot see statement 1's result in code. Use a guard in the WHERE (`INSERT ... SELECT ... WHERE (SELECT count(*) ...) < ?`), a flag parameter (`UPDATE ... WHERE user_id = ?1 AND ?2`, observed to change 0 rows with 0 bound and 1 row with 1), `last_insert_rowid()`, or a subquery.
- **A single statement is atomic**, and statements do not interleave, so a one-statement check-and-write is safe against concurrent requests. Two awaited statements in a row are not: another request can run between them.
- **Results.** `.first()` gives one row or null, `.all()` gives `results` plus `meta`, `.run()` is for writes. `meta` carries `changes`, `last_row_id`, `rows_read`, `rows_written` and `duration`. Check `changes` after a guarded write, and use `RETURNING` to get the affected rows back in the same call.
- **Parameters** are `?` or numbered `?1`; named parameters are not supported. Bind `null`, never `undefined`. Booleans arrive as 0 and 1.
- **`db.exec()`** runs raw SQL text without parameters. Keep it for setup scripts; never pass it anything built from input.
- **Triggers run inside the statement that fires them**, so a trigger is a way to keep two tables in step atomically. It is also invisible to someone reading the application code: comment it where the write happens.
- **Read replication**, when enabled, means a read can be served by a replica that has not yet seen your last write unless you use the session mechanism D1 provides for it. Check the current docs before assuming read-your-writes.

## D1: limits and costs that shape queries

Figures as remembered at the time of writing; check the D1 limits and pricing pages for the current ones.

- A limit on bound parameters per statement (100): chunk `IN (...)` lists and multi-row inserts.
- A limit on queries per Worker invocation (50 on the free plan, 1,000 on paid): N+1 patterns hit it.
- A limit on the duration of one query (30 seconds) and on statement size (100 KB): batch large backfills and deletes.
- A maximum size per row, string or blob (2 MB) and per database (500 MB free, 10 GB paid): large documents belong in object storage with a key in the row.
- Billing counts rows read and rows written, and an index adds written rows. A full scan on a hot path is a cost line, visible as `meta.rows_read` far above the number of rows returned. Logging `rows_read` for slow routes is the cheapest scan detector on D1.

## D1: local and remote commands

Local and remote are different databases. The local one is a SQLite file under `.wrangler/state/` in the project; it has whatever your tests put in it, not production's data or even production's schema if a migration was skipped. Pass `--local` or `--remote` explicitly on every command: the default has changed between wrangler versions.

```bash
npx wrangler d1 migrations create <database> add_orders_status   # new numbered file in the migrations folder
npx wrangler d1 migrations list <database> --local               # which files are not applied yet
npx wrangler d1 migrations apply <database> --local
npx wrangler d1 migrations apply <database> --remote             # production: only after the dry run

npx wrangler d1 execute <database> --remote --command "SELECT sqlite_version()"
npx wrangler d1 execute <database> --remote --command "EXPLAIN QUERY PLAN SELECT ..."
npx wrangler d1 execute <database> --local --file ./scratch/check.sql

npx wrangler d1 export <database> --remote --output ./backup.sql # schema and data as SQL
npx wrangler d1 time-travel info <database>                      # the current restore point
```

`<database>` is the `database_name` from the `d1_databases` binding in the wrangler config, which also names the migrations folder (`migrations_dir`). Applied files are recorded in a table in the database itself (`d1_migrations` unless configured otherwise), which is how `list` knows what is pending, and why editing an applied file changes nothing where it already ran.

Before a remote migration:

1. `migrations list --remote` shows exactly the files you expect and no others.
2. Export, or note the time-travel bookmark, and say in the hand-over how to restore. An export can slow or block the database while it runs, so pick a quiet moment.
3. Dry-run the file on a copy built from that export (next section).
4. Decide the order against the code deploy: an additive migration goes before the code that needs it, a destructive one after the code that stopped using the old shape.
5. Check what happens when a statement in the file fails: try a deliberately broken file with `--local` and see whether the earlier statements were rolled back. Write each file so that a half-applied state can be finished by hand (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `DROP ... IF EXISTS`).

Reading remote data with `execute --remote` runs against production. Keep such statements to SELECT, EXPLAIN and PRAGMA reads unless the user asked for a write, and never paste their output where it should not go.

## A dry-run script

Apply one migration file to a copy and print what changed. Node 22.5 or later (`node:sqlite`; some versions print an experimental warning). This ran as shown on Node 24 against a 52 MB scratch database: it reported the one table whose count changed, 0 foreign key violations and `integrity: ok`.

```js
// node dryrun.mjs copy.db migrations/0015_add_kind.sql
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
const [file, migration] = process.argv.slice(2);
const db = new DatabaseSync(file);
const counts = () => Object.fromEntries(
  db.prepare("SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name").all()
    .map(({ name }) => [name, db.prepare(`SELECT count(*) AS n FROM "${name}"`).get().n]));
const before = counts();
const t = Date.now();
db.exec(readFileSync(migration, 'utf8'));
const after = counts();
for (const name of new Set([...Object.keys(before), ...Object.keys(after)])) {
  if (before[name] !== after[name]) console.log(`${name}: ${before[name] ?? 'new'} -> ${after[name] ?? 'dropped'}`);
}
console.log(`applied in ${Date.now() - t} ms; foreign_key_check: ${db.prepare('PRAGMA foreign_key_check').all().length} violations; ` +
  `integrity: ${db.prepare('PRAGMA integrity_check').get().integrity_check}`);
```

Getting the copy:

- Plain SQLite: `VACUUM INTO 'copy.db';` from any connection (observed to work), or copy the file while nothing is writing. Never run the dry run on the original.
- D1: `wrangler d1 export ... --remote --output backup.sql`, then load it into a new file with the same three lines of Node (`new DatabaseSync('copy.db').exec(readFileSync('backup.sql', 'utf8'))`) or `sqlite3 copy.db < backup.sql`. Loading a D1 export this way was not tested here. If the export cannot leave production, apply the full migration history to an empty file and insert generated rows that reproduce the sizes and the awkward cases (NULLs, duplicates, orphans) you counted on the remote.
- The copy holds real user data. Keep it out of the repository and delete it when done.

The script uses the local SQLite, which can be newer than D1's. Syntax that passes here can still fail there, so compare `sqlite_version()` on both and finish with `migrations apply --local` through wrangler, which uses the runtime's own SQLite.

After applying, run the plans of the queries the migration was for:

```js
for (const row of db.prepare('EXPLAIN QUERY PLAN SELECT id FROM orders WHERE user_id = ? AND status = ? ORDER BY created DESC LIMIT 20').all(42, 'open')) {
  console.log(row.detail);
}
```
