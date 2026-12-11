import json
from pathlib import Path
from threading import Event

import pytest

from storage_api.annotation_match import extract_references
from storage_api.annotation_preview import parse_annotation_preview
from storage_api.comparison_artifacts import coco_rows, grouped_rows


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


def test_multi_image_records_keep_all_pages_and_questions(tmp_path: Path) -> None:
    content = b'\n'.join(json.dumps(record).encode() for record in [
        {"file_name": "a.png", "images": ["a.png", "b.png"], "question": "First?", "answer": "Both pages"},
        {"images": ["b.png"], "question": "Second?", "answer": "Second page"},
    ])
    names, reason, supported = extract_references(content, "jsonl", "labels.jsonl")
    assert supported and not reason and names == {"a.png", "b.png"}
    preview = parse_annotation_preview(content, "jsonl", "labels.jsonl", None, None)
    assert [row.asset_reference for row in preview.rows] == ["a.png", "b.png", "b.png"]
    grouped = dict(grouped_rows(iter(preview.rows), tmp_path / "records.sqlite", Event()))
    assert len(grouped["a.png"]) == 1 and len(grouped["b.png"]) == 2
    selected = parse_annotation_preview(content, "jsonl", "labels.jsonl", None, {"b.png"})
    assert [row.label for row in selected.rows] == grouped["b.png"]
    limited = parse_annotation_preview(content, "jsonl", "labels.jsonl", 1, None)
    assert len(limited.rows) == 1 and limited.total_rows == 3


def test_coco_images_that_share_a_file_name_are_merged_not_rejected(tmp_path: Path) -> None:
    path=tmp_path/'labels.json'
    path.write_text(json.dumps({'categories':[{'id':1,'name':'Table'}],
        'images':[{'id':1,'file_name':'page.png'},{'id':2,'file_name':'page.png'}],
        'annotations':[{'id':1,'image_id':1,'category_id':1,'bbox':[1,2,3,4]},{'id':2,'image_id':2,'category_id':1,'bbox':[5,6,7,8]}]}))
    rows=list(coco_rows(path,tmp_path/'stage.sqlite',Event()))
    grouped=dict(grouped_rows(iter(rows),tmp_path/'records.sqlite',Event()))
    assert list(grouped)==['page.png'] and len(grouped['page.png'])==2


def test_nul_characters_are_dropped_before_jsonb(tmp_path: Path) -> None:
    from storage_api.annotation_preview import PreviewRecord
    record=PreviewRecord('page.png',{'html':'<td>0.001\x00</td>','cells':['a\x00b'],'k\x00':1})
    [(reference,labels)]=list(grouped_rows(iter([record]),tmp_path/'records.sqlite',Event()))
    assert labels==[{'html':'<td>0.001</td>','cells':['ab'],'k':1}]
