"""Real database/API coverage for group isolation and atomic frame redistribution."""

from uuid import uuid4
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from cvat.apps.engine import models
from cvat.apps.dataset_hub.frame_review import annotation_fingerprints, record_decision
from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.partner_views import engagement_summary


def verify_groups(storage, admin):
    users = [get_user_model().objects.create_user(username="group-" + uuid4().hex) for _ in range(6)]
    with storage.database.comparison_connection() as db:
        for user in users:
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,false,true)",
                (uuid4(), user.username, user.pk))
    owner, reviewer, second_reviewer, outsider, first_anno, second_anno = users
    partner = models.HubAnnotationPartner.objects.create(name="groups-" + uuid4().hex)
    for index, user in enumerate(users):
        models.HubPartnerMember.objects.create(partner=partner, user=user, reviewer=index<4, administrator=index==0)
    clients = []
    for user in [*users, admin]:
        client = APIClient(); client.force_authenticate(user=user); clients.append(client)
    root, review, co_review, wrong_review, anno, destination, internal = clients
    endpoint = "/api/dataset-hub/v1/partner-portal/groups"
    draft = {"name": "Layout", "reviewer_ids": [reviewer.pk, second_reviewer.pk], "annotator_ids": [first_anno.pk, second_anno.pk]}
    response = root.post(endpoint, draft, format="json")
    assert response.status_code == 200, response.content
    group = response.data["items"][0]["id"]
    assert review.post(endpoint, draft, format="json").status_code == 403
    assert anno.get(endpoint).status_code == 403
    duplicate = root.post(endpoint, {**draft, "name": "Duplicate"}, format="json")
    assert duplicate.status_code == 409, duplicate.content
    assert models.HubPartnerGroup.objects.filter(partner=partner).count() == 1
    other = root.post(endpoint, {"name":"Other", "reviewer_ids":[outsider.pk], "annotator_ids":[]}, format="json")
    assert other.status_code == 200, other.content
    import io
    from PIL import Image as PillowImage
    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    dataset = uuid4()
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Group fixture',%s)",
            (dataset, str(dataset), storage.database.resolve_cvat_user(admin.pk).user_id))
    items=[]
    for frame in range(6):
        buffer=io.BytesIO(); PillowImage.new('RGB',(100,100),(frame*30,41,151)).save(buffer,format='PNG')
        key=f'{storage.s3.raw_root}group-check/{uuid4().hex}.png'
        storage.s3.put_landing(key,buffer.getvalue(),'image/png')
        items.append(CommitItem(landing_key=key,original_name=f'{frame}.png'))
    report=run_batch(storage.s3,storage.database,IngestCommitRequest(batch_id=uuid4().hex,
        dataset_id=dataset,source_system='test',items=items),1,1000000)
    assert all(item.content_sha256 for item in report.items),report
    hashes=[bytes.fromhex(item.content_sha256) for item in report.items]
    engagement = models.HubDatasetEngagement.objects.create(dataset_id=dataset, partner=partner, created_by=admin.pk,
        max_active_jobs=10,max_rejections=3)
    data = models.Data.objects.create(size=6, stop_frame=5, storage_method="cache", chunk_size=6)
    task = models.Task.objects.create(name="Group task", owner=admin, data=data, mode="annotation", dimension="2d", media_type="image", overlap=0)
    for frame, digest in enumerate(hashes):
        models.Image.objects.create(data=data, frame=frame, path=digest.hex()+'.png', width=100,height=100)
    job = models.Job.objects.create(segment=models.Segment.objects.create(task=task,start_frame=0,stop_frame=4),
        type="annotation",stage="annotation",state="rejected",assignee=first_anno,hub_group_id=group)
    pending = models.Job.objects.create(segment=models.Segment.objects.create(task=task,start_frame=5,stop_frame=5),
        type="annotation",stage="validation",state="new",assignee=first_anno,hub_group_id=group)
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','groups','test',true)", (task.pk,dataset))
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)",(task.pk,digest))
    assert review.get(f"/api/jobs/{job.pk}").status_code == 200
    assert co_review.get(f"/api/jobs/{job.pk}").status_code == 200
    assert wrong_review.get(f"/api/jobs/{job.pk}").status_code == 403
    assert wrong_review.get(f"/api/jobs?task_id={task.pk}").data["results"] == []
    assert wrong_review.get(f"/api/tasks/{task.pk}/annotations").status_code == 403
    assert anno.get(f"/api/jobs/{job.pk}").status_code == 200
    assert destination.get(f"/api/jobs/{job.pk}").status_code == 403
    from partner_group_boundary_checks import verify_group_boundaries
    verify_group_boundaries(storage, users, clients, group, job, pending, engagement)
    label = models.Label.objects.create(task=task,name="Table")
    spec = models.AttributeSpec.objects.create(label=label,name="content",mutable=True,input_type="text",default_value="",values="")
    shapes=[]
    for frame in range(5):
        shape=models.LabeledShape.objects.create(job=job,frame=frame,label=label,type="rectangle",points=[0,0,10,10],occluded=False,outside=False,z_order=0,rotation=0,group=0)
        models.LabeledShapeAttributeVal.objects.create(job=job,shape=shape,spec=spec,value=f"<b>frame {frame}</b>")
        shapes.append(shape.pk)
    models.HubJobProgress.objects.create(job=job,complete=True)
    models.HubFrameProgress.objects.create(job=job,frame=1,edited_at=timezone.now(),edited_by=first_anno.pk)
    fingerprint=annotation_fingerprints(job)
    generation=storage.database.working_state(dataset).generation
    record_decision(job,0,fingerprint[0],"accepted","",reviewer.pk,generation)
    record_decision(job,1,fingerprint[1],"rejected","wrong",reviewer.pk,generation)
    issue=models.Issue.objects.create(job=job,frame=1,position=[0,0,10,10],owner=reviewer,resolved=False)
    comment=models.Comment.objects.create(issue=issue,owner=reviewer,message="Fix table")
    url=f"/api/dataset-hub/v1/engagements/{engagement.pk}"
    body={"job_ids":[job.pk,pending.pk],"user_ids":[second_anno.pk],"images_per_job":2}
    assert wrong_review.post(url+'/redistribution/preview',body,format="json").status_code==403
    quota=wrong_review.put(url+'/quota',{"user_id":second_anno.pk,"max_active_jobs":20,"max_rejections":3},format="json")
    assert quota.status_code==403,quota.content
    duplicate_segment=models.Segment.objects.create(task=task,start_frame=0,stop_frame=0)
    models.Job.objects.create(segment=duplicate_segment,type='annotation',assignee=first_anno)
    overlap=review.post(url+'/redistribution/preview',body,format='json')
    assert overlap.status_code==409,overlap.content
    duplicate_segment.delete()
    limited=models.HubEngagementQuota.objects.create(engagement=engagement,user=second_anno,max_active_jobs=1,max_rejections=3)
    blocked=review.post(url+'/redistribution/preview',body,format="json")
    assert blocked.status_code==200 and blocked.data['conflicts'],blocked.content
    blocked_confirm=review.post(url+'/redistribution',{**body,'signature':blocked.data['signature'],'operation_id':str(uuid4())},format='json')
    assert blocked_confirm.status_code==409,blocked_confirm.content
    assert not models.HubRedistribution.objects.filter(engagement=engagement).exists()
    limited.delete()
    preview=review.post(url+'/redistribution/preview',body,format="json")
    assert preview.status_code==200,preview.content
    assert preview.data["images"]==4 and preview.data["protected_images"]==2, preview.data
    assert len(preview.data["allocations"])==2 and not preview.data["conflicts"],preview.data
    with storage.database.comparison_connection() as db:
        db.execute("UPDATE image_aliases SET attrs=jsonb_build_object('custom_source',jsonb_build_object('document_id','paired-pages')) WHERE dataset_id=%s AND content_sha256=ANY(%s)",(dataset,hashes[:2]))
    document_plan=review.post(url+'/redistribution/preview',body,format='json')
    assert document_plan.status_code==200 and document_plan.data['images']==3,document_plan.content
    with storage.database.comparison_connection() as db:
        db.execute("UPDATE image_aliases SET attrs='{}' WHERE dataset_id=%s",(dataset,))
    operation={**body,"signature":preview.data["signature"],"operation_id":str(uuid4())}
    # Saved content changes invalidate the confirmation, leaving source assignments untouched.
    models.LabeledShapeAttributeVal.objects.filter(shape_id=shapes[2]).update(value="<i>updated</i>")
    assert review.post(url+'/redistribution',operation,format="json").status_code==409
    preview=review.post(url+'/redistribution/preview',body,format="json")
    operation["signature"]=preview.data["signature"]
    from django.db import transaction
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
    from cvat.apps.dataset_hub.partner_redistribution import RedistributionPlan, apply_redistribution
    before_jobs=models.Job.objects.filter(segment__task=task).count()
    rolled_back=uuid4()
    with capacity_transaction():
        apply_redistribution(engagement,RedistributionPlan.model_validate(preview.data),rolled_back,reviewer.pk)
        transaction.set_rollback(True)
    assert models.Job.objects.filter(segment__task=task).count()==before_jobs
    assert not models.HubRedistribution.objects.filter(pk=rolled_back).exists()
    assert models.LabeledShape.objects.get(pk=shapes[1]).job_id==job.pk
    from concurrent.futures import ThreadPoolExecutor
    def simultaneous_confirmation(index):
        client=APIClient(); client.force_authenticate(user=reviewer)
        response=client.post(url+'/redistribution',operation,format='json')
        return response.status_code
    with ThreadPoolExecutor(max_workers=2) as workers:
        statuses=list(workers.map(simultaneous_confirmation,range(2)))
    assert 200 in statuses and set(statuses)<={200,409},statuses
    result=review.post(url+'/redistribution',operation,format="json")
    assert result.status_code==200,result.content
    assert models.HubRedistribution.objects.filter(engagement=engagement).count()==1
    assert review.post(url+'/redistribution',operation,format="json").data==result.data
    job.refresh_from_db(); pending.refresh_from_db(); issue.refresh_from_db()
    stale=anno.put(f'/api/jobs/{job.pk}/annotations',{'shapes':[],'tags':[],'tracks':[]},
        format='json',HTTP_X_HUB_ASSIGNMENT='0')
    assert stale.status_code==409,stale.content
    assert relative_frames(job)=={0} and relative_frames(pending)=={5}
    destinations=[models.Job.objects.select_related('segment__task__data').get(pk=row['job_id']) for row in result.data['jobs']]
    assert {frame for child in destinations for frame in relative_frames(child)}=={1,2,3,4}
    assert all(child.segment.task_id==task.pk and child.assignee_id==second_anno.pk and child.hub_group_id==group for child in destinations)
    assert models.LabeledShape.objects.filter(pk__in=shapes).count()==5
    assert models.LabeledShape.objects.get(pk=shapes[1]).job_id==issue.job_id
    assert models.Comment.objects.get(pk=comment.pk).issue_id==issue.pk
    assert models.HubFrameProgress.objects.get(frame=1,job__in=destinations).edited_by==first_anno.pk
    child=next(child for child in destinations if 1 in relative_frames(child))
    history=review.get(f'/api/dataset-hub/v1/cvat/jobs/{child.pk}/frames/1/review')
    assert history.status_code==200,history.content
    assert any(entry['decision']=='rejected' for entry in history.data['history'])
    assert anno.get(f'/api/jobs/{child.pk}').status_code==403
    assert destination.get(f'/api/jobs/{child.pk}').status_code==200
    content=destination.get(f'/api/jobs/{child.pk}/annotations')
    assert content.status_code==200,content.content
    assert any(attribute['value']=='<b>frame 1</b>' for shape in content.data['shapes'] for attribute in shape['attributes'])
    # Membership removal revokes edit/review grants immediately.
    group_model=models.HubPartnerGroup.objects.get(pk=group)
    group_model.reviewers.remove(models.HubPartnerMember.objects.get(user=second_reviewer,partner=partner))
    assert co_review.get(f'/api/jobs/{child.pk}').status_code==403
    group_model.reviewers.add(models.HubPartnerMember.objects.get(user=second_reviewer,partner=partner))
    from threading import Thread
    from wsgiref.simple_server import make_server
    from django.core.wsgi import get_wsgi_application
    from rest_framework.authtoken.models import Token
    from partner_release_checks import QuietRequests
    from storage_api.cvat_sync import checkpoint_cvat, native_task_revision, task_revision
    from storage_api.cvat_client import configured_cvat
    from storage_api.models import VersionSelector
    import os
    server=make_server('127.0.0.1',0,get_wsgi_application(),handler_class=QuietRequests)
    os.environ['CVAT_URL']=f'http://127.0.0.1:{server.server_port}'
    os.environ['CVAT_ACCESS_TOKEN']=Token.objects.get_or_create(user=admin)[0].key
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        checkpoint_cvat(storage,dataset,'group-test-before')
        # Retire a completely emptied source while preserving its original event rows.
        remaining=next(child for child in destinations if 1 not in relative_frames(child))
        second_body={"job_ids":[remaining.pk],"user_ids":[first_anno.pk],"images_per_job":5}
        plan=co_review.post(url+'/redistribution/preview',second_body,format='json')
        result2=co_review.post(url+'/redistribution',{**second_body,"signature":plan.data['signature'],"operation_id":str(uuid4())},format='json')
        assert result2.status_code==200,result2.content
        remaining.refresh_from_db(); assert remaining.hub_retired and relative_frames(remaining)==set()
        assert destination.get(f'/api/jobs/{remaining.pk}').status_code==403
        assert remaining.pk not in [row['id'] for row in root.get(f'/api/jobs?task_id={task.pk}').data['results']]
        assert sum(row['images'] for row in engagement_summary(engagement)['jobs'])==6
        assert models.HubFrameReviewEvent.objects.filter(job=job,frame=1,decision='rejected').exists()
        checkpoint_cvat(storage,dataset,'group-test')
        native=configured_cvat()
        assert native_task_revision(task.pk)==task_revision(native.task(task.pk),native.jobs(task.pk))
        current=storage.database.cvat_job_sync(task.pk)
        assert remaining.pk not in [row.job_id for row in current]
        assert len(current)==4 and not any(row.approved for row in current),current
        # Task annotations include each surviving frame once; retired jobs cannot duplicate data.
        exported=native.request('GET',f'tasks/{task.pk}/annotations',None).json()
        assert sorted(shape['frame'] for shape in exported['shapes'])==[0,1,2,3,4],exported
        from cvat.apps.dataset_hub.engagement_release import release_engagement
        release_engagement(storage,engagement.pk)
        engagement.refresh_from_db(); assert engagement.released_version is None
        resolved=review.patch(f'/api/issues/{issue.pk}',{'resolved':True},format='json')
        assert resolved.status_code==200,resolved.content
        for active in models.Job.objects.filter(segment__task=task,hub_retired=False).select_related('segment__task__data'):
            if active.stage=='annotation':
                submitter=APIClient();submitter.force_authenticate(user=get_user_model().objects.get(pk=active.assignee_id))
                submitted=submitter.patch(f'/api/jobs/{active.pk}',{'stage':'validation','state':'new'},format='json')
                assert submitted.status_code==200,submitted.content
            frame=min(relative_frames(active))
            review_url=f'/api/dataset-hub/v1/cvat/jobs/{active.pk}/frames/{frame}/review'
            current_review=internal.get(review_url)
            approved=internal.post(review_url,{'revision':current_review.data['revision'],'action':'approve_all'},format='json')
            assert approved.status_code==200,approved.content
            accepted=review.patch(f'/api/jobs/{active.pk}',{'stage':'acceptance','state':'new'},format='json')
            assert accepted.status_code==200,accepted.content
            final=internal.patch(f'/api/jobs/{active.pk}',{'state':'completed'},format='json')
            assert final.status_code==200,final.content
        release_engagement(storage,engagement.pk)
        engagement.refresh_from_db(); assert engagement.released_version is not None
        from storage_api.version_content import read_manifest
        version=storage.database.version_by_dataset(dataset,engagement.released_version)
        assert version is not None
        manifest=read_manifest(storage.s3,version["manifest_uri"])
        assert version["member_count"]==manifest["member_count"]==6,manifest
        assert all(row["review_status"]=="accepted" for row in manifest["annotation_sets_snapshot"].values())
        release_engagement(storage,engagement.pk)
        with storage.database.comparison_connection() as db:
            assert db.execute('SELECT count(*) FROM dataset_versions WHERE dataset_id=%s',(dataset,)).fetchone()[0]==1
            assert not db.execute("SELECT 1 FROM cvat_job_sync WHERE job_id=%s",(remaining.pk,)).fetchone()
    finally:
        server.shutdown();server.server_close()
    removed=root.delete(f'/api/dataset-hub/v1/partner-portal/team/{second_anno.pk}')
    assert removed.status_code==204,removed.content
    assert not models.HubPartnerGroupMember.objects.filter(group_id=group,member__user_id=second_anno.pk).exists()
    assert models.Job.objects.filter(pk__in=[row['job_id'] for row in result.data['jobs']]).count()==2
    assert models.HubFrameReviewEvent.objects.filter(job=job,frame=1,decision='rejected').exists()
    removed=root.delete(f'/api/dataset-hub/v1/partner-portal/team/{second_reviewer.pk}')
    assert removed.status_code==204,removed.content
    assert models.HubPartnerGroup.objects.get(pk=group).reviewers.count()==1
    print('PASS: joint reviewers, group boundaries, quotas, stale preview, atomic redistribution, preserved HTML/issues/progress/audit, idempotent retry, retirement')
