import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  discardSource,
  listSourceItems,
  listSources,
  startSource,
  updateSourceItemSelection,
} from "../../api/client";
import type {
  IngestSourceItem,
  IngestSourceItemsResponse,
  IngestSourceResponse,
} from "../../api/types";
import { Icon } from "../../components/hf/icons";

const PAGE_SIZE = 100;

function expiryWarning(items: IngestSourceItem[]): string | null {
  const signed = items.filter((item) => item.is_signed_url);
  if (signed.length === 0) return null;
  const stamps = signed
    .map((item) => (item.expires_at === null ? null : Date.parse(item.expires_at)))
    .filter((value): value is number => value !== null && !Number.isNaN(value));
  if (stamps.length === 0) {
    return `${signed.length} link có chữ ký và sẽ hết hạn — bấm bắt đầu sớm.`;
  }
  const soonest = Math.min(...stamps);
  const hours = (soonest - Date.now()) / 3_600_000;
  if (hours <= 0) {
    return `Link đã HẾT HẠN lúc ${new Date(soonest).toLocaleString()} — kéo về sẽ lỗi 403. Dán lại link mới.`;
  }
  return `Link hết hạn lúc ${new Date(soonest).toLocaleString()} (còn ~${hours.toFixed(1)} giờ) — bấm bắt đầu trước lúc đó.`;
}

type ItemFilter = "all" | "selected" | "excluded" | "quarantined";

const STATUS_LABEL: Record<string, string> = {
  pending: "Chờ duyệt",
  listing: "Đang liệt kê",
  ready: "Đang kéo",
  done: "Hoàn tất",
  failed: "Lỗi",
};

const ITEM_STATUS_LABEL: Record<IngestSourceItem["status"], string> = {
  waiting: "Chờ kéo",
  fetching: "Đang tải",
  unpacking: "Đang bung",
  landed: "Đã vào kho",
  quarantined: "Bị loại",
  excluded: "Đã bỏ",
};

// Tiến độ của MỘT item đang chạy. Trả null khi không có gì để nói — item nhỏ
// qua NiFi không báo tiến độ, và item đã xong thì trạng thái tự nói rồi.
//
// Hai pha đọc hai con số khác nhau: pha tải nhìn bytes_downloaded, pha bung
// nhìn images_unpacked. Ở pha bung, bytes_downloaded đã đứng im ở 100% nên
// dùng nó sẽ hiện "100%" suốt nhiều giờ — đúng cái nhầm lẫn cần tránh.
// Ngưỡng "nguồn ít file": dưới mức này, phần dở dang của một file là tín
// hiệu đáng kể; trên mức này nó là nhiễu.
const FEW_ITEMS = 20;

function sourcePercent(
  source: IngestSourceResponse,
  page: IngestSourceItemsResponse | null,
): number {
  if (source.n_items <= 0) return 0;
  const resolved = source.n_fetched + source.n_quarantined;
  const base = Math.round((resolved / source.n_items) * 100);
  if (page === null || source.n_items > FEW_ITEMS) return base;

  // Cộng phần dở dang của các item đang chạy. Pha bung không biết tổng số ảnh
  // nên không quy ra % được — giữ nguyên base, phần đó đã có "N ảnh" ở dòng
  // item nói thay.
  let partial = 0;
  for (const item of page.items) {
    if (item.status === "unpacking") {
      // Pha bung: việc TẢI của item này đã xong hẳn, nên nó đóng góp trọn
      // vẹn phần tải. Không tính là 0 — thanh sẽ tụt từ 47% về 0% đúng lúc
      // chuyển pha và trông như hỏng. Phần bung còn lại không quy ra % được
      // (không biết tổng số ảnh trong archive), và dòng item đã hiện
      // "N ảnh" nói thay.
      partial += 1;
      continue;
    }
    if (item.status !== "fetching") continue;
    if (item.size_bytes === null || item.size_bytes <= 0) continue;
    partial += Math.min(1, item.bytes_downloaded / item.size_bytes);
  }
  return Math.min(100, Math.round(((resolved + partial) / source.n_items) * 100));
}

function itemProgress(item: IngestSourceItem): string | null {
  if (item.status === "unpacking") {
    if (item.images_unpacked <= 0) return "đang mở archive…";
    return `${item.images_unpacked.toLocaleString("vi-VN")} ảnh`;
  }
  if (item.status !== "fetching") return null;
  if (item.bytes_downloaded <= 0) return null;
  const done = formatBytes(item.bytes_downloaded);
  if (item.size_bytes === null || item.size_bytes <= 0) return done;
  const pct = Math.floor((100 * item.bytes_downloaded) / item.size_bytes);
  return `${pct}% · ${done}`;
}

function formatBytes(value: number | null): string {
  if (value === null) return "—";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

// Locator của nguồn http/huggingface là URL đầy đủ — hiển thị nguyên thì mỗi
// dòng dài vài trăm ký tự. Phần đuôi mới là thứ phân biệt các file.
function displayLocator(locator: string): string {
  const withoutQuery = locator.split("?")[0];
  const segments = withoutQuery.split("/").filter(Boolean);
  return segments.slice(-2).join("/") || withoutQuery;
}

/**
 * Tab "Nguồn": nơi duyệt file của một nguồn CHƯA bắt đầu, và nơi soi lại một
 * nguồn đã chạy xong xem file nào bị loại vì lý do gì.
 *
 * Wizard `/datasets/new` cũng có màn duyệt, nhưng chỉ cho nguồn vừa đăng ký
 * trong chính phiên đó. Nguồn đăng ký qua API (`auto_start: false`) hoặc nguồn
 * mà người dùng rời trang giữa chừng thì đây là đường duy nhất quay lại.
 */
export default function SourcesTab({
  datasetId,
  onPendingChange,
}: {
  datasetId: string;
  // Huy hiệu "chờ duyệt" sống ở DatasetDetailPage (nó vẽ thanh tab), nhưng chỉ
  // tab này biết khi nào con số đổi. Không báo ngược thì bỏ nguồn cuối cùng
  // rồi đứng nguyên đây sẽ thấy huy hiệu vẫn đếm một nguồn không còn tồn tại.
  onPendingChange?: (count: number) => void;
}) {
  const [sources, setSources] = useState<IngestSourceResponse[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [page, setPage] = useState<IngestSourceItemsResponse | null>(null);
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState<ItemFilter>("all");
  const [glob, setGlob] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const itemsRequestId = useRef(0);

  function loadSources() {
    listSources(datasetId)
      .then((rows) => {
        setSources(rows);
        setError(null);
        onPendingChange?.(rows.filter((row) => row.status === "pending").length);
      })
      .catch((err) => setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    setLoading(true);
    loadSources();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  // Chỉ poll khi CÓ nguồn đang chạy. Nguồn 'pending' đứng yên chờ người bấm,
  // và một tick vào giữa lúc đang tick chọn sẽ ghi đè bằng bản chụp cũ hơn.
  //
  // Phụ thuộc vào một BOOLEAN chứ không phải mảng `sources`: mảng đổi identity
  // sau mỗi lượt poll, nên phụ thuộc vào nó sẽ huỷ và dựng lại interval mỗi 5
  // giây — chạy đúng nhưng là một vòng dựng/huỷ vô ích.
  const isPolling = sources.some(
    (item) => item.status === "ready" || item.status === "listing",
  );
  const openSourceIsPolling = sources.some(
    (item) =>
      item.source_id === openId && (item.status === "ready" || item.status === "listing"),
  );
  useEffect(() => {
    if (!isPolling) return;
    const timer = window.setInterval(() => {
      loadSources();
      if (openId !== null && openSourceIsPolling && !busy) {
        void refreshItems(openId, offset, filter);
      }
    }, 5000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPolling, openSourceIsPolling, busy, datasetId, openId, offset, filter]);

  function applyItemsResponse(sourceId: string, result: IngestSourceItemsResponse) {
    setPage(result);
    setSources((previous) =>
      previous.map((item) => (item.source_id === sourceId ? result.source : item)),
    );
  }

  async function refreshItems(sourceId: string, nextOffset: number, only: ItemFilter) {
    const requestId = ++itemsRequestId.current;
    try {
      const result = await listSourceItems(datasetId, sourceId, {
        limit: PAGE_SIZE,
        offset: nextOffset,
        only,
      });
      if (requestId !== itemsRequestId.current) return;
      applyItemsResponse(sourceId, result);
      setError(null);
    } catch (err) {
      if (requestId !== itemsRequestId.current) return;
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    }
  }

  async function loadItems(sourceId: string, nextOffset: number, only: ItemFilter) {
    const requestId = ++itemsRequestId.current;
    setBusy(true);
    try {
      const result = await listSourceItems(datasetId, sourceId, {
        limit: PAGE_SIZE,
        offset: nextOffset,
        only,
      });
      if (requestId !== itemsRequestId.current) return;
      applyItemsResponse(sourceId, result);
      setError(null);
    } catch (err) {
      if (requestId !== itemsRequestId.current) return;
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      if (requestId === itemsRequestId.current) setBusy(false);
    }
  }

  useEffect(() => {
    if (openId === null) return;
    void loadItems(openId, offset, filter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId, offset, filter]);

  function open(sourceId: string) {
    if (openId === sourceId) {
      itemsRequestId.current += 1;
      setOpenId(null);
      setPage(null);
      return;
    }
    setOpenId(sourceId);
    setPage(null);
    setOffset(0);
    // Nguồn đã chạy xong mà CÓ file bị loại thì thứ đáng xem là đúng phần đó,
    // không phải cả nghìn file đã vào kho êm xuôi. Nguồn chờ duyệt thì ngược
    // lại: phải thấy toàn bộ danh sách mới chọn được.
    const source = sources.find((item) => item.source_id === sourceId);
    const worthLookingAt =
      source !== undefined && source.status !== "pending" && source.n_quarantined > 0;
    setFilter(worthLookingAt ? "quarantined" : "all");
  }

  async function applySelection(
    sourceId: string,
    excluded: boolean,
    selector: { item_indexes?: number[]; match_glob?: string },
  ) {
    setBusy(true);
    setError(null);
    try {
      const result = await updateSourceItemSelection(datasetId, sourceId, { excluded, ...selector });
      setSources((previous) =>
        previous.map((item) => (item.source_id === sourceId ? result.source : item)),
      );
      await loadItems(sourceId, offset, filter);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  /** Bỏ hẳn một nguồn chưa bắt đầu — không kéo byte nào nên không để lại gì. */
  async function discard(sourceId: string) {
    setBusy(true);
    setError(null);
    try {
      await discardSource(datasetId, sourceId);
      setOpenId(null);
      setPage(null);
      setSources((previous) => {
        const next = previous.filter((item) => item.source_id !== sourceId);
        onPendingChange?.(next.filter((row) => row.status === "pending").length);
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function start(sourceId: string) {
    setBusy(true);
    setError(null);
    try {
      const updated = await startSource(datasetId, sourceId);
      setSources((previous) => {
        const next = previous.map((item) => (item.source_id === sourceId ? updated : item));
        onPendingChange?.(next.filter((row) => row.status === "pending").length);
        return next;
      });
      await loadItems(sourceId, offset, filter);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <p className="empty-hint">Đang tải danh sách nguồn…</p>;

  return (
    <div className="sources-panel">
      {error !== null && <div className="note error">{error}</div>}

      {sources.length === 0 ? (
        <p className="empty-hint">
          Bộ này chưa có nguồn kéo nào. Dán link nguồn ở wizard tạo dataset, hoặc gọi{" "}
          <span className="mono">POST /v1/datasets/{"{id}"}/sources</span>.
        </p>
      ) : (
        sources.map((source) => {
          const isOpen = openId === source.source_id;
          const isPending = source.status === "pending";
          // Đếm theo FILE ĐÃ XONG là đúng cho nguồn nhiều file, nhưng vô dụng
          // với nguồn MỘT file lớn: n_fetched đứng ở 0 suốt cả lượt tải lẫn
          // lượt bung (đo thật: 6 tiếng ở 0%) rồi nhảy thẳng lên 100%.
          //
          // Khi nguồn đang mở và item đã tải về, lấy tiến độ trong-file của
          // item để bù. Chỉ áp cho nguồn ÍT file — với 100k item thì phần
          // dở dang của một file là nhiễu, không phải tín hiệu.
          const percent = sourcePercent(source, isOpen ? page : null);
          const unpacking =
            isOpen && (page?.items ?? []).some((item) => item.status === "unpacking");
          return (
            <section key={source.source_id} className="source-card">
              <header onClick={() => open(source.source_id)}>
                <span className={`source-badge ${source.status}`}>
                  {STATUS_LABEL[source.status] ?? source.status}
                </span>
                <div>
                  <span className="mono">{source.uri}</span>
                  <small>
                    {source.kind} · {source.n_items} file
                    {source.n_fetched > 0 && ` · ${source.n_fetched} đã vào kho`}
                    {source.n_quarantined > 0 && ` · ${source.n_quarantined} bị loại`}
                  </small>
                </div>
                <button className="btn" type="button">
                  {isOpen ? "Đóng" : isPending ? "Duyệt file" : "Xem file"}
                </button>
              </header>

              {source.status === "ready" && (
                <div
                  className="source-progress"
                  aria-label={`Tiến độ nguồn ${displayLocator(source.uri)}`}
                >
                  {/* Đang bung thì KHÔNG hiện "100%": tải xong không phải là
                      xong, và 100% cạnh thanh đầy trông y như đã hoàn tất.
                      Dòng item bên dưới hiện "N ảnh" là tiến độ thật. */}
                  <span>{unpacking ? "đang bung" : `${percent}%`}</span>
                  <div>
                    <i style={{ width: `${Math.max(percent, 4)}%` }} />
                  </div>
                </div>
              )}

              {source.error_msg !== null && (
                <div className="note">
                  <b>Lý do</b>
                  <p className="mono">{source.error_msg}</p>
                </div>
              )}

              {isOpen && (
                <div className="source-items">
                  {isPending && (
                    <>
                      <p className="empty-hint">
                        Nguồn này chưa bắt đầu — chưa có byte nào được tải về. Bỏ file không cần
                        rồi bấm bắt đầu; sau đó không sửa lựa chọn được nữa.
                      </p>
                      <div className="review-tools">
                        <input
                          type="text"
                          value={glob}
                          placeholder="Bỏ theo mẫu: *.txt, train/*, *.zip"
                          onChange={(event) => setGlob(event.target.value)}
                        />
                        <button
                          className="btn"
                          disabled={busy || glob.trim() === ""}
                          onClick={() =>
                            void applySelection(source.source_id, true, { match_glob: glob.trim() })
                          }
                        >
                          Bỏ file khớp
                        </button>
                        <button
                          className="btn"
                          disabled={busy || (page?.n_excluded ?? 0) === 0}
                          onClick={() =>
                            void applySelection(source.source_id, false, { match_glob: "*" })
                          }
                        >
                          Chọn lại tất cả
                        </button>
                      </div>
                    </>
                  )}

                  {page !== null && expiryWarning(page.items) !== null && (
                    <div className="note warn">
                      <b>Link có hạn dùng</b>
                      <p>{expiryWarning(page.items)}</p>
                    </div>
                  )}

                  {isPending && page !== null && page.n_selected_archives > 0 && (
                    <div className={`note ${page.n_selected === 1 && page.n_selected_archives === 1 ? "" : "warn"}`}>
                      <b>Một archive là một dataset</b>
                      <p>
                        {page.n_selected === 1 && page.n_selected_archives === 1
                          ? "Archive này sẽ được tải, bung và đưa nhãn phát hiện được sang bước duyệt."
                          : "Chỉ giữ đúng một file .zip/.tar cho dataset này; không trộn archive với file khác."}
                      </p>
                    </div>
                  )}

                  <div className="review-filters">
                    {([
                      { key: "all", label: "Tất cả" },
                      { key: "selected", label: "Sẽ kéo" },
                      { key: "excluded", label: "Đã bỏ" },
                      { key: "quarantined", label: "Bị loại" },
                    ] as const).map((option) => (
                      <button
                        key={option.key}
                        type="button"
                        className={`pill ${filter === option.key ? "selected" : ""}`}
                        onClick={() => {
                          setOffset(0);
                          setFilter(option.key);
                        }}
                      >
                        {option.label}
                      </button>
                    ))}
                  </div>

                  {page === null ? (
                    <p className="empty-hint">Đang tải…</p>
                  ) : page.items.length === 0 ? (
                    <p className="empty-hint">Không có file nào trong bộ lọc này.</p>
                  ) : (
                    <table className="data-table review-table">
                      <thead>
                        <tr>
                          {isPending && <th>Kéo</th>}
                          <th>File</th>
                          <th>Trạng thái</th>
                          <th>Dung lượng</th>
                        </tr>
                      </thead>
                      <tbody>
                        {page.items.map((item) => {
                          // Tính MỘT lần: JSX dưới dùng hai chỗ (điều kiện + nội
                          // dung), gọi hai lần là thừa với danh sách 100k item.
                          const progress = itemProgress(item);
                          return (
                            <tr
                              key={item.item_index}
                              className={item.status === "excluded" ? "muted" : ""}
                            >
                              {isPending && (
                                <td>
                                  <input
                                    type="checkbox"
                                    checked={item.status !== "excluded"}
                                    disabled={busy}
                                    aria-label={`Kéo ${displayLocator(item.locator)}`}
                                    onChange={() =>
                                      void applySelection(
                                        source.source_id,
                                        item.status !== "excluded",
                                        { item_indexes: [item.item_index] },
                                      )
                                    }
                                  />
                                </td>
                              )}
                              <td className="mono" title={item.locator}>
                                {displayLocator(item.locator)}
                                {item.is_archive && <small> archive · 1 dataset</small>}
                              </td>
                              <td title={item.quarantine_reason ?? undefined}>
                                {ITEM_STATUS_LABEL[item.status]}
                                {progress !== null && (
                                  <small
                                    className="mono"
                                    data-testid={`source-item-progress-${item.item_index}`}
                                  >
                                    {" "}{progress}
                                  </small>
                                )}
                                {item.quarantine_reason !== null && (
                                  <small className="mono"> {item.quarantine_reason}</small>
                                )}
                              </td>
                              <td>{formatBytes(item.size_bytes)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}

                  <div className="review-pager">
                    <button
                      className="btn"
                      disabled={busy || offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    >
                      Trang trước
                    </button>
                    <span>
                      {page === null ? "—" : `${offset + 1}–${offset + page.items.length}`}
                    </span>
                    <button
                      className="btn"
                      disabled={busy || page?.next_offset == null}
                      onClick={() => setOffset(page?.next_offset ?? offset)}
                    >
                      Trang sau
                    </button>
                  </div>

                  {isPending && (
                    <div className="wizard-actions">
                      <button
                        className="btn danger"
                        disabled={busy}
                        onClick={() => void discard(source.source_id)}
                      >
                        Bỏ nguồn này
                      </button>
                      <button
                        className="btn primary"
                        disabled={
                          busy ||
                          (page?.n_selected ?? 0) === 0 ||
                          ((page?.n_selected_archives ?? 0) > 0 &&
                            ((page?.n_selected_archives ?? 0) !== 1 || page?.n_selected !== 1))
                        }
                        onClick={() => void start(source.source_id)}
                      >
                        <Icon name="download" /> Bắt đầu tải {page?.n_selected ?? 0} file
                      </button>
                    </div>
                  )}
                </div>
              )}
            </section>
          );
        })
      )}
    </div>
  );
}
