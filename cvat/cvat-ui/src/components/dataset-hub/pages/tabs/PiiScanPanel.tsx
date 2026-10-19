import {
  useEffect, useMemo, useRef, useState,
} from "react";
import {
  ApiError, cancelPiiScanRun, listPiiScanItems, listPiiScanRuns, startPiiScanRun,
} from "../../api/client";
import type { DatasetResponse, PiiScanItemResponse, PiiScanRunResponse } from "../../api/types";
import { Icon } from "../../components/hf/icons";

const STATUS_LABEL: Record<PiiScanRunResponse["status"], string> = {
  pending: "Đang chờ",
  running: "Đang phân tích",
  done: "Đã hoàn thành",
  failed: "Không hoàn tất",
  cancelled: "Đã dừng",
};
const ACTIVE_STATUSES: PiiScanRunResponse["status"][] = ["pending", "running"];
const CONTROLLED_VISIBILITIES = new Set(["restricted", "confidential"]);

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("vi-VN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function governanceState(dataset: DatasetResponse, run: PiiScanRunResponse | null): {
  tone: "neutral" | "progress" | "safe" | "warning" | "danger";
  label: string; title: string; description: string;
} {
  if (run === null) {
    return {
      tone: "neutral",
      label: "Chưa đánh giá",
      title: "Chưa có bằng chứng quét PII",
      description:
         "Phân loại hiện tại chỉ dựa trên khai báo. Hãy chạy scan trước khi chia sẻ hoặc phát hành dataset.",
    };
  }
  if (ACTIVE_STATUSES.includes(run.status)) {
    return {
      tone: "progress",
      label: "Đang đánh giá",
      title: "Đang kiểm tra dữ liệu nhạy cảm",
      description:
         "Kết luận governance sẽ được cập nhật khi toàn bộ ảnh đã được phân tích.",
    };
  }
  if (run.status !== "done") {
    return {
      tone: "warning",
      label: "Chưa xác minh",
      title: "Lần quét gần nhất không hoàn tất",
      description:
         "Không nên xem kết quả này là bằng chứng an toàn. Chạy lại scan trước khi thay đổi phạm vi truy cập.",
    };
  }
  if (run.n_total !== dataset.n_assets) {
    return {
      tone: "warning",
      label: "Kết quả đã cũ",
      title: "Dataset đã thay đổi sau lần quét",
      description:
         `Lần quét bao phủ ${run.n_total.toLocaleString(
         )} ảnh nhưng dataset hiện có ${dataset.n_assets.toLocaleString(
         )} ảnh. Hãy quét lại trước khi đưa ra quyết định governance.`,
    };
  }
  if (run.n_flagged === 0) {
    return {
      tone: "safe",
      label: "Không phát hiện PII",
      title: "Không có phát hiện trong phạm vi đã quét",
      description:
         "Kết quả tự động không thay thế review thủ công và cần được quét lại khi dataset có ảnh mới.",
    };
  }
  if (CONTROLLED_VISIBILITIES.has(dataset.visibility)) {
    return {
      tone: "warning",
      label: "Đã kiểm soát",
      title:
         `Phát hiện ${run.n_flagged.toLocaleString()} ảnh có dấu hiệu PII`,
      description:
         `Mức ${dataset.visibility} phù hợp để hạn chế truy cập. Hãy review danh sách phát hiện trước khi sử dụng.`,
    };
  }
  return {
    tone: "danger",
    label: "Cần xử lý",
    title: `Phát hiện ${run.n_flagged.toLocaleString()} ảnh có dấu hiệu PII`,
    description:
       `Phân loại ${dataset.visibility} chưa phù hợp với kết quả scan. Nên chuyển sang restricted và review từng ảnh.`,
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
        <div><span>Privacy &amp; data governance</span><h2>Thông tin nhạy cảm và PII</h2><p>Đối chiếu phân loại do
          chủ sở hữu khai báo với bằng chứng từ lần quét gần nhất.</p></div>
        <button type="button" className="btn primary" onClick={handleStart} disabled={starting || active}><Icon
          name="search" />{starting ? "Đang khởi tạo…" : active ? "Đang quét PII" : run ? "Quét lại" :
          "Bắt đầu quét"}</button>
      </header>
      <div className={`pii-governance-verdict ${state.tone}`}>
        <div><span>{state.label}</span><strong>{state.title}</strong><p>{state.description}</p></div>
        <div className="pii-declared-level"><small>Phân loại đã khai báo</small><strong>{dataset.visibility}
        </strong><span>{dataset.gated === "none" ? "Không gated" : `Gated: ${dataset.gated}`}</span></div>
      </div>
      {error && <div className="pii-scan-error" role="alert">{error}</div>}
      <div className="pii-evidence-grid">
        <div><small>Phạm vi scan</small><strong>{run ?
          `${run.n_done.toLocaleString()} / ${run.n_total.toLocaleString()}` : "—"}</strong><span>{run ?
          `${pct}% hoàn tất` : "Chưa có lần quét"}</span></div>
        <div><small>Phát hiện PII</small><strong className={run && run.n_flagged > 0 ? "flagged" : ""}>{
          run?.n_flagged.toLocaleString() ?? "—"}</strong><span>ảnh cần review</span></div>
        <div><small>Chất lượng scan</small><strong>{run ? STATUS_LABEL[run.status] : "Chưa đánh giá"}
        </strong><span>{run?.n_failed ? `${run.n_failed} ảnh lỗi` : "Không ghi nhận lỗi"}</span></div>
        <div><small>Lần đánh giá</small><strong>{run ? formatDate(run.updated_at) : "—"}</strong><span>{run ?
          `bởi ${run.created_by}` : "Chưa có bằng chứng"}</span></div>
      </div>
      {active && <div className="pii-progress-area"><div><span>Đang phân tích ảnh bằng vision model</span><strong>{
        pct}%</strong></div><div className="pii-progress"><i style={{ width: `${Math.max(pct, 2)}%` }}
      /></div><button type="button" onClick={handleCancel} disabled={cancelling}>{cancelling ? "Đang dừng…" :
        "Dừng quét"}</button></div>}
      {run?.error_msg && <div className="pii-scan-error">{run.error_msg}</div>}
      {run?.status === "done" && <div className="pii-findings">
        <div className="pii-findings-heading"><div><strong>Chi tiết phát hiện</strong><span>{categories.length > 0 ?
          `${categories.length} nhóm thông tin nhạy cảm` : "Không có nhóm PII nào được phát hiện"}
        </span></div><button type="button" onClick={() => setShowFlagged((visible) => !visible)} disabled={
          flaggedItems.length === 0}>{showFlagged ? "Ẩn danh sách" : `Review ${flaggedItems.length} ảnh`}</button></div>
        {categories.length > 0 && <div className="pii-category-list">{categories.map(([category, count]) => <span
          key={category}>{category}<b>{count}</b></span>)}</div>}
        {showFlagged && <div className=
          "pii-table-wrap"><table><thead><tr><th>Ảnh / record</th><th>Loại phát hiện</th><th>Giải thích của
            model</th></tr></thead><tbody>{flaggedItems.map((item) => <tr key={item.content_sha256}><td><strong>{
            item.original_name}</strong><code>{item.content_sha256.slice(0, 12)}…</code></td><td>{
            item.detail?.categories?.map((category) => <span key={category}>{category}</span>) ?? "—"}</td><td>{
            item.detail?.reason ?? "Không có giải thích"}</td></tr>)}</tbody></table></div>}
      </div>}
    </section>
  );
}
