import { Alert, Button, Popconfirm } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { intlLocale } from "i18n/language";
import { formatMessage, translate, type Message } from "i18n";
import { getViewPauses, liftViewPause, type ViewPause } from "../api/client";

const reasons: Record<ViewPause["reason"], Message> = {
  unattended: "Đọc nhiều job mà không có thao tác nào trên trang",
  bulk: "Tải ảnh nhanh hơn mức một người có thể xem",
  automation: "Trình duyệt do phần mềm điều khiển",
};

function clock(value: string): string {
  return new Date(value).toLocaleTimeString(intlLocale, { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit" });
}

/** Partner accounts the server stopped from reading images, with a way to let them continue early. */
export default function ViewPauses(): JSX.Element | null {
  const client = useQueryClient();
  const pauses = useQuery({
    queryKey: ["view-pauses"], queryFn: ({ signal }) => getViewPauses(signal), refetchInterval: 60_000,
  });
  const lift = useMutation({
    mutationFn: liftViewPause,
    onSettled: () => Promise.all([
      client.invalidateQueries({ queryKey: ["view-pauses"] }), client.invalidateQueries({ queryKey: ["audit-logs"] }),
    ]),
  });
  const error = pauses.error ?? lift.error;
  if (error) {
    return <Alert type="error" showIcon data-testid="view-pauses-error"
      message={translate("Chưa tải hoặc cập nhật được danh sách tạm dừng xem ảnh")} description={error.message} />;
  }
  if (!pauses.data?.length) return null;
  return <Alert type="warning" showIcon data-testid="view-pauses"
    message={formatMessage("{0} tài khoản đang bị tạm dừng xem ảnh", [String(pauses.data.length)])}
    description={<ul className="audit-view-pauses">{pauses.data.map((pause) => <li key={pause.user_id}>
      <span><strong>{pause.name}</strong>{" · "}{translate(reasons[pause.reason])}{" · "}
        {formatMessage("từ {0}, tự mở lúc {1}", [clock(pause.paused_at), clock(pause.until)])}</span>
      <Popconfirm title={formatMessage("Mở lại quyền xem ảnh cho {0}?", [pause.name])} okText={translate("Mở lại")}
        cancelText={translate("Hủy")} onConfirm={() => lift.mutateAsync(pause.user_id).catch(() => undefined)}>
        <Button size="small" data-testid={`view-pause-lift-${pause.user_id}`}
          loading={lift.isPending && lift.variables === pause.user_id}>{translate("Mở lại")}</Button>
      </Popconfirm>
    </li>)}</ul>} />;
}
