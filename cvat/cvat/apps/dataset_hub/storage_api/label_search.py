"""Rebuildable annotation search projection, processed by the comparison worker.

Only normalized category and visible text are duplicated. S3 labels and Iceberg
snapshots remain authoritative. Each transaction handles at most 100 image rows;
partial projections are never exposed as complete search results.
"""

import logging
import unicodedata
from html.parser import HTMLParser
from threading import Event

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter
from storage_api.database import DatabaseConnector

logger = logging.getLogger(__name__)

SEARCH_SQL = """SELECT m.asset_id,m.member FROM comparison_members m JOIN (
    SELECT DISTINCT r.asset_id FROM annotation_search_rows s
    JOIN annotation_search_members r USING(artifact_key,reference)
    WHERE r.index_key=%s AND (%s::uuid IS NULL OR r.asset_id>%s)
    AND (%s='' OR s.category=%s) AND (%s='' OR s.content LIKE %s)
    ORDER BY r.asset_id LIMIT %s
    ) hits ON hits.asset_id=m.asset_id WHERE m.index_key=%s ORDER BY m.asset_id"""


def link_search_batch(database: DatabaseConnector) -> None:
    """Link at most 1000 existing comparison members without touching source data."""
    with database.comparison_connection() as connection:
        connection.execute("SET LOCAL statement_timeout='10s'")
        row = connection.execute("SELECT index_key,search_cursor FROM comparison_indexes "
            "WHERE search_requested AND NOT search_linked AND search_error IS NULL AND state='ready' ORDER BY created_at LIMIT 1").fetchone()
        if row is None:
            return
        key, cursor = row
        try:
            with connection.transaction():
                page = connection.execute("SELECT asset_id FROM comparison_members WHERE index_key=%s "
                    "AND (%s::uuid IS NULL OR asset_id>%s) ORDER BY asset_id LIMIT 1000", (key,cursor,cursor)).fetchall()
                assets = [item[0] for item in page]
                connection.execute("INSERT INTO annotation_search_members SELECT m.index_key,m.asset_id,ref->>'artifact',ref->>'reference' "
                    "FROM comparison_members m CROSS JOIN LATERAL jsonb_array_elements(m.labels) ref "
                    "WHERE m.index_key=%s AND m.asset_id=ANY(%s) ON CONFLICT DO NOTHING", (key,assets))
                connection.execute("INSERT INTO annotation_search_jobs(artifact_key) SELECT DISTINCT artifact_key "
                    "FROM annotation_search_members WHERE index_key=%s AND asset_id=ANY(%s) ON CONFLICT DO NOTHING", (key,assets))
                connection.execute("UPDATE comparison_indexes SET search_cursor=%s,search_linked=%s WHERE index_key=%s",
                    (assets[-1] if assets else cursor,len(assets)<1000,key))
        except Exception as error:
            connection.execute("UPDATE comparison_indexes SET search_error=%s WHERE index_key=%s", (str(error), key))
            logger.exception("Annotation search membership failed", extra={"index_key": key})



def literal_pattern(value: str) -> str:
    return '%' + value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


class TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.hidden += 1
        if tag in ("td", "th", "tr", "p", "div", "br", "li"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1
        if tag in ("td", "th", "tr", "p", "div", "li"):
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


from storage_client.document_labels import DocumentField


class SearchAnnotation(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    category_name: str
    document_annotation: DocumentField | None = None
    text: str = ""


def search_objects(label: JsonValue) -> list[tuple[str, str]]:
    if not isinstance(label, dict) or not isinstance(label.get("annotations"), list):
        raise ValueError("Annotation search requires normalized COCO image rows with an annotations array")
    annotations = TypeAdapter(list[SearchAnnotation]).validate_python(label["annotations"])
    result: list[tuple[str, str]] = []
    for annotation in annotations:
        parser = TextParser()
        parser.feed(annotation.text)
        parser.close()
        result.append((normalized_text(annotation.document_annotation.key if annotation.document_annotation else annotation.category_name), normalized_text("".join(parser.parts))))
    return result


def build_search_batch(database: DatabaseConnector, stopped: Event) -> None:
    """Process one queued artifact page only; leave comparison/upload priority intact."""
    with database.comparison_connection() as connection:
        connection.execute("SET LOCAL statement_timeout='10s'")
        job = connection.execute("SELECT j.artifact_key,j.last_reference FROM annotation_search_jobs j "
            "JOIN comparison_artifacts a USING(artifact_key) WHERE j.state='queued' AND a.state='ready' "
            "ORDER BY j.updated_at LIMIT 1").fetchone()
        if job is None:
            return
        key, last = job
        try:
            with connection.transaction():
                rows = connection.execute("SELECT reference,label FROM comparison_label_rows "
                    "WHERE artifact_key=%s AND (%s::text IS NULL OR reference>%s) ORDER BY reference LIMIT 100",
                    (key, last, last)).fetchall()
                with connection.cursor().copy("COPY annotation_search_rows(artifact_key,reference,ordinal,category,content) FROM STDIN") as writer:
                    for reference, label in rows:
                        if stopped.is_set():
                            raise InterruptedError("Annotation search indexing interrupted")
                        for ordinal, (category, content) in enumerate(search_objects(label)):
                            writer.write_row((key, reference, ordinal, category, content))
                connection.execute("UPDATE annotation_search_jobs SET last_reference=%s,processed=processed+%s,"
                    "state=%s,updated_at=clock_timestamp() WHERE artifact_key=%s",
                    (rows[-1][0] if rows else last, len(rows), 'queued' if len(rows)==100 else 'ready', key))
        except InterruptedError:
            raise
        except Exception as error:
            connection.execute("UPDATE annotation_search_jobs SET state='failed',error=%s WHERE artifact_key=%s", (str(error), key))
            logger.exception("Annotation search projection failed", extra={"artifact_key": key})
