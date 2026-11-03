"""Validate selected labels and ingest selected landing objects through existing CAS paths."""

import json
import tempfile
from pathlib import Path, PurePosixPath
from uuid import uuid5
from pydantic import JsonValue
from storage_api.archive_review_models import ArchiveReview, ArchiveEntry
from storage_api.archive_review_store import review_entries
from storage_api.archive_review_yolo import prepare_yolo
from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.coco_validation import validate_coco
from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.annotation import commit_annotation, validate_against_dataset
from storage_api.models import CommitItem, IngestCommitRequest, AnnotationCommitRequest, AnnotationValidateRequest
from storage_client.custom_labels import CustomDocument, pages_to_coco
from storage_client.source_layout import CustomSource
from storage_client.uploader import IMAGE_SUFFIXES


def image_path_index(images: list[ArchiveEntry]) -> dict[str, list[ArchiveEntry]]:
    index: dict[str, list[ArchiveEntry]] = {}
    for image in images:
        parts = image.path.split('/')
        for offset in range(len(parts)):
            index.setdefault('/'.join(parts[offset:]), []).append(image)
    return index


def match_image(reference: str, index: dict[str, list[ArchiveEntry]]) -> ArchiveEntry:
    candidates = index.get(reference, [])
    exact = [image for image in candidates if image.path == reference]
    matches = exact or candidates or index.get(PurePosixPath(reference).name, [])
    if len(matches) != 1:
        raise ValueError(f'Label reference must match one archive image: reference={reference}, matches={len(matches)}')
    return matches[0]


def custom_document(storage: StorageContext, entry: ArchiveEntry, image_stems: dict[str, list[ArchiveEntry]], selected_paths: set[str]) -> dict[str, JsonValue]:
    document = CustomDocument.model_validate_json(storage.s3.read_annotation_landing(entry.landing_key, storage.settings.max_annotation_bytes))
    label_path = PurePosixPath(entry.path)
    stem = label_path.name.removesuffix('.json').removesuffix('.labels')
    bindings = []
    with tempfile.TemporaryDirectory(prefix='hub-custom-review-') as directory:
        for key, page in document.pages.items():
            if not key.isdecimal():
                raise ValueError(f'Custom page must be a zero-based integer: path={entry.path}, page={key}')
            stems = {f'{stem}_page_{int(key)+1:04d}'}
            if len(document.pages) == 1:
                stems.add(stem)
            candidates = [image for stem in stems for image in image_stems.get(stem, [])]
            local = [image for image in candidates if PurePosixPath(image.path).parent == label_path.parent]
            candidates = local or candidates
            if len(candidates) != 1:
                raise ValueError(f'Custom page must match one selected image: labels={entry.path}, page={key}, matches={len(candidates)}')
            image = candidates[0]
            if image.path not in selected_paths:
                continue
            path = Path(directory) / PurePosixPath(image.path).name
            path.write_bytes(storage.s3.read_landing(image.landing_key, storage.settings.max_image_bytes, 'MAX_IMAGE_BYTES'))
            source = CustomSource(relative_path=image.path, sample_path=str(PurePosixPath(image.path).parent),
                                  label_path=entry.path, document_id=str(label_path.with_suffix('')).removesuffix('.labels'),
                                  page_index=int(key), page_count=len(document.pages))
            bindings.append((path,page,source))
        result = pages_to_coco(bindings)
        for image in result['images']:
            image['file_name'] = image['custom_source']['relative_path']
        return result


def import_review(storage: StorageContext, review: ArchiveReview) -> None:
    with tempfile.TemporaryDirectory(prefix="hub-review-labels-") as directory:
        import_selected(storage, review, Path(directory))


def import_selected(storage: StorageContext, review: ArchiveReview, directory: Path) -> None:
    storage.database.assert_task_accepts_format(review.task, "coco")
    images = review_entries(storage.database,review.review_id,'data')
    labels = review_entries(storage.database,review.review_id,'label')
    entries = [*images, *labels, *review_entries(storage.database,review.review_id,'ignore')]
    all_images = [entry for entry in entries
                  if PurePosixPath(entry.path).suffix.lower() in IMAGE_SUFFIXES]
    selected_paths = {entry.path for entry in images}
    path_index = image_path_index(all_images)
    image_stems: dict[str, list[ArchiveEntry]] = {}
    for image in all_images:
        image_stems.setdefault(PurePosixPath(image.path).stem, []).append(image)
    if not images:
        raise ValueError('Select at least one image as data before importing')
    for image in images:
        if PurePosixPath(image.path).suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(f'Selected data is not a supported image: path={image.path}; choose page images for PDF documents')
    prepared: list[tuple[str, Path]] = []
    attrs: dict[str, dict[str, JsonValue]] = {}
    # Resolve all selected references before creating any image aliases.
    if review.label_format == 'yolo':
        if review.task != 'object-detection':
            raise ValueError('YOLO TXT import currently supports object-detection; select the matching task')
        prepared = prepare_yolo(storage, labels, images, entries, directory)
    for label in labels if review.label_format != 'yolo' else []:
        if review.label_format == 'custom':
            raw = custom_document(storage,label,image_stems,selected_paths)
        else:
            if PurePosixPath(label.path).suffix.lower() != '.json':
                raise ValueError(f'COCO requires JSON labels: path={label.path}; for YOLO .txt labels select YOLO TXT in the import format')
            content = storage.s3.read_annotation_landing(label.landing_key,storage.settings.max_annotation_bytes)
            validate_coco(content)
            raw = json.loads(content)
        document = CocoDocument.model_validate(raw)
        mapped = {image.id: match_image(image.file_name,path_index).path for image in document.images}
        raw = {**raw, 'images':[image for image in raw['images'] if mapped[image['id']] in selected_paths]}
        if not raw['images']:
            raise ValueError(f'Selected label file does not cover any selected image: path={label.path}')
        for image in raw['images']:
            source = image.get('custom_source')
            if source is not None:
                attrs[mapped[image['id']]] = {'custom_source':source}
        for offset in range(0,len(raw['images']),1000):
            from storage_api.live_normalize import selected_content
            part = raw['images'][offset:offset+1000]
            identifiers = {image['id'] for image in part}
            references = {image.file_name: mapped[image.id] for image in document.images}
            selected = {mapped[identifier] for identifier in identifiers}
            payload = json.loads(selected_content(json.dumps(raw).encode(), 'coco', references, selected))
            payload['images'] = [{**image, 'file_name': mapped[image['id']]} for image in payload['images']]
            path = directory / f'{len(prepared)}.json'
            path.write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':')), encoding='utf-8')
            prepared.append((f'{label.path}:{offset}',path))
    for offset in range(0,len(images),128):
        batch = images[offset:offset+128]
        signature = '|'.join(image.path for image in batch)
        report = run_batch(storage.s3,storage.database,IngestCommitRequest(
            batch_id=str(uuid5(review.review_id,signature)),dataset_id=review.dataset_id,source_system='archive-review',
            items=[CommitItem(landing_key=image.landing_key,original_name=image.path,original_path=image.path,
                             attrs={'relative_path':image.path, 'archive_review_id':str(review.review_id), **attrs.get(image.path,{})}) for image in batch]),
            storage.settings.ingest_workers,storage.settings.max_image_bytes)
        failed = [item for item in report.items if item.status == 'quarantined']
        if failed:
            raise ValueError(f'Image ingestion failed: {failed[0].model_dump_json()}')
    for name,path in prepared:
        content = path.read_bytes()
        identifier = uuid5(review.review_id,name)
        key = f'{storage.s3.raw_root}reviews/{review.review_id}/labels-{identifier}.json'
        storage.s3.put_landing(key,content,'application/json')
        report = validate_against_dataset(storage.s3,storage.database,AnnotationValidateRequest(
            dataset_id=review.dataset_id,task=review.task,annotation_format='coco',landing_key=key,original_name='labels.coco.json'),storage.settings.max_annotation_bytes)
        if not report.fits:
            raise ValueError(f'Selected labels do not match imported images: file={name}, report={report.model_dump_json()}')
        commit_annotation(storage.s3,storage.database,AnnotationCommitRequest(annotation_set_id=identifier,
            dataset_id=review.dataset_id,task=review.task,annotation_format='coco',media_type='application/json',
            source_system='archive-review',original_name=PurePosixPath(name).name,original_path=name,landing_key=key,
            created_by=review.created_by,assets=report.matched_hashes,metadata={'archive_review_id':str(review.review_id)}),storage.settings.max_annotation_bytes,'pending')
