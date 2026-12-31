import { formatMessage, translate, type Message } from "i18n";
import type { AuditCategory, AuditEntry } from "../api/client";
import { cvatActionParts, isChange, plainValue } from "./audit-values";

export const categoryLabels: Record<AuditCategory, Message> = {
  auth: "Đăng nhập",
  data: "Dữ liệu",
  labels: "Gán nhãn",
  review: "Duyệt",
  access: "Quyền & tài khoản",
  workflow: "Công việc",
  system: "Hệ thống",
};

const actionLabels: Record<string, Message> = {
  "auth.login": "Đăng nhập",
  "auth.logout": "Đăng xuất",
  "auth.login_failed": "Đăng nhập thất bại",
  "partner.created": "Tạo đối tác",
  "partner.member_added": "Thêm thành viên đối tác",
  "partner.member_removed": "Xóa thành viên đối tác",
  "partner.member_password_reset": "Đặt lại mật khẩu thành viên đối tác",
  "engagement.created": "Giao dataset cho đối tác",
  "engagement.quota_changed": "Đổi hạn mức đợt giao",
  "engagement.closed": "Đóng đợt giao",
  "engagement.daily_report_changed": "Đổi cấu hình báo cáo ngày",
  "engagement.daily_report_sent": "Gửi thử báo cáo ngày",
  "engagement.jobs_requested": "Yêu cầu tạo job",
  "job.assigned": "Gán job",
  "job.accepted": "Nghiệm thu job",
  "acceptance.returned": "Trả job từ nghiệm thu",
  "mcp.view_image": "Xem ảnh qua MCP",
  "mcp.get_frame": "Xem ảnh và nhãn qua MCP",
  "mcp.get_labels": "Đọc nhãn qua MCP",
  "mcp.get_job": "Mở job qua MCP",
  "mcp.accept_job": "Nghiệm thu job qua MCP",
  "mcp.return_job": "Trả job qua MCP",
  "mcp.list_images": "Liệt kê ảnh qua MCP",
  "mcp.search_labels": "Tìm nhãn qua MCP",
  "mcp.find_datasets": "Tìm dataset qua MCP",
  "mcp.list_rework": "Xem ảnh cần sửa qua MCP",
  "mcp.count_acceptance": "Đếm ảnh nghiệm thu qua MCP",
  "labels.saved_via_mcp": "Sửa nhãn qua MCP",
  "quota.person_changed": "Đổi hạn mức cá nhân",
  "group.created": "Tạo nhóm",
  "group.updated": "Sửa nhóm",
  "group.deleted": "Xóa nhóm",
  "group.jobs_bound": "Gán job vào nhóm",
  "jobs.redistributed": "Chia lại job",
  "sprint.created": "Tạo Sprint",
  "sprint.updated": "Sửa Sprint",
  "dataset.export_requested": "Yêu cầu tải ZIP dataset",
  "dataset.export_downloaded": "Tải ZIP dataset",
  "dataset.samples_downloaded": "Tải mẫu dataset",
  "cvat.export_downloaded": "Tải file export CVAT",
  "version.release_accessed": "Lấy bản phát hành để train",
  "version.reviewed": "Duyệt version",
  "review.accepted": "Duyệt ảnh",
  "review.rejected": "Trả sửa ảnh",
  "review.invalidated": "Hủy kết quả duyệt",
  "review.corrected": "Người duyệt sửa trực tiếp",
  "dataset.created": "Tạo dataset",
  "dataset.updated": "Sửa dataset",
  "dataset.deleted": "Xóa dataset",
  "dataset.trashed": "Chuyển dataset vào thùng rác",
  "dataset.restored": "Khôi phục dataset",
  "dataset.purged": "Xóa vĩnh viễn dataset",
  "member.upserted": "Cấp quyền dataset",
  "member.removed": "Thu hồi quyền dataset",
  "user.created": "Tạo tài khoản",
  "user.updated": "Sửa tài khoản",
  "user.email_changed": "Tự đổi email",
  "screen.capture_attempt": "Thử chụp màn hình job",
  "screen.view_paused": "Tạm dừng xem ảnh",
  "screen.view_resumed": "Mở lại quyền xem ảnh",
  "access.automation_blocked": "Chặn công cụ tự động",
  "user.disabled": "Khóa tài khoản",
  "user.api_key_rotated": "Cấp lại API key",
  "dataset.merged": "Gộp dataset",
  "dataset.reverted": "Khôi phục version cũ",
  "dataset.source_linked": "Liên kết nguồn dữ liệu",
  "dataset.source_unlinked": "Gỡ liên kết nguồn dữ liệu",
  "annotation.reviewed": "Duyệt bộ nhãn",
  "job.updated": "Cập nhật job",
  "workforce.allocated": "Phân bổ job cho nhân sự",
  "workforce.capacity_applied": "Áp dụng hạn mức job",
  "workforce.image_capacity_applied": "Áp dụng hạn mức ảnh",
  "workforce.untouched_transferred": "Chuyển job chưa làm",
  "cvat.assignment_deleted": "Xóa giao việc CVAT",
  "cvat.label_aliases_updated": "Sửa bảng gộp nhãn CVAT",
  "cvat.image_orientation_changed": "Sửa hướng ảnh gốc",
  "cvat.task_deleted_externally": "Task CVAT bị xóa bên ngoài",
  "cvat.task_missing_before_delete": "Task CVAT đã mất trước khi xóa",
  "user.cvat_linked": "Liên kết tài khoản CVAT",
  "user.password_login_enabled": "Bật đăng nhập bằng mật khẩu",
  "user.disable_cvat_failed": "Khóa tài khoản CVAT thất bại",
  "training.prepare_started": "Bắt đầu chuẩn bị dữ liệu train",
  "training.run_started": "Bắt đầu train",
  "training.run_stopped": "Dừng train",
  "training.run_deleted": "Xóa lượt train",
  "training.evaluation_started": "Bắt đầu đánh giá model",
  "training.script_started": "Chạy script train",
  "training.script_sync_retried": "Đồng bộ lại script train",
  "model.checkpoint_released": "Phát hành checkpoint",
  "model.publish_queued": "Xếp hàng phát hành model",
  "model.deployed": "Triển khai model",
  "model.deployment_started": "Bật bản triển khai model",
  "model.deployment_stopped": "Dừng bản triển khai model",
  "model.deployment_deleted": "Xóa bản triển khai model",
  "model.inferred": "Chạy suy luận model",
  "model.infer_run_created": "Tạo lượt suy luận",
  "model.infer_run_cancelled": "Hủy lượt suy luận",
  "model.infer_item_removed": "Xóa kết quả suy luận",
  "model.repository_removed": "Xóa kho model",
  "model.revision_removed": "Xóa bản model",
  "prelabel.endpoint_started": "Bật dịch vụ gán nhãn sơ bộ",
  "prelabel.retried": "Chạy lại gán nhãn sơ bộ",
};

const verbs: Record<string, Message> = {
  create: "Tạo", update: "Sửa", delete: "Xóa", export: "Xuất", import: "Nhập", call: "Chạy",
};
const objects: Record<string, Message> = {
  shapes: "hình gán nhãn",
  tracks: "track",
  tags: "tag",
  job: "job",
  task: "task",
  project: "project",
  issue: "issue",
  comment: "bình luận",
  membership: "thành viên tổ chức",
  user: "tài khoản",
  accesstoken: "access token",
  label: "nhãn",
  webhook: "webhook",
  cloudstorage: "cloud storage",
  organization: "tổ chức",
  invitation: "lời mời",
  dataset: "dataset",
  function: "model tự động",
};

export function actionLabel(action: string): string {
  if (actionLabels[action]) return translate(actionLabels[action]);
  const parts = cvatActionParts(action);
  if (parts && verbs[parts.verb] && objects[parts.object]) {
    return formatMessage("{0} {1}", [translate(verbs[parts.verb]), translate(objects[parts.object])]);
  }
  return action;
}

/** Every detail field as one display line; changes read `before → after`. */
export function changeLines(detail: Record<string, unknown>): [string, string][] {
  if (typeof detail.field === "string" && "after" in detail) {
    return [[detail.field, `${plainValue(detail.before)} → ${plainValue(detail.after)}`],
      ...Object.entries(detail).filter(([key]) => !["field", "before", "after"].includes(key))
        .map(([key, value]): [string, string] => [key, plainValue(value)])];
  }
  return Object.entries(detail).map(([key, value]) => [key, isChange(value) ?
    `${plainValue(value.before)} → ${plainValue(value.after)}` : plainValue(value)]);
}

export function detailSummary(entry: AuditEntry): string {
  if (typeof entry.detail.count === "number") return formatMessage("{0} đối tượng", [String(entry.detail.count)]);
  if (entry.source === "review" && typeof entry.detail.reason === "string" && entry.detail.reason) return entry.detail.reason;
  const lines = changeLines(entry.detail).filter(([key]) => !["task_id", "dataset_id", "export_id", "operation_id", "content_sha256", "image"].includes(key));
  return lines.slice(0, 3).map(([key, value]) => `${key}: ${value}`).join(" · ").slice(0, 240);
}
