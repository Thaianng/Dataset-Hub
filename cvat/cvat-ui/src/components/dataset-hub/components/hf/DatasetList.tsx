import { Button, Popover, Progress, Skeleton, Table, Tag, Typography } from "antd";
import { Link } from "react-router-dom";
import type { DatasetCatalogItem } from "../../api/types";
import { READINESS_BY_KEY, labelCoverage } from "../../vocab";

export default function DatasetList({ datasets }: { datasets: DatasetCatalogItem[] }): JSX.Element {
  return <Table<DatasetCatalogItem> className="catalog-table" size="small" rowKey="dataset_id" dataSource={datasets} pagination={false}
    scroll={{ x: 950 }} columns={[
      { title: "Dataset", dataIndex: "pretty_name", key: "name", sorter: (a, b) => a.pretty_name.localeCompare(b.pretty_name),
        render: (_, row) => <div className="catalog-dataset-name"><Link to={`/datasets/${encodeURIComponent(row.dataset_id)}`} data-testid={`dataset-open-${row.dataset_id}`}>{row.pretty_name}</Link>
          <div className="catalog-task-badges"><span className="catalog-owner">{row.owner}</span>{row.task_coverage.map((task) => <Tag key={task.task} data-testid={`dataset-task-${row.dataset_id}-${task.task}`}>{task.label}</Tag>)}
            {!row.task_coverage.length && <Typography.Text type="secondary">Chưa chọn task</Typography.Text>}</div></div> },
      { title: "Trạng thái", dataIndex: "readiness", key: "readiness", width: 120, render: (value: DatasetCatalogItem["readiness"]) => <Tag color={READINESS_BY_KEY.get(value)?.color}>{READINESS_BY_KEY.get(value)?.label ?? value}</Tag> },
      { title: "Ảnh", dataIndex: "n_assets", key: "assets", width: 100, align: "right", sorter: (a, b) => a.n_assets - b.n_assets, render: (value: number) => value.toLocaleString("vi-VN") },
      { title: "Độ phủ nhãn", key: "coverage", width: 250, render: (_, row) => <div className="catalog-task-coverage">
        {row.task_coverage.filter((task) => task.n_labeled_assets !== null).map((task) => <div key={task.task} data-testid={`dataset-coverage-${row.dataset_id}-${task.task}`}>
          {task.n_labeled_assets !== null && <>
            <div className="catalog-coverage-heading">{row.task_coverage.length > 1 && <span>{task.label}</span>}<small>{task.n_labeled_assets.toLocaleString("vi-VN")}/{row.n_assets.toLocaleString("vi-VN")} ảnh</small></div>
            <Progress aria-label={`Độ phủ nhãn ${task.label}`} percent={labelCoverage(task.n_labeled_assets, row.n_assets)} size="small" strokeColor="var(--color-success)" format={(percent) => `${percent}%`} />
          </>}
        </div>)}
        {!row.task_coverage.length && <Typography.Text type="secondary">—</Typography.Text>}
        {row.task_coverage_state === "failed" && <Popover trigger="click" title="Không tính được độ phủ nhãn" content={<div className="catalog-coverage-error" role="alert">{row.task_coverage_error}</div>}>
          <Button type="text" danger size="small" data-testid={`dataset-coverage-error-${row.dataset_id}`}>Lỗi thống kê · Chi tiết</Button>
        </Popover>}
        {row.task_coverage_state === "pending" && <Typography.Text type="secondary">Đang thống kê</Typography.Text>}
        {row.task_coverage_state === "updating" && <Typography.Text type="secondary">Đang cập nhật</Typography.Text>}
      </div> },
      { title: "Version", dataIndex: "n_frozen_versions", key: "versions", width: 85, align: "right" },
      { title: "Cập nhật", dataIndex: "updated_at", key: "updated", width: 150, defaultSortOrder: "descend", sorter: (a, b) => a.updated_at.localeCompare(b.updated_at), render: (value: string) => <span className="catalog-updated">{new Date(value).toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })}</span> },
    ]} />;
}

export function DatasetListSkeleton({ rows }: { rows?: number }) {
  return <Skeleton active paragraph={{ rows: rows ?? 6 }} />;
}
