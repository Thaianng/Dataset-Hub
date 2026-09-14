"""Exercise native CVAT cloud job mapping with three existing S3 images.

    Creates and deletes an isolated project/task; existing images are read-only.
    Run explicitly inside the configured CVAT server.
"""

from uuid import uuid4

import psycopg

from storage_api.cvat_client import configured_cvat
from storage_api.settings import load_settings


def test_cloud_document_order() -> None:
    client = configured_cvat()
    binding = client.cloud_binding()
    with psycopg.connect(load_settings().database_url) as connection:
        rows = connection.execute("""SELECT b.s3_key FROM blobs b JOIN images i USING(content_sha256)
            WHERE b.status='active' AND b.s3_bucket=%s AND starts_with(b.s3_key,%s)
            ORDER BY b.size_bytes, b.s3_key LIMIT 3""", (binding.bucket, binding.prefix)).fetchall()
    assert len(rows) == 3, "Integration fixture needs three existing images in the bound storage"
    keys = sorted([row[0] for row in rows], reverse=True)
    project = client.request("POST", "projects", {"name": "document-order-check-" + uuid4().hex,
        "labels": [{"name": "object"}]}).json()
    try:
        task = client.request("POST", "tasks", {"name": "document-order-check", "project_id": project["id"]}).json()
        try:
            operation = client.attach_cloud_images(task["id"], binding.id, keys)
            client.wait_for_request(operation)
            meta = client.request("GET", f"tasks/{task['id']}/data/meta", None).json()
            assert [frame["name"] for frame in meta["frames"]] == keys
            jobs = client.request("GET", f"jobs?task_id={task['id']}", None).json()
            assert jobs["count"] == 1
            assert jobs["results"][0]["start_frame"] == 0
            assert jobs["results"][0]["stop_frame"] == 2
        finally:
            client.delete_task(task["id"])
    finally:
        client.request("DELETE", f"projects/{project['id']}", None)


if __name__ == "__main__":
    test_cloud_document_order()
    print("PASS: real bound S3 images, native cloud upload, exact non-lexical page order, one native job, isolated task/project removed")
