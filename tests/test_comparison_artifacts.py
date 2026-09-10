import json
from pathlib import Path
from threading import Event

import pytest

from storage_api.comparison_artifacts import coco_rows


def test_streamed_coco_keeps_negative_images_and_matches_reordered_records(tmp_path: Path) -> None:
    path=tmp_path/'labels.json'
    path.write_text(json.dumps({
        'annotations':[{'id':9,'image_id':2,'category_id':4,'bbox':[1,2,3,4],'text':'Nội dung'},
                       {'id':3,'image_id':2,'category_id':4,'bbox':[5,6,7,8]}],
        'images':[{'id':2,'file_name':'b.jpg'},{'id':1,'file_name':'a.jpg'}],
        'categories':[{'id':4,'name':'Text'}],
    }))
    rows=list(coco_rows(path,tmp_path/'stage.sqlite',Event()))
    assert [row.asset_reference for row in rows]==['a.jpg','b.jpg']
    assert rows[0].label['annotations']==[]
    assert len(rows[1].label['annotations'])==2
    assert rows[1].label['annotations'][0]['category_name']=='Text'
    assert rows[1].label['annotations'][0]['text']=='Nội dung'


def test_streamed_coco_does_not_drop_orphan_annotations(tmp_path: Path) -> None:
    path=tmp_path/'labels.json'
    path.write_text(json.dumps({'images':[],'categories':[{'id':1,'name':'Text'}],
        'annotations':[{'id':1,'image_id':99,'category_id':1,'bbox':[1,2,3,4]}]}))
    with pytest.raises(ValueError,match='unknown image'):
        list(coco_rows(path,tmp_path/'stage.sqlite',Event()))
