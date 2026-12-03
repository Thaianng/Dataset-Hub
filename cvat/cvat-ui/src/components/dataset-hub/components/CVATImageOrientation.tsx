import { translate } from "i18n";
import { useState } from "react";
import { useSelector } from "react-redux";
import {
  Button, Tooltip, Typography, message,
} from "antd";
import {
  ColumnHeightOutlined, ColumnWidthOutlined, RotateLeftOutlined, RotateRightOutlined,
} from "@ant-design/icons";
import type { CombinedState } from "reducers";
import { correctImageOrientation, type ImageOrientationOperation } from "../api/client";

/**
 * Fixes scans stored rotated or mirrored; shown under CVAT's view rotation in the sidebar popover. Unlike the view
 * rotation this changes the image for everyone: every job showing it, the boxes and issues on it, and exported
 * pixels. The editor reloads afterwards.
 */
export default function CVATImageOrientation(): JSX.Element | null {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const [busy, setBusy] = useState<ImageOrientationOperation | null>(null);
  if (!job) return null;

  async function turn(operation: ImageOrientationOperation): Promise<void> {
    if (!job) return;
    if (saving || preview || job.annotations.hasUnsavedChanges()) {
      message.warning(translate("Hãy Save nhãn trước khi sửa hướng ảnh: trang sẽ tải lại sau khi xoay.")); return;
    }
    setBusy(operation);
    try {
      await correctImageOrientation(job.id, frame, operation);
      const url = new URL(window.location.href);
      url.searchParams.set("frame", String(frame));
      window.location.assign(url.toString());
    } catch (error) {
      message.error(error instanceof Error ? error.message : String(error));
      setBusy(null);
    }
  }

  const actions: { operation: ImageOrientationOperation; icon: JSX.Element; label: string; hint: string }[] = [
    {
      operation: "rotate_counterclockwise", icon: <RotateLeftOutlined />, label: translate("Xoay trái"), hint: translate("Xoay ảnh gốc 90° sang trái"),
    },
    {
      operation: "rotate_clockwise", icon: <RotateRightOutlined />, label: translate("Xoay phải"), hint: translate("Xoay ảnh gốc 90° sang phải"),
    },
    {
      operation: "flip_horizontal", icon: <ColumnWidthOutlined />, label: translate("Lật ngang"), hint: translate("Lật ngang (ảnh bị soi gương trái–phải)"),
    },
    {
      operation: "flip_vertical", icon: <ColumnHeightOutlined />, label: translate("Lật dọc"), hint: translate("Lật dọc (ảnh bị lộn ngược từ trên xuống)"),
    },
  ];
  return (
    <div className="cvat-image-orientation" data-testid="cvat-image-orientation">
      <Typography.Text strong>{translate("Lưu hướng ảnh gốc")}</Typography.Text>
      <div className="cvat-image-orientation-actions">
        {actions.map(({
          operation, icon, label, hint,
        }) => (
          <Tooltip key={operation} title={hint} placement="right">
            <Button size="small" icon={icon} loading={busy === operation} disabled={busy !== null && busy !== operation}
              data-testid={`cvat-image-orientation-${operation}`} onClick={() => { void turn(operation); }}>
              {label}
            </Button>
          </Tooltip>
        ))}
      </div>
      <Typography.Text type="secondary" className="cvat-image-orientation-hint">
        {translate("Sửa luôn ảnh gốc cho mọi job và bản xuất dataset; box trên ảnh xoay theo.")}
      </Typography.Text>
    </div>
  );
}
