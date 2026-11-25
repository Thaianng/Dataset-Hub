"""Dataset version lock under contention: queued waiters are served in turn, try-locks yield to them, and a
held lock leaves no open transaction behind."""

import threading
import time
from uuid import uuid4

from storage_api.deps import StorageContext


def verify_lock_queue(storage: StorageContext) -> None:
    database = storage.database
    dataset = uuid4()
    holder = database.try_acquire_dataset_version_lock(dataset)
    assert holder is not None
    try:
        # Holding a session lock must not keep a transaction open (it would pin the vacuum horizon).
        with database.comparison_connection() as db:
            states = db.execute("""SELECT a.state FROM pg_locks l JOIN pg_stat_activity a USING (pid)
                WHERE l.locktype = 'advisory' AND l.granted AND l.classid = hashtext('dataset-version-checkpoint')::oid
                  AND l.objid = hashtext(%s)::oid""", (str(dataset),)).fetchall()
        assert states == [("idle",)], states

        started = time.monotonic()
        assert database.acquire_dataset_version_lock(dataset, 0.3) is None
        assert time.monotonic() - started >= 0.25

        acquired: list[object] = []
        waiter = threading.Thread(target=lambda: acquired.append(database.acquire_dataset_version_lock(dataset, 10)))
        waiter.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with database.comparison_connection() as db:
                waiting = db.execute("""SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted
                    AND objid = hashtext(%s)::oid""", (str(dataset),)).fetchone()[0]
            if waiting:
                break
            time.sleep(0.05)
        assert waiting == 1
    finally:
        database.release_dataset_version_lock(holder, dataset)
    # The background synchronizer's try-lock right after a release must not overtake the queued user.
    jumped = database.try_acquire_dataset_version_lock(dataset)
    if jumped is not None:
        database.release_dataset_version_lock(jumped, dataset)
    assert jumped is None, "a try-lock overtook the queued waiter"
    waiter.join(10)
    assert len(acquired) == 1 and acquired[0] is not None, acquired
    database.release_dataset_version_lock(acquired[0], dataset)
    print("PASS: dataset lock waiters queue fairly, time out, and hold no open transaction")
