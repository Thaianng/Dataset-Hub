import { Progress, Skeleton, Table, Tag, Typography } from "antd";
import { Link } from "react-router-dom";
import type { DatasetResponse } from "../../api/types";
import { READINESS_BY_KEY, labelCoverage } from "../../vocab";

export default function DatasetList({ datasets }: { datasets: DatasetResponse[] }) {
  return <Table<DatasetResponse> rowKey="dataset_id" dataSource={datasets} pagination={false}
    scroll={{ x: 850 }} columns={[
      { title: "Dataset", dataIndex: "pretty_name", key: "name", sorter: (a, b) => a.pretty_name.localeCompare(b.pretty_name),
        render: (_, row) => <Link to={`/datasets/${encodeURIComponent(row.dataset_id)}`} data-testid={`dataset-open-${row.dataset_id}`}><Typography.Text type="secondary">{row.owner}/</Typography.Text>{row.pretty_name}</Link> },
      { title: "Trạng thái", dataIndex: "readiness", key: "readiness", render: (value: DatasetResponse["readiness"]) => <Tag color={READINESS_BY_KEY.get(value)?.color}>{READINESS_BY_KEY.get(value)?.label ?? value}</Tag> },
      { title: "Ảnh", dataIndex: "n_assets", key: "assets", sorter: (a, b) => a.n_assets - b.n_assets },
      { title: "Độ phủ nhãn", key: "coverage", sorter: (a, b) => (a.n_assets - a.n_labeled_assets) - (b.n_assets - b.n_labeled_assets), render: (_, row) => <Progress percent={labelCoverage(row.n_labeled_assets, row.n_assets)} size="small" style={{ minWidth: 120 }} /> },
      { title: "Version", dataIndex: "n_frozen_versions", key: "versions" },
      { title: "Cập nhật", dataIndex: "updated_at", key: "updated", defaultSortOrder: "descend", sorter: (a, b) => a.updated_at.localeCompare(b.updated_at), render: (value: string) => new Date(value).toLocaleString("vi-VN") },
    ]} />;
}

export function DatasetListSkeleton({ rows }: { rows?: number }) {
  return <Skeleton active paragraph={{ rows: rows ?? 6 }} />;
}
