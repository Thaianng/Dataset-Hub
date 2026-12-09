"""Send each engagement's end-of-day report once its local send time has passed.

Prod runs no rqscheduler, so PERIODIC_RQ_JOBS would never fire; this follows
the other Hub workers instead. Every server process polls, and claim_report()
lets exactly one of them send a given day's email.
"""

import logging
from threading import Event, Thread

from django.db import close_old_connections

from storage_api.deps import StorageContext

logger = logging.getLogger(__name__)
POLL_SECONDS = 60


def run_daily_reports(storage: StorageContext, stopped: Event) -> None:
    from cvat.apps.dataset_hub.daily_report import send_due_reports

    while not stopped.wait(POLL_SECONDS):
        try:
            close_old_connections()
            send_due_reports(storage.database)
        except Exception:
            logger.exception("Daily report poll failed; retrying")
        finally:
            close_old_connections()


def start_daily_report_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_daily_reports, args=(storage, stopped), name="hub-daily-report", daemon=True)
    worker.start()
    return worker
