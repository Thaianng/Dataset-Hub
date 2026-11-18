import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { Tooltip } from "antd";
import type { InferResult } from "../api/client";

export default function InferTiming({ result }: { result: InferResult }): React.JSX.Element {
  const { timings } = result;
  const total = result.request_elapsed_ms ?? result.elapsed_ms;
  const seconds = (ms: number): string => `${(ms / 1000).toLocaleString(intlLocale, { maximumFractionDigits: 2 })} s`;
  return <Tooltip title={timings ? <div>
    {timings.queue_ms > 0 && <div>{`${translate("Chờ worker:")} `}{seconds(timings.queue_ms)}</div>}
    {result.client_prepare_ms !== undefined && <div>{`${translate("Chuẩn bị ảnh/PDF ở trình duyệt:")} `}{
      seconds(result.client_prepare_ms)}</div>}
    <div>{`${translate("Đọc S3:")} `}{seconds(timings.storage_ms)}</div>
    <div>{`${translate("Chuẩn bị ảnh:")} `}{seconds(timings.prepare_ms)}</div>
    <div>{`${translate("Gửi ảnh & chờ endpoint:")} `}{seconds(timings.endpoint_ms)}</div>
    <div>{`${translate("Đọc kết quả:")} `}{seconds(timings.parse_ms)}</div>
    {result.request_elapsed_ms !== undefined && <div>{`${translate("Giao tiếp Hub & cập nhật trạng thái:")} `}{
      seconds(Math.max(0, total - result.elapsed_ms - (result.client_prepare_ms ?? 0)))}</div>}
  </div> : undefined}>
    <small data-testid="infer-timing">{`${translate("Tổng")} `}{seconds(total)}{timings && formatMessage("· Endpoint {0}", [String(seconds(timings.endpoint_ms))])}</small>
  </Tooltip>;
}
