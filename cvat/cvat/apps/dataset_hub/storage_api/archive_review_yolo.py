"""Convert selected YOLO detection labels using archive-local class definitions."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictStr, TypeAdapter
from PIL import Image
import yaml
from storage_api.annotation_preview import parse_yolo
from storage_api.archive_review_models import ArchiveEntry
from storage_api.deps import StorageContext


class YoloBox(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    class_id: int = Field(ge=0)
    center_x: float = Field(ge=0, le=1)
    center_y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)
    extra: list[str] = Field(max_length=0)


class YoloObjects(BaseModel):
    objects: list[YoloBox]


def class_names(content: bytes, path: str) -> dict[int, str]:
    document = yaml.safe_load(content)
    if not isinstance(document, dict) or 'names' not in document:
        raise ValueError(f'YOLO config requires names: path={path}')
    names = TypeAdapter(list[StrictStr] | dict[int, StrictStr]).validate_python(document['names'])
    result = dict(enumerate(names)) if isinstance(names, list) else names
    if not result or set(result) != set(range(len(result))) or any(not name.strip() for name in result.values()):
        raise ValueError(f'YOLO class names must be nonempty with contiguous IDs starting at zero: path={path}')
    if 'nc' in document and document['nc'] != len(result):
        raise ValueError(f'YOLO nc does not match names: path={path}')
    return result


def yolo_annotations(content: bytes, path: str, width: int, height: int, names: dict[int, str]) -> list[dict[str, JsonValue]]:
    try:
        boxes = YoloObjects.model_validate(parse_yolo(content, path).rows[0].label).objects
    except ValueError as error:
        raise ValueError(f'Invalid YOLO detection labels: path={path}; expected class_id center_x center_y width height, normalized 0–1; {error}') from error
    annotations: list[dict[str, JsonValue]] = []
    for box in boxes:
        if box.class_id not in names:
            raise ValueError(f'Unknown YOLO class ID: path={path}, class_id={box.class_id}')
        bbox = [(box.center_x - box.width / 2) * width, (box.center_y - box.height / 2) * height, box.width * width, box.height * height]
        annotations.append({'id':len(annotations)+1, 'image_id':1, 'category_id':box.class_id+1, 'bbox':bbox, 'area':bbox[2]*bbox[3], 'iscrowd':0})
    return annotations


def prepare_yolo(storage: StorageContext, labels: list[ArchiveEntry], images: list[ArchiveEntry], entries: list[ArchiveEntry], directory: Path) -> list[tuple[str, Path]]:
    configs = {entry.path: class_names(storage.s3.read_annotation_landing(entry.landing_key, storage.settings.max_annotation_bytes), entry.path)
               for entry in entries if PurePosixPath(entry.path).name.lower() in {'data.yaml','data.yml'}}
    if not configs:
        raise ValueError('YOLO import requires data.yaml or data.yml containing class names in the archive')
    stems: dict[str, list[ArchiveEntry]] = {}
    for image in images:
        stems.setdefault(str(PurePosixPath(image.path).with_suffix('')), []).append(image)
    bindings: list[tuple[ArchiveEntry, ArchiveEntry, dict[int, str]]] = []
    for label in labels:
        if label.path in configs:
            continue
        path = PurePosixPath(label.path)
        if path.suffix.lower() != '.txt':
            raise ValueError(f'YOLO labels must be .txt files: path={label.path}')
        parts = list(path.with_suffix('').parts)
        if 'labels' in parts:
            parts[len(parts) - 1 - parts[::-1].index('labels')] = 'images'
        candidates = stems.get('/'.join(parts), [])
        if len(candidates) != 1:
            raise ValueError(f'YOLO label must match one selected image: path={label.path}, matches={len(candidates)}; expected matching images/ and labels/ paths')
        parents = [key for key in configs if PurePosixPath(key).parent in path.parents]
        if not parents:
            raise ValueError(f'No ancestor data.yaml for YOLO labels: path={label.path}')
        depth = max(len(PurePosixPath(key).parts) for key in parents)
        closest = [key for key in parents if len(PurePosixPath(key).parts) == depth]
        if len(closest) != 1:
            raise ValueError(f'Ambiguous YOLO configs: path={label.path}, configs={closest}')
        bindings.append((label, candidates[0], configs[closest[0]]))
    if not bindings:
        raise ValueError('Select YOLO .txt label files, not only data.yaml')

    def convert(binding: tuple[ArchiveEntry, ArchiveEntry, dict[int, str]]) -> dict[str, JsonValue]:
        label, image, names = binding
        content = storage.s3.read_annotation_landing(label.landing_key, storage.settings.max_annotation_bytes)
        with Image.open(io.BytesIO(storage.s3.read_landing(image.landing_key, storage.settings.max_image_bytes, 'MAX_IMAGE_BYTES'))) as media:
            width, height = media.size
        return {'images':[{'id':1, 'file_name':image.path, 'width':width, 'height':height}],
                'annotations':yolo_annotations(content, label.path, width, height, names),
                'categories':[{'id':key+1, 'name':value} for key,value in names.items()]}

    prepared: list[tuple[str, Path]] = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        # Bound downloads and memory to one batch; normalize category IDs across configs.
        for offset in range(0, len(bindings), 128):
            documents = list(executor.map(convert, bindings[offset:offset+128]))
            batch_images: list[JsonValue] = []
            annotations: list[JsonValue] = []
            categories: dict[str, int] = {}
            for doc in documents:
                image_id = len(batch_images)+1
                batch_images.append({**doc['images'][0], 'id':image_id})
                mapping = {}
                for category in doc['categories']:
                    categories.setdefault(category['name'], len(categories)+1)
                    mapping[category['id']] = categories[category['name']]
                for item in doc['annotations']:
                    annotations.append({**item, 'id':len(annotations)+1, 'image_id':image_id, 'category_id':mapping[item['category_id']]})
            output = directory / f'yolo-{offset}.json'
            output.write_text(json.dumps({'images':batch_images,'annotations':annotations,'categories':[{'id':value,'name':key} for key,value in categories.items()]}), encoding='utf-8')
            prepared.append((f'yolo:{offset}', output))
    return prepared
