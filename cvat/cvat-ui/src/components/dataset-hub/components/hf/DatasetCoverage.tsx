import {
  Button, Popover, Progress, Typography,
} from "antd";
import type { DatasetCatalogItem, DatasetTaskCoverage } from "../../api/types";
import { labelCoverage } from "../../vocab";

export function taskLabel(task: DatasetTaskCoverage): string {
  return task.task === "key-information-extraction" ? "KIE" : task.label;
}

export default function DatasetCoverage({ dataset }: { dataset: DatasetCatalogItem }): JSX.Element {
  return <div className="catalog-task-coverage">
    {dataset.task_coverage.filter((task) => task.n_labeled_assets !== null).map((task) => <div key={task.task}
      data-testid={`dataset-coverage-${dataset.dataset_id}-${task.task}`}>
      {task.n_labeled_assets !== null && <>
        <div className="catalog-coverage-heading">{dataset.task_coverage.length > 1 && <span title={task.label}>{
          taskLabel(task)}</span>}<small>{task.n_labeled_assets.toLocaleString("vi-VN")}/{
          dataset.n_assets.toLocaleString("vi-VN")} ảnh</small></div>
        <Progress aria-label={`Độ phủ nhãn ${taskLabel(task)}`} percent={labelCoverage(task.n_labeled_assets,
          dataset.n_assets)} size="small" strokeColor="var(--color-success)" format={(percent) => `${percent}%`} />
      </>}
    </div>)}
    {!dataset.task_coverage.length && <Typography.Text type="secondary">Chưa chọn task</Typography.Text>}
    {dataset.task_coverage_state === "failed" && <Popover trigger="click" title="Không tính được độ phủ nhãn"
      content={<div className="catalog-coverage-error" role="alert">{dataset.task_coverage_error}</div>}>
      <Button type="text" danger size="small" data-testid={`dataset-coverage-error-${dataset.dataset_id}`}
      >Lỗi thống kê · Chi tiết</Button>
    </Popover>}
    {dataset.task_coverage_state === "pending" && <Typography.Text type="secondary">Đang thống kê</Typography.Text>}
    {dataset.task_coverage_state === "updating" && <Typography.Text type="secondary">Đang cập nhật</Typography.Text>}
  </div>;
}
