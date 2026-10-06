"""Verify task coverage against the real PostgreSQL label index."""

import os
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from storage_api.database import DatabaseConnector
from storage_api.comparison_models import IndexedLabel
from storage_api.dataset_coverage import cache_task_coverage


@pytest.mark.skipif(not os.environ.get("TASK_COVERAGE_TEST_DATABASE_URL"), reason="Requires isolated PostgreSQL")
def test_task_coverage_counts_nonempty_images_once_per_task() -> None:
    database = DatabaseConnector(os.environ["TASK_COVERAGE_TEST_DATABASE_URL"], 1, 3)
    database.open()
    dataset_id, user_id = uuid4(), uuid4()
    index = str(uuid4())
    artifacts = [str(uuid4()) for _ in range(3)]
    try:
        with database.comparison_connection() as connection:
            connection.execute("INSERT INTO users(user_id,display_name) VALUES(%s,%s)", (user_id, str(user_id)))
            connection.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,%s)",
                (dataset_id, user_id, str(dataset_id), "Task coverage integration"))
            connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,state) VALUES(%s,%s,'working','ready')", (index, dataset_id))
            for artifact in artifacts:
                connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state) VALUES(%s,%s,'ready')", (artifact, uuid4()))
            for number in range(3):
                reference = f"{number}.png"
                labels: list[IndexedLabel] = []
                for artifact, task in zip(artifacts, ["object-detection", "visual-question-answering", "visual-question-answering"], strict=True):
                    count = int(task == "object-detection" or number == 0)
                    connection.execute("INSERT INTO comparison_label_rows VALUES(%s,%s,%s,%s,%s)",
                        (artifact, reference, [bytes(32)] if count else [], count, Jsonb({"annotations": [{}] if count else []})))
                    labels.append(IndexedLabel(artifact=artifact, reference=reference, revision={"task": task}))
                connection.execute("INSERT INTO comparison_members VALUES(%s,%s,%s,%s,%s,'train',%s,%s,%s)",
                    (index, uuid4(), bytes([number]) * 32, bytes(32), bytes(32), 3 if number == 0 else 1, Jsonb({}), Jsonb([label.model_dump() for label in labels])))
            cache_task_coverage(connection, index)
            assert connection.execute("SELECT task_coverage FROM comparison_indexes WHERE index_key=%s", (index,)).fetchone()[0] == [
                {"task": "object-detection", "n_labeled_assets": 3},
                {"task": "visual-question-answering", "n_labeled_assets": 1},
            ]
            connection.execute("UPDATE comparison_label_rows SET label_count=0,object_hashes='{}',label=%s WHERE artifact_key=ANY(%s)",
                (Jsonb({"annotations": []}), artifacts[1:]))
            cache_task_coverage(connection, index)
            assert connection.execute("SELECT task_coverage FROM comparison_indexes WHERE index_key=%s", (index,)).fetchone()[0] == [
                {"task": "object-detection", "n_labeled_assets": 3},
            ]
    finally:
        with database.comparison_connection() as connection:
            connection.execute("DELETE FROM comparison_artifacts WHERE artifact_key=ANY(%s)", (artifacts,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset_id,))
            connection.execute("DELETE FROM users WHERE user_id=%s", (user_id,))
        database.close()
