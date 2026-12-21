import { translate } from "i18n";

type ErrorValue = string | number | boolean | null | ErrorValue[] | { [key: string]: ErrorValue };

type ErrorHelp = { title: string; action: string };

// Cloudflare answers 52x when the Hub origin is unreachable or slow; the request itself was fine.
const gateway = (): ErrorHelp => ({
  title: translate("Máy chủ Hub không phản hồi kịp"),
  action: translate("Đợi một lát rồi tải lại. Nếu kéo dài quá vài phút, báo admin kèm thời điểm: lỗi nằm ở máy chủ hoặc mạng, không phải ở thao tác của bạn."),
});

/** Keep upstream causes visible while explaining how the user can unblock the operation. */
export function errorHelp(detail: string, status: number | null): ErrorHelp {
  if (/CSRF/i.test(detail)) {
    return {
      title: translate("Phiên trình duyệt chưa được xác thực cho yêu cầu này"),
      action: translate("Tải lại trang rồi thực hiện lại thao tác. Nếu vẫn lỗi, gửi URL đang mở cho admin để kiểm tra cookie và cấu hình origin/CSRF của link truy cập Hub."),
    };
  }
  if (/CVAT.*status=401/is.test(detail)) {
    return {
      title: translate("Hub chưa xác thực được với CVAT"),
      action: translate("Nhờ admin kiểm tra tài khoản kết nối và CVAT_ACCESS_TOKEN trên server; đăng nhập lại Hub không sửa được token này."),
    };
  }
  if (/CVAT.*status=403/is.test(detail)) {
    return {
      title: translate("CVAT từ chối quyền thực hiện thao tác"),
      action: translate("Nhờ admin kiểm tra quyền của tài khoản kết nối CVAT trên project/task bên dưới. Quyền Admin Hub và quyền CVAT cần được kiểm tra riêng."),
    };
  }
  if (/Cannot assign documents with identical page content/i.test(detail)) {
    return {
      title: translate("Ảnh trùng đang thuộc nhiều tài liệu hoặc vị trí trang khác nhau"),
      action: translate("Kiểm tra ảnh theo content_sha256 trong chi tiết, sửa document_id/page_index hoặc loại bản trùng rồi tạo job lại. Giữ đủ các trang của từng tài liệu."),
    };
  }
  if (/Document is already partially assigned/i.test(detail)) {
    return {
      title: translate("Một tài liệu đang được giao thiếu trang"),
      action: translate("Kiểm tra task đã có. Nếu cần chia lại, Save các job, chờ đồng bộ rồi dùng Xóa phân công và tạo lại job cho toàn bộ tài liệu."),
    };
  }
  if (/Specify non-empty label names|upload COCO categories/i.test(detail)) {
    return {
      title: translate("Chưa có lớp nhãn để tạo task CVAT"),
      action: translate("Khai báo tên lớp trong ô Lớp nhãn khi tạo job, ví dụ Table, Paragraph. Ảnh chưa có annotation vẫn tạo được job; không cần gán nhãn ảnh trước."),
    };
  }
  if (/COCO dimensions differ|image dimensions.*mismatch/i.test(detail)) {
    return {
      title: translate("Kích thước ảnh trong nhãn khác ảnh đã lưu"),
      action: translate("Đối chiếu width/height và chiều xoay của ảnh trong chi tiết lỗi, sửa file nhãn theo ảnh gốc rồi tải lại."),
    };
  }
  if (/Reserved category .* requires document_annotation|Spatial document annotation requires a KIE key|KIE.*requires.*(field name|kind=kie)/i.test(detail)) {
    return {
      title: translate("Nhãn KIE/QA chưa khai báo đúng loại và trường thông tin"),
      action: translate("Kiểm tra annotation_id trong chi tiết: nhãn cần document_annotation.kind và key phù hợp. Đáp án chung của tài liệu phải có document_scope, không dùng box toàn trang để thay phạm vi tài liệu. Sửa bộ nhãn rồi tạo job lại."),
    };
  }
  if (/has data but no persisted upload request|contains different annotations while provisioning/i.test(detail)) {
    return {
      title: translate("Task CVAT chưa hoàn tất và cần được đối chiếu"),
      action: translate("Mở task có ID trong chi tiết để kiểm tra ảnh và nhãn trước khi thử lại. Nhờ admin xử lý trạng thái tải lên; không xóa task khi chưa lưu nhãn cần giữ."),
    };
  }
  if (/No space left on device|DiskUsage|disk usage exceeds/i.test(detail)) {
    return {
      title: translate("Server không đủ dung lượng để hoàn tất thao tác"),
      action: translate("Nhờ admin kiểm tra ổ đĩa của dịch vụ báo lỗi và dọn cache/image không dùng, rồi thử lại."),
    };
  }
  if (/ObjectMissingError|NoSuchKey|Hub image disappeared|outside the fixed cloud storage/i.test(detail)) {
    return {
      title: translate("Ảnh trên kho lưu trữ chưa sẵn sàng cho thao tác này"),
      action: translate("Kiểm tra file/key trong chi tiết, phiên upload và cấu hình S3 của CVAT. Khôi phục file thiếu hoặc sửa cấu hình trước khi thử lại."),
    };
  }
  if (/quota changed|team.*changed|configuration changed|đã thay đổi.*làm mới/i.test(detail)) {
    return {
      title: translate("Cấu hình đã thay đổi từ lúc bạn mở trang"),
      action: translate("Làm mới để lấy cấu hình mới nhất, kiểm tra lại lựa chọn rồi thực hiện lại thao tác."),
    };
  }
  if (/team.*quota|đội ngũ.*quota|global quota|active-job capacity|quota chung/i.test(detail)) {
    return {
      title: translate("Cấu hình đội ngũ hoặc quota chưa sẵn sàng"),
      action: translate("Lưu đội ngũ tại Nhân sự → Đội ngũ & quota. Nhờ Admin Hub áp dụng quota chung trong Tài khoản, sau đó tính và áp dụng phân công."),
    };
  }
  if (/member is no longer active|CVAT account is inactive|annotator is not eligible/i.test(detail)) {
    return {
      title: translate("Có thành viên chưa đủ điều kiện nhận job"),
      action: translate("Vào Nhân sự → Đội ngũ & quota, kiểm tra tài khoản còn hoạt động và quyền editor của User Hub hoặc chọn tài khoản Annotator, rồi lưu đội ngũ lại."),
    };
  }
  if (/chưa được liên kết với CVAT|Link your CVAT account|CVAT_URL and CVAT_ACCESS_TOKEN/i.test(detail)) {
    return {
      title: translate("Kết nối tài khoản CVAT chưa được thiết lập"),
      action: translate("Nhờ admin kiểm tra liên kết tài khoản và cấu hình kết nối CVAT trên server trước khi tạo job."),
    };
  }
  if (/active annotation or version operation|being updated or versioned|being deleted or restored|Finish.*(update|revert)|Dataset đang đồng bộ|Another operation owns|Working data changed/i.test(detail)) {
    return {
      title: translate("Dataset đang thay đổi hoặc có thao tác chưa hoàn tất"),
      action: translate("Kiểm tra tiến trình cập nhật/khôi phục và Phiên bản. Chờ hoàn tất, hoặc tiếp tục thao tác đang dở, rồi làm mới dataset trước khi thử lại."),
    };
  }
  if (/Assignment deletion is pending|Hoàn tất xóa phân công/i.test(detail)) {
    return {
      title: translate("Lần xóa phân công trước chưa hoàn tất"),
      action: translate("Bấm Xóa phân công để tiếp tục lần xóa đang dở, rồi tạo job lại khi thao tác hoàn tất."),
    };
  }
  if (/New images arrived while jobs were being created/i.test(detail)) {
    return {
      title: translate("Có ảnh mới được thêm trong lúc tạo job"),
      action: translate("Kiểm tra các task đã tạo rồi bấm Thử lại tạo job để giao phần ảnh còn lại."),
    };
  }
  if (/schema_id|kie_schema|KIE schema/i.test(detail)) {
    return {
      title: translate("Schema KIE chưa khớp dữ liệu"),
      action: translate("Mở Dữ liệu → Schema KIE, kiểm tra schema_id và các trường báo lỗi. Tải schema chung hoặc bộ schema đúng trước khi cập nhật nhãn."),
    };
  }
  if (/CVAT.*(timed out|timeout|did not finish within|failed:.*Connection)/is.test(detail)) {
    return {
      title: translate("Hub chưa nhận được kết quả từ CVAT"),
      action: translate("Kiểm tra task và mục Requests trên CVAT trước khi thử lại; yêu cầu có thể vẫn đang xử lý. Nhờ admin kiểm tra worker và kết nối nếu trạng thái không tiến triển."),
    };
  }
  const help: Record<number, ErrorHelp> = {
    401: { title: translate("Phiên đăng nhập hoặc API key không hợp lệ"), action: translate("Đăng nhập lại. Với CLI, kiểm tra API key của tài khoản trong Hồ sơ cá nhân.") },
    403: { title: translate("Bạn chưa có quyền thực hiện thao tác này"), action: translate("Nhờ chủ dataset hoặc Admin Hub kiểm tra quyền được cấp. Annotator chỉ mở job CVAT được giao cho mình.") },
    404: { title: translate("Không tìm thấy dữ liệu được yêu cầu"), action: translate("Làm mới danh sách và kiểm tra ID trong chi tiết; dữ liệu có thể đã bị xóa hoặc đường dẫn đã thay đổi.") },
    409: { title: translate("Thao tác bị chặn bởi trạng thái hiện tại"), action: translate("Xử lý điều kiện được nêu trong chi tiết, làm mới dữ liệu rồi thực hiện lại.") },
    413: { title: translate("Dữ liệu vượt giới hạn xử lý"), action: translate("Kiểm tra giới hạn trong chi tiết. Chia nhỏ phiên tải lên hoặc nhờ admin kiểm tra giới hạn xử lý của server.") },
    422: { title: translate("Dữ liệu hoặc cấu hình chưa hợp lệ"), action: translate("Sửa các trường và file được nêu trong chi tiết rồi gửi lại.") },
    424: { title: translate("Dịch vụ liên kết chưa xác thực được"), action: translate("Nhờ admin kiểm tra token và quyền của dịch vụ được nêu trong chi tiết trước khi thử lại.") },
    429: { title: translate("Có quá nhiều yêu cầu đang xử lý"), action: translate("Chờ các yêu cầu đang chạy hoàn tất rồi thử lại; tránh gửi thêm nhiều lần cùng một thao tác.") },
    500: { title: translate("Server không hoàn tất được thao tác"), action: translate("Gửi chi tiết lỗi, link trang và thời điểm xảy ra cho admin để đối chiếu log trước khi chạy lại thao tác ghi dữ liệu.") },
    502: { title: translate("Dịch vụ liên kết không hoàn tất được yêu cầu"), action: translate("Kiểm tra phản hồi của dịch vụ trong chi tiết. Nhờ admin kiểm tra kết nối và trạng thái xử lý trước khi thử lại.") },
    503: { title: translate("Dịch vụ hiện chưa sẵn sàng"), action: translate("Chờ dịch vụ hoạt động lại; nếu kéo dài, gửi chi tiết cho admin để kiểm tra health và worker.") },
    504: { title: translate("Hết thời gian chờ phản hồi"), action: translate("Kiểm tra tiến trình trước khi gửi lại vì server có thể vẫn đang xử lý yêu cầu.") },
    520: gateway(),
    521: gateway(),
    522: gateway(),
    523: gateway(),
    524: gateway(),
  };
  return (status === null ? undefined : help[status]) ?? {
    title: translate("Thao tác chưa hoàn tất"),
    action: translate("Xem nguyên nhân trong chi tiết. Khi báo lỗi, gửi kèm link trang, mã dataset/job và thời điểm xảy ra để admin kiểm tra."),
  };
}

function detailLines(value: ErrorValue, path: string[]): string[] {
  if (value === null) return [];
  if (Array.isArray(value)) return value.flatMap((entry) => detailLines(entry, path));
  if (typeof value === "object") {
    if ("detail" in value) return detailLines(value.detail, path);
    if (typeof value.msg === "string" && Array.isArray(value.loc)) {
      const location = value.loc.filter((part) => typeof part === "string" || typeof part === "number").join(".");
      return [`${location}: ${value.msg}`];
    }
    if (typeof value.message === "string") return detailLines(value.message, path);
    return Object.entries(value).flatMap(([key, entry]) => detailLines(entry, [...path, key]));
  }
  return [`${path.length ? `${path.join(".")}: ` : ""}${String(value)}`];
}

export function responseErrorDetail(body: string, statusText: string): string {
  if (!body.trim()) return statusText || translate("Server trả về phản hồi lỗi rỗng.");
  let value: ErrorValue;
  try {
    value = JSON.parse(body);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    // Gateways (Cloudflare, nginx) answer with a whole HTML page; its title is the useful part.
    if (/^\s*(<!doctype html|<html)/i.test(body)) {
      const title = /<title[^>]*>([^<]*)<\/title>/i.exec(body)?.[1]?.trim();
      return title || statusText || translate("Máy chủ trả về trang lỗi HTML.");
    }
    return body;
  }
  return detailLines(value, []).join("\n") || body;
}

export type SubmittedJob = "review" | "acceptance" | "accepted";

/** Where a job the annotator already submitted is now; null when the error has another cause. */
export function submittedJob(error: unknown): SubmittedJob | null {
  // The client appends the request path to the server's text, so the state is not at the end.
  const match = error instanceof ApiError && error.status === 403 ?
    /only while the job is in annotation: job_id=\d+, stage=(\w+), state=(\w+)/.exec(error.detail) : null;
  if (match === null) return null;
  if (match[1] !== "acceptance") return "review";
  return match[2] === "completed" ? "accepted" : "acceptance";
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    const help = errorHelp(detail, status);
    super(`${help.title}\n${help.action}\nHTTP ${status} · ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}
