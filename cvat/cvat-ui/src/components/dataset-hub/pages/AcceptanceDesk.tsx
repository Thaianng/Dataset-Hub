import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Checkbox, Empty, Input, InputNumber, Modal, Progress, Radio, Segmented, Select, Space, Switch,
  Table, Tag,
  type TableColumnsType,
} from "antd";
import {
  CheckOutlined, CloseOutlined, DownloadOutlined, EditOutlined, ExportOutlined, MailOutlined, ReloadOutlined,
  RollbackOutlined, SwapOutlined,
} from "@ant-design/icons";
import {
  acceptSampleJobs, cancelAcceptanceSample, cancelDatasetExport, createAcceptanceSample, createDatasetExport,
  distributeAcceptance, getAcceptanceDesk, getDatasetExport, markAcceptanceSample, returnSampleJob,
  saveAcceptancePool, transferAcceptanceJobs,
  type AcceptanceDesk as Desk, type AcceptanceJob, type AcceptanceResult, type AcceptanceSample,
  type AcceptanceDeskEngagement, type AcceptanceSampleItem,
} from "../api/client";
import type { DatasetExportStatus } from "../api/types";
import { useAuthenticatedThumbnail } from "../api/useAuthenticatedThumbnail";
import AcceptanceGuideMail from "./AcceptanceGuideMail";
import AcceptedJobs from "./AcceptedJobs";
import ReturnedJobs from "./ReturnedJobs";
import { byJobId, jobSearchTerms, matchesJobSearch } from "./job-search";
import "./acceptance-desk.css";

const ACCEPT_CHUNK = 10;
type Filter = "mine" | "all" | "unassigned" | "accepted" | "returned";
const listTitle = { accepted: "Job đã nghiệm thu", returned: "Job đã trả về" } as const;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function count(value: number): string {
  return value.toLocaleString(intlLocale);
}

function SampleThumbnail({ sha }: { sha: string | null }): JSX.Element {
  const { src } = useAuthenticatedThumbnail(sha);
  return src ? <img src={src} alt="" /> : <span className="acceptance-thumb-empty" />;
}

function ExportStatus({ datasetId, initial, onClose }: {
  datasetId: string; initial: DatasetExportStatus; onClose: () => void;
}): JSX.Element {
  const link = useRef<HTMLAnchorElement>(null);
  const clicked = useRef(false);
  const status = useQuery({
    queryKey: ["acceptance-export", initial.export_id],
    queryFn: () => getDatasetExport(datasetId, initial.export_id),
    initialData: initial,
    retry: false,
    refetchOnWindowFocus: false,
    refetchInterval: (query) => (["queued", "building"].includes(query.state.data?.state ?? "") ? 1000 : false),
  });
  const result = status.data ?? initial;
  const url = result.state === "ready" ?
    `/api/dataset-hub/v1/datasets/${encodeURIComponent(datasetId)}/exports/${encodeURIComponent(result.export_id)}/download` :
    undefined;
  useEffect(() => {
    if (url && !clicked.current && link.current) {
      clicked.current = true;
      link.current.click();
    }
  }, [url]);
  const percent = result.total_bytes ?
    Math.min(99, Math.floor((result.processed_bytes / result.total_bytes) * 100)) : 0;
  const failed = result.state === "failed" || result.state === "cancelled";
  return <Alert className="acceptance-export" type={failed ? "error" : result.state === "ready" ? "success" : "info"} showIcon
    message={<Space wrap>
      <span>{result.filename}</span>
      {result.state === "ready" ? <a ref={link} href={url} download={result.filename}><DownloadOutlined />
        {` ${translate("Tải lại")}`}</a> : !failed && <Progress size="small" percent={percent} style={{ width: 160 }} />}
    </Space>}
    description={failed ? result.error ?? translate("Không tạo được file ZIP.") :
      result.state === "ready" ? undefined : translate("Đang đóng gói ảnh và nhãn của các job…")}
    action={<Button size="small" onClick={() => {
      if (result.state === "queued" || result.state === "building") {
        void cancelDatasetExport(datasetId, result.export_id).finally(onClose);
      } else {
        onClose();
      }
    }}>{translate(result.state === "ready" || failed ? "Đóng" : "Huỷ")}</Button>} />;
}

function SampleCard({
  item, name, busy, onMark,
}: {
  item: AcceptanceSampleItem; name: string; busy: boolean;
  onMark: (item: AcceptanceSampleItem, verdict: "passed" | "failed" | null) => void;
}): JSX.Element {
  const link = item.task_id === null ? undefined : `/tasks/${item.task_id}/jobs/${item.job}?frame=${item.frame}`;
  return <li className="acceptance-sample-card" data-verdict={item.verdict ?? "pending"}>
    <a className="acceptance-sample-image" href={link} target="_blank" rel="noopener noreferrer"
      aria-label={formatMessage("Mở job #{0}, ảnh {1} trong CVAT", [String(item.job), String(item.frame)])}>
      <SampleThumbnail sha={item.content_sha256} />
    </a>
    <div className="acceptance-sample-meta">
      <span>{`#${item.job} · ${translate("ảnh")} ${item.frame}`}</span>
      <span className="acceptance-muted">{name}</span>
      {item.verdict === "failed" && <span className="acceptance-sample-note">{item.note}</span>}
    </div>
    <div className="acceptance-sample-actions">
      <Button size="small" icon={<CheckOutlined />} type={item.verdict === "passed" ? "primary" : "default"} disabled={busy}
        onClick={() => onMark(item, item.verdict === "passed" ? null : "passed")}>{translate("Đạt")}</Button>
      <Button size="small" icon={<CloseOutlined />} danger={item.verdict === "failed"} disabled={busy}
        onClick={() => onMark(item, item.verdict === "failed" ? null : "failed")}>{translate("Lỗi")}</Button>
      {link && <a href={link} target="_blank" rel="noopener noreferrer"><ExportOutlined />{` ${translate("CVAT")}`}</a>}
    </div>
  </li>;
}

export default function AcceptanceDesk({ engagements, chosen, onChoose }: {
  engagements: AcceptanceDeskEngagement[]; chosen: number | null; onChoose: (id: number) => void;
}): JSX.Element {
  const client = useQueryClient();
  const active = engagements.filter((item) => !item.closed);
  const engagementId = active.some((item) => item.id === chosen) ? chosen : active[0]?.id ?? null;
  const desk = useQuery({
    queryKey: ["acceptance-desk", engagementId],
    queryFn: ({ signal }) => getAcceptanceDesk(engagementId!, signal),
    enabled: engagementId !== null,
  });
  const { data } = desk;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pool, setPool] = useState<number[]>([]);
  const [autoAssign, setAutoAssign] = useState(true);
  const [manualOnly, setManualOnly] = useState<number[]>([]);
  const [mode, setMode] = useState<"equal" | "counts">("equal");
  const [shares, setShares] = useState<Record<number, number>>({});
  const [filter, setFilter] = useState<Filter>("mine");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [target, setTarget] = useState<number | null>(null);
  const [percent, setPercent] = useState(5);
  const [minimum, setMinimum] = useState(20);
  const [failing, setFailing] = useState<{ item: AcceptanceSampleItem; note: string } | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [results, setResults] = useState<AcceptanceResult[]>([]);
  const [download, setDownload] = useState<DatasetExportStatus | null>(null);
  const [editingPool, setEditingPool] = useState(false);
  const [mailing, setMailing] = useState(false);

  useEffect(() => {
    if (data) {
      setPool(data.reviewers.map((reviewer) => reviewer.id));
      setAutoAssign(data.auto_assign);
      setManualOnly(data.reviewers.filter((reviewer) => !reviewer.auto_assign).map((reviewer) => reviewer.id));
    }
  }, [data?.engagement_id, data?.reviewers.map((reviewer) => `${reviewer.id}:${reviewer.auto_assign}`).join(","),
    data?.auto_assign]);
  useEffect(() => { setSelected([]); setResults([]); }, [engagementId, filter]);
  useEffect(() => { setEditingPool(false); }, [engagementId]);

  function store(value: Desk): void {
    client.setQueryData(["acceptance-desk", engagementId], value);
  }
  function storeSample(sample: AcceptanceSample): void {
    if (data) store({ ...data, sample });
  }
  async function run<T>(key: string, action: () => Promise<T>): Promise<T | undefined> {
    setBusy(key);
    setError(null);
    try {
      return await action();
    } catch (failure) {
      setError(errorText(failure));
      return undefined;
    } finally {
      setBusy(null);
    }
  }

  const name = (id: number | null): string => (id === null ? "—" : data?.people[String(id)] ?? `#${id}`);
  const jobs = useMemo(() => {
    const terms = jobSearchTerms(search);
    return (data?.jobs ?? []).filter((job) => (
      filter === "all" || (filter === "mine" ? job.reviewer === data?.me : job.reviewer === null)) &&
      matchesJobSearch(job.id, terms)).sort(byJobId);
  }, [data, filter, search]);
  const mine = (data?.jobs ?? []).filter((job) => job.reviewer === data?.me);
  const inPool = data?.reviewers.some((reviewer) => reviewer.id === data.me) ?? false;
  const sample = data?.sample ?? null;
  const failedJobs = new Set(sample?.items.filter((item) => item.verdict === "failed").map((item) => item.job) ?? []);
  const acceptable = sample?.open_jobs.filter((job) => !failedJobs.has(job)) ?? [];
  const returnable = sample?.open_jobs.filter((job) => failedJobs.has(job)) ?? [];
  const shareTotal = Object.values(shares).reduce((sum, value) => sum + value, 0);
  const mineImages = mine.reduce((sum, job) => sum + job.images, 0);
  const waitingImages = (data?.jobs ?? []).reduce((sum, job) => sum + job.images, 0);
  const sampleJobs = filter === "mine" && selected.length ? mine.filter((job) => selected.includes(job.id)) : mine;
  const sampleImages = sampleJobs.reduce((sum, job) => sum + job.images, 0);
  const sampleSize = Math.min(sampleImages, 2000, Math.max(minimum, Math.ceil((sampleImages * percent) / 100)));
  const heaviest = Math.max(1, ...(data?.reviewers ?? []).map((reviewer) => reviewer.open_images));
  const savedPool = data?.reviewers.map((reviewer) => reviewer.id) ?? [];
  const savedManual = data?.reviewers.filter((reviewer) => !reviewer.auto_assign).map((reviewer) => reviewer.id) ?? [];
  const manualInPool = manualOnly.filter((id) => pool.includes(id));
  const poolChanged = data !== undefined && (autoAssign !== data.auto_assign ||
    pool.length !== savedPool.length || pool.some((id, index) => id !== savedPool[index]) ||
    manualInPool.length !== savedManual.length || manualInPool.some((id) => !savedManual.includes(id)));
  const poolNames = new Map((data?.candidates ?? []).map((person) => [person.id, person.name]));
  const decided = (data?.completed_jobs ?? 0) + (data?.jobs.length ?? 0);
  const step = !sample ? 1 : sample.pending > 0 ? 2 : 3;

  async function startDownload(ids: number[]): Promise<void> {
    if (!data || !ids.length) return;
    const status = await run("download", () => createDatasetExport(data.dataset_id, null, ids));
    if (status) setDownload(status);
  }
  async function mark(item: AcceptanceSampleItem, verdict: "passed" | "failed" | null, note = ""): Promise<void> {
    if (!sample || engagementId === null) return;
    if (verdict === "failed" && !note) {
      setFailing({ item, note: "" });
      return;
    }
    const updated = await run(`mark-${item.index}`, () => markAcceptanceSample(engagementId, sample.id, item.index, verdict, note));
    if (updated) storeSample(updated);
  }
  async function acceptAll(): Promise<void> {
    if (!sample || engagementId === null || !acceptable.length) return;
    const collected: AcceptanceResult[] = [];
    setResults([]);
    setProgress({ done: 0, total: acceptable.length });
    setBusy("accept");
    setError(null);
    try {
      for (let start = 0; start < acceptable.length; start += ACCEPT_CHUNK) {
        const chunk = acceptable.slice(start, start + ACCEPT_CHUNK);
        const response = await acceptSampleJobs(engagementId, sample.id, chunk);
        collected.push(...response.results);
        setProgress({ done: Math.min(acceptable.length, start + chunk.length), total: acceptable.length });
      }
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setResults(collected.filter((result) => !result.ok));
      setBusy(null);
      setProgress(null);
      await desk.refetch();
    }
  }

  if (!active.length) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Chưa có đợt giao nào đang thực hiện")} />;
  }

  const columns: TableColumnsType<AcceptanceJob> = [
    {
      title: translate("Job"),
      key: "job",
      render: (_, job) => <a href={`/tasks/${job.task_id}/jobs/${job.id}`} target="_blank"
        rel="noopener noreferrer">{`#${job.id}`}</a>,
      sorter: byJobId,
      defaultSortOrder: "ascend",
      sortDirections: ["ascend", "descend", "ascend"],
    },
    {
      title: translate("Ảnh"),
      dataIndex: "images",
      align: "right",
      render: (value: number) => count(value),
      sorter: (left, right) => left.images - right.images,
    },
    { title: translate("Người gán nhãn"), key: "annotator", render: (_, job) => name(job.annotator) },
    { title: translate("Người kiểm duyệt"), key: "validator", render: (_, job) => name(job.validator) },
    {
      title: translate("Người nghiệm thu"),
      key: "reviewer",
      render: (_, job) => (job.reviewer === null ? <Tag>{translate("Chưa chia")}</Tag> : name(job.reviewer)),
    },
    {
      title: translate("Vào nghiệm thu"),
      dataIndex: "updated",
      sorter: (left, right) => left.updated.localeCompare(right.updated),
      render: (value: string) => new Date(value).toLocaleString(intlLocale, { dateStyle: "short", timeStyle: "short" }),
    },
    {
      title: "",
      key: "download",
      align: "right",
      render: (_, job) => <Button size="small" icon={<DownloadOutlined />}
        aria-label={formatMessage("Tải job #{0}", [String(job.id)])} disabled={busy !== null || download !== null}
        onClick={() => { void startDownload([job.id]); }} />,
    },
  ];
  const history = filter === "accepted" || filter === "returned" ? filter : null;
  const selectable = filter === "mine" || data?.superuser;

  return <div className="acceptance-desk" data-testid="acceptance-desk">
    <div className="partner-search-toolbar">
      <Select className="acceptance-engagement" value={engagementId ?? undefined} onChange={onChoose}
        aria-label={translate("Đợt giao")}
        options={active.map((item) => ({ value: item.id, label: `${item.dataset_name} · ${item.partner_name}` }))} />
      <Button icon={<ReloadOutlined />} loading={desk.isFetching} onClick={() => {
        void desk.refetch();
        void client.invalidateQueries({ queryKey: ["acceptance-accepted", engagementId] });
        void client.invalidateQueries({ queryKey: ["acceptance-returned", engagementId] });
      }}>{translate("Làm mới")}</Button>
    </div>
    {(error || desk.error) && <Alert type="error" showIcon closable message={error ?? errorText(desk.error)} onClose={() => setError(null)} />}
    {download && data && (
      <ExportStatus datasetId={data.dataset_id} initial={download} onClose={() => setDownload(null)} />
    )}
    {data && <>
      <section className="acceptance-summary" aria-label={translate("Tổng quan nghiệm thu")} role="status">
        <div className="acceptance-metrics">
          <div className="acceptance-metric">
            <span>{translate("Chờ nghiệm thu")}</span>
            <strong>{count(data.jobs.length)}</strong>
            <small>{formatMessage("{0} ảnh", [count(waitingImages)])}</small>
          </div>
          <div className="acceptance-metric" data-tone="mine">
            <span>{translate("Của tôi")}</span>
            <strong>{count(mine.length)}</strong>
            <small>{formatMessage("{0} ảnh", [count(mineImages)])}</small>
          </div>
          <div className="acceptance-metric" data-tone={data.unassigned_jobs ? "warning" : undefined}>
            <span>{translate("Chưa chia")}</span>
            <strong>{count(data.unassigned_jobs)}</strong>
            <small>{data.unassigned_jobs ? translate("job chưa có người nghiệm thu") : translate("đã chia hết")}</small>
          </div>
          <div className="acceptance-metric" data-tone="success">
            <span>{translate("Đã nghiệm thu")}</span>
            <strong>{count(data.completed_jobs)}</strong>
            <small>{formatMessage("{0}% số job", [decided ? String(Math.floor((data.completed_jobs / decided) * 100)) : "0"])}</small>
          </div>
        </div>
        <Progress percent={decided ? (data.completed_jobs / decided) * 100 : 0} showInfo={false} size="small"
          strokeColor="var(--color-success)" aria-label={translate("Tiến độ nghiệm thu")} />
      </section>

      <section className="acceptance-panel">
        <header>
          <div><h2>{translate("Nhóm nghiệm thu")}</h2>
            <p className="acceptance-muted">{translate("Mỗi người chỉ nghiệm thu hoặc trả job mình đang giữ.")}</p></div>
          {data.can_manage && <Space wrap className="acceptance-panel-actions">
            <Tag className="acceptance-auto-tag" color={data.auto_assign ? "success" : undefined}>
              {data.auto_assign ? translate("Tự chia job mới: bật") : translate("Tự chia job mới: tắt")}</Tag>
            <Button icon={<MailOutlined />} disabled={!data.reviewers.length} onClick={() => setMailing(true)}>
              {translate("Gửi hướng dẫn")}</Button>
            <Button icon={<EditOutlined />} type={editingPool ? "primary" : "default"} ghost={editingPool}
              aria-expanded={editingPool} onClick={() => setEditingPool(!editingPool)}>{translate("Sửa nhóm")}</Button>
          </Space>}
        </header>
        {data.can_manage && editingPool && <div className="acceptance-pool">
          <Select mode="multiple" className="acceptance-pool-select" value={pool} onChange={setPool} optionFilterProp="label"
            popupMatchSelectWidth={false} allowClear
            aria-label={translate("Chọn người nghiệm thu")} placeholder={translate("Chọn người nghiệm thu")}
            options={data.candidates.map((person) => ({
              value: person.id,
              label: person.role === "editor" ? formatMessage("{0} (quyền sửa dataset)", [person.name]) : person.name,
            }))} />
          {pool.length > 0 && <fieldset className="acceptance-manual">
            <legend>{translate("Chỉ nhận job được chuyển tay")}</legend>
            <p>{translate("Người được chọn không nhận job tự chia hay \"Chia đều\"; họ chỉ có job khi bạn chuyển cho họ.")}</p>
            <Checkbox.Group value={manualInPool} onChange={(value) => setManualOnly(value as number[])}
              options={pool.map((id) => ({ value: id, label: poolNames.get(id) ?? `#${id}` }))} />
          </fieldset>}
          <div className="acceptance-pool-footer">
            <Space><Switch checked={autoAssign} onChange={setAutoAssign} id="acceptance-auto" />
              <label htmlFor="acceptance-auto">{translate("Tự chia job mới vào nghiệm thu")}</label></Space>
            <Space>
              <Button onClick={() => {
                setPool(savedPool);
                setAutoAssign(data.auto_assign);
                setManualOnly(savedManual);
                setEditingPool(false);
              }}>{translate("Huỷ")}</Button>
              <Button type="primary" disabled={!poolChanged} loading={busy === "pool"} onClick={() => {
                void run("pool", () => saveAcceptancePool(data.engagement_id, pool, autoAssign, manualInPool)).then((value) => {
                  if (value) { store(value); setEditingPool(false); }
                });
              }}>{translate("Lưu")}</Button>
            </Space>
          </div>
        </div>}
        {data.reviewers.length > 0 ? <div className="acceptance-load-scroll"><table className="acceptance-load">
          <thead><tr><th scope="col">{translate("Người nghiệm thu")}</th><th scope="col">{translate("Ảnh đang giữ")}</th>
            <th scope="col">{translate("Job đang giữ")}</th><th scope="col">{translate("Đã nghiệm thu")}</th>
            {mode === "counts" && <th scope="col">{translate("Nhận thêm")}</th>}</tr></thead>
          <tbody>{data.reviewers.map((reviewer) => <tr key={reviewer.id} data-me={reviewer.id === data.me || undefined}>
            <th scope="row"><span className="acceptance-person">
              <span className="acceptance-person-name">{reviewer.name}</span>
              {reviewer.id === data.me && <Tag className="acceptance-me" color="red">{translate("Bạn")}</Tag>}
              {reviewer.role === "editor" && <Tag>{translate("Quyền sửa dataset")}</Tag>}
              {!reviewer.auto_assign && <Tag>{translate("Chỉ nhận job chuyển tay")}</Tag>}
            </span></th>
            <td><span className="acceptance-share">
              <span className="acceptance-share-bar" aria-hidden="true">
                <span style={{ width: `${(reviewer.open_images / heaviest) * 100}%` }} /></span>
              {count(reviewer.open_images)}</span></td>
            <td>{count(reviewer.open_jobs)}</td>
            <td>{count(reviewer.completed_jobs)}</td>
            {mode === "counts" && <td><InputNumber min={0} max={data.unassigned_jobs} value={shares[reviewer.id] ?? 0}
              aria-label={formatMessage("Số job giao thêm cho {0}", [reviewer.name])}
              onChange={(value) => setShares({ ...shares, [reviewer.id]: Number(value ?? 0) })} /></td>}
          </tr>)}</tbody>
        </table></div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={data.can_manage ?
          translate("Chưa có ai trong nhóm nghiệm thu. Bấm \"Sửa nhóm\" để thêm.") :
          translate("Chưa có ai trong nhóm nghiệm thu")} />}
        {data.can_manage && data.unassigned_jobs > 0 && <div className="acceptance-distribute">
          <span><strong>{count(data.unassigned_jobs)}</strong>{` ${translate("job đang chờ chia")}`}</span>
          <Radio.Group value={mode} onChange={(event) => setMode(event.target.value)} optionType="button" options={[
            { value: "equal", label: translate("Chia đều") }, { value: "counts", label: translate("Ngẫu nhiên theo số lượng") },
          ]} />
          <Button type="primary" disabled={!data.reviewers.length ||
            (mode === "counts" && (shareTotal === 0 || shareTotal > data.unassigned_jobs))}
          loading={busy === "distribute"} onClick={() => {
            void run("distribute", () => distributeAcceptance(data.engagement_id, mode, Object.entries(shares)
              .map(([user, share]) => ({ user_id: Number(user), jobs: share }))))
              .then((value) => { if (value) { store(value); setShares({}); } });
          }}>{mode === "equal" ? formatMessage("Chia {0} job", [count(data.unassigned_jobs)]) :
              formatMessage("Chia {0} job", [count(shareTotal)])}</Button>
        </div>}
      </section>

      <section className="acceptance-panel">
        <header>
          <div><h2>{translate("Mẫu kiểm tra")}</h2>
            <p className="acceptance-muted">{translate("Lấy ngẫu nhiên ảnh trong các job của bạn; mọi ảnh mẫu đạt thì nghiệm thu cả lô.")}</p></div>
        </header>
        <ol className="acceptance-steps" aria-label={translate("Các bước nghiệm thu")}>
          {[translate("Lấy mẫu"), translate("Đánh dấu Đạt hoặc Lỗi từng ảnh"), translate("Nghiệm thu hoặc trả job")]
            .map((label, index) => <li key={label} data-state={index + 1 < step ? "done" : index + 1 === step ? "current" : undefined}
              aria-current={index + 1 === step ? "step" : undefined}>
              <span className="acceptance-step-index">{index + 1 < step ? <CheckOutlined /> : index + 1}</span>{label}</li>)}
        </ol>
        {!sample ? <div className="acceptance-sample-form">
          <label className="acceptance-field"><span>{translate("Tỉ lệ ảnh mẫu (%)")}</span>
            <InputNumber min={0.1} max={100} step={1} value={percent}
              onChange={(value) => setPercent(Number(value ?? 5))}
              aria-label={translate("Tỉ lệ ảnh mẫu (%)")} /></label>
          <label className="acceptance-field"><span>{translate("Tối thiểu")}</span>
            <InputNumber min={1} max={2000} value={minimum} onChange={(value) => setMinimum(Number(value ?? 1))}
              aria-label={translate("Số ảnh mẫu tối thiểu")} /></label>
          <Button type="primary" disabled={!inPool || (!mine.length)} loading={busy === "sample"} onClick={() => {
            const ids = filter === "mine" && selected.length ? selected : null;
            void run("sample", () => createAcceptanceSample(data.engagement_id, ids, percent, minimum)).then((value) => value && store(value));
          }}>{filter === "mine" && selected.length ? formatMessage("Lấy mẫu từ {0} job đã chọn", [count(selected.length)]) :
              formatMessage("Lấy mẫu từ {0} job của tôi", [count(mine.length)])}</Button>
          <span className="acceptance-muted">{!inPool ? translate("Bạn chưa ở nhóm nghiệm thu của đợt này.") :
            !mine.length ? translate("Bạn chưa giữ job nào.") :
              formatMessage("Khoảng {0} / {1} ảnh sẽ được lấy mẫu", [count(sampleSize), count(sampleImages)])}</span>
        </div> : <>
          <div className="acceptance-sample-summary">
            <span>{formatMessage("{0} job · {1} ảnh mẫu", [count(sample.jobs.length), count(sample.items.length)])}</span>
            <Tag color="success">{formatMessage("{0} đạt", [count(sample.passed)])}</Tag>
            <Tag color="error">{formatMessage("{0} lỗi", [count(sample.failed)])}</Tag>
            <Tag>{formatMessage("{0} chưa xem", [count(sample.pending)])}</Tag>
            <Space wrap className="acceptance-sample-buttons">
              <Button disabled={busy !== null} onClick={() => {
                Modal.confirm({
                  title: translate("Huỷ mẫu này?"),
                  content: translate("Các đánh giá trên ảnh mẫu sẽ bị bỏ."),
                  onOk: () => run("cancel", () => cancelAcceptanceSample(data.engagement_id, sample.id)).then((value) => value && store(value)),
                });
              }}>{translate("Huỷ mẫu")}</Button>
              <Button type="primary" disabled={sample.pending > 0 || !acceptable.length || busy !== null}
                loading={busy === "accept"} onClick={() => { void acceptAll(); }}>
                {formatMessage("Nghiệm thu {0} job", [count(acceptable.length)])}</Button>
            </Space>
          </div>
          <Progress percent={sample.items.length ? ((sample.passed + sample.failed) / sample.items.length) * 100 : 0}
            success={{ percent: sample.items.length ? (sample.passed / sample.items.length) * 100 : 0, strokeColor: "var(--color-success)" }}
            strokeColor="var(--color-destructive)" showInfo={false} size="small" aria-label={translate("Tiến độ xem ảnh mẫu")} />
          {progress && <Progress percent={Math.round((progress.done / progress.total) * 100)}
            format={() => `${progress.done}/${progress.total}`} />}
          {results.length > 0 && <Alert type="warning" showIcon message={formatMessage("{0} job chưa nghiệm thu được", [count(results.length)])}
            description={<ul className="acceptance-errors">{results.map((result) => <li key={result.job}>{`#${result.job}: ${result.error}`}</li>)}</ul>} />}
          {returnable.length > 0 && <Alert type="error" showIcon message={translate("Job có ảnh mẫu lỗi")}
            description={<Space wrap>{returnable.map((job) => <Button key={job} size="small" icon={<RollbackOutlined />}
              loading={busy === `return-${job}`} disabled={busy !== null} onClick={() => {
                void run(`return-${job}`, () => returnSampleJob(data.engagement_id, sample.id, job)).then(async (value) => {
                  if (value) { storeSample(value); await desk.refetch(); }
                });
              }}>{formatMessage("Trả #{0} về cho đối tác", [String(job)])}</Button>)}</Space>} />}
          <ul className="acceptance-sample-grid">{sample.items.map((item) => <SampleCard key={item.index} item={item}
            name={name(item.annotator)} busy={busy !== null}
            onMark={(value, verdict) => { void mark(value, verdict); }} />)}</ul>
        </>}
      </section>

      <section className="acceptance-panel">
        <header><div><h2>{translate(history ? listTitle[history] : "Job chờ nghiệm thu")}</h2></div></header>
        <div className="acceptance-job-toolbar">
          <Space wrap>
            <Input.Search className="acceptance-job-search" data-testid="acceptance-job-search" allowClear
              inputMode="numeric" aria-label={translate("Tìm job")} placeholder={translate("Mã job, vd 1493, 1443")}
              value={search} onChange={(event) => setSearch(event.target.value)} />
            <Segmented<Filter> value={filter} onChange={setFilter} options={[
              { value: "mine", label: formatMessage("Của tôi ({0})", [count(mine.length)]) },
              { value: "all", label: formatMessage("Tất cả ({0})", [count(data.jobs.length)]) },
              { value: "unassigned", label: formatMessage("Chưa chia ({0})", [count(data.unassigned_jobs)]) },
              { value: "accepted", label: formatMessage("Đã nghiệm thu ({0})", [count(data.completed_jobs)]) },
              { value: "returned", label: formatMessage("Đã trả về ({0})", [count(data.returned_jobs)]) },
            ]} />
          </Space>
          {history === null && <Space wrap>
            {selectable && selected.length > 0 && <span className="acceptance-muted" role="status">
              {formatMessage("Đã chọn {0} job", [count(selected.length)])}</span>}
            <Select className="acceptance-target" value={target ?? undefined} onChange={setTarget} allowClear
              placeholder={translate("Chuyển cho…")} aria-label={translate("Chuyển cho…")}
              options={data.reviewers.filter((reviewer) => reviewer.id !== data.me || data.superuser)
                .map((reviewer) => ({ value: reviewer.id, label: reviewer.name }))} />
            <Button icon={<SwapOutlined />} disabled={!selected.length || target === null || busy !== null}
              loading={busy === "transfer"} onClick={() => {
                void run("transfer", () => transferAcceptanceJobs(data.engagement_id, selected, target!))
                  .then((value) => { if (value) { store(value); setSelected([]); } });
              }}>{selected.length ? formatMessage("Chuyển {0} job", [count(selected.length)]) : translate("Chuyển job")}</Button>
            <Button icon={<DownloadOutlined />} disabled={!selected.length || busy !== null || download !== null}
              onClick={() => { void startDownload(selected); }}>
              {selected.length ? formatMessage("Tải {0} job đã chọn", [count(selected.length)]) :
                translate("Tải job đã chọn")}</Button>
            <Button icon={<DownloadOutlined />} disabled={!mine.length || busy !== null || download !== null}
              onClick={() => { void startDownload(mine.map((job) => job.id)); }}>{formatMessage("Tải toàn bộ {0} job của tôi", [count(mine.length)])}</Button>
          </Space>}
        </div>
        {history === "accepted" && <AcceptedJobs engagementId={data.engagement_id} search={search} />}
        {history === "returned" && <ReturnedJobs engagementId={data.engagement_id} search={search} />}
        {history === null && <Table<AcceptanceJob> rowKey="id" size="small" dataSource={jobs} columns={columns}
          loading={desk.isLoading} scroll={{ x: "max-content" }}
          rowSelection={selectable ?
            { selectedRowKeys: selected, onChange: (keys) => setSelected(keys.map(Number)) } : undefined}
          pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Không có job")} /> }} />}
      </section>
      {data.can_manage && <AcceptanceGuideMail desk={data} open={mailing} onClose={() => setMailing(false)} />}
    </>}
    <Modal open={failing !== null} title={failing ? formatMessage("Ảnh {0} của job #{1} lỗi gì?", [String(failing.item.frame),
      String(failing.item.job)]) : ""} okText={translate("Đánh dấu lỗi")} okButtonProps={{ disabled: !failing?.note.trim() }}
    onCancel={() => setFailing(null)} onOk={() => {
      const current = failing;
      setFailing(null);
      if (current) void mark(current.item, "failed", current.note.trim());
    }}>
      <Input.TextArea autoFocus rows={3} maxLength={2000} value={failing?.note ?? ""}
        aria-label={translate("Mô tả lỗi")} placeholder={translate("Mô tả lỗi để người kiểm duyệt sửa")}
        onChange={(event) => failing && setFailing({ ...failing, note: event.target.value })} />
    </Modal>
  </div>;
}
