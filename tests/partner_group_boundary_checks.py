"""Exercise two groups sharing one native task through real permission endpoints."""

from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from rest_framework.test import APIClient
from storage_api.deps import StorageContext

from cvat.apps.engine import models


def verify_group_boundaries(storage: StorageContext, users: list[User], clients: list[APIClient], group_id: int,
    source: models.Job, pending: models.Job, engagement: models.HubDatasetEngagement) -> None:
    _, reviewer, joint_reviewer, _, annotator, target = users
    root, first, shared, other, assigned, _, internal = clients
    partner = engagement.partner
    second_group = models.HubPartnerGroup.objects.get(partner=partner, name="Other")
    second_annotator = get_user_model().objects.create_user(username="group-boundary-" + uuid4().hex)
    second_member = models.HubPartnerMember.objects.create(partner=partner, user=second_annotator,
        reviewer=False, administrator=False)
    models.HubPartnerGroupMember.objects.create(group=second_group, member=second_member)
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,false,true)",
            (uuid4(), second_annotator.username, second_annotator.pk))
    pending.hub_group = second_group
    pending.assignee = second_annotator
    pending.save(update_fields=["hub_group", "assignee"])
    source_url = f"/api/jobs/{source.pk}"
    pending_url = f"/api/jobs/{pending.pk}"
    base = f"/api/dataset-hub/v1/engagements/{engagement.pk}"
    endpoint = "/api/dataset-hub/v1/partner-portal/groups"
    group_url = f"{endpoint}/{group_id}"
    for client, visible in ((first, {source.pk}), (other, {pending.pk})):
        listed = client.get(f"/api/jobs?task_id={source.segment.task_id}&page_size=96")
        assert listed.status_code == 200, listed.content
        assert {row["id"] for row in listed.data["results"]} == visible, listed.data
    assert first.get(pending_url).status_code == 403
    assert other.get(source_url).status_code == 403
    assert first.get(pending_url + "/annotations").status_code == 403
    assert other.get(source_url + "/annotations").status_code == 403
    assert first.get(pending_url + "/data/meta").status_code == 403
    assert first.get(f"/api/tasks/{source.segment.task_id}/annotations").status_code == 403
    assert other.get(f"/api/tasks/{source.segment.task_id}/annotations").status_code == 403
    prepared = first.post(f"/api/dataset-hub/v1/cvat/jobs/{pending.pk}/objects", {}, format="json")
    assert prepared.status_code == 403, prepared.content
    issued = other.post("/api/issues", {"job": pending.pk, "frame": 5, "position": [1, 1, 10, 10],
        "message": "Second group issue"}, format="json")
    assert issued.status_code == 201, issued.content
    issue_id = issued.data["id"]
    assert first.get(f"/api/issues/{issue_id}").status_code == 403
    assert first.patch(f"/api/issues/{issue_id}", {"resolved": True}, format="json").status_code == 403
    assert first.post("/api/comments", {"issue": issue_id, "message": "Outside group"}, format="json").status_code == 403
    assert not first.get(f"/api/issues?job_id={pending.pk}").data["results"]
    assert not first.get(f"/api/comments?issue_id={issue_id}").data["results"]
    frame_url = f"/api/dataset-hub/v1/cvat/jobs/{pending.pk}/frames/5/review"
    assert first.get(frame_url).status_code == 403
    current = other.get(frame_url)
    assert current.status_code == 200 and current.data["can_review"], current.content
    assert other.post(frame_url, {"revision": current.data["revision"], "action": "approve_all"}, format="json").status_code == 403
    blocked = other.post(frame_url, {"revision": current.data["revision"], "action": "accepted"}, format="json")
    assert blocked.status_code == 409 and f"issue #{issue_id}" in str(blocked.data), blocked.content
    bulk = internal.post(frame_url, {"revision": current.data["revision"], "action": "approve_all"}, format="json")
    assert bulk.status_code == 409 and f"issue #{issue_id}" in str(bulk.data), bulk.content
    accepted = other.patch(pending_url, {"stage": "acceptance", "state": "new"}, format="json")
    assert accepted.status_code == 409 and f"issue #{issue_id}" in str(accepted.data), accepted.content
    assert not models.HubFrameReview.objects.filter(job=pending, decision="accepted").exists()
    # One reviewer can manage both groups without granting other reviewers sibling access.
    shared_member = models.HubPartnerMember.objects.get(partner=partner, user=joint_reviewer)
    second_group.reviewers.add(shared_member)
    both = shared.get(f"/api/jobs?task_id={source.segment.task_id}&page_size=96")
    assert {row["id"] for row in both.data["results"]} == {source.pk, pending.pk}, both.data
    models.HubPartnerMember.objects.filter(pk=shared_member.pk).update(reviewer=False)
    assert shared.get(pending_url).status_code == 403
    models.HubPartnerMember.objects.filter(pk=shared_member.pk).update(reviewer=True)
    assert shared.get(pending_url).status_code == 200
    second_group.reviewers.remove(shared_member)
    assert shared.get(pending_url).status_code == 403
    assert shared.get(source_url).status_code == 200
    # Assisting the assigned annotator must preserve rich text through native Save.
    label = models.Label.objects.create(task=source.segment.task, name="Boundary text")
    spec = models.AttributeSpec.objects.create(label=label, name="content", mutable=True,
        input_type="text", default_value="", values="")
    payload = {"shapes": [{"type": "rectangle", "frame": 0, "label_id": label.pk,
        "points": [1, 1, 20, 20], "attributes": [{"spec_id": spec.pk, "value": "<b>Assisted</b> <i>text</i>"}]}],
        "tags": [], "tracks": []}
    assert other.put(source_url + "/annotations", payload, format="json").status_code == 403
    saved = shared.put(source_url + "/annotations", payload, format="json")
    assert saved.status_code == 200, saved.content
    loaded = assigned.get(source_url + "/annotations")
    assert loaded.status_code == 200, loaded.content
    assert loaded.data["shapes"][0]["attributes"][0]["value"] == "<b>Assisted</b> <i>text</i>"
    assert models.HubFrameProgress.objects.get(job=source, frame=0).edited_by == joint_reviewer.pk
    empty = internal.put(source_url + "/annotations", {"shapes": [], "tags": [], "tracks": []}, format="json")
    assert empty.status_code == 200, empty.content
    models.HubFrameProgress.objects.filter(job=source).delete()
    models.HubJobProgress.objects.filter(job=source).delete()
    label.delete()
    # Quotas and source/target manipulation remain group scoped, even with forged IDs.
    body = {"job_ids": [source.pk, pending.pk], "user_ids": [target.pk], "images_per_job": 2}
    assert first.post(base + "/redistribution/preview", body, format="json").status_code == 403
    quota = {"user_id": second_annotator.pk, "max_active_jobs": 20, "max_rejections": 3}
    assert first.put(base + "/quota", quota, format="json").status_code == 403
    assert other.put(base + "/quota", quota, format="json").status_code == 200
    assert first.post(base, {"job_id": source.pk, "user_id": second_annotator.pk}, format="json").status_code == 403
    invalid = {"name": "Invalid reviewer", "reviewer_ids": [annotator.pk], "annotator_ids": []}
    assert root.post(endpoint, invalid, format="json").status_code == 400
    get_user_model().objects.filter(pk=target.pk).update(is_active=False)
    try:
        invalid = {"name": "Inactive member", "reviewer_ids": [reviewer.pk], "annotator_ids": [target.pk]}
        assert root.post(endpoint, invalid, format="json").status_code == 400
    finally:
        get_user_model().objects.filter(pk=target.pk).update(is_active=True)
    assert root.put(group_url, {"name": "Layout", "reviewer_ids": [reviewer.pk, joint_reviewer.pk],
        "annotator_ids": [target.pk]}, format="json").status_code == 409
    models.Issue.objects.filter(pk=issue_id).delete()
    models.HubEngagementQuota.objects.filter(engagement=engagement, user=second_annotator).delete()
    pending.hub_group_id = group_id
    pending.assignee = annotator
    pending.save(update_fields=["hub_group", "assignee"])
    source.refresh_from_db()
    pending.refresh_from_db()
    print("PASS: same-task group isolation, shared reviewer assistance and HTML Save, scoped issues/comments/quotas, open-issue approval gates, role revocation and invalid rosters")
