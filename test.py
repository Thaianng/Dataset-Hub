import os

from storage_client.dataset_downloader import load_dataset

summary = load_dataset(
    "cb11db32-9c10-4df2-8dd9-84527e77bb5c",
    api_key="dh_admin_DyYAdc8H_hl8-m7dCId4CLPfddzrnZtMzYzTwxnvM1I",
    output_dir="./vtsai-dla-eval",
    api_url="http://127.0.0.1:8001",
)
print(summary.images_dir, summary.n_images, "ảnh")
print(summary.annotations_dir, summary.n_annotation_sets, "bộ nhãn")
