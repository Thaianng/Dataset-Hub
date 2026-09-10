"""Live URL/NiFi archive selection contract on an isolated dataset."""

import json
import os
import time
from pathlib import Path
from uuid import uuid4
import pytest
from test_cvat_integration import Credentials, login, require_status


@pytest.mark.skipif(not os.environ.get('ARCHIVE_REVIEW_ADMIN'), reason='Requires live NiFi and archive fixture')
def test_url_archive_stays_staged_until_selection() -> None:
    session = login('http://localhost:8086',Credentials.model_validate_json(Path(os.environ['ARCHIVE_REVIEW_ADMIN']).read_bytes()))
    hub = 'http://localhost:8086/api/dataset-hub/v1'
    identifier = str(uuid4())
    dataset = f'{hub}/datasets/{identifier}'
    require_status(session.post(f'{hub}/datasets',json={'dataset_id':identifier,'slug':f'archive-test-{identifier}','pretty_name':'Archive integration'},timeout=30),201)
    Path('.state/archive-review-test-dataset.json').write_text(json.dumps({'dataset_id':identifier}))
    source = require_status(session.post(f'{dataset}/sources',json={'kind':'http','uri':os.environ['ARCHIVE_REVIEW_URL'],
        'source_system':'review-test','created_by':'test','auto_start':True},timeout=30),201).json()
    deadline = time.monotonic()+150
    while time.monotonic()<deadline:
        reviews = require_status(session.get(f'{dataset}/archive-reviews',timeout=30),200).json()
        if reviews and reviews[0]['status'] == 'review':
            break
        if reviews and reviews[0]['status']=='failed':
            pytest.fail(reviews[0]['error'])
        time.sleep(2)
    else:
        states = require_status(session.get(f'{dataset}/sources',timeout=30),200).json()
        pytest.fail(f'NiFi did not stage archive: reviews={reviews}, sources={states}')
    review = reviews[0]
    base = f"{dataset}/archive-reviews/{review['review_id']}"
    root = require_status(session.get(base+'/entries',timeout=30),200).json()
    assert root['total_count']==4 and root['data_count']==0 and root['label_count']==0
    state = require_status(session.get(dataset,timeout=30),200).json()
    assert state['n_assets']==0
    require_status(session.get(base+'/entries',params={'directory':'../'},timeout=30),422)
    require_status(session.patch(base+'/selection',json={'paths':[],'directory':'','role':'data'},timeout=30),200)
    require_status(session.post(base+'/import',json={'task':'object-detection','label_format':'coco'},timeout=30),200)
    deadline = time.monotonic()+30
    while time.monotonic()<deadline:
        failed = require_status(session.get(f'{dataset}/archive-reviews',timeout=30),200).json()[0]
        if failed['status']=='failed':
            break
        time.sleep(1)
    assert failed['status']=='failed' and 'not a supported image' in failed['error']
    assert require_status(session.get(dataset,timeout=30),200).json()['n_assets']==0
    assert require_status(session.post(base+'/retry',timeout=30),200).json()['status']=='review'
    require_status(session.patch(base+'/selection',json={'paths':[],'directory':'','role':'ignore'},timeout=30),200)
    for directory,role in [('images','data'),('labels','label')]:
        require_status(session.patch(base+'/selection',json={'paths':[],'directory':directory,'role':role},timeout=30),200)
    preview = require_status(session.get(base+'/preview',params={'path':'labels/labels.coco.json'},timeout=30),200).json()
    assert 'Review test' in preview['text']
    require_status(session.post(base+'/import',json={'task':'object-detection','label_format':'coco'},timeout=30),200)
    deadline = time.monotonic()+90
    while time.monotonic()<deadline:
        reviews = require_status(session.get(f'{dataset}/archive-reviews',timeout=30),200).json()
        if reviews[0]['status']=='done':
            break
        if reviews[0]['status']=='failed':
            pytest.fail(reviews[0]['error'])
        time.sleep(1)
    else:
        pytest.fail(f'Import did not finish: {reviews}')
    state = require_status(session.get(dataset,timeout=30),200).json()
    assert state['n_assets']==1 and state['n_labeled_assets']==1
    require_status(session.patch(base+'/selection',json={'paths':[],'directory':'','role':'ignore'},timeout=30),409)
    Path('.state/archive-review-test-dataset.json').write_text(json.dumps({'dataset_id':identifier,'review_id':review['review_id']}))
