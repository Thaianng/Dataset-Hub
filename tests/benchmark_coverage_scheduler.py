"""Bounded, local-only microbenchmark. Run only on a fresh disposable PostgreSQL cluster.

No HTTP, network endpoint, application worker, CVAT, S3 or real annotation input.
The driver supplies the two checked-out builder modules and a verified local DSN.
"""

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from storage_api.comparison_models import ComparisonIndex
from storage_api.database import DatabaseConnector
from storage_api.workspace_state import WorkspaceMember


def verify_cluster() -> str:
    supplied = Path(os.environ["HUB_SYNTHETIC_ROOT"])
    if not supplied.is_absolute() or supplied.is_symlink():
        raise RuntimeError("Expected an absolute disposable cluster path")
    root = supplied.resolve()
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077 or (root / "socket").is_symlink():
        raise RuntimeError("Expected a private local root and socket directory")
    dsn = psycopg.conninfo.make_conninfo(host=str(root / "socket"), port=56138,
                                         dbname="postgres", connect_timeout=2)
    with psycopg.connect(dsn) as check:
        settings = check.execute("SELECT current_setting('data_directory'), current_setting('listen_addresses'), "
                                 "inet_server_addr(),current_setting('cluster_name')").fetchone()
        if settings != (str(root / "data"), "", None, "dataset_hub_synthetic"):
            raise RuntimeError("Only the disposable Unix-socket benchmark cluster is allowed")
    return dsn


def benchmark(builder, label: str, n: int = 30000, group: int = 50) -> dict:
    if not (0 < n <= 30000 and 25 <= group <= 1000):
        raise ValueError("outside the bounded synthetic fixture")
    database = DatabaseConnector(verify_cluster(), 1, 5)
    database.open()
    owner, dataset = uuid4(), uuid4()
    key = f"v3:{dataset}:working:0:0"
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    groups = [uuid4() for _ in range((n + group - 1) // group)]
    names = [f"synthetic/{i}.png" for i in range(n)]
    hashes = [hashlib.sha256(f"fixture-95:{i}".encode()).digest() for i in range(n)]
    def synthetic_members(*_):
        for i, digest in enumerate(hashes):
            yield WorkspaceMember(alias_id=UUID(int=i+1), content_sha256=digest, source_system="fixture",
                original_name=names[i], original_path=names[i], attrs_json="{}", split="",
                ingested_at=stamp, annotation_set_ids=[groups[i//group]], dataset_id=dataset, seq=i,
                s3_bucket="unused", s3_key="unused", mime="image/png", size_bytes=1, width=32, height=32)

    def metadata(identifier):
        return SimpleNamespace(annotation_set_id=identifier, task="object-detection", source_system="fixture",
             created_by="synthetic", created_at=stamp, review_status="accepted", metadata={}, annotation_format="coco")

    try:
        with database.comparison_connection() as conn:
            conn.execute("INSERT INTO users(user_id,display_name) VALUES (%s,%s)", (owner, str(owner)))
            conn.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,'synthetic')",
                         (dataset,owner,str(dataset)))
            conn.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,revision,total,state) "
                         "VALUES (%s,%s,'working',0,%s,'building')", (key,dataset,n))
            with conn.cursor().copy("COPY comparison_artifacts(artifact_key,annotation_set_id,state) FROM STDIN") as stream:
                for g in groups:
                    stream.write_row((str(g),g,"ready"))
            with conn.cursor().copy("COPY comparison_label_rows FROM STDIN") as stream:
                for i in range(n):
                    objects = [hashes[i]] if i % 5 else []
                    stream.write_row((str(groups[i//group]), names[i], objects, len(objects), Jsonb({})))
            start_lsn = conn.execute("SELECT pg_current_wal_insert_lsn()").fetchone()[0]
        index = ComparisonIndex(index_key=key,dataset_id=dataset,kind="working",revision=0,total=n,
                                version_name=None,state="building",error=None,processed=0)
        with (patch.object(builder,"members",synthetic_members),
              patch.object(builder,"ensure_artifact",lambda _,row,stop: str(row.annotation_set_id)),
              patch.object(database,"image_identities",lambda _: {str(UUID(int=i+1)):str(UUID(int=i+1)) for i in range(n)}),
              patch.object(database,"annotation_set_metadata",metadata),
              patch.object(database,"annotation_reference_rows",lambda *_: [])):
            start = time.monotonic()
            cpu = time.thread_time()
            builder.build_index(SimpleNamespace(database=database),index,Event())
            elapsed, thread_cpu = time.monotonic()-start, time.thread_time()-cpu
        with database.comparison_connection() as conn:
            wal = conn.execute("SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(),%s)",(start_lsn,)).fetchone()[0]
            state, count, coverage = conn.execute("SELECT state,processed,task_coverage FROM comparison_indexes "
                                                   "WHERE index_key=%s",(key,)).fetchone()
            assert (state,count,coverage) == ("ready",n,[{"task":"object-detection","n_labeled_assets":n-(n+4)//5}])
            digest = hashlib.sha256()
            with conn.cursor(name="verify") as cursor:
                cursor.execute("SELECT asset_id,image_hash,label_hash,metadata_hash,label_count FROM comparison_members "
                               "WHERE index_key=%s ORDER BY asset_id",(key,))
                for i, (asset, image, obj, info, amount) in enumerate(cursor):
                    assert asset.int==i+1 and image==hashes[i] and amount==int(i%5!=0)
                    assert obj==hashlib.sha256(hashes[i] if i%5 else b"").digest()
                    digest.update(asset.bytes+image+obj+info)
                assert i+1 == n
        result = dict(arm=label, images=n, sets=len(groups), wall_s=round(elapsed,3),
                      cpu_s=round(thread_cpu,3), wal_bytes=int(wal), digest=digest.hexdigest())
        print(json.dumps(result), flush=True)
        return result
    finally:
        with database.comparison_connection() as conn:
            conn.execute("DELETE FROM comparison_artifacts WHERE artifact_key=ANY(%s)",([str(g) for g in groups],))
            conn.execute("DELETE FROM datasets WHERE dataset_id=%s",(dataset,))
            conn.execute("DELETE FROM users WHERE user_id=%s",(owner,))
        database.close()


def replay_queue(candidate_sql: str, label: str, factor: int, queue_index) -> None:
    """180 virtual minutes. One Hub revision/min, four consumers per round.
    Vary reads independently of CVAT Saves. Artificial 12-minute completions.
    A real scheduler and real SQL run against temporary tables, with a virtual clock.
    """
    if factor not in (1,3):
        raise ValueError("only 1x and 3x supported")
    from contextlib import contextmanager
    with psycopg.connect(verify_cluster()) as conn:
        conn.execute("CREATE TEMP TABLE datasets(dataset_id uuid PRIMARY KEY, working_generation bigint,"
                     " working_revert_version text, deleted_at timestamptz)")
        conn.execute("CREATE TEMP TABLE dataset_readiness(dataset_id uuid PRIMARY KEY,n_assets bigint)")
        conn.execute("CREATE TEMP TABLE comparison_indexes(LIKE public.comparison_indexes INCLUDING ALL)")
        dataset = uuid4()
        conn.execute("INSERT INTO datasets VALUES(%s,0,NULL,NULL)", (dataset,))
        conn.execute("INSERT INTO dataset_readiness VALUES(%s,30000)", (dataset,))
        @contextmanager
        def connection():
            yield conn
        db = SimpleNamespace(comparison_connection=connection)
        now = "current_setting('fixture.simulated_time')::timestamptz"
        sql = candidate_sql.replace("statement_timestamp()",now).replace("clock_timestamp()",now)
        latencies = []
        started = []
        current = None
        checks = 0
        for minute in range(180):
            conn.execute("SELECT set_config('fixture.simulated_time',"
                         " (now()+%s*interval '1 minute')::text,true)", (minute,))
            if current and minute >= started[-1]+12:
                conn.execute(f"UPDATE comparison_indexes SET completed_at={now},state='ready',task_coverage='[]' "
                             "WHERE index_key=%s",(current,))
                current = None
            key = f"v3:{dataset}:working:0:{minute}"
            for _ in range(factor):
                for estimate in (0,0,0,30000):
                    start = time.perf_counter_ns()
                    ticket = queue_index(db,key,dataset,None,"working",minute,estimate)
                    latencies.append((time.perf_counter_ns()-start)/1e6)
                    assert ticket.index_key == key
            conn.execute(f"UPDATE comparison_indexes SET created_at={now} WHERE index_key=%s",(key,))
            if not current:
                checks += 1
                work = conn.execute(sql).fetchone()
                if work:
                    assert work[0] == key
                    current = key
                    started.append(minute)
                    conn.execute("UPDATE comparison_indexes SET state='building',total=30000 WHERE index_key=%s",(key,))
        count = conn.execute("SELECT count(*) FROM comparison_indexes").fetchone()[0]
        print(dict(arm=label,factor=factor,requests=len(latencies),rows=count,checks=checks,
                   start_minutes=started,queue_p95_ms=round(sorted(latencies)[int(.95*len(latencies))],3)),flush=True)
        if label=="patched":
            assert started==[0,72,144]
        assert count==180


def paced_tickets(queue_index, label: str, factor: int) -> None:
    """Fixed, single-client SQL smoke. No web requests. 10 s steady and a 2 s peak.
    Rates model only synthetic ticket reads, never CVAT Saves or distinct users.
    """
    from contextlib import contextmanager
    if factor not in (1, 3):
        raise ValueError("only 1x and 3x supported")
    with psycopg.connect(verify_cluster(), autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE comparison_indexes(LIKE public.comparison_indexes INCLUDING ALL)")
        @contextmanager
        def connection():
            yield conn
        db = SimpleNamespace(comparison_connection=connection)
        dataset = uuid4()
        for phase, count, seconds in (("steady",65*factor,10), ("peak",24*factor,2)):
            start = time.monotonic()
            times = []
            for i in range(count):
                time.sleep(max(0, start + seconds*i/count - time.monotonic()))
                if i % 20 == 0:
                    if int(Path("/sys/fs/cgroup/memory.current").read_text()) > 16_000_000_000:
                        raise RuntimeError("cgroup memory stop")
                    if float(Path("/sys/fs/cgroup/cpu.pressure").read_text().split()[1].split("=")[1]) > 20:
                        raise RuntimeError("cgroup CPU contention stop")
                rev = (0 if phase=="steady" else 1000) + i//(10*factor)
                key = f"v3:{dataset}:working:0:{rev}"
                began = time.monotonic()
                ticket = queue_index(db,key,dataset,None,"working",rev,30000 if i%4==3 else 0)
                duration = (time.monotonic()-began)*1000
                assert ticket.index_key==key
                times.append(duration)
                if duration > 250:
                    raise RuntimeError("latency stop")
            print(dict(arm=label, factor=factor, phase=phase, requests=count, elapsed=round(time.monotonic()-start,2),
                       p95_ms=round(sorted(times)[int(.95*count)],3), max_ms=round(max(times),3)),flush=True)
