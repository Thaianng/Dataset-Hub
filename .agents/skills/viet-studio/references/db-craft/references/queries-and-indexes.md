# Queries and indexes

How to read a plan on each engine, the index rules with the plans that show them, and the query patterns that are easy to get wrong.

Every SQLite plan line below was produced by `EXPLAIN QUERY PLAN` on SQLite 3.53 against a scratch database with real-shaped data (2,000 users, 60,000 to 272,000 rows in the larger tables). Timings are in-process and only meaningful relative to each other. Table and index names are changed from the test schema; the plan lines are as observed. Postgres output is the typical shape written from memory, with invented numbers, and was not captured from a server: run the command yourself.

## Contents

- Reading a SQLite plan
- Reading a Postgres plan
- Index rules, with observed plans
- Partial indexes
- Expression indexes and JSON filtering
- Date and time filtering
- Pagination
- N+1
- Counting
- Upsert
- Atomic conditional writes
- Trimming and retention deletes

## Reading a SQLite plan

```sql
EXPLAIN QUERY PLAN
SELECT id, title FROM notes WHERE user_id = ? ORDER BY created DESC LIMIT 20;
```

Bind real values when you run it. SQLite looks at bound values for some decisions (LIKE prefixes, partial indexes), so a plan with nothing bound can differ. Run `ANALYZE` (or `PRAGMA optimize`) on the copy after loading data: one plan below changed only after statistics existed.

| Line | Meaning |
|---|---|
| `SEARCH notes USING INDEX notes_user (user_id=? AND created>?)` | A seek. The parenthesis lists the columns really used to position in the index. Columns of the WHERE that are missing from it are checked row by row afterwards |
| `SEARCH notes USING COVERING INDEX ...` | Everything the query needs is in the index; the table is not read |
| `SEARCH users USING INTEGER PRIMARY KEY (rowid=?)` | Lookup by the integer primary key |
| `SCAN notes` | Every row of the table is read |
| `SCAN notes USING COVERING INDEX ...` | Every entry of the index is read. Cheaper than the table, still everything |
| `USE TEMP B-TREE FOR ORDER BY` (or `GROUP BY`, `DISTINCT`) | The rows are sorted after being fetched. With a LIMIT, all matching rows are still fetched first |
| `USE TEMP B-TREE FOR LAST TERM OF ORDER BY` | The index gave the first sort columns, the last one is sorted |
| `MULTI-INDEX OR` | An OR answered by one index lookup per branch |
| `CORRELATED SCALAR SUBQUERY` / `LIST SUBQUERY` | A subquery; read the indented lines under it the same way |

The plan says how, not how much. For cost, compare timings on the copy, or on D1 read `meta.rows_read` from the result: a query that returns 20 rows and reads 50,000 is a scan whatever its plan line looked like at first glance.

The plan of a DELETE on a parent table also lists the foreign key work, one line per child table:

```
DELETE FROM users WHERE id = ?
|--SEARCH users USING INTEGER PRIMARY KEY (rowid=?)
|--SEARCH sessions USING COVERING INDEX sessions_user (user_id=?)
|--SCAN answers                                             <- child column with no index
|--SEARCH documents USING COVERING INDEX documents_user (user_id=?)
```

With 40,000 rows in the unindexed child, deleting one user took 13.8 ms; after `CREATE INDEX answers_user ON answers(user_id)` it took 7.9 ms, and the gap grows with the table.

## Reading a Postgres plan

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title FROM notes WHERE user_id = 42 ORDER BY created_at DESC LIMIT 20;
```

`ANALYZE` runs the statement. For INSERT, UPDATE and DELETE wrap it: `BEGIN; EXPLAIN (ANALYZE, BUFFERS) UPDATE ...; ROLLBACK;`. Typical output:

```
Limit  (cost=0.42..12.51 rows=20 width=48) (actual time=0.031..0.068 rows=20 loops=1)
  Buffers: shared hit=24
  ->  Index Scan Backward using notes_user_created on notes  (cost=0.42..3120.10 rows=5160 width=48) (actual time=0.030..0.064 rows=20 loops=1)
        Index Cond: (user_id = 42)
Planning Time: 0.110 ms
Execution Time: 0.085 ms
```

and the same query without a usable index:

```
Limit  (actual time=41.2..41.2 rows=20 loops=1)
  ->  Sort  (actual time=41.2..41.2 rows=20 loops=1)
        Sort Key: created_at DESC
        Sort Method: top-N heapsort  Memory: 27kB
        ->  Seq Scan on notes  (actual time=0.01..39.8 rows=5160 loops=1)
              Filter: (user_id = 42)
              Rows Removed by Filter: 494840
```

What to look at, in order:

1. **Node types.** `Seq Scan` on a large table with a selective filter is the missing index. `Index Scan` seeks and visits the table; `Index Only Scan` does not visit it when `Heap Fetches` is near 0 (that depends on vacuum having run). `Bitmap Heap Scan` is normal for medium selectivity.
2. **`Rows Removed by Filter`.** Rows read and thrown away. Large numbers under an Index Scan mean the index covers only part of the WHERE.
3. **Estimated `rows` against actual `rows`.** A gap of 10 times or more means stale or missing statistics (`ANALYZE tablename;`) or correlated columns, and the planner is choosing blind.
4. **`loops`.** Actual time and rows are per loop. A cheap inner node with `loops=50000` is the cost.
5. **`Sort Method: external merge  Disk:`.** The sort spilled to disk: give it an index order or a smaller row set.
6. **`Buffers: shared read=`.** Pages that came from disk, not cache. The same query is slower cold.

Find the slow statements in the first place with the `pg_stat_statements` extension, ordered by total time, when it is installed.

## Index rules, with observed plans

**Equality columns first, then one range or the sort.**

```
SELECT COUNT(*) FROM usage WHERE user_id = ? AND created >= ? AND created < ?
index (user_id, created):  SEARCH usage USING COVERING INDEX usage_user (user_id=? AND created>? AND created<?)   0.013 ms
index (created, user_id):  SEARCH usage USING COVERING INDEX usage_created_user (created>? AND created<?)          5.1 ms
```

With the range column first, the index could only narrow by time and then checked every entry for the user: 400 times slower on 100,000 rows.

**A column is only used if every column before it in the index is constrained.**

```
SELECT COUNT(*) FROM usage WHERE created < ?         -- index is (user_id, created)
SCAN usage USING COVERING INDEX usage_user
DELETE FROM usage WHERE created < ?
SCAN usage
```

A retention job that deletes by time needs its own index starting with the time column.

**The index must give the ORDER BY, or the rows are sorted.**

```
index (user_id, created)
... WHERE user_id = ? ORDER BY created DESC LIMIT ?          SEARCH posts USING INDEX posts_user (user_id=?)
... WHERE user_id = ? ORDER BY created DESC, id DESC LIMIT ? SEARCH posts USING COVERING INDEX posts_user (user_id=?)
... WHERE user_id = ? ORDER BY id DESC LIMIT ?               SEARCH posts USING INDEX posts_user (user_id=?)
                                                             USE TEMP B-TREE FOR ORDER BY
... WHERE user_id = ? ORDER BY created DESC, id ASC LIMIT ?  USE TEMP B-TREE FOR LAST TERM OF ORDER BY
```

In a SQLite rowid table every index ends, invisibly, with the rowid. So an index on `(user_id)` alone returns a user's rows in id order with no sort (observed), and `(user_id, created)` returns them in `created, id` order. Ordering by `id` on the second index sorts. Either order by the column the index has, or index what you order by. Mixed directions (`DESC` then `ASC`) need a sort unless the index declares the same mix; in Postgres declare it: `(user_id, created_at DESC, id DESC)`.

**Operators that cannot seek.** `!=`, `NOT IN`, `IS NOT NULL` on a plain index, a leading-wildcard `LIKE '%x'`, and any function around the column:

```
SELECT count(*) FROM reports WHERE status != 'failed'     SCAN reports USING COVERING INDEX reports_queue
... WHERE user_id = ? AND kind NOT IN ('daily', 'digest')  SEARCH ... (user_id=?)            <- kind not used
... WHERE user_id = ? AND kind IN ('basic', 'full')         SEARCH ... (user_id=? AND kind=?)
```

Rewrite a negative as the positive list when the set of values is known.

**OR across columns** was answered with `MULTI-INDEX OR` when each branch had its own index. If one branch has none, the whole query scans. A `UNION ALL` of two indexed queries is the explicit form.

**Covering.** If the query reads only columns that are in the index (plus the rowid in SQLite), the table is skipped:

```
SELECT COUNT(*) FROM usage WHERE user_id = ? AND created >= ? AND created < ? AND status != 'failed'
index (user_id, created):          SEARCH usage USING INDEX usage_user (user_id=? AND created>? AND created<?)
index (user_id, created, status):  SEARCH usage USING COVERING INDEX usage_cover (user_id=? AND created>? AND created<?)
SELECT * FROM posts WHERE user_id = ? AND created > ?         SEARCH posts USING INDEX ...
SELECT id, created FROM posts WHERE user_id = ? AND created > ?  SEARCH posts USING COVERING INDEX ...
```

Worth it for a query that runs on every request. In Postgres the equivalent is extra key columns or `INCLUDE (status)`.

**Cost.** Each index is one more B-tree to update on every insert, delete and update of its columns, and it takes space: on the scratch data a two-column index on a 60,000-row table was about 1.1 MB next to a 17.6 MB table. A longer index makes its own prefix redundant: with `(user_id, created)` in place, an index on `(user_id)` alone is only useful for the id-order trick above. Remove what no plan names.

## Partial indexes

An index over the slice that queries ask for: open jobs, the one default row, rows with a value.

```sql
CREATE INDEX reports_queued ON reports(created) WHERE status = 'queued';
CREATE UNIQUE INDEX addresses_one_default ON addresses(user_id) WHERE is_default = 1;      -- at most one per user
```

On the scratch data the partial index over 9 open rows was one 4 KB page; the full `(status, id)` index was 1.1 MB.

The planner uses a partial index only when it can see that the query's WHERE implies the index's WHERE. Observed in SQLite:

| Index WHERE | Query WHERE | Used |
|---|---|---|
| `is_default = 1` | `is_default = 1` | Yes |
| `is_default = 1` | `is_default = ?` | Only when the bound value was 1 at run time; forcing it with `INDEXED BY` failed with `no query solution` |
| `is_default = 1` | `is_default` (truthy) | No |
| `status IN ('queued', 'running')` | the same list, same order | Usable, and chosen only after `ANALYZE` |
| `status IN ('queued', 'running')` | `status IN ('running', 'queued')` or `status = 'queued'` | No |
| `rating IS NOT NULL` | `rating IS NOT NULL` or `rating >= 4` | Yes |

So write the index's condition into the query as a literal, exactly as the index has it, and do not bind it as a parameter. Postgres proves more implications than SQLite but has the same parameter problem with prepared statements; the same habit works there.

## Expression indexes and JSON filtering

A filter on a key inside a JSON text column, with only an index on `(user_id, created)`:

```
SELECT id FROM reports WHERE user_id = ? AND json_extract(payload, '$.kind') = 'daily' ORDER BY id DESC LIMIT 1
SEARCH reports USING INDEX reports_user (user_id=?)
USE TEMP B-TREE FOR ORDER BY
```

The index finds the user's rows; each one's JSON is then parsed. Without the `user_id` equality the same filter was `SCAN reports`, 26 ms for 60,000 rows.

Option 1, an expression index:

```sql
CREATE INDEX reports_kind ON reports(user_id, json_extract(payload, '$.kind'));
-- SEARCH reports USING INDEX reports_kind (user_id=? AND <expr>=?)
```

It is used only when the query's expression is the same expression. Observed:

| Query writes | Index used for the JSON key |
|---|---|
| `json_extract(payload, '$.kind') = 'daily'` (spacing may differ) | Yes |
| `payload ->> '$.kind' = 'daily'` | No, only `user_id=?` |
| `COALESCE(json_extract(payload, '$.kind'), 'basic') = 'daily'` | No, only `user_id=?` |

Option 2, a generated column, which gives the expression one name that queries cannot misspell:

```sql
ALTER TABLE reports ADD COLUMN kind TEXT
  GENERATED ALWAYS AS (COALESCE(json_extract(payload, '$.kind'), 'basic')) VIRTUAL;
CREATE INDEX reports_user_kind ON reports(user_id, kind, id);
-- SELECT id FROM reports WHERE user_id = ? AND kind = 'daily' ORDER BY id DESC LIMIT 1
-- SEARCH reports USING INDEX reports_user_kind (user_id=? AND kind=?)        no sort, 0.010 ms against 0.043 ms
```

Queries must then use the column: one still written with the raw `COALESCE(json_extract(...))` expression did not use the new index (observed). SQLite can add a VIRTUAL generated column with ALTER; a STORED one needs a table rebuild.

Option 3, a real column, when the key is part of what the row is (a kind, a status, a date). Add it, backfill from the JSON, write it on insert, and keep the JSON for the rest. This is the choice when the key also needs a constraint, such as one row per user per kind per day: `CREATE UNIQUE INDEX ... ON reports(user_id, kind, day)`.

Postgres: `jsonb`, with `CREATE INDEX ON reports ((payload->>'kind'))` for one key, the same exact-match rule, or a GIN index for containment queries (`payload @> '{"kind":"daily"}'`). Generated columns exist from version 12 (STORED).

Validate what goes in on both engines: `CHECK (json_valid(payload))` in SQLite (observed to reject malformed text); `jsonb` rejects it by type.

## Date and time filtering

Filter with a half-open range on the stored value: `col >= start AND col < next_start`. It works for integer epochs, ISO text and native timestamps, and it is the form an index can always seek.

A month of a text day column (`YYYY-MM-DD`), primary key `(user_id, day)`, written three ways:

```
WHERE user_id = ? AND day LIKE '2026-11-%'       SEARCH entries USING INDEX sqlite_autoindex_entries_1 (user_id=?)
WHERE user_id = ? AND day LIKE ?                 SEARCH entries USING INDEX sqlite_autoindex_entries_1 (user_id=?)
WHERE user_id = ? AND day >= ? AND day < ?       SEARCH entries USING INDEX sqlite_autoindex_entries_1 (user_id=? AND day>? AND day<?)
WHERE user_id = ? AND substr(day, 1, 7) = ?      SEARCH entries USING COVERING INDEX sqlite_autoindex_entries_1 (user_id=?)
```

What this shows. The `LIKE` version does use the index, but only for the equality column in front: it reads all of that user's days (680 in the test) and tests each against the pattern, 0.091 ms against 0.022 ms for the range. That is acceptable when the equality in front already narrows to a few hundred rows. It is not when nothing is in front:

```
index (day)
SELECT count(*) FROM entries WHERE day LIKE '2026-11-%'                       SCAN entries USING COVERING INDEX entries_day      17.8 ms
SELECT count(*) FROM entries WHERE day >= '2026-11-01' AND day < '2026-12-01' SEARCH entries USING COVERING INDEX entries_day (day>? AND day<?)   0.16 ms
```

Why the LIKE does not become a range: SQLite's LIKE is case-insensitive by default, and an ordinary text index is case-sensitive, so the planner cannot use one for the other. It did turn the prefix into a range (`day>? AND day<?`) in three cases, all observed: with `GLOB '2026-11-*'`, which is case-sensitive; with `PRAGMA case_sensitive_like = ON`; and with an index declared `COLLATE NOCASE`. The range form needs none of that, so prefer it:

```sql
WHERE user_id = ?1 AND day >= ?2 AND day < ?3      -- '2026-11-01', '2026-12-01'
```

Postgres has the same shape of rule: `LIKE 'abc%'` uses a B-tree index only in the C collation or with a `text_pattern_ops` index. And for timestamps, `date_trunc('month', created_at) = ...`, `to_char(...)` or `created_at::date = ...` wrap the column and cannot use a plain index; write the range.

Other points:

- Compute the bounds in application code in the time zone the product means, then pass them as parameters. "Today" for a user in Hanoi starts at 17:00 UTC the day before.
- Text dates only sort correctly when zero-padded and fixed-width. `2026-9-5` sorts after `2026-10-01`.
- Grouping by month (`GROUP BY substr(day, 1, 7)`) used `USE TEMP B-TREE FOR GROUP BY` after the range seek. Fine over a bounded range; keep the range in the WHERE.

## Pagination

OFFSET reads and discards every skipped row. On 100,000 rows with an index on `(created, id)`:

```
SELECT id, created FROM posts ORDER BY created DESC, id DESC LIMIT 20 OFFSET ?
SCAN posts USING COVERING INDEX posts_all               OFFSET 0: 0.027 ms    OFFSET 90000: 1.44 ms

SELECT id, created FROM posts WHERE (created, id) < (?, ?) ORDER BY created DESC, id DESC LIMIT 20
SEARCH posts USING COVERING INDEX posts_all (created<?)                       same page: 0.039 ms
```

Both returned the same rows. OFFSET also shifts when rows are inserted or deleted between requests, so a reader sees a row twice or misses one.

Keyset rules:

- Sort by a key that ends in a unique column (`created DESC, id DESC`), or two rows with the same `created` straddle a page boundary and one is lost.
- The cursor is the sort key of the last row returned. Encode it opaquely for clients; the API side of this belongs to `api-contracts`.
- Use the row-value comparison `(created, id) < (?, ?)`. In SQLite the expanded form `created < ? OR (created = ? AND id < ?)` was planned as a full index scan and took 5.6 ms on the same page (observed). Postgres supports the row-value form too.
- Per user: `WHERE user_id = ? AND (created, id) < (?, ?) ORDER BY created DESC, id DESC LIMIT 20` on an index `(user_id, created)` gave `SEARCH ... (user_id=? AND created<?)`.
- Fetch `LIMIT n + 1` to know whether a next page exists without a count.

OFFSET is fine for small, bounded sets (an admin table of 200 rows) and when the user needs to jump to page 37.

## N+1

The shape: one query returns a list, then code runs one more query per item.

```
reports = SELECT id, title FROM reports WHERE user_id = ?           -- 1
for each report:
  comments = SELECT ... FROM comments WHERE report_id = ?          -- N
```

Each query is fast and indexed, so no plan shows it. What shows it is the count: 31 statements to build one response in the test. In-process that cost half a millisecond; over a network or on D1 each statement is a round trip, and D1 limits the number of queries per invocation.

How to see it: wrap the database call in a counter and log statements per request; read the query log for the same statement repeated with different parameters; or search the code for a query inside `for`, `map` or `Promise.all(list.map(...))`. An ORM hides it behind a property access, so check the ORM's query log.

Fixes:

```sql
-- one JOIN, grouped in code
SELECT q.report_id, q.id, q.body
FROM comments q JOIN reports r ON r.id = q.report_id
WHERE r.user_id = ?
ORDER BY q.report_id, q.id;
-- SEARCH r USING COVERING INDEX reports_user (user_id=?) / SEARCH q USING INDEX comments_report (report_id=?) / USE TEMP B-TREE FOR ORDER BY

-- or one IN query for the ids of this page
SELECT report_id, id, body FROM comments WHERE report_id IN (?, ?, ?, ?, ?) ORDER BY report_id, id;
```

The JOIN also carries the owner scope into the child query. An IN list is limited by the engine's maximum number of bound parameters (low on D1; check the limit), so chunk it. With an ORM use its eager-loading option. On D1, `batch()` sends several statements in one round trip when they cannot be merged.

A per-row subquery inside one statement (`SELECT ..., (SELECT count(*) FROM ...) FROM list`) is the same pattern executed by the engine. It shows as a correlated subquery in the plan and is fine when the inner lookup is an index seek and the list is bounded.

## Counting

- `SELECT count(*) FROM t` reads a whole index in SQLite (`SCAN t USING COVERING INDEX`) and the whole table or an index in Postgres. Neither engine keeps a row count. Do not put an unfiltered count on a hot path.
- `count(*) WHERE user_id = ?` on an index starting with `user_id` is a covering seek and costs in proportion to that user's rows.
- For "is there at least one": `SELECT EXISTS (SELECT 1 FROM t WHERE ...)` or `LIMIT 1` stops at the first row. A count reads them all.
- For "page 1 of N": count only if the UI needs it, cap it (`SELECT count(*) FROM (SELECT 1 FROM t WHERE ... LIMIT 1001)` to show "1000+"), or drop the total and use the `n + 1` trick.
- A count that gates a write (a quota, a maximum number of items) belongs inside the write. See Atomic conditional writes.
- A counter that is read on every request and incremented often is better as a stored row updated in the same transaction as the write, with the unique key that makes the increment an upsert.

## Upsert

```sql
INSERT INTO settings (user_id, data, updated) VALUES (?, ?, ?)
ON CONFLICT (user_id) DO UPDATE SET data = excluded.data, updated = excluded.updated
RETURNING user_id;
```

Same syntax on SQLite (3.24 and later; RETURNING from 3.35) and Postgres (which spells it `EXCLUDED`, case-insensitive).

- The conflict target must match a primary key or unique index, or the statement is rejected (observed: `ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint`). For a partial unique index, repeat its WHERE in the conflict target: `ON CONFLICT (user_id) WHERE is_default = 1 DO UPDATE ...` (observed: rejected without the WHERE, accepted with it).
- A counter: `... VALUES (?, ?, 1) ON CONFLICT (day, kind) DO UPDATE SET n = n + 1` (unqualified `n` is the existing row).
- `ON CONFLICT DO NOTHING` with `RETURNING` returns no row when the row already existed. Follow with a SELECT if you need the id.
- `INSERT OR REPLACE` (SQLite) and `REPLACE INTO` are a delete followed by an insert. Observed with foreign keys on: the child row of the replaced parent was removed by ON DELETE CASCADE, where the `ON CONFLICT DO UPDATE` form kept it. They also give the row a new rowid and reset columns not listed. Use `ON CONFLICT`.
- In Postgres, `ON CONFLICT DO UPDATE` takes a row lock; two upserts on the same key serialise, which is what you want.

## Atomic conditional writes

A read followed by a write that depends on it is a race whenever two requests can run between the two statements: both read "2 of 3 used" and both insert.

**Let a constraint decide** when the rule is "at most one": a unique index, then handle the conflict. Nothing else is as reliable.

**One statement that checks and writes**, for "at most N":

```sql
INSERT INTO notes (user_id, body, created)
SELECT ?1, ?2, ?3
WHERE (SELECT count(*) FROM notes WHERE user_id = ?1) < ?4
RETURNING id;
```

Observed in SQLite with a limit of 3 and 3 rows present: no row returned, `changes = 0`, and that is the "limit reached" signal. In SQLite and D1 this is atomic because a statement runs alone: there is one writer. In Postgres under READ COMMITTED it is not: two transactions each evaluate the subquery before the other commits, and both insert. There, use one of the next two.

**A guarded counter row**, which works on both engines because the row itself is locked:

```sql
INSERT INTO quota (user_id, day, used) VALUES (?1, ?2, 1)
ON CONFLICT (user_id, day) DO UPDATE SET used = used + 1 WHERE used < ?3
RETURNING used;
```

Observed in SQLite with a limit of 3: returns 1, 2, 3, then no row. A failed attempt that should give the slot back needs an explicit decrement, also guarded (`... SET used = used - 1 WHERE used > 0`).

**Lock the owner, then check** (Postgres): `BEGIN; SELECT id FROM users WHERE id = $1 FOR UPDATE;` then the count and the insert, then `COMMIT`. All writers for that user queue on the row lock. `SERIALIZABLE` isolation with a retry on serialization failure is the other route.

**Claim work with a guarded update**, so two workers cannot both take a job and a redelivered message does nothing:

```sql
UPDATE jobs SET status = 'running', started = ?2 WHERE id = ?1 AND status = 'queued' RETURNING id;
```

Observed: the first call returned the row, the second returned nothing. A plain `SELECT status` followed by `UPDATE ... SET status = 'running' WHERE id = ?` lets both proceed. In Postgres, pick the next job with `SELECT id FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED` inside the claiming transaction.

On D1, where code cannot run between the statements of a transaction, every conditional has to be written this way: in the WHERE of the write, or as a multiplying flag (`UPDATE ... WHERE user_id = ?1 AND ?2`, with 0 or 1 bound).

## Trimming and retention deletes

Keep the newest N per user:

```sql
-- works, sorts the user's rows when the index does not give id order
DELETE FROM posts WHERE user_id = ?1 AND id NOT IN (SELECT id FROM posts WHERE user_id = ?1 ORDER BY id DESC LIMIT ?2);
-- seeks on (user_id, created): delete everything older than the Nth newest
DELETE FROM posts WHERE user_id = ?1
  AND created < (SELECT created FROM posts WHERE user_id = ?1 ORDER BY created DESC LIMIT 1 OFFSET ?2);
```

Plans: the first was `SEARCH ... (user_id=?)` plus a `LIST SUBQUERY` with a temp B-tree; the second `SEARCH ... (user_id=? AND created<?)` with a scalar subquery and no sort. The second keeps ties at the boundary, so it may leave a few more than N.

Delete by age, in batches:

```sql
-- SQLite and D1: DELETE ... LIMIT is a syntax error in a standard build (observed)
DELETE FROM events WHERE id IN (SELECT id FROM events WHERE created < ?1 ORDER BY id LIMIT 1000);
-- Postgres has no DELETE ... LIMIT either; same subquery form
```

Loop until a batch deletes fewer rows than the limit, with a cap on batches per run. The cutoff column needs an index that starts with it, or every run scans the table (see the `DELETE FROM usage WHERE created < ?` plan above). Preview with `SELECT count(*) FROM events WHERE created < ?1` before the first run, and log the number deleted on every run so a cutoff bug shows up as a number.

An anti-join cleanup of orphaned parents is fine when the inner lookup seeks:

```
DELETE FROM visitors WHERE NOT EXISTS (SELECT 1 FROM visits WHERE visitor_id = visitors.id AND site = visitors.site)
SCAN visitors
CORRELATED SCALAR SUBQUERY: SEARCH visits USING COVERING INDEX sqlite_autoindex_visits_1 (visitor_id=? AND site=?)
```

It still scans the outer table once per run, so run it on a schedule, not per request.
