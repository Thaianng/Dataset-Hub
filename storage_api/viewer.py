"""Gallery HTML tối giản — gọi thẳng /v1/assets/search, không cache, không nhân
bản ảnh. Thay cho FiftyOne: đủ để ML engineer xem layout (kích thước, tỉ lệ,
định dạng), không có filter/embedding sâu.
"""

VIEWER_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Dataset Hub — Viewer</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, sans-serif; margin: 0; padding: 1.5rem; background: Canvas; color: CanvasText; }
  h1 { font-size: 1.1rem; margin: 0 0 1rem; }
  form { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: end; margin-bottom: 1rem; }
  label { display: flex; flex-direction: column; font-size: 0.75rem; gap: 0.25rem; }
  input { padding: 0.4rem; font-size: 0.85rem; }
  button { padding: 0.45rem 0.9rem; font-size: 0.85rem; cursor: pointer; }
  #status { font-size: 0.8rem; opacity: 0.7; margin-bottom: 0.75rem; }
  #grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 0.75rem; }
  .card { border: 1px solid color-mix(in srgb, CanvasText 20%, transparent); border-radius: 6px; overflow: hidden; font-size: 0.72rem; }
  .card img { width: 100%; height: 140px; object-fit: contain; background: color-mix(in srgb, CanvasText 6%, transparent); display: block; }
  .card .meta { padding: 0.4rem 0.5rem; line-height: 1.4; word-break: break-all; }
  .card .meta b { display: block; font-weight: 600; }
  #loadMore { margin-top: 1rem; }
  #error { color: #c0392b; font-size: 0.85rem; }
</style>
</head>
<body>
<h1>Dataset Hub — Viewer</h1>
<form id="searchForm">
  <label>dataset_id <input name="dataset_id" required placeholder="uuid" size="20"></label>
  <label>query <input name="query" placeholder="tên file"></label>
  <label>source_system <input name="source_system"></label>
  <label>mime <input name="mime" placeholder="image/jpeg"></label>
  <label>shard_prefix <input name="shard_prefix" placeholder="1-4 hex" maxlength="4" size="4"></label>
  <label>limit <input name="limit" type="number" min="1" max="500" value="60" size="4"></label>
  <button type="submit">Tìm</button>
</form>
<div id="status"></div>
<div id="error"></div>
<div id="grid"></div>
<button id="loadMore" hidden>Xem thêm</button>

<script>
const form = document.getElementById("searchForm");
const grid = document.getElementById("grid");
const statusEl = document.getElementById("status");
const errorEl = document.getElementById("error");
const loadMoreBtn = document.getElementById("loadMore");
let lastRequest = null;
let nextCursor = null;
let totalShown = 0;

function card(item) {
  const el = document.createElement("div");
  el.className = "card";
  const img = document.createElement("img");
  img.src = item.url;
  img.loading = "lazy";
  img.alt = item.original_name;
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.innerHTML =
    "<b>" + item.original_name.replace(/</g, "&lt;") + "</b>" +
    item.width + "×" + item.height + " · " + item.mime + "<br>" +
    item.source_system;
  el.appendChild(img);
  el.appendChild(meta);
  return el;
}

async function runSearch(body, append) {
  errorEl.textContent = "";
  statusEl.textContent = "Đang tải…";
  let response;
  try {
    response = await fetch("/v1/assets/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (networkError) {
    errorEl.textContent = "Không gọi được API: " + networkError;
    statusEl.textContent = "";
    return;
  }
  if (!response.ok) {
    const detail = await response.text();
    errorEl.textContent = "API trả lỗi " + response.status + ": " + detail;
    statusEl.textContent = "";
    return;
  }
  const data = await response.json();
  if (!append) {
    grid.innerHTML = "";
    totalShown = 0;
  }
  for (const item of data.items) grid.appendChild(card(item));
  totalShown += data.items.length;
  nextCursor = data.next_cursor;
  loadMoreBtn.hidden = !nextCursor;
  statusEl.textContent = totalShown + " ảnh" + (nextCursor ? " (còn nữa)" : "");
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const formData = new FormData(form);
  const body = {
    dataset_id: formData.get("dataset_id").trim(),
    query: formData.get("query").trim(),
    source_system: formData.get("source_system").trim() || null,
    mime: formData.get("mime").trim() || null,
    shard_prefix: formData.get("shard_prefix").trim() || null,
    attrs_contains: null,
    limit: Number(formData.get("limit")) || 60,
    cursor: null,
  };
  lastRequest = body;
  runSearch(body, false);
});

loadMoreBtn.addEventListener("click", () => {
  if (!lastRequest || !nextCursor) return;
  runSearch({ ...lastRequest, cursor: nextCursor }, true);
});
</script>
</body>
</html>
"""
