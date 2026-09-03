import { useEffect, useState } from "react";
import { ApiError, listDatasetVersions } from "../../api/client";
import type { DatasetResponse, VersionResponse } from "../../api/types";
import type { VersionContext } from "../versionContext";
import { Icon } from "../../components/hf/icons";

type Tab = "cli" | "import" | "python";

/**
 * Không tự bịa endpoint tải "trọn gói" — hệ hiện chỉ có /v1/assets/search và
 * /v1/annotation-sets/search (mỗi item trả sẵn URL presigned GET) cho dữ liệu
 * sống, cộng /v1/versions/{name}/{version}/members cho snapshot đã freeze,
 * nên ba cách đưa ra ở đây (CLI có sẵn trong repo, package import, và script
 * Python độc lập) đều đi qua đúng các endpoint đó, giống hệt cách
 * storage_client/dataset_downloader.py đã làm và đã verify bằng tay.
 */
export default function DownloadDatasetDialog({
  dataset,
  initialVersionContext,
  onClose,
}: {
  dataset: DatasetResponse;
  initialVersionContext: VersionContext;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<Tab>("cli");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const [versions, setVersions] = useState<VersionResponse[]>([]);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<string>(
    initialVersionContext.kind === "frozen" ? initialVersionContext.dataset_version : "",
  );
  const apiUrl = window.location.origin;

  useEffect(() => {
    listDatasetVersions(dataset.dataset_id)
      .then((rows) => {
        setVersions(rows);
        setVersionsError(null);
      })
      .catch((err) =>
        setVersionsError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)),
      );
  }, [dataset.dataset_id]);

  const slugPath = dataset.slug.replace(/\//g, "-");
  const outputDir = selectedVersion ? `./${slugPath}-${selectedVersion}` : `./${slugPath}`;
  const cliCommand = [
    "python3 -m scripts.download_dataset",
    `--dataset-id ${dataset.dataset_id}`,
    `--output ${outputDir}`,
    `--api-url ${apiUrl}`,
    '--api-key "$DATASET_HUB_API_KEY"',
    ...(selectedVersion ? [`--dataset-version ${selectedVersion}`] : []),
  ].join(" \\\n  ");

  const importSnippet = `import os

from storage_client.dataset_downloader import load_dataset

summary = load_dataset(
    "${dataset.dataset_id}",
    api_key=os.environ["DATASET_HUB_API_KEY"],
    output_dir="${outputDir}",
    api_url="${apiUrl}",${selectedVersion ? `\n    dataset_version="${selectedVersion}",` : ""}
)
print(summary.images_dir, summary.n_images, "ảnh")
print(summary.annotations_dir, summary.n_annotation_sets, "bộ nhãn")
`;

  const pythonScript = selectedVersion
    ? `import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

API_URL = "${apiUrl}"
API_KEY = os.environ["DATASET_HUB_API_KEY"]
DATASET_ID = "${dataset.dataset_id}"
DATASET_VERSION = "${selectedVersion}"
OUTPUT_DIR = Path("${outputDir}")


def get_json(path: str) -> dict:
    request = urllib.request.Request(
        f"{API_URL}{path}",
        headers={"X-API-Key": API_KEY},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def search_all(path: str, dataset_id: str) -> list[dict]:
    items, cursor = [], None
    while True:
        body = {"dataset_id": dataset_id, "limit": 500}
        if cursor:
            body["cursor"] = cursor
        request = urllib.request.Request(
            f"{API_URL}{path}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            page = json.loads(response.read())
        items.extend(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return items


def download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        destination.write_bytes(response.read())


# Đọc thẳng member đã freeze qua endpoint phân trang — bất biến,
# không tính lại từ dữ liệu sống hiện tại.
version = urllib.parse.quote(DATASET_VERSION, safe="")
members, cursor, annotation_set_ids = [], None, set()
while True:
    query = f"?limit=500" + (f"&cursor={cursor}" if cursor is not None else "")
    page = get_json(f"/v1/datasets/{DATASET_ID}/versions/{version}/members{query}")
    members.extend(page["items"])
    cursor = page.get("next_cursor")
    if cursor is None:
        break
for member in members:
    annotation_set_ids.update(member.get("annotation_set_ids") or [])

for member in members:
    path = member.get("original_path") or member["original_name"]
    download(member["url"], OUTPUT_DIR / "images" / path)

for item in search_all("/v1/annotation-sets/search", DATASET_ID):
    if item["annotation_set_id"] not in annotation_set_ids:
        continue
    name_out = f"{item['annotation_set_id']}__{item['original_name']}"
    download(item["url"], OUTPUT_DIR / "annotations" / name_out)

print("done")
`
    : `import json
import os
import urllib.request
from pathlib import Path

API_URL = "${apiUrl}"
API_KEY = os.environ["DATASET_HUB_API_KEY"]
DATASET_ID = "${dataset.dataset_id}"
OUTPUT_DIR = Path("${outputDir}")


def search_all(path: str) -> list[dict]:
    items, cursor = [], None
    while True:
        body = {"dataset_id": DATASET_ID, "limit": 500}
        if cursor:
            body["cursor"] = cursor
        request = urllib.request.Request(
            f"{API_URL}{path}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            page = json.loads(response.read())
        items.extend(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return items


def download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        destination.write_bytes(response.read())


for item in search_all("/v1/assets/search"):
    path = item.get("original_path") or item["original_name"]
    download(item["url"], OUTPUT_DIR / "images" / path)

for item in search_all("/v1/annotation-sets/search"):
    name = f"{item['annotation_set_id']}__{item['original_name']}"
    download(item["url"], OUTPUT_DIR / "annotations" / name)

print("done")
`;

  const activeText = tab === "cli" ? cliCommand : tab === "import" ? importSnippet : pythonScript;

  async function handleCopy() {
    setCopyError(null);
    try {
      if (navigator.clipboard === undefined) {
        throw new Error("Trình duyệt không cấp quyền truy cập clipboard.");
      }
      await navigator.clipboard.writeText(activeText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch (err) {
      setCopyError(String(err));
    }
  }

  return (
    <div className="modal-overlay" role="presentation" onClick={onClose}>
      <div
        className="modal-panel download-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="download-dataset-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="download-dialog-header">
          <span className="download-dialog-icon"><Icon name="download" /></span>
          <div>
            <span>Download dataset</span>
            <h2 id="download-dataset-title">{dataset.pretty_name}</h2>
          </div>
          <button type="button" className="download-close" onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </header>

        <div className="download-summary">
          <div><strong>{dataset.n_assets.toLocaleString()}</strong><span>ảnh gốc</span></div>
          <div><strong>{dataset.n_annotation_sets}</strong><span>bộ nhãn</span></div>
          <div><strong>{dataset.formats.length || "—"}</strong><span>định dạng</span></div>
        </div>

        <p className="download-description">
          Chọn cách tải phù hợp với môi trường của bạn. Dữ liệu ảnh và nhãn được giữ nguyên
          định dạng lúc nộp.
        </p>

        <label className="download-version-picker">
          <span>Phiên bản</span>
          <select
            value={selectedVersion}
            onChange={(event) => setSelectedVersion(event.target.value)}
          >
            <option value="">Live (dữ liệu mới nhất)</option>
            {versions.map((version) => (
              <option key={version.dataset_version} value={version.dataset_version}>
                {version.dataset_version} · {version.member_count.toLocaleString()} ảnh
                {version.frozen ? "" : " (draft)"}
              </option>
            ))}
          </select>
        </label>
        {versionsError !== null && (
          <div className="note error">Không tải được danh sách phiên bản: {versionsError}</div>
        )}

        <div className="side-tabs download-tabs">
          <button
            type="button"
            className={`side-tab ${tab === "cli" ? "active" : ""}`}
            onClick={() => setTab("cli")}
            aria-pressed={tab === "cli"}
          >
            <Icon name="terminal" />
            <span><strong>CLI</strong><small>Khuyến nghị</small></span>
          </button>
          <button
            type="button"
            className={`side-tab ${tab === "import" ? "active" : ""}`}
            onClick={() => setTab("import")}
            aria-pressed={tab === "import"}
          >
            <Icon name="stack" />
            <span><strong>Python</strong><small>Import package</small></span>
          </button>
          <button
            type="button"
            className={`side-tab ${tab === "python" ? "active" : ""}`}
            onClick={() => setTab("python")}
            aria-pressed={tab === "python"}
          >
            <Icon name="doc" />
            <span><strong>Standalone</strong><small>Không cần repo</small></span>
          </button>
        </div>

        <div className="download-hint">
          <Icon name="spark" />
          {tab === "cli" && (
            <p>Chạy trong thư mục gốc của repo Dataset Hub, sử dụng downloader có sẵn.</p>
          )}
          {tab === "import" && (
            <p>Dùng <code>load_dataset()</code> trực tiếp trong notebook hoặc Python script.</p>
          )}
          {tab === "python" && (
            <p>Chỉ cần Python 3 và kết nối mạng tới <code>{apiUrl}</code>.</p>
          )}
          <p>Đặt API key trước khi chạy: <code>export DATASET_HUB_API_KEY=...</code></p>
        </div>

        <div className="download-code-shell">
          <div className="download-code-toolbar">
            <span><i />{tab === "cli" ? "Terminal" : "Python 3"}</span>
            <button
              type="button"
              className={copied ? "copied" : ""}
              onClick={() => void handleCopy()}
            >
              <Icon name={copied ? "check" : "copy"} />
              {copied ? "Đã copy" : "Copy"}
            </button>
          </div>
          <pre className="code-block">
            <code>{activeText}</code>
          </pre>
        </div>
        {copyError !== null && <div className="note error">Không copy được: {copyError}</div>}

        <footer className="download-footer">
          <p>URL tải trực tiếp hết hạn sau 15 phút. Chạy lại lệnh để tạo URL mới.</p>
          <button type="button" className="btn" onClick={onClose}>Đóng</button>
        </footer>
      </div>
    </div>
  );
}
