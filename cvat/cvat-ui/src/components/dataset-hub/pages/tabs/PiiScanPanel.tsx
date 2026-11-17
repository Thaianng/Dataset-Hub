import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import {
  ApiError, cancelPiiScanRun, listPiiScanItems, listPiiScanRuns, startPiiScanRun,
} from "../../api/client";
import type { DatasetResponse, PiiScanItemResponse, PiiScanRunResponse } from "../../api/types";
import { Icon } from "../../components/hf/icons";

const STATUS_LABEL: Record<PiiScanRunResponse["status"], string> = {
  pending: translate("Đang chờ"),
  running: translate("Đang phân tích"),
  done: translate("Đã hoàn thành"),
  failed: translate("Không hoàn tất"),
  cancelled: translate("Đã dừng"),
};
const ACTIVE_STATUSES: PiiScanRunResponse["status"][] = ["pending", "running"];
const CONTROLLED_VISIBILITIES = new Set(["restricted", "confidential"]);

function formatDate(value: string): string {
  return new Intl.DateTimeFormat(intlLocale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function governanceState(dataset: DatasetResponse, run: PiiScanRunResponse | null): {
  tone: "neutral" | "progress" | "safe" | "warning" | "danger";
  label: string; title: string; description: string;
} {
  if (run === null) {
    return {
      tone: "neutral",
      label: translate("Chưa đánh giá"),
      title: translate("Chưa có bằng chứng quét PII"),
      description:
         translate("Phân loại hiện tại chỉ dựa trên khai báo. Hãy chạy scan trước khi chia sẻ hoặc phát hành dataset."),
    };
  }
  if (ACTIVE_STATUSES.includes(run.status)) {
    return {
      tone: "progress",
      label: translate("Đang đánh giá"),
      title: translate("Đang kiểm tra dữ liệu nhạy cảm"),
      description:
         translate("Kết luận governance sẽ được cập nhật khi toàn bộ ảnh đã được phân tích."),
    };
  }
  if (run.status !== "done") {
    return {
      tone: "warning",
      label: translate("Chưa xác minh"),
      title: translate("Lần quét gần nhất không hoàn tất"),
      description:
         translate("Không nên xem kết quả này là bằng chứng an toàn. Chạy lại scan trước khi thay đổi phạm vi truy cập."),
    };
  }
  if (run.n_total !== dataset.n_assets) {
    return {
      tone: "warning",
      label: translate("Kết quả đã cũ"),
      title: translate("Dataset đã thay đổi sau lần quét"),
      description:
         formatMessage("Lần quét bao phủ {0} ảnh nhưng dataset hiện có {1} ảnh. Hãy quét lại trước khi đưa ra quyết định governance.", [String(run.n_total.toLocaleString(intlLocale,
         )), String(dataset.n_assets.toLocaleString(intlLocale,
         ))]),
    };
  }
  if (run.n_flagged === 0) {
    return {
      tone: "safe",
      label: translate("Không phát hiện PII"),
      title: translate("Không có phát hiện trong phạm vi đã quét"),
      description:
         translate("Kết quả tự động không thay thế review thủ công và cần được quét lại khi dataset có ảnh mới."),
    };
  }
  if (CONTROLLED_VISIBILITIES.has(dataset.visibility)) {
    return {
      tone: "warning",
      label: translate("Đã kiểm soát"),
      title:
         formatMessage("Phát hiện {0} ảnh có dấu hiệu PII", [String(run.n_flagged.toLocaleString(intlLocale))]),
      description:
         formatMessage("Mức {0} phù hợp để hạn chế truy cập. Hãy review danh sách phát hiện trước khi sử dụng.", [String(dataset.visibility)]),
    };
  }
  return {
    tone: "danger",
    label: translate("Cần xử lý"),
    title: formatMessage("Phát hiện {0} ảnh có dấu hiệu PII", [String(run.n_flagged.toLocaleString(intlLocale))]),
    description:
       formatMessage("Phân loại {0} chưa phù hợp với kết quả scan. Nên chuyển sang restricted và review từng ảnh.", [String(dataset.visibility)]),
  };
}

export default function PiiScanPanel({ dataset }: { dataset: DatasetResponse }): React.JSX.Element {
  const [run, setRun] = useState<PiiScanRunResponse | null>(null);
  const [items, setItems] = useState<PiiScanItemResponse[] | null>(null);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showFlagged, setShowFlagged] = useState(false);
  const intervalRef = useRef<number | null>(null);

  useEffect(() => {
    listPiiScanRuns(dataset.dataset_id)
      .then((runs) => {
        setRun(runs.find((item) => ACTIVE_STATUSES.includes(item.status)) ?? runs[0] ?? null);
        setError(null);
      })
      .catch((requestError) => setError(requestError instanceof ApiError ?
        `${requestError.status}: ${requestError.message}` : String(requestError)));
  }, [dataset.dataset_id]);

  useEffect(() => {
    if (intervalRef.current !== null) window.clearInterval(intervalRef.current);
    if (!run || !ACTIVE_STATUSES.includes(run.status)) return undefined;
    intervalRef.current = window.setInterval(() => {
      listPiiScanRuns(dataset.dataset_id)
        .then((runs) => {
          setRun(runs.find((item) => item.run_id === run.run_id) ?? run);
          setError(null);
        })
        .catch((requestError) => setError(
          requestError instanceof ApiError ?
            `${requestError.status}: ${requestError.message}` :
            String(requestError),
        ),
        );
    }, 3000);
    return () => { if (intervalRef.current !== null) window.clearInterval(intervalRef.current); };
  }, [dataset.dataset_id, run]);

  useEffect(() => {
    if (!run || ACTIVE_STATUSES.includes(run.status)) { setItems(null); return; }
    listPiiScanItems(run.run_id).then(setItems).catch((requestError) => {
      setItems(null);
      setError(requestError instanceof ApiError ? `${requestError.status}: ${requestError.message}` :
        String(requestError));
    });
  }, [run]);

  async function handleStart(): Promise<void> {
    setStarting(true); setError(null); setShowFlagged(false);
    try { setRun(await startPiiScanRun(dataset.dataset_id)); } catch (requestError) {
      setError(requestError instanceof ApiError ? `${requestError.status}: ${requestError.message}` :
        String(requestError));
    } finally { setStarting(false); }
  }

  async function handleCancel(): Promise<void> {
    if (!run) return;
    setCancelling(true); setError(null);
    try { setRun(await cancelPiiScanRun(run.run_id)); } catch (requestError) {
      setError(requestError instanceof ApiError ? `${requestError.status}: ${requestError.message}` :
        String(requestError));
    } finally { setCancelling(false); }
  }

  const active = run !== null && ACTIVE_STATUSES.includes(run.status);
  const pct = run && run.n_total > 0 ? Math.round(((run.n_done + run.n_failed) / run.n_total) * 100) : 0;
  const flaggedItems = useMemo(
    () => items?.filter((item) => item.has_pii) ?? [],
    [items],
  );
  const state = governanceState(dataset, run);
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    flaggedItems.forEach((item) => item.detail?.categories?.forEach((category) => counts.set(category,
      (counts.get(category) ?? 0) + 1)));
    return [...counts.entries()].sort((left, right) => right[1] - left[1]);
  }, [flaggedItems]);

  return (
    <section className="pii-governance-panel">
      <header className="pii-governance-header">
        <span className="pii-governance-icon"><Icon name="lock" /></span>
        <div><span>{translate("Privacy & data governance")}</span><h2>{translate("Thông tin nhạy cảm và PII")}</h2><p>{translate("Đối chiếu phân loại do chủ sở hữu khai báo với bằng chứng từ lần quét gần nhất.")}</p></div>
        <button type="button" className="btn primary" onClick={handleStart} disabled={starting || active}><Icon
          name="search" />{starting ? translate("Đang khởi tạo…") : active ? translate("Đang quét PII") : run ? translate("Quét lại") :
          translate("Bắt đầu quét")}</button>
      </header>
      <div className={`pii-governance-verdict ${state.tone}`}>
        <div><span>{state.label}</span><strong>{state.title}</strong><p>{state.description}</p></div>
        <div className="pii-declared-level"><small>{translate("Phân loại đã khai báo")}</small><strong>{dataset.visibility}
        </strong><span>{dataset.gated === "none" ? translate("Không gated") : formatMessage("Gated: {0}", [String(dataset.gated)])}</span></div>
      </div>
      {error && <div className="pii-scan-error" role="alert">{error}</div>}
      <div className="pii-evidence-grid">
        <div><small>{translate("Phạm vi scan")}</small><strong>{run ?
          `${run.n_done.toLocaleString(intlLocale)} / ${run.n_total.toLocaleString(intlLocale)}` : "—"}</strong><span>{run ?
          formatMessage("{0}% hoàn tất", [String(pct)]) : translate("Chưa có lần quét")}</span></div>
        <div><small>{translate("Phát hiện PII")}</small><strong className={run && run.n_flagged > 0 ? "flagged" : ""}>{
          run?.n_flagged.toLocaleString() ?? "—"}</strong><span>{translate("ảnh cần review")}</span></div>
        <div><small>{translate("Chất lượng scan")}</small><strong>{run ? STATUS_LABEL[run.status] : translate("Chưa đánh giá")}
        </strong><span>{run?.n_failed ? formatMessage("{0} ảnh lỗi", [String(run.n_failed)]) : translate("Không ghi nhận lỗi")}</span></div>
        <div><small>{translate("Lần đánh giá")}</small><strong>{run ? formatDate(run.updated_at) : "—"}</strong><span>{run ?
          formatMessage("bởi {0}", [String(run.created_by)]) : translate("Chưa có bằng chứng")}</span></div>
      </div>
      {active && <div className="pii-progress-area"><div><span>{translate("Đang phân tích ảnh bằng vision model")}</span><strong>{
        pct}%</strong></div><div className="pii-progress"><i style={{ width: `${Math.max(pct, 2)}%` }}
      /></div><button type="button" onClick={handleCancel} disabled={cancelling}>{cancelling ? translate("Đang dừng…") :
        translate("Dừng quét")}</button></div>}
      {run?.error_msg && <div className="pii-scan-error">{run.error_msg}</div>}
      {run?.status === "done" && <div className="pii-findings">
        <div className="pii-findings-heading"><div><strong>{translate("Chi tiết phát hiện")}</strong><span>{categories.length > 0 ?
          formatMessage("{0} nhóm thông tin nhạy cảm", [String(categories.length)]) : translate("Không có nhóm PII nào được phát hiện")}
        </span></div><button type="button" onClick={() => setShowFlagged((visible) => !visible)} disabled={
          flaggedItems.length === 0}>{showFlagged ? translate("Ẩn danh sách") : formatMessage("Review {0} ảnh", [String(flaggedItems.length)])}</button></div>
        {categories.length > 0 && <div className="pii-category-list">{categories.map(([category, count]) => <span
          key={category}>{category}<b>{count}</b></span>)}</div>}
        {showFlagged && <div className=
          "pii-table-wrap"><table><thead><tr><th>{translate("Ảnh / record")}</th><th>{translate("Loại phát hiện")}</th><th>{translate("Giải thích của model")}</th></tr></thead><tbody>{flaggedItems.map((item) => <tr key={item.content_sha256}><td><strong>{
            item.original_name}</strong><code>{item.content_sha256.slice(0, 12)}…</code></td><td>{
            item.detail?.categories?.map((category) => <span key={category}>{category}</span>) ?? "—"}</td><td>{
            item.detail?.reason ?? translate("Không có giải thích")}</td></tr>)}</tbody></table></div>}
      </div>}
    </section>
  );
}
