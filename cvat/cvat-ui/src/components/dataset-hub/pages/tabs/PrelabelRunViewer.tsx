import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import { useQuery } from "@tanstack/react-query";
import { useState, type CSSProperties } from "react";
import {
  Button, Modal, Segmented, Spin, Table, Tag, Typography,
} from "antd";
import { getImageUrl, getPrelabelResult, getPrelabelResults } from "../../api/client";
import type { PrelabelResultItem, PrelabelRunResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import OperationError from "../../components/OperationError";
import InferCanvas, { NO_SELECTION, useSideWidth, type Selection } from "../InferCanvas";
import InferBlocks from "../InferBlocks";
import "components/common/annotation-view-switch.scss";
import "../infer.css";
import "./prelabel-live.css";

function ResultPreview({ run, item, onClose }: {
  run: PrelabelRunResponse; item: PrelabelResultItem; onClose: () => void;
}): React.JSX.Element {
  const user = useCurrentUser();
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const [raw, setRaw] = useState(false);
  const [width, startResize] = useSideWidth("dh-prelabel-result-side", 440);
  const result = useQuery({
    queryKey: ["dataset", user?.user_id, run.dataset_id, "prelabel-result", run.run_id, item.content_sha256],
    queryFn: ({ signal }) => getPrelabelResult(run.run_id, item.content_sha256, signal),
    staleTime: Infinity,
  });
  const image = useQuery({
    queryKey: ["prelabel-image", user?.user_id, item.content_sha256],
    queryFn: ({ signal }) => getImageUrl(item.content_sha256, signal),
    staleTime: 60_000,
  });
  function select(from: Selection["from"], index: number | null): void {
    setSelection((previous) => ({ index, from, seq: previous.seq + 1 }));
  }
  const error = result.error ?? image.error;
  return <Modal open getContainer={false} width="min(1440px, 96vw)" footer={null} title={item.original_name}
    onCancel={onClose} className="hub-prelabel-result-modal" data-testid="prelabel-result-preview">
    {error ? <OperationError title={translate("Không xem được kết quả Prelabel")} error={error}
      context={`run_id=${run.run_id}\ncontent_sha256=${item.content_sha256}`} testId="prelabel-result-error" /> :
      result.data && image.data ? <div className="infer-playground hub-prelabel-live-preview"
        style={{ "--infer-side": `${width}px` } as CSSProperties}>
        <InferCanvas url={image.data.url} alt={item.original_name} regions={result.data.regions}
          selection={selection} onSelect={(index) => select("canvas", index)} />
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label={translate("Đổi độ rộng nhãn")}
          onPointerDown={startResize} />
        <aside className="infer-side">
          <div className="infer-inspector-head"><strong>{result.data.regions.length}{` ${translate("nhãn")}`}</strong>
            <Segmented className="cvat-annotation-view-switch" data-testid="prelabel-result-view" size="small" value={raw ? "raw" : "rendered"}
              aria-label={translate("Cách hiển thị nhãn")} options={[
                { value: "rendered", label: <span data-testid="prelabel-result-rendered">{translate("Hiển thị")}</span> },
                { value: "raw", label: <span data-testid="prelabel-result-raw">{translate("Raw")}</span> },
              ]}
              onChange={(value) => setRaw(value === "raw")} /></div>
          <InferBlocks regions={result.data.regions} selection={selection} onSelect={(index) => select("list", index)} raw={raw} />
        </aside>
      </div> : <Spin />}
  </Modal>;
}

export default function PrelabelRunViewer({ run }: { run: PrelabelRunResponse }): React.JSX.Element {
  const user = useCurrentUser();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<PrelabelResultItem | null>(null);
  const active = ["pending", "running", "paused", "merging"].includes(run.status);
  const results = useQuery({
    queryKey: ["dataset", user?.user_id, run.dataset_id, "prelabel-results", run.run_id, page],
    queryFn: ({ signal }) => getPrelabelResults(run.run_id, 50, (page - 1) * 50, signal),
    refetchInterval: active ? 3000 : false,
  });
  return <div className="hub-prelabel-live" data-testid="prelabel-live-results">
    <div className="hub-prelabel-live-status" role="status">
      <Tag color={active ? "processing" : "default"}>{run.status === "paused" ? translate("Prelabel tạm dừng") : active ? translate("Prelabel đang xử lý") : translate("Kết quả Prelabel")}</Tag>
      <span data-testid="prelabel-live-count">{results.data?.total ?? run.n_done}/{run.n_total}{` ${translate("ảnh đã có kết quả")}`}</span>
      {run.n_failed > 0 && <Tag color="error">{run.n_failed}{` ${translate("ảnh lỗi")}`}</Tag>}
      {run.endpoint_config && <span>{run.endpoint_config.max_tokens.toLocaleString(intlLocale)} token</span>}
    </div>
    {results.error ? <OperationError title={translate("Không tải được ảnh đã Prelabel")} error={results.error}
      context={`run_id=${run.run_id}`} testId="prelabel-results-error" /> :
      <Table<PrelabelResultItem> size="small" rowKey="content_sha256" dataSource={results.data?.items ?? []}
        loading={results.isPending} scroll={{ x: 600 }}
        locale={{ emptyText: <span data-testid="prelabel-results-empty">{translate("Chưa có ảnh Prelabel thành công.")}</span> }}
        pagination={{
          current: page,
          pageSize: 50,
          total: results.data?.total ?? 0,
          showSizeChanger: false,
          hideOnSinglePage: true,
          onChange: setPage,
          itemRender: (number, type, element) => (type === "page" ? <span data-testid={`prelabel-results-page-${number}`}>{element}</span> : element),
        }}
        columns={[
          {
            title: translate("Ảnh đã Prelabel"),
            dataIndex: "original_name",
            render: (name: string, entry) => <div>
              <Button type="link" data-testid={`prelabel-result-open-${entry.content_sha256}`} onClick={() => setSelected(entry)}>{name}</Button>
              <Typography.Text type="secondary" code>{entry.content_sha256.slice(0, 12)}</Typography.Text>
            </div>,
          },
          { title: translate("Kích thước"), render: (_, entry) => (entry.width && entry.height ? `${entry.width} × ${entry.height}` : "—") },
          { title: translate("Hoàn thành"), dataIndex: "completed_at", render: (time: string | null) => (time ? new Date(time).toLocaleString(intlLocale) : "—") },
        ]} />}
    {selected && <ResultPreview key={selected.content_sha256} run={run} item={selected}
      onClose={() => setSelected(null)} />}
  </div>;
}
