"""Từ vựng nhãn: task_definitions/annotation_formats."""

from typing import Any, cast

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from storage_api.errors import AnnotationValidationError


def task_catalog(pool: ConnectionPool) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT t.task, t.label, t.category, t.modalities,
                       t.allowed_formats, t.default_format, t.selectable,
                       coalesce(
                           jsonb_agg(
                               jsonb_build_object(
                                   'annotation_format', f.annotation_format,
                                   'label', f.label,
                                   'media_type', f.media_type,
                                   'cardinality', f.cardinality,
                                   'file_extensions', f.file_extensions
                               ) ORDER BY f.annotation_format
                           ) FILTER (WHERE f.annotation_format IS NOT NULL),
                           '[]'::jsonb
                       ) AS formats
                FROM task_definitions t
                LEFT JOIN annotation_formats f
                       ON f.annotation_format = ANY(t.allowed_formats)
                GROUP BY t.task, t.label, t.category, t.modalities,
                         t.allowed_formats, t.default_format, t.selectable, t.sort_order
                ORDER BY t.sort_order, t.task
                """
            ).fetchall()


def assert_task_accepts_format(pool: ConnectionPool, task: str, annotation_format: str) -> None:
    """Ràng buộc "chọn detection ⇒ nộp COCO". Kiểm ở tầng DB chứ không ở
    pydantic vì từ vựng nằm trong bảng — thêm task mới không phải sửa code."""
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT allowed_formats FROM task_definitions WHERE task = %s",
            (task,),
        ).fetchone()
        if row is None:
            known = connection.execute(
                "SELECT array_agg(task ORDER BY sort_order) FROM task_definitions"
            ).fetchone()
            raise AnnotationValidationError(
                f"unknown task: task={task!r}, known_tasks={(known and known[0]) or []!r}"
            )
        allowed = [str(value) for value in cast(list[object], row[0])]
    if annotation_format not in allowed:
        raise AnnotationValidationError(
            "annotation format is not allowed for this task: "
            f"task={task!r}, annotation_format={annotation_format!r}, "
            f"allowed_formats={allowed!r}"
        )
