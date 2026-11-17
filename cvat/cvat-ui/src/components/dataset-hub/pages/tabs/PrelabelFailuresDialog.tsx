import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import {
  Button, Modal, Select, Table, Typography,
} from "antd";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getPrelabelFailures } from "../../api/client";
import type { PrelabelFailure, PrelabelRunResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import OperationError from "../../components/OperationError";
import "./prelabel-failures.css";

const PAGE_SIZE = 50;

export default function PrelabelFailuresDialog({
  datasetId, runs, initialRunId, onClose, onRetry,
}: {
  datasetId: string; runs: PrelabelRunResponse[]; initialRunId: string; onClose: () => void;
  onRetry: (run: PrelabelRunResponse) => void;
}): React.JSX.Element {
  const user = useCurrentUser();
  const [selection, setSelection] = useState({ runId: initialRunId, page: 1 });
  const run = runs.find((entry) => entry.run_id === selection.runId);
  const failures = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "prelabel-failures", selection.runId, selection.page],
    queryFn: ({ signal }) => getPrelabelFailures(selection.runId, PAGE_SIZE, (selection.page - 1) * PAGE_SIZE, signal),
    refetchInterval: run && ["pending", "running", "paused", "merging"].includes(run.status) ? 3000 : false,
  });
  return <Modal open getContainer={false} title={translate("Ảnh Prelabel lỗi")} footer={null} width={1040} onCancel={onClose}
    className="hub-prelabel-failures" data-testid="prelabel-failures-dialog">
    <label className="hub-prelabel-failures-run">{translate("Lần chạy")}<Select data-testid="prelabel-failures-run" aria-label={translate("Lần chạy Prelabel")} value={selection.runId}
      options={runs.map((entry) => ({
        value: entry.run_id,
        label: <span data-testid={`prelabel-failures-run-${entry.run_id}`}>
          {new Date(entry.created_at).toLocaleString(intlLocale)} · {entry.run_id.slice(0, 8)} · {entry.n_failed}{` ${translate("ảnh lỗi")}`}</span>,
      }))}
      onChange={(runId: string) => setSelection({ runId, page: 1 })} />
    </label>
    {run && user?.is_admin && run.n_failed > 0 && ["done", "failed"].includes(run.status) &&
      <Button data-testid="prelabel-retry-open" disabled={runs.some((entry) => ["pending", "running", "paused", "merging"].includes(entry.status))}
        onClick={() => onRetry(run)}>{translate("Thử lại ảnh lỗi · Chỉnh tham số")}</Button>}
    {failures.error && <OperationError title={translate("Không tải được ảnh Prelabel lỗi")} error={failures.error}
      context={`dataset_id=${datasetId}\nrun_id=${selection.runId}`} testId="prelabel-failures-error" />}
    {!failures.error && <Table<PrelabelFailure> rowKey="content_sha256" size="small" scroll={{ x: 720, y: "55vh" }}
      loading={failures.isFetching} dataSource={failures.data?.items ?? []}
      onRow={(entry) => ({ className: "hub-prelabel-failure", "data-testid": `prelabel-failure-${entry.content_sha256}` })}
      locale={{ emptyText: <span data-testid="prelabel-failures-empty">{translate("Không có ảnh lỗi trong lần chạy này")}</span> }}
      pagination={{
        current: selection.page,
        pageSize: PAGE_SIZE,
        total: failures.data?.total ?? 0,
        showSizeChanger: false,
        hideOnSinglePage: true,
        itemRender: (page, type, element) => (type === "page" ?
          <span data-testid={`prelabel-failures-page-${page}`}>{element}</span> : element),
        onChange: (page) => setSelection({ ...selection, page }),
      }}
      columns={[
        {
          title: translate("Ảnh"),
          dataIndex: "original_name",
          width: 230,
          render: (name: string, entry) => <div>
            <strong>{name}</strong><Typography.Text type="secondary" code copyable={{ text: entry.content_sha256 }}>
              {entry.content_sha256.slice(0, 12)}</Typography.Text></div>,
        },
        {
          title: translate("Nguyên nhân"),
          dataIndex: "error_msg",
          render: (message: string | null) => (message ?
            <Typography.Paragraph copyable>{message}</Typography.Paragraph> :
            <span>{translate("Không có thông báo lỗi được lưu cho ảnh này.")}</span>),
        },
        { title: translate("Lượt thử"), dataIndex: "retry_count", width: 85 },
        {
          title: translate("Thời điểm lỗi"),
          dataIndex: "failed_at",
          width: 155,
          render: (time: string | null) => (time ?
            new Date(time).toLocaleString(intlLocale) : "—"),
        },
      ]} />}
  </Modal>;
}
