"""The reviewer job scope must not join jobs to partner members.

Production case: the scope joined each job to its group's reviewers and to every member of the partner, so a
partner administrator's job list multiplied rows by reviewers x members (6 x 500 for NMS) and took 10-20 s while
holding the shared workforce lock; reviewers queued behind it got HTTP 409 "resource is busy".
"""

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
from cvat.apps.engine.models import Job


def test_review_scope_filters_jobs_by_group_ids_without_joins() -> None:
    sql = str(scoped_review_jobs(Job.objects.filter(type="annotation"), actor=0).query)
    assert "engine_hubpartnermember" not in sql and "engine_hubpartnergroup_reviewers" not in sql, sql
    assert "DISTINCT" not in sql, sql
