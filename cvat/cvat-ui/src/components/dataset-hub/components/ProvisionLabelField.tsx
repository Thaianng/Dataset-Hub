import { formatMessage, translate } from "i18n";
import { Form, Select } from "antd";
import type { ProvisionLabelOptions } from "../api/client";

export default function ProvisionLabelField({ task, options, testId }: {
  task: string | undefined; options: ProvisionLabelOptions; testId: string;
}): JSX.Element {
  const builtin = task ? options.builtin_labels[task] : [];
  if (!builtin) throw new Error(formatMessage("Unsupported annotation task: {0}", [String(task)]));
  const available = [...new Set([...options.configured_labels, ...builtin])];
  const required = !!task && available.length === 0 && !options.has_annotation_sources;
  return <Form.Item name="labels" label={translate("Lớp nhãn")} dependencies={["task"]} data-testid={`${testId}-field`}
    extra={required ? translate("Nhập tên lớp rồi nhấn Enter hoặc dấu phẩy.") :
      available.length ? formatMessage("Đã có: {0}{1}", [String(available.slice(0, 5).join(", ")), String(available.length > 5 ? "…" : "")]) :
        translate("Tự lấy các lớp từ bộ nhãn đã tải lên; có thể khai báo thêm.")}
    rules={[{
      required, type: "array", min: required ? 1 : 0, message: translate("Khai báo ít nhất một lớp nhãn để bắt đầu gán nhãn."),
    }]}>
    <Select mode="tags" data-testid={testId} disabled={!task} tokenSeparators={[","]}
      placeholder={translate("Ví dụ: Table, Paragraph")} options={available.map((name) => ({ value: name, label: name }))} />
  </Form.Item>;
}
