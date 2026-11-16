import { Form, Select } from "antd";
import type { ProvisionLabelOptions } from "../api/client";

export default function ProvisionLabelField({ task, options, testId }: {
  task: string | undefined; options: ProvisionLabelOptions; testId: string;
}): JSX.Element {
  const builtin = task ? options.builtin_labels[task] : [];
  if (!builtin) throw new Error(`Unsupported annotation task: ${task}`);
  const available = [...new Set([...options.configured_labels, ...builtin])];
  const required = !!task && available.length === 0 && !options.has_annotation_sources;
  return <Form.Item name="labels" label="Lớp nhãn" dependencies={["task"]} data-testid={`${testId}-field`}
    extra={required ? "Nhập tên lớp rồi nhấn Enter hoặc dấu phẩy." :
      available.length ? `Đã có: ${available.slice(0, 5).join(", ")}${available.length > 5 ? "…" : ""}` :
        "Tự lấy các lớp từ bộ nhãn đã tải lên; có thể khai báo thêm."}
    rules={[{
      required, type: "array", min: required ? 1 : 0, message: "Khai báo ít nhất một lớp nhãn để bắt đầu gán nhãn.",
    }]}>
    <Select mode="tags" data-testid={testId} disabled={!task} tokenSeparators={[","]}
      placeholder="Ví dụ: Table, Paragraph" options={available.map((name) => ({ value: name, label: name }))} />
  </Form.Item>;
}
