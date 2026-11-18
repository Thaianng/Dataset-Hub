# Migration recipes

Recipes for the common schema changes on SQLite and D1 and on Postgres. Each says what it locks or rewrites and how to verify it. The deploy sequence around them (expand, dual-write, switch reads, contract) is in the `api-contracts` skill; this file is the SQL.

SQLite behaviour marked "observed" was run on SQLite 3.53. Postgres statements are from the documented behaviour of versions 12 and later and were not run here; where a version matters it is named, and for anything else check the docs for your version.

## Contents

- Ground rules for both engines
- Add a column
- Add NOT NULL to an existing column
- Rename a column or a table
- Change a column's type
- Drop a column or a table
- Add a foreign key
- Add a unique constraint to dirty data
- Add a CHECK constraint
- Split a table
- Backfill in batches
- The SQLite table rebuild
- Create or drop an index on a live table
- Dry run on a copy
- Down migrations

## Ground rules for both engines

**SQLite and D1.** One writer for the whole database. Any statement that writes, DDL included, blocks every other write until it finishes, so the cost of a migration is its duration. D1 runs queries one after another and limits how long one query may take (check the current limits), so a single UPDATE over a large table can fail outright: batch it. DDL is transactional (observed: a failed statement inside `BEGIN` rolled back an earlier `ADD COLUMN` and `CREATE TABLE`). Check how your tool wraps a migration file before relying on that.

**Postgres.** Most `ALTER TABLE` forms take an ACCESS EXCLUSIVE lock, which blocks reads and writes. The work is often instant; the wait is the danger. An ALTER queued behind one long transaction makes every later query on that table queue behind the ALTER. Put this at the top of every migration and retry on timeout:

```sql
SET lock_timeout = '5s';
```

DDL is transactional, with one exception that matters: anything `CONCURRENTLY` cannot run inside a transaction block. Put those statements in their own migration file and use the migration tool's switch for running a file without a transaction.

**Both.** Before the migration, save the numbers you will compare afterwards:

```sql
SELECT count(*) FROM orders;
SELECT count(*) FROM orders WHERE status IS NULL;   -- whatever the change is about
```

## Add a column

```sql
-- both engines
ALTER TABLE orders ADD COLUMN note TEXT;
ALTER TABLE orders ADD COLUMN lang TEXT NOT NULL DEFAULT 'vi';
```

SQLite: metadata only, existing rows read the default (observed). Limits, each observed with its error:

| Attempt | Result |
|---|---|
| `ADD COLUMN lang TEXT NOT NULL` | `Cannot add a NOT NULL column with default value NULL` |
| `ADD COLUMN slug TEXT UNIQUE` | `Cannot add a UNIQUE column` (add the column, then `CREATE UNIQUE INDEX`) |
| `ADD COLUMN at TEXT DEFAULT CURRENT_TIMESTAMP` or `DEFAULT (unixepoch())` | `Cannot add a column with non-constant default` |
| `ADD COLUMN owner_id INTEGER NOT NULL DEFAULT 1 REFERENCES users(id)` | `Cannot add a REFERENCES column with non-NULL default value` (a nullable one is accepted) |
| `ADD COLUMN n INTEGER DEFAULT 0 CHECK (n > 0)` when rows exist | `CHECK constraint failed`: the default is tested against existing rows |
| `... GENERATED ALWAYS AS (expr) STORED` | `cannot add a STORED column` (VIRTUAL is accepted) |

Postgres: metadata only for no default or a constant default (version 11 and later). A volatile default such as `gen_random_uuid()` or `clock_timestamp()` rewrites the whole table under ACCESS EXCLUSIVE; add the column without it, backfill in batches, then set the default.

Verify: the column is listed (`PRAGMA table_info(orders)` or `\d orders`), the row count is unchanged, and old application code still inserts successfully, which it will not if the column is NOT NULL without a default.

## Add NOT NULL to an existing column

First make it true, then enforce it.

```sql
SELECT count(*) FROM orders WHERE status IS NULL;          -- how many rows are in the way
-- backfill them in batches (see Backfill in batches), and deploy code that always writes the column
```

Postgres, without a long lock:

```sql
ALTER TABLE orders ADD CONSTRAINT orders_status_not_null CHECK (status IS NOT NULL) NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT orders_status_not_null;   -- scans, but allows reads and writes
ALTER TABLE orders ALTER COLUMN status SET NOT NULL;             -- version 12 and later skip the scan because of the valid CHECK
ALTER TABLE orders DROP CONSTRAINT orders_status_not_null;
```

A bare `SET NOT NULL` scans the table while holding ACCESS EXCLUSIVE.

SQLite and D1: the portable way is the table rebuild below, declaring the column `NOT NULL` in the new table and copying with `COALESCE(status, 'queued')`. SQLite 3.53 accepted `ALTER TABLE t ALTER COLUMN c SET NOT NULL` and rejected it with `constraint failed` while NULLs remained (observed), but older versions give a syntax error. Run `SELECT sqlite_version();` on the target database, D1 included, before using it.

Verify: `SELECT count(*) ... IS NULL` returns 0, and an insert of NULL fails.

## Rename a column or a table

The statement is cheap on both engines. The risk is the code that is running during the deploy and still uses the old name, so a rename in place is acceptable only when no deployed code reads the column. Otherwise add the new column, write both, backfill, switch reads, drop the old one.

```sql
ALTER TABLE notes RENAME COLUMN kind TO category;   -- both engines
ALTER TABLE notes RENAME TO memos;
```

SQLite (observed): `RENAME COLUMN` rewrote the column name inside an index, a partial index's WHERE and a view. `RENAME TO` carried the table's indexes and triggers along. Postgres updates dependent objects too; views keep working because they refer to the column by identity.

Verify: search the code for the old name, including SQL strings, ORM models and reports, and run the application's tests against the migrated copy.

## Change a column's type

Postgres: `ALTER TABLE ... ALTER COLUMN ... TYPE` rewrites the table under ACCESS EXCLUSIVE in most cases (widening `varchar(n)` or changing it to `text` are exceptions). On a table of any size, do it as a column swap:

```sql
ALTER TABLE orders ADD COLUMN total_minor bigint;
-- backfill in batches: UPDATE orders SET total_minor = round(total * 100) WHERE ...
-- deploy code that writes both, then code that reads total_minor, then:
ALTER TABLE orders DROP COLUMN total;
```

SQLite and D1: there is no `ALTER COLUMN TYPE` (observed: syntax error). Because declared types are only affinities, the stored values do not change by declaring a new type anyway. Use the same column swap, or the table rebuild with a `CAST` in the copy. After either, check what is really stored:

```sql
SELECT typeof(total_minor), count(*) FROM orders GROUP BY 1;
```

Verify: that query shows one type, and sums or counts over the old and the new column agree.

## Drop a column or a table

Dropping is the one change with no undo. It ships alone, after no deployed code references the column, and after a backup.

```sql
ALTER TABLE orders DROP COLUMN legacy_code;
DROP TABLE old_exports;
```

SQLite (observed): `DROP COLUMN` fails while an index names the column (`error in index notes_user after drop column: no such column`), including a partial index's WHERE, and for a primary key column. Drop the indexes first. It did not notice a trigger on another table that wrote the dropped column: the ALTER succeeded and the next statement that fired the trigger failed with `no such column`. Search triggers and views yourself:

```sql
SELECT name, type FROM sqlite_schema WHERE sql LIKE '%legacy_code%';
```

`DROP COLUMN` rewrites the table's rows, so it takes time on a large table.

Postgres: metadata only, with a brief ACCESS EXCLUSIVE lock. The space is reclaimed later. Indexes and table constraints that involve the column are dropped with it, multi-column ones included, so list them first. Anything outside the table that depends on it (a view, a foreign key from another table) blocks the drop unless `CASCADE` is given, and `CASCADE` should be read as a list of what you are about to lose.

`DROP TABLE` on a parent table in SQLite with foreign keys on deletes its rows first and so fires ON DELETE CASCADE into child tables. See The SQLite table rebuild.

Verify: row counts of every other table are unchanged, and the application starts and passes its tests against the copy.

## Add a foreign key

First find the rows that would violate it:

```sql
SELECT n.id FROM notes n LEFT JOIN users u ON u.id = n.user_id WHERE u.id IS NULL;
```

Fix or delete them, then add the constraint and an index on the referencing column.

Postgres:

```sql
ALTER TABLE notes ADD CONSTRAINT notes_user_fk FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE NOT VALID;
ALTER TABLE notes VALIDATE CONSTRAINT notes_user_fk;
CREATE INDEX CONCURRENTLY notes_user_id ON notes(user_id);   -- own migration, no transaction
```

`NOT VALID` enforces the key for new writes at once and skips the scan of existing rows; `VALIDATE` scans them under a lock that allows reads and writes.

SQLite and D1: a new column can carry `REFERENCES` if it is nullable. Adding a foreign key to an existing column needs the table rebuild (`ADD CONSTRAINT ... FOREIGN KEY` was a syntax error on 3.53, observed). Enforcement depends on the connection: `PRAGMA foreign_keys` is off by default in plain SQLite and on in D1. See `sqlite-d1.md` in this folder.

Verify: `PRAGMA foreign_key_check;` returns no rows (SQLite), an insert with a missing parent fails, and the plan of a parent delete shows a SEARCH on the child, not a SCAN.

## Add a unique constraint to dirty data

Creating the index fails while duplicates exist (observed in SQLite: `UNIQUE constraint failed: index 'users_email'`). Find them, decide per group which row survives, repair, then create.

```sql
-- 1. find duplicate groups (use the same expression the index will use)
SELECT lower(email) AS e, count(*) AS n, min(id) AS keep FROM users GROUP BY lower(email) HAVING count(*) > 1;

-- 2. repair. Either repoint children and delete the extra rows, or rename the extras:
UPDATE users SET email = email || '+dup' || id
WHERE id NOT IN (SELECT min(id) FROM users GROUP BY lower(email));

-- 3. enforce
CREATE UNIQUE INDEX users_email ON users(lower(email));               -- SQLite
CREATE UNIQUE INDEX CONCURRENTLY users_email ON users(lower(email));  -- Postgres, own migration
```

Step 2 decides which user keeps the address, so show the groups to the user before running it. Deleting the extras means moving their child rows first. Multiple NULLs remain allowed in a unique index on both engines (observed in SQLite).

In Postgres, to have a named table constraint on plain columns: `ALTER TABLE users ADD CONSTRAINT users_email_key UNIQUE USING INDEX users_email_idx;`. A `CREATE UNIQUE INDEX CONCURRENTLY` that fails leaves an INVALID index behind; drop it before retrying.

Between step 2 and step 3 new duplicates can arrive. Deploy the code that prevents them first, or run 1 to 3 in one transaction when the table is small enough.

Verify: the query in step 1 returns no rows and a duplicate insert fails.

## Add a CHECK constraint

Count the rows that fail the rule first: `SELECT count(*) FROM orders WHERE NOT (total_minor >= 0);`.

Postgres: `ADD CONSTRAINT ... CHECK (...) NOT VALID`, then `VALIDATE CONSTRAINT`, as for NOT NULL.

SQLite and D1: a CHECK can ride on a new column (`ADD COLUMN state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'done'))`, observed). For an existing column the portable way is the table rebuild. SQLite 3.53 accepted `ALTER TABLE t ADD CONSTRAINT name CHECK (...)`, validated existing rows (`constraint failed` when one violated) and accepted `DROP CONSTRAINT` (observed); older versions do not, so check the version on the target.

## Split a table

Moving columns out of a wide table (for example usage counters out of `documents`) is an expand and contract across two tables.

```sql
-- 1. expand: the new table, keyed by the old one
CREATE TABLE document_stats (
  document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  views INTEGER NOT NULL DEFAULT 0,
  last_viewed INTEGER
);
-- 2. deploy code that writes both places
-- 3. backfill, in batches, skipping rows already copied so it can be rerun
INSERT INTO document_stats (document_id, views, last_viewed)
SELECT id, views, last_viewed FROM documents
WHERE id > ?1 AND id <= ?2
ON CONFLICT (document_id) DO NOTHING;
-- 4. compare, then switch reads, then stop writing the old columns
SELECT (SELECT count(*) FROM documents) AS docs, (SELECT count(*) FROM document_stats) AS stats;
SELECT count(*) FROM documents d JOIN document_stats s ON s.document_id = d.id WHERE s.views != d.views;
-- 5. contract, in a later deploy
ALTER TABLE documents DROP COLUMN views;
ALTER TABLE documents DROP COLUMN last_viewed;
```

`ON CONFLICT DO NOTHING` in step 3 keeps the newer value that the dual-write already stored. A trigger can stand in for the dual-write code when several writers exist, but a trigger is hidden behaviour: name it in the migration comment and drop it at the contract step.

## Backfill in batches

One UPDATE over the whole table holds the write lock for its full duration in SQLite, can exceed D1's per-query limit, and in Postgres holds row locks and produces one large transaction. Batch it.

Two shapes. Either walk the primary key in ranges:

```sql
UPDATE orders SET total_minor = CAST(round(total * 100) AS INTEGER)
WHERE id > ?1 AND id <= ?2 AND total_minor IS NULL;      -- the caller advances ?1 and ?2
```

or take the next rows that still need work:

```sql
-- SQLite and D1 (UPDATE ... LIMIT is a syntax error in a standard build, observed)
UPDATE notes SET owner_email = COALESCE((SELECT email FROM users WHERE users.id = notes.user_id), '')
WHERE id IN (SELECT id FROM notes WHERE owner_email IS NULL ORDER BY id LIMIT 1000);

-- Postgres
UPDATE notes SET owner_email = COALESCE(u.email, '')
FROM users u
WHERE u.id = notes.user_id
  AND notes.id IN (SELECT id FROM notes WHERE owner_email IS NULL ORDER BY id LIMIT 5000 FOR UPDATE SKIP LOCKED);
```

Rules:

- The loop ends when a batch changes zero rows. The second shape ends only if every row a batch touches stops matching the predicate. In the example a user without an email would leave `owner_email` NULL for ever, which is why the value is coalesced (observed: the loop finished in three batches with it). When the value can legitimately stay NULL, use the id-range shape.
- Cap the number of batches per run and make reruns harmless (`... AND total_minor IS NULL`), so the job can be stopped and resumed.
- Pause between batches on a busy database. On D1, send one batch per request or queue message, not a loop inside one invocation that may hit the subrequest or duration limits.
- New rows written during the backfill must already carry the value: deploy the dual-write before starting.

Verify: `SELECT count(*) FROM t WHERE new_col IS NULL` reaches 0, and a spot check compares old and new values on a sample.

## The SQLite table rebuild

Needed in SQLite and D1 for what ALTER cannot do: change a type, add or remove a constraint on an existing column, add a foreign key to an existing column, reorder a primary key. The order of steps is fixed.

```sql
-- plain SQLite: switch enforcement off first. It must be outside a transaction:
-- inside BEGIN the pragma is ignored (observed).
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE notes_new (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'memo',
  created INTEGER NOT NULL
);
INSERT INTO notes_new (id, user_id, body, kind, created)
  SELECT id, user_id, body, COALESCE(kind, 'memo'), created FROM notes;
DROP TABLE notes;
ALTER TABLE notes_new RENAME TO notes;
CREATE INDEX notes_user ON notes(user_id, created);   -- every index and trigger the old table had
PRAGMA foreign_key_check;                             -- must return no rows
COMMIT;
PRAGMA foreign_keys = ON;
```

Before writing it, save what the old table owns, because `DROP TABLE` removes it:

```sql
SELECT type, name, sql FROM sqlite_schema WHERE tbl_name = 'notes' AND type IN ('index', 'trigger');
SELECT name, sql FROM sqlite_schema WHERE type IN ('view', 'trigger') AND sql LIKE '%notes%';
```

Four traps, all observed:

1. **Create new, copy, drop old, rename new. Not the other way round.** Renaming the old table away first (`ALTER TABLE users RENAME TO users_old`) rewrote the child table's definition to `REFERENCES "users_old"(id)`.
2. **A view, or a trigger on another table, that names the table makes the final rename fail** with `error in view memo: no such table: main.notes`. Drop those views and triggers before the rebuild and recreate them after it, or set `PRAGMA legacy_alter_table = ON` for the migration (observed to work).
3. **Dropping a parent table fires its cascades.** With foreign keys enforced, `DROP TABLE users` first deletes every row of `users`, and each `ON DELETE CASCADE` child table was emptied (3 child rows before, 0 after). `ON DELETE SET NULL` children were set to NULL. `PRAGMA defer_foreign_keys = ON` did not prevent either: it defers the violation check, not the actions.
4. **Under `defer_foreign_keys`, a parent rebuilt by create-new, drop, rename failed** with `FOREIGN KEY constraint failed` when its children had no ON DELETE action or RESTRICT. Copying the rows aside, dropping, recreating the table under its final name and copying back passed.

What this means per situation:

| Situation | Procedure |
|---|---|
| Plain SQLite, any table | `PRAGMA foreign_keys = OFF` outside the transaction, the block above, `foreign_key_check`, then ON again. Child rows are untouched (observed) |
| D1 or any setup where enforcement cannot be turned off, table is a child only (nothing references it) | The block above with `PRAGMA defer_foreign_keys = ON;` as the first statement instead of the OFF/ON pair (observed in SQLite: rows kept, check clean). In a D1 migration file leave out `BEGIN` and `COMMIT`, which D1 does not accept in SQL |
| Same, table is a parent of ON DELETE CASCADE or SET NULL children | Avoid the rebuild if there is any other way (a new column, a new table and a switch). If not, copy every affected child table aside in the same transaction and restore it after the rename, as below, and prove it on a copy first |

```sql
PRAGMA defer_foreign_keys = ON;
CREATE TABLE notes_keep AS SELECT * FROM notes;          -- one per cascading child table
CREATE TABLE users_new (id INTEGER PRIMARY KEY, email TEXT, created INTEGER NOT NULL, plan TEXT NOT NULL DEFAULT 'free');
INSERT INTO users_new (id, email, created) SELECT id, email, created FROM users;
DROP TABLE users;                                        -- empties notes through the cascade
ALTER TABLE users_new RENAME TO users;
INSERT INTO notes SELECT * FROM notes_keep;
DROP TABLE notes_keep;
```

Observed on 3.53: the three notes were back and `foreign_key_check` was clean. Grandchildren cascade too, so list the whole tree with `PRAGMA foreign_key_list(child)` for every table before trusting this. Whether your migration tool runs the file as one transaction decides whether a failure halfway leaves the children empty: check, and keep an export from just before.

Verify: row counts of the rebuilt table and of every table that references it are the same before and after, `PRAGMA foreign_key_check` returns nothing, the index and trigger lists match the saved ones, and the application's tests pass on the copy.

## Create or drop an index on a live table

SQLite and D1: `CREATE INDEX` blocks writes while it builds. It is usually quick (seconds for some hundred thousand rows), but time it on the copy. One index per migration.

Postgres:

```sql
CREATE INDEX CONCURRENTLY orders_user_status ON orders(user_id, status, created_at DESC);
DROP INDEX CONCURRENTLY orders_user_old;
```

Neither can run in a transaction block. A failed or cancelled concurrent build leaves an index marked INVALID that still costs writes: find it with `\d orders`, drop it, and run the build again.

Verify: the plan of the target query names the new index (see `queries-and-indexes.md` in this folder).

## Dry run on a copy

A migration is tested when it has run against data shaped like production: the same row counts within an order of magnitude, the same NULLs and duplicates and orphans. An empty local database proves only that the SQL parses.

SQLite: copy the file (`VACUUM INTO 'copy.db';` from a connection, or a file copy while nothing writes). D1: export the remote database to a `.sql` file and load it into a fresh local SQLite file; the commands and a script that prints row counts before and after are in `sqlite-d1.md` in this folder.

Postgres:

```bash
pg_dump --format=custom --no-owner "$SOURCE_URL" > snapshot.dump
createdb scratch_migration
pg_restore --no-owner --dbname=scratch_migration snapshot.dump
psql scratch_migration -v ON_ERROR_STOP=1 -f migrations/0042_add_status.sql
```

If production data may not leave production, build the copy from the schema plus generated rows that reproduce the awkward cases you counted there (NULLs, duplicates, the largest table's size).

On the copy, record:

1. Row counts per table before and after. A table whose count changed and that the migration does not mention is a cascade or a trigger.
2. The integrity checks: `PRAGMA foreign_key_check;` and `PRAGMA integrity_check;` in SQLite; in Postgres, that no constraint is left `NOT VALID` (`SELECT conname FROM pg_constraint WHERE NOT convalidated;`) and no index INVALID.
3. How long each statement took, and for Postgres which locks it held.
4. The plans of the queries the change was for.
5. The application's test suite, or its key requests, against the migrated copy, with the old code as well as the new when both will run during the deploy.

Delete the copy afterwards if it holds real user data.

## Down migrations

Write the reverse of each migration and run it on the copy: up, down, up again. Where the reverse cannot restore data, say so in the migration and name the route back.

| Up | Down |
|---|---|
| Add a column, table or index | Drop it. Loses whatever was written to it since |
| Add a constraint | Drop the constraint |
| Backfill | Usually nothing; the old column still holds the old values |
| Drop a column or table | No down. Restore from the backup taken before, or keep the old column until the release has baked |
| Rewrite values in place | No down unless the old values were kept in another column first |

A migration tool with no down mechanism still needs the answer written down: "to undo, apply a new migration that drops `orders_user_status`".
