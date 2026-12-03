import { translate } from "i18n";
import { useState } from "react";
import { useSelector } from "react-redux";
import { Button, Dropdown, message } from "antd";
import type { MenuProps } from "antd";
import {
  ColumnHeightOutlined, ColumnWidthOutlined, RotateLeftOutlined, RotateRightOutlined,
} from "@ant-design/icons";
import type { CombinedState } from "reducers";
import { correctImageOrientation, type ImageOrientationOperation } from "../api/client";

/**
 * Fixes scans stored rotated or mirrored. Unlike CVAT's view rotation this changes the image for everyone:
 * every job showing it, the boxes and issues on it, and exported pixels. The editor reloads afterwards.
 */
export default function CVATImageOrientation(): JSX.Element | null {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const [busy, setBusy] = useState(false);
  if (!job) return null;

  async function turn(operation: ImageOrientationOperation): Promise<void> {
    if (!job) return;
    if (saving || preview || job.annotations.hasUnsavedChanges()) {
      message.warning(translate("Hãy Save nhãn trước khi sửa hướng ảnh: trang sẽ tải lại sau khi xoay.")); return;
    }
    setBusy(true);
    try {
      await correctImageOrientation(job.id, frame, operation);
      const url = new URL(window.location.href);
      url.searchParams.set("frame", String(frame));
      window.location.assign(url.toString());
    } catch (error) {
      message.error(error instanceof Error ? error.message : String(error));
      setBusy(false);
    }
  }

  const items: MenuProps["items"] = [
    { key: "rotate_clockwise", icon: <RotateRightOutlined />, label: translate("Xoay ảnh gốc 90° sang phải") },
    { key: "rotate_counterclockwise", icon: <RotateLeftOutlined />, label: translate("Xoay ảnh gốc 90° sang trái") },
    { key: "flip_horizontal", icon: <ColumnWidthOutlined />, label: translate("Lật ngang (ảnh bị soi gương trái–phải)") },
    { key: "flip_vertical", icon: <ColumnHeightOutlined />, label: translate("Lật dọc (ảnh bị lộn ngược từ trên xuống)") },
    { type: "divider" },
    {
      key: "hint",
      disabled: true,
      label: <span style={{ whiteSpace: "normal", display: "block", maxWidth: 280 }}>
        {translate("Sửa luôn ảnh gốc cho mọi job và bản xuất dataset; box trên ảnh xoay theo.")}
      </span>,
    },
  ];
  return (
    <Dropdown trigger={["click"]} disabled={busy} menu={{
      items, onClick: ({ key }) => { if (key !== "hint") void turn(key as ImageOrientationOperation); },
    }}>
      <Button size="small" loading={busy} icon={<RotateRightOutlined />} data-testid="cvat-image-orientation">
        {translate("Hướng ảnh")}
      </Button>
    </Dropdown>
  );
}
