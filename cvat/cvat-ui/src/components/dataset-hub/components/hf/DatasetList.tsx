import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import {
  Skeleton, Table, Tag, Typography,
} from "antd";
import { Link } from "react-router-dom";
import type { DatasetCatalogItem } from "../../api/types";
import { READINESS_BY_KEY } from "../../vocab";

import DatasetCoverage, { taskLabel } from "./DatasetCoverage";

export default function DatasetList({ datasets }: { datasets: DatasetCatalogItem[] }): JSX.Element {
  return <Table<DatasetCatalogItem> className="catalog-table" size="small" rowKey="dataset_id" dataSource={datasets} pagination={false}
    scroll={{ x: 950 }} columns={[
      {
        title: translate("Dataset"),
        dataIndex: "pretty_name",
        key: "name",
        sorter: (a, b) => a.pretty_name.localeCompare(b.pretty_name),
        render: (_, row) => <div className="catalog-dataset-name"><Link to={`/datasets/${encodeURIComponent(row.dataset_id)}`} data-testid={`dataset-open-${row.dataset_id}`}>{row.pretty_name}</Link>
          <div className="catalog-task-badges"><span className="catalog-owner">{row.owner}</span>{row.task_coverage.map((task) => <Tag key={task.task} title={task.label} data-testid={`dataset-task-${row.dataset_id}-${task.task}`}>{taskLabel(task)}</Tag>)}
            {!row.task_coverage.length && <Typography.Text type="secondary">{translate("Chưa chọn task")}</Typography.Text>}</div></div>,
      },
      {
        title: translate("Trạng thái"), dataIndex: "readiness", key: "readiness", width: 120, render: (value: DatasetCatalogItem["readiness"]) => <Tag color={READINESS_BY_KEY.get(value)?.color}>{READINESS_BY_KEY.get(value)?.label ?? value}</Tag>,
      },
      {
        title: translate("Ảnh"), dataIndex: "n_assets", key: "assets", width: 100, align: "right", sorter: (a, b) => a.n_assets - b.n_assets, render: (value: number) => value.toLocaleString(intlLocale),
      },
      {
        title: translate("Độ phủ nhãn"), key: "coverage", width: 250, render: (_, row) => <DatasetCoverage dataset={row} />,
      },
      {
        title: translate("Version"), dataIndex: "n_frozen_versions", key: "versions", width: 85, align: "right",
      },
      {
        title: translate("Cập nhật"),
        dataIndex: "updated_at",
        key: "updated",
        width: 150,
        defaultSortOrder: "descend",
        sorter: (a, b) => a.updated_at.localeCompare(b.updated_at),
        render: (value: string) => <span className="catalog-updated">{new Date(value).toLocaleString(intlLocale, {
          day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
        })}</span>,
      },
    ]} />;
}

export function DatasetListSkeleton({ rows }: { rows?: number }): React.JSX.Element {
  return <Skeleton active paragraph={{ rows: rows ?? 6 }} />;
}
