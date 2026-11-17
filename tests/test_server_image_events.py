"""Check the packaged event producer and consumer without mounting application source."""

import os
import subprocess

import pytest


@pytest.mark.skipif(not os.environ.get("CVAT_SERVER_TEST_IMAGE"), reason="Requires a built server image")
def test_packaged_working_time_ingestion() -> None:
    script = """
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'cvat.settings.production')
import django
django.setup()
import json
from datetime import datetime, timedelta, timezone
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from cvat.apps.events.handlers import handle_client_events_push
from cvat.apps.events.serializers import ClientEventsSerializer
from cvat.apps.events.utils import compute_working_time_per_ids

request = RequestFactory().post('/api/events')
request.user = get_user_model()(id=1, username='image-event-check', email='')
request.iam_context = {'organization': None}
now = datetime.now(timezone.utc)
for payload, stage in [({}, 'unclassified'), ({'job_stage': 'annotation', 'is_active': True}, 'annotation')]:
    events = [{'scope': 'click:element', 'job_id': 1, 'task_id': 1,
        'timestamp': (now-timedelta(seconds=seconds)).isoformat(), 'payload': json.dumps(payload)}
        for seconds in [20, 10]]
    serializer = ClientEventsSerializer(data={'timestamp': now.isoformat(), 'events': events}, context={'request': request})
    serializer.is_valid(raise_exception=True)
    working = compute_working_time_per_ids(serializer.validated_data)
    assert working[(1, 1, None, stage)]['value'] == timedelta(seconds=10), working
    handle_client_events_push(request, serializer.validated_data)
print('PASS: built image ingests legacy and stage-aware events without source mounts')
"""
    result = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "python3",
        os.environ["CVAT_SERVER_TEST_IMAGE"], "-c", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
