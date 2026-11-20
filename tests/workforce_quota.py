"""Put the global workforce quota into the state a live test needs, and put it back afterwards.

Some workforce tests activate the quota themselves and must start without one; others exercise
behaviour that only exists once a quota is active. Each test declares which state it needs, so
the whole suite runs in one pass on a dev stack, in any order. Import only after django.setup().
"""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.types.json import Jsonb

DEFAULT_QUOTA = {"max_active_jobs": 100, "max_rejections_per_unit": 3}


@contextmanager
def workforce_quota(active: bool) -> Iterator[None]:
    from cvat.apps.engine.models import HubWorkforceLimit
    from storage_api.settings import load_settings

    url = load_settings().database_url
    with psycopg.connect(url) as db:
        draft = db.execute("SELECT configuration, updated_by, updated_at FROM workforce_quota_draft WHERE singleton").fetchone()
    limits = list(HubWorkforceLimit.objects.values())
    try:
        if not active:
            HubWorkforceLimit.objects.all().delete()
            with psycopg.connect(url) as db:
                db.execute("DELETE FROM workforce_quota_draft")
        else:
            configuration = draft[0] if draft else {"revision": 1, **DEFAULT_QUOTA}
            if draft is None:
                with psycopg.connect(url) as db:
                    admin = db.execute("SELECT user_id FROM users WHERE is_admin AND disabled_at IS NULL ORDER BY created_at LIMIT 1").fetchone()
                    assert admin is not None, "A Hub administrator is required to save the quota draft"
                    db.execute("INSERT INTO workforce_quota_draft(singleton, configuration, updated_by) VALUES(true, %s, %s)",
                               (Jsonb(configuration), admin[0]))
            if not limits:
                HubWorkforceLimit.objects.create(pk=1, revision=1, max_active_jobs=configuration["max_active_jobs"],
                                                 max_rejections_per_unit=configuration["max_rejections_per_unit"])
        yield
    finally:
        HubWorkforceLimit.objects.all().delete()
        for row in limits:
            HubWorkforceLimit.objects.create(**row)
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM workforce_quota_draft")
            if draft is not None:
                db.execute("INSERT INTO workforce_quota_draft(singleton, configuration, updated_by, updated_at) VALUES(true, %s, %s, %s)",
                           (Jsonb(draft[0]), draft[1], draft[2]))
