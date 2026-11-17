import { translate } from "i18n";
import { Link } from "react-router-dom";
import { errorHelp } from "../api/errors";
import glossary from "./guide-glossary.json";

type GuideTopic = { id: string; title: string; location: string; steps: string[]; note: string };

const TOPICS: GuideTopic[] = [
  {
    id: "guide-upload",
    title: translate("Tạo dataset và đưa dữ liệu lên Hub"),
    location: translate("Tạo dataset → Dữ liệu / Nguồn"),
    steps: [
      translate("Đặt tên, chọn một hoặc nhiều task đúng với dữ liệu: Detection cho vùng đối tượng, OCR cho chữ, KIE cho trường thông tin, QA cho cặp hỏi đáp. Một dataset có thể phục vụ nhiều task."),
      translate("Chọn dữ liệu từ máy hoặc đăng ký nguồn URL. Với dữ liệu lớn trên server, tải CLI trong Hồ sơ cá nhân và dùng API key của tài khoản có quyền ghi dataset."),
      translate("Upload ảnh kèm nhãn; kiểm tra file_name trỏ đúng ảnh, width/height đúng kích thước và chiều xoay. Detection được chuẩn hoá về COCO trên Hub."),
      translate("Mở Nguồn để xem phiên tải lên và lỗi từng file. Sau đó mở Dữ liệu, đối chiếu tổng ảnh, nhãn và một vài ảnh đại diện trước khi tạo job."),
    ],
    note: translate("Upload thành công chưa có nghĩa mọi ảnh đều có nhãn. Độ phủ được tính theo từng task; bộ chưa gán nhãn vẫn có thể được đưa lên Hub."),
  },
  {
    id: "guide-inspect",
    title: translate("Kiểm tra, xóa ảnh rác và gộp dataset"),
    location: translate("Dataset → Dữ liệu / Phiên bản"),
    steps: [
      translate("Chuyển giữa Bảng, Lưới hoặc Tài liệu. Bấm ảnh để xem box, nội dung nhãn và lịch sử; dùng bộ lọc trạng thái để tìm ảnh chưa có nhãn."),
      translate("Tạo phiên bản đầu tiên trước khi dọn dữ liệu để có mốc khôi phục. Tick từng ảnh, Shift + click để chọn một dải, hoặc kéo chuột quét chọn trong lưới."),
      translate("Bấm Xóa ảnh đã chọn và kiểm tra số ảnh trước khi xác nhận. Nếu có task CVAT, Hub dựng lại task theo số ảnh còn lại; ID task/job có thể thay đổi."),
      translate("Khi gộp hai bộ, xem trước rồi tạo dataset mới. Các dataset nguồn được giữ lại; kiểm tra đủ ảnh, nhãn và phiên bản ở bộ mới trước khi quyết định xóa nguồn."),
    ],
    note: translate("Xóa ảnh tác động đến Bản đang làm. Phiên bản đã chốt giữ dữ liệu tại thời điểm tạo; Khôi phục sẽ thay nội dung Bản đang làm bằng phiên bản bạn chọn."),
  },
  {
    id: "guide-schema",
    title: translate("Schema KIE và tài liệu nhiều trang"),
    location: translate("Dataset → Dữ liệu → Schema KIE"),
    steps: [
      translate("Mở Schema KIE, tải File mẫu rồi Upload JSON. Schema mô tả tên trường, kiểu dữ liệu và cấu trúc, không phải box Detection hay đáp án đã gán."),
      translate("Dùng schema chung nếu cả bộ cùng biểu mẫu. Nếu có nhiều biểu mẫu, tải danh mục schema theo schema_id và đối chiếu schema_id của từng bản ghi nhãn."),
      translate("Xem trước danh sách trường rồi bấm Áp dụng cho dataset. Dataset chưa có nhãn vẫn lưu được schema để dùng cho những lần upload hoặc gán nhãn sau."),
      translate("Khi mỗi ảnh/tài liệu có schema riêng, gửi kie_schema hoặc schema_id cùng bản ghi nhãn trong lần upload cả bộ. Không có bước upload schema riêng trong cửa sổ từng ảnh."),
      translate("Với tài liệu nhiều trang, giữ document_id và thứ tự trang. Đáp án KIE cấp tài liệu được xem từ mọi trang; chỉ gán box vào trang khi có vị trí trang/box thực tế."),
    ],
    note: translate("Nhãn KIE cấp tài liệu hiển thị để đối chiếu trong CVAT, không bị nhân thành box hoặc dồn vào trang 1. CLI hỗ trợ lệnh schema --file và --dry-run để kiểm tra trước khi áp dụng."),
  },
  {
    id: "guide-cvat",
    title: translate("Thiết lập đội ngũ và tạo job CVAT"),
    location: translate("Dataset → Nhân sự → Đội ngũ & quota / Tạo & quản lý job"),
    steps: [
      translate("Chủ dataset hoặc Admin Hub vào Đội ngũ & quota, chọn người phụ trách, reviewer và annotator, rồi bấm Lưu đội ngũ. Tài khoản được chọn phải còn hoạt động và liên kết CVAT."),
      translate("Admin Hub vào Tài khoản để lưu và áp dụng quota chung. User Hub được chọn làm annotator cần quyền editor của dataset; tài khoản Annotator nhận job theo phân công."),
      translate("Tính phương án, kiểm tra rồi áp dụng phân công. Job đang làm hoặc đang duyệt được giữ; job vượt quota chờ người đủ điều kiện nhận."),
      translate("Vào Tạo & quản lý job, bấm Tạo job, chọn tác vụ. Nếu chưa có bộ lớp, khai báo trong ô Lớp nhãn, ví dụ Table, Paragraph. Ảnh chưa được gán nhãn vẫn tạo job được. Các trang của một tài liệu được giữ trong cùng job."),
      translate("Chờ task chuyển Sẵn sàng rồi mở CVAT. Bạn có thể rời trang trong lúc tạo: tiến trình được lưu trên server."),
      translate("Nếu Tạo job đã dừng, mở Chi tiết lỗi, xử lý nguyên nhân rồi bấm Thử lại tạo job. Kiểm tra các task đã tạo vì một số task có thể đã thành công trước khi tiến trình dừng."),
    ],
    note: translate("Cần nghiệm thu, phát hành phiên bản và kết thúc đợt giao đối tác trước khi xóa phân công CVAT. Thao tác xóa giữ dữ liệu và phiên bản trên Hub. Hãy Save và chờ đồng bộ ở mọi job đang mở trước khi thực hiện."),
  },
  {
    id: "guide-label",
    title: translate("Gán nhiều loại nhãn, lưu và gửi duyệt"),
    location: translate("CVAT → Job được giao"),
    steps: [
      translate("Annotator mở job trong Việc của tôi. Nếu không vào được, kiểm tra đúng tài khoản và đúng người đang được giao job; ID cũ có thể không còn dùng sau khi dựng lại task."),
      translate("Chọn tác vụ trên thanh lọc để xem nhóm nhãn cần làm. Với KIE, tên trường là tên nhãn, giá trị nằm ở Nội dung; với Detection, chọn lớp đối tượng và vẽ vùng tương ứng."),
      translate("OCR lưu phần chữ; QA nhập câu hỏi và câu trả lời. Thêm một task cho dataset không tự chuyển nhãn KIE thành Detection hoặc tự sinh nhãn OCR."),
      translate("Dùng Hiển thị để đọc nội dung HTML/bảng và Raw để đối chiếu dữ liệu gốc. Với bảng, sửa ô rồi bấm Áp dụng; sau đó vẫn phải Save job."),
      translate("Thực hiện Save → chờ Đã đồng bộ → Gửi duyệt. Nếu đồng bộ lỗi, giữ job, mở chi tiết và xử lý trước khi gửi duyệt."),
      translate("Trong tab Issues, bấm Báo lỗi, khoanh vùng trên ảnh và mô tả lỗi cần sửa. Reviewer chỉ từ chối ảnh khi có issue chưa xử lý; mọi trao đổi về lỗi nằm trong issue."),
      translate("Annotator sửa nhãn, lưu và bấm Đã xử lý trong issue rồi gửi lại. Đóng issue không tự duyệt ảnh; mở lại issue sẽ yêu cầu duyệt lại ảnh đó. Khi reviewer đánh giá đủ ảnh, job tự trả về sửa hoặc chuyển admin nghiệm thu."),
    ],
    note: translate("Những thay đổi chưa Save chỉ nằm trong trình duyệt. Chuyển tác vụ là đổi nhóm nhãn đang xem/làm, không tạo dataset mới và không thay task khác một cách tự động."),
  },
  {
    id: "guide-prelabel",
    title: translate("Prelabel bằng model hoặc custom endpoint"),
    location: translate("Dataset → Nhân sự → Tạo & quản lý job → Chạy Prelabel"),
    steps: [
      translate("Chọn deployment IVP được cấp quyền dùng hoặc Custom Endpoint tương thích OpenAI. Điền URL, tên model và API key nếu endpoint yêu cầu."),
      translate("Chọn bài toán và prompt đúng định dạng kết quả. Với Detection, chạy thử một ảnh rồi kiểm tra tên lớp, vị trí box và chiều ảnh trong phần kết quả."),
      translate("Sau khi kết quả thử đạt yêu cầu, xác nhận chạy cho dataset. Theo dõi số ảnh thành công/thất bại; có thể chuyển tab trong lúc server xử lý."),
      translate("Khi hoàn tất, kiểm tra phiên bản được tạo tự động và các ảnh báo lỗi. Nếu nhãn đã xong nhưng phát hành phiên bản chưa thành công, dùng Phát hành Prelabel và đọc lỗi cụ thể."),
    ],
    note: translate("Prelabel là nhãn model đề xuất, vẫn cần kiểm tra trước khi duyệt dùng. Không coi một lượt chạy có ảnh lỗi là toàn bộ dataset đã được gán nhãn thành công."),
  },
  {
    id: "guide-version",
    title: translate("Tạo phiên bản, khôi phục và tải dataset"),
    location: translate("Dataset → Phiên bản / Tải dataset"),
    steps: [
      translate("Với đợt giao đối tác, Hub tự tạo một phiên bản khi admin nghiệm thu hết các job. Bản đang làm vẫn giữ nhãn nháp; nhãn CVAT chưa nghiệm thu không được đưa vào version."),
      translate("Dùng So sánh để kiểm tra ảnh/nhãn thêm, xóa hoặc thay đổi giữa hai mốc. Nếu có lỗi so sánh, mở lỗi để kiểm tra nguồn nhãn thay vì kết luận hai bản giống nhau."),
      translate("Muốn quay lại bản cũ, chọn Khôi phục và xác nhận tác động lên Bản đang làm cùng task CVAT. Nếu thao tác bị dừng, hoàn tất thao tác đang dở trước khi tạo thêm thay đổi."),
      translate("Bấm Tải dataset, chọn Bản đang làm hoặc phiên bản đã chốt. Chọn ZIP để server đóng gói và tải trực tiếp, hoặc sao chép lệnh CLI cho dữ liệu lớn."),
    ],
    note: translate("Nên dùng phiên bản đã chốt cho training để biết chính xác dữ liệu của mỗi lượt chạy. File tải về gồm ảnh, nhãn và schema KIE khi dataset có cấu hình schema."),
  },
  {
    id: "guide-training",
    title: translate("Training và quản lý model trên IVP"),
    location: translate("Training → Thiết lập training / Upload .sh"),
    steps: [
      translate("Chọn Thiết lập training nếu muốn cấu hình trên UI: chọn task trước để lọc dataset, chọn phiên bản dữ liệu, tỷ lệ train/val/test, model gốc và tham số."),
      translate("Hoặc chọn Upload .sh: tải script, kiểm tra thư mục làm việc, Data, model, output, môi trường và file .env được phát hiện. Sửa các đường dẫn chưa đúng trước khi xác nhận."),
      translate("Chọn số GPU và device ở ngoài script trên UI. Hub dùng lựa chọn này khi khởi chạy bash script; đồng bộ Data lên Hub chạy song song với training, có trạng thái riêng."),
      translate("Trong Lượt training, theo dõi bước train và log. Kiểm tra cả kết quả đồng bộ Data; training xong chưa đồng nghĩa đồng bộ dữ liệu đã thành công."),
      translate("Dùng Model & Eval để xem kết quả. Với lượt hỗ trợ xuất model, chọn checkpoint/repository rồi đẩy lên IVP; xem các revision ở Version IVP. Phiên bản DLA / KIE có danh mục và kết quả đánh giá riêng."),
      translate("Triển khai và infer kiểm tra bản trên IVP trước khi Giải phóng checkpoint. Dọn job cũ chỉ xóa bản ghi job trong danh sách, giữ checkpoint/log và model trên IVP."),
    ],
    note: translate("Script .sh chạy theo nội dung của script: cần tự cấu hình eval/xuất model phù hợp. Không mặc định mọi script đều có các bước tự động giống lượt tạo bằng Thiết lập training."),
  },
  {
    id: "guide-infer",
    title: translate("Triển khai và thử model"),
    location: translate("Infer → Playground"),
    steps: [
      translate("Chọn Deployment IVP và một deployment đang chạy mà token được quyền sử dụng, hoặc chọn Custom Endpoint và điền URL/model/API key."),
      translate("Chọn bài toán: hỏi đáp nếu cần câu trả lời, Detection/OCR vùng nếu cần box. Tải ảnh hoặc PDF, kiểm tra prompt và tham số rồi chạy thử."),
      translate("Đối chiếu kết quả trên canvas và nội dung nhãn; dùng Raw khi cần xem phản hồi gốc. Với PDF, kiểm tra đúng trang đang được chọn."),
      translate("Nếu chậm, xem các mốc thời gian trong kết quả để phân biệt chuẩn bị ảnh, chờ endpoint và xử lý phản hồi. Gửi các mốc này cùng ID lượt chạy khi báo lỗi."),
      translate("Trong quản lý deployment, Stop khi không cần phục vụ và xóa các deployment đã dừng/lỗi khi cần dọn danh sách. Việc nhả GPU phụ thuộc trạng thái dừng thực tế trên cụm IVP."),
    ],
    note: translate("Danh sách deployment phụ thuộc quyền của token IVP. Không thấy deployment không đủ để kết luận cụm đã hết GPU."),
  },
];

const ERROR_CASES = [
  {
    id: "cvat-token", label: translate("CVAT trả 401: token kết nối không hợp lệ"), detail: "CVAT POST tasks: status=401", status: 502,
  },
  {
    id: "kie-format", label: translate("Nhãn KIE/QA thiếu loại hoặc tên trường"), detail: "Reserved category KIE requires document_annotation.kind and key", status: 422,
  },
  {
    id: "team", label: translate("Chưa tạo được job: đội ngũ / quota"), detail: "team and global quota", status: 409,
  },
  {
    id: "labels", label: translate("Chưa có lớp nhãn"), detail: "Specify non-empty label names", status: 422,
  },
  {
    id: "duplicates", label: translate("Ảnh trùng giữa các tài liệu"), detail: "Cannot assign documents with identical page content", status: 409,
  },
  {
    id: "cvat-auth", label: translate("CVAT trả 403 dù đã đăng nhập Hub"), detail: "CVAT POST tasks: status=403", status: 502,
  },
  {
    id: "busy", label: translate("Dataset bận / cập nhật chưa hoàn tất"), detail: "Dataset is being updated or versioned", status: 409,
  },
  {
    id: "dimensions", label: translate("Kích thước COCO không khớp ảnh"), detail: "COCO dimensions differ", status: 422,
  },
  {
    id: "schema", label: translate("Schema KIE hoặc schema_id không khớp"), detail: "KIE schema", status: 422,
  },
  {
    id: "permission", label: translate("Annotator không mở được job"), detail: "Annotator accounts can access assigned CVAT jobs only", status: 403,
  },
  {
    id: "storage", label: translate("Ảnh không có trên S3 / CVAT không đọc được"), detail: "NoSuchKey", status: 502,
  },
  {
    id: "timeout", label: translate("Chờ tạo task quá lâu / hết thời gian chờ"), detail: "CVAT request did not finish within", status: 504,
  },
  {
    id: "disk", label: translate("CVAT báo DiskUsage"), detail: "DiskUsage", status: 503,
  },
];

export default function GuideWorkflows(): React.JSX.Element {
  return <section className="guide-practical" aria-labelledby="guide-practical-title">
    <header><h2 id="guide-practical-title">{translate("Bạn cần làm gì?")}</h2><p>{translate("Chọn một mục để xem các bước thực hiện và điều kiện cần kiểm tra.")}</p></header>
    <nav className="guide-topic-nav" aria-label={translate("Tra cứu hướng dẫn")}>
      <Link to="/docs/guide#glossary" data-testid="guide-glossary-link">{translate("Bảng thuật ngữ")}</Link>
      {TOPICS.map((topic) => <Link key={topic.id}
        to={`/docs/guide#${topic.id}`} data-testid={`link-${topic.id}`}>{topic.title}</Link>)}
      <Link to="/docs/guide#troubleshooting" data-testid="guide-troubleshooting-link">{translate("Xử lý lỗi thường gặp")}</Link>
    </nav>
    <details id="glossary" data-testid="guide-glossary" className="guide-topic guide-glossary">
      <summary><strong>{translate("Bảng thuật ngữ")}</strong><span>{translate("CVAT, KIE, OCR, QA và các khái niệm thường gặp")}</span></summary>
      <p className="guide-topic-note">{translate("QA trong Hub là hỏi–đáp. Kiểm duyệt chất lượng nhãn là Review / Verify.")}</p>
      <table aria-label={translate("Thuật ngữ trong Dataset Hub")}>
        <thead><tr><th scope="col">{translate("Thuật ngữ")}</th><th scope="col">{translate("Giải thích và cách dùng")}</th></tr></thead>
        <tbody>{glossary.map((entry) => <tr key={entry.term}><th scope="row">{entry.term}</th>
          <td><strong>{entry.full_name}</strong><p>{entry.meaning}</p></td></tr>)}</tbody>
      </table>
    </details>
    <div className="guide-topics">{TOPICS.map((topic) => <details key={topic.id} id={topic.id}
      data-testid={topic.id} className="guide-topic"><summary><strong>{topic.title}</strong><span>{topic.location}</span></summary>
      <ol>{topic.steps.map((step) => <li key={step}>{step}</li>)}</ol><p className="guide-topic-note">{topic.note}</p>
    </details>)}</div>
    <section id="troubleshooting" className="guide-troubleshooting" data-testid="guide-troubleshooting">
      <header><h2>{translate("Xử lý lỗi thường gặp")}</h2><p>{translate("Khi một thao tác dừng, đọc nguyên nhân trước khi bấm thử lại. Các task đã tạo thành công có thể vẫn còn trên CVAT.")}</p></header>
      {ERROR_CASES.map((entry) => {
        const help = errorHelp(entry.detail, entry.status);
        return <details key={entry.id} data-testid={`guide-error-${entry.id}`}><summary>{entry.label}</summary>
          <strong>{help.title}</strong><p>{help.action}</p></details>;
      })}
      <aside className="guide-report-error"><strong>{translate("Khi cần báo admin")}</strong><p>{translate("Mở Chi tiết lỗi và sao chép nội dung. Gửi kèm link dataset/job, thao tác vừa làm, thời điểm xảy ra và ảnh chụp lỗi. Không gửi API key, token hoặc nội dung file .env.")}</p></aside>
    </section>
  </section>;
}
