import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useCurrentUser } from "../../api/useCurrentUser";
import ArchiveReviews from "./ArchiveReviews";
import UploadSessions from "./UploadSessions";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import {
  ApiError,
  discardSource,
  listSourceItems,
  listSources,
  startSource,
} from "../../api/client";
import type {
  IngestSourceItem,
  IngestSourceItemsResponse,
  IngestSourceResponse,
} from "../../api/types";
import { Icon } from "../../components/hf/icons";
import { ListSkeleton } from "../../components/ui/skeleton";

const PAGE_SIZE = 100;

function expiryWarning(items: IngestSourceItem[]): string | null {
  const signed = items.filter((item) => item.is_signed_url);
  if (signed.length === 0) return null;
  const stamps = signed
    .map((item) => (item.expires_at === null ? null : Date.parse(item.expires_at)))
    .filter((value): value is number => value !== null && !Number.isNaN(value));
  if (stamps.length === 0) {
    return formatMessage("{0} link có chữ ký và sẽ hết hạn — bấm bắt đầu sớm.", [String(signed.length)]);
  }
  const soonest = Math.min(...stamps);
  const hours = (soonest - Date.now()) / 3_600_000;
  if (hours <= 0) {
    return formatMessage("Link đã HẾT HẠN lúc {0} — kéo về sẽ lỗi 403. Dán lại link mới.", [String(new Date(soonest).toLocaleString(intlLocale))]);
  }
  return formatMessage("Link hết hạn lúc {0} (còn ~{1} giờ) — bấm bắt đầu trước lúc đó.", [String(new Date(soonest).toLocaleString(intlLocale)), String(hours.toFixed(
    1))]);
}

type ItemFilter = "all" | "selected" | "excluded" | "quarantined";

const STATUS_LABEL: Record<string, string> = {
  pending: translate("Chưa bắt đầu"),
  listing: translate("Đang liệt kê"),
  ready: translate("Đang kéo"),
  done: translate("Đã tải về"),
  failed: translate("Lỗi"),
};

const ITEM_STATUS_LABEL: Record<IngestSourceItem["status"], string> = {
  waiting: translate("Chờ kéo"),
  fetching: translate("Đang tải"),
  unpacking: translate("Đang bung"),
  landed: translate("Đã tải về"),
  quarantined: translate("Bị loại"),
  excluded: translate("Đã bỏ"),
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
    if (item.images_unpacked <= 0) return translate("đang mở archive…");
    return `${item.images_unpacked.toLocaleString(intlLocale)} ảnh`;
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
  if (value < (1024 * 1024) * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / ((1024 * 1024) * 1024)).toFixed(2)} GB`;
}

// Locator của nguồn http/huggingface là URL đầy đủ — hiển thị nguyên thì mỗi
// dòng dài vài trăm ký tự. Phần đuôi mới là thứ phân biệt các file.
function displayLocator(locator: string): string {
  const withoutQuery = locator.split("?")[0];
  const segments = withoutQuery.split("/").filter(Boolean);
  return segments.slice(-2).join("/") || withoutQuery;
}

/** Track remote downloads and select archive contents after extraction. */
export default function SourcesTab({ datasetId }: { datasetId: string }): React.JSX.Element {
  const client = useQueryClient();
  const user = useCurrentUser();
  const sourcesKey = ["dataset", user?.user_id, datasetId, "sources"];
  // DatasetDetailPage owns polling; this observer shares its response and badge.
  const sourcesQuery = useQuery({
    queryKey: sourcesKey,
    queryFn: ({ signal }) => listSources(datasetId, signal),
  });
  const sources = sourcesQuery.data ?? [];
  function setSources(update: (previous: IngestSourceResponse[]) => IngestSourceResponse[]): void {
    client.setQueryData<IngestSourceResponse[]>(sourcesKey, (previous) => update(previous ?? []));
  }
  const [openId, setOpenId] = useState<string | null>(null);
  const [page, setPage] = useState<IngestSourceItemsResponse | null>(null);
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState<ItemFilter>("all");
  const [busy, setBusy] = useState(false);
  const loading = sourcesQuery.isPending;
  const [actionError, setError] = useState<string | null>(null);
  const itemsRequestId = useRef(0);

  const error = actionError ?? sourcesQuery.error?.message ?? null;
  function loadSources(): void {
    setError(null);
    void client.invalidateQueries({ queryKey: sourcesKey });
  }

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
    (item) => item.source_id === openId && (item.status === "ready" || item.status === "listing"),
  );
  useEffect(() => {
    if (!isPolling) return undefined;
    const timer = window.setInterval(() => {
      if (openId !== null && openSourceIsPolling && !busy) {
        void refreshItems(openId, offset, filter);
      }
    }, 5000);
    return () => window.clearInterval(timer);
  }, [isPolling, openSourceIsPolling, busy, datasetId, openId, offset, filter]);

  function applyItemsResponse(sourceId: string, result: IngestSourceItemsResponse): void {
    setPage(result);
    setSources((previous) => previous.map((item) => (item.source_id === sourceId ? result.source : item)),
    );
  }

  async function refreshItems(sourceId: string, nextOffset: number, only: ItemFilter): Promise<void> {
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

  async function loadItems(sourceId: string, nextOffset: number, only: ItemFilter): Promise<void> {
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
  }, [openId, offset, filter]);

  function open(sourceId: string): void {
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

  async function discard(sourceId: string): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await discardSource(datasetId, sourceId);
      await client.cancelQueries({ queryKey: sourcesKey });
      setOpenId(null);
      setPage(null);
      setSources((previous) => {
        const next = previous.filter((item) => item.source_id !== sourceId);
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function start(sourceId: string): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const updated = await startSource(datasetId, sourceId);
      await client.cancelQueries({ queryKey: sourcesKey });
      setSources((previous) => {
        const next = previous.map((item) => (item.source_id === sourceId ? updated : item));
        return next;
      });
      await loadItems(sourceId, offset, filter);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <ListSkeleton rows={3} height={78} label={translate("Đang tải danh sách nguồn")} />;

  return (
    <div className="sources-panel">
      <DatasetTabHeader title={translate("Nguồn dữ liệu")} description={null}
        actions={<span className="hub-tab-count">{sources.length}{` ${translate("nguồn")}`}</span>} />
      {error !== null && <div className="note error">{error}</div>}

      <ArchiveReviews datasetId={datasetId} onSourceCreated={loadSources} />
      <UploadSessions datasetId={datasetId} />
      {sources.length === 0 ? (
        /* Dùng lại khuôn versions-empty: bốn tab anh em đều có empty state
           đàng hoàng, riêng chỗ này từng là một dòng chữ trần phơi endpoint
           API ra cho người dùng. Endpoint lùi vào <details> cho ai cần. */
        <div className="versions-empty">
          <span><Icon name="download" /></span>
          <strong>{translate("Chưa có nguồn dữ liệu")}</strong>
          <p>{translate("Quản lý các nguồn S3, HTTP hoặc Hugging Face tại đây.")}</p>
          <details className="sources-empty-api">
            <summary>{translate("Thêm nguồn bằng API")}</summary>
            <code>POST /v1/datasets/{"{id}"}/sources</code>
          </details>
        </div>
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
              <header>
                <span className={`source-badge ${source.status}`}>
                  {STATUS_LABEL[source.status] ?? source.status}
                </span>
                <div>
                  <span className="mono">{source.uri}</span>
                  <small>
                    {source.kind} · {source.n_items}{` ${translate("file")}`}{source.n_fetched > 0 && formatMessage("· {0} đã tải về", [String(source.n_fetched)])}
                    {source.n_quarantined > 0 && formatMessage("· {0} bị loại", [String(source.n_quarantined)])}
                  </small>
                </div>
                <button className="btn" type="button" onClick={() => open(source.source_id)} aria-expanded={isOpen}
                  data-testid={`source-open-${source.source_id}`}>
                  {isOpen ? "Đóng" : translate("Xem tiến độ")}
                </button>
              </header>

              {source.status === "ready" && (
                <div
                  className="source-progress"
                  aria-label={formatMessage("Tiến độ nguồn {0}", [String(displayLocator(source.uri))])}
                >
                  {/* Đang bung thì KHÔNG hiện "100%": tải xong không phải là
                      xong, và 100% cạnh thanh đầy trông y như đã hoàn tất.
                      Dòng item bên dưới hiện "N ảnh" là tiến độ thật. */}
                  <span>{unpacking ? translate("đang bung") : `${percent}%`}</span>
                  <div>
                    <i style={{ width: `${Math.max(percent, 4)}%` }} />
                  </div>
                </div>
              )}

              {source.error_msg !== null && (
                <div className="note">
                  <b>{translate("Lý do")}</b>
                  <p className="mono">{source.error_msg}</p>
                </div>
              )}

              {isOpen && (
                <div className="source-items">
                  {page !== null && expiryWarning(page.items) !== null && (
                    <div className="note warn">
                      <b>{translate("Link có hạn dùng")}</b>
                      <p>{expiryWarning(page.items)}</p>
                    </div>
                  )}

                  <div className="review-filters">
                    {([
                      { key: "all", label: "Tất cả" },
                      { key: "selected", label: translate("Sẽ kéo") },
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
                    <ListSkeleton rows={2} height={44} />
                  ) : page.items.length === 0 ? (
                    <p className="empty-hint">{translate("Không có file nào trong bộ lọc này.")}</p>
                  ) : (
                    <table className="data-table review-table">
                      <thead>
                        <tr>
                          <th>{translate("File")}</th>
                          <th>{translate("Trạng thái")}</th>
                          <th>{translate("Dung lượng")}</th>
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
                              <td className="mono" title={item.locator}>
                                {displayLocator(item.locator)}
                                {item.is_archive && <small>{` ${translate("archive · 1 dataset")}`}</small>}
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
                    >{translate("Trang trước")}</button>
                    <span>
                      {page === null ? "—" : `${offset + 1}–${offset + page.items.length}`}
                    </span>
                    <button
                      className="btn"
                      disabled={busy || page?.next_offset == null}
                      onClick={() => setOffset(page?.next_offset ?? offset)}
                    >{translate("Trang sau")}</button>
                  </div>

                  {isPending && (
                    <div className="wizard-actions">
                      <button
                        className="btn danger"
                        disabled={busy}
                        onClick={() => { void discard(source.source_id); }}
                      >{translate("Bỏ nguồn này")}</button>
                      <button
                        className="btn primary"
                        disabled={
                          busy ||
                          (page?.n_selected ?? 0) === 0 ||
                          ((page?.n_selected_archives ?? 0) > 0 &&
                            ((page?.n_selected_archives ?? 0) !== 1 || page?.n_selected !== 1))
                        }
                        onClick={() => { void start(source.source_id); }}
                      >
                        <Icon name="download" />{` ${translate("Bắt đầu tải")} `}{page?.n_selected ?? 0}{` ${translate("file")}`}</button>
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
