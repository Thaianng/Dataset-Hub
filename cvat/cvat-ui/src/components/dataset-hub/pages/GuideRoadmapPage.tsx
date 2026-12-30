import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import { Modal } from "antd";
import { useLocation } from "react-router-dom";
import {
  ArrowRight, BookOpen, Check, CircleDot, CloudUpload, Code2, Download, Flag, GitCompareArrows, ListChecks,
  LockKeyhole, Maximize2, Route, Search, Sparkles, TableProperties, Users,
} from "lucide-react";
import DatasetTabHeader from "../components/DatasetTabHeader";
import GuideWorkflows from "./GuideWorkflows";
import "../components/management-pages.css";
import "./guide-roadmap.css";
import createDatasetScreenshot from "../../../assets/guide/01-create-dataset.jpg";
import reviewDataScreenshot from "../../../assets/guide/02-review-data.jpg";
import dataStudioScreenshot from "../../../assets/guide/03-data-studio.jpg";
import workforceScreenshot from "../../../assets/guide/04-workforce.jpg";
import labelingScreenshot from "../../../assets/guide/05-labeling-review.jpg";
import versionsScreenshot from "../../../assets/guide/06-versions.jpg";
import downloadScreenshot from "../../../assets/guide/07-download-dataset.jpg";
import workforcePlanningScreenshot from "../../../assets/guide/08-workforce-planning.png";
import workforceReviewScreenshot from "../../../assets/guide/09-workforce-review.png";
import cvatSyncScreenshot from "../../../assets/guide/10-cvat-sync.png";
import tableEditorScreenshot from "../../../assets/guide/11-cvat-table-editor.png";
import labelInspectorScreenshot from "../../../assets/guide/12-label-inspector.png";
import labelHistoryScreenshot from "../../../assets/guide/13-label-history.png";
import adminApprovalScreenshot from "../../../assets/guide/14-admin-approval.png";
import reviewControlsScreenshot from "../../../assets/guide/15-cvat-review-controls.png";

type GuideTab = "guide" | "roadmap";
type GuideCallout = { number: number; x: number; y: number; label: string };
type GuideScreenshot = { src: string; alt: string; caption: string; callouts?: GuideCallout[]; layout?: "toolbar" };
type GuideStep = { icon: typeof CloudUpload; title: string; description: string; actions: string[]; screenshots:
GuideScreenshot[] };
type DeepDive = { icon: typeof CloudUpload; eyebrow: string; title: string; description: string; note: string;
  screenshots: GuideScreenshot[] };

const GUIDE_STEPS: GuideStep[] = [
  {
    icon: CloudUpload,
    title: translate("Đưa dữ liệu vào Hub"),
    description:
       translate("Tạo dataset rồi tải dữ liệu từ máy cá nhân, CLI hoặc nguồn URL. Với file nén, kiểm tra cây thư mục sau khi giải nén và chọn phần dùng làm dữ liệu hoặc nhãn."),
    actions: ["Tạo dataset", translate("Chọn định dạng nhãn"), translate("Kiểm tra phiên tải lên")],
    screenshots: [{
      src: createDatasetScreenshot,
      alt:
       translate("Màn hình Tạo Dataset với bốn bước thiết lập thông tin, task và dữ liệu"),
      caption:
       translate("Tạo Dataset · Bước thiết lập thông tin"),
    }],
  },
  {
    icon: Search,
    title: translate("Kiểm tra và tìm dữ liệu"),
    description:
       translate("Duyệt theo bảng, lưới hoặc tài liệu nhiều trang. Dùng Data Studio để lọc theo loại nhãn, nội dung và split mà không cần tự viết toàn bộ câu SQL."),
    actions: [translate("Xem ảnh hoặc tài liệu"), translate("Kiểm tra nhãn"), translate("Tạo truy vấn trong Data Studio")],
    screenshots: [{
      src: reviewDataScreenshot,
      alt:
       translate("Màn hình dữ liệu hiển thị danh sách ảnh, trạng thái và số lượng nhãn"),
      caption:
       translate("Dữ liệu · Kiểm tra ảnh và độ phủ nhãn"),
    }, {
      src: dataStudioScreenshot,
      alt:
       translate("Màn hình Data Studio với bộ lọc loại nhãn, nội dung và tên file"),
      caption:
       translate("Data Studio · Tìm kiếm có hướng dẫn"),
    }],
  },
  {
    icon: Users,
    title: translate("Thiết lập nhân sự"),
    description:
       translate("Chọn người phụ trách, reviewer và annotator cho dataset. Hệ thống chia job theo quota, giữ các trang của cùng một tài liệu trong một job và tự cân bằng job chưa bắt đầu."),
    actions: [translate("Chọn vai trò"), translate("Đặt quota"), "Phân công tự động"],
    screenshots: [{
      src: workforceScreenshot,
      alt:
       translate("Màn hình Nhân sự liệt kê job, annotator được giao và trạng thái công việc"),
      caption:
       translate("Nhân sự · Theo dõi phân công và kiểm duyệt"),
    }],
  },
  {
    icon: ListChecks,
    title: translate("Gán nhãn và duyệt"),
    description:
       translate("Annotator làm việc trong CVAT rồi gửi duyệt. Reviewer chấp nhận hoặc trả lại; admin nghiệm thu kết quả cuối cùng trước khi phát hành."),
    actions: [translate("Mở job CVAT"), translate("Gửi reviewer"), translate("Nghiệm thu dataset")],
    screenshots: [{
      src: labelingScreenshot,
      alt: translate("Màn hình Tạo và quản lý job với các task CVAT sẵn sàng"),
      caption:
       translate("Gán nhãn · Tạo job và mở CVAT"),
    }],
  },
  {
    icon: GitCompareArrows,
    title: translate("Đóng băng phiên bản"),
    description:
       translate("Chốt ảnh, nhãn và metadata thành một phiên bản bất biến. Có thể so sánh hai phiên bản, xem thay đổi trên từng file và khôi phục bản đang làm từ phiên bản cũ."),
    actions: ["Tạo phiên bản", translate("So sánh thay đổi"), translate("Khôi phục khi cần")],
    screenshots: [{
      src: versionsScreenshot,
      alt:
       translate("Màn hình Phiên bản hiển thị các bản đã chốt và thao tác dùng cho train hoặc khôi phục"),
      caption:
       translate("Phiên bản · Chốt, phát hành và khôi phục"),
    }],
  },
  {
    icon: Download,
    title: translate("Sử dụng dataset"),
    description:
       translate("Chọn bản đang làm hoặc một phiên bản đã chốt, rồi tải ZIP trực tiếp hoặc dùng CLI. API key cho CLI nằm trong Hồ sơ cá nhân."),
    actions: ["Chọn phiên bản", translate("Tải ZIP hoặc dùng CLI"), translate("Kiểm tra checksum")],
    screenshots: [{
      src: downloadScreenshot,
      alt:
       translate("Hộp thoại tải dataset với lựa chọn phiên bản và lệnh CLI có thể sao chép"),
      caption:
       translate("Tải Dataset · Chọn phiên bản và cách tải"),
    }],
  },
];

const DEEP_DIVES: DeepDive[] = [
  {
    icon: Users,
    eyebrow: translate("ADMIN · PHÂN CÔNG"),
    title: translate("Chia job đúng vai trò và đúng tải"),
    description:
       translate("Admin chọn người phụ trách, reviewer, annotator và quota trước khi tính phương án. Job đang làm hoặc đang duyệt được giữ nguyên để tránh mất công việc."),
    note: translate("Kiểm tra phương án bên dưới trước khi áp dụng. Quota chỉ tác động đến job chưa mở."),
    screenshots: [
      {
        src: workforcePlanningScreenshot,
        alt: translate("Màn hình cấu hình đội ngũ và quota cho annotator, reviewer và người phụ trách"),
        caption: translate("Cấu hình đội ngũ, quota và xem trước phân công"),
        callouts: [{
          number: 1, x: 38, y: 41, label: translate("Chọn người phụ trách, reviewer và annotator"),
        }, {
          number: 2, x: 74, y: 40, label: translate("Đặt giới hạn job active và ngưỡng reject"),
        }, {
          number: 3, x: 39, y: 74, label: translate("Tính phương án trước khi giao việc"),
        }],
      },
      {
        src: workforceReviewScreenshot,
        alt: translate("Danh sách job với người phụ trách, trạng thái đã duyệt và nút mở kiểm tra"),
        caption: translate("Theo dõi trạng thái và mở job kiểm tra"),
        callouts: [{
          number: 1, x: 18, y: 43, label: translate("Lọc theo công việc, người phụ trách hoặc trạng thái"),
        }, {
          number: 2, x: 68, y: 69, label: translate("Xác nhận người đang chịu trách nhiệm"),
        }, {
          number: 3, x: 87, y: 69, label: translate("Mở kiểm tra hoặc trả lại job"),
        }],
      },
    ],
  },
  {
    icon: ListChecks,
    eyebrow: "ANNOTATOR · CVAT",
    title: translate("Gán nhãn, lưu và kiểm tra đồng bộ"),
    description:
       translate("Annotator mở đúng job trong CVAT, tạo hoặc sửa object rồi nhấn Save. Hub nhận nhãn sau mỗi lần lưu và cập nhật trạng thái job."),
    note:
       translate("Chỉ gửi duyệt sau khi thanh trạng thái báo Đã đồng bộ Hub. Nếu còn object lỗi, xử lý trước khi đổi trạng thái job."),
    screenshots: [
      {
        src: cvatSyncScreenshot,
        alt: translate("Canvas CVAT với thanh công cụ gán nhãn, nút Save và thông báo đã đồng bộ Hub"),
        caption: translate("CVAT · Canvas, công cụ nhãn và trạng thái đồng bộ"),
        callouts: [{
          number: 1, x: 3, y: 44, label: translate("Chọn công cụ và kiểu hình học ở thanh bên trái"),
        }, {
          number: 2, x: 8, y: 8, label: translate("Nhấn Save sau khi tạo hoặc sửa nhãn"),
        }, {
          number: 3, x: 17, y: 8, label: translate("Chờ thông báo Đã đồng bộ Hub"),
        }, {
          number: 4, x: 87, y: 18, label: translate("Kiểm tra Objects, Labels và Issues"),
        }],
      },
      {
        src: labelInspectorScreenshot,
        alt: translate("Cửa sổ xem ảnh của Hub với hai bounding box và danh sách nhãn"),
        caption: translate("Hub · Kiểm tra nhanh nhãn đã đồng bộ"),
        callouts: [{
          number: 1, x: 31, y: 52, label: translate("Đối chiếu vị trí và kích thước vùng nhãn"),
        }, {
          number: 2, x: 80, y: 30, label: translate("Kiểm tra lớp nhãn và loại hình học"),
        }, {
          number: 3, x: 91, y: 16, label: translate("Mở chỉnh sửa khi cần quay lại CVAT"),
        }],
      },
    ],
  },
  {
    icon: TableProperties,
    eyebrow: translate("KIE · BẢNG"),
    title: translate("Sửa nội dung bảng ngay trong CVAT"),
    description:
       translate("Với tài liệu KIE hoặc bảng, mở Sửa bảng để chỉnh text theo từng ô. Đối chiếu đúng hàng, cột và nội dung ảnh gốc trước khi áp dụng."),
    note:
       translate("Nút Áp dụng chỉ cập nhật dữ liệu trên canvas. Phải nhấn Save của CVAT thêm một lần để lưu và đồng bộ về Hub."),
    screenshots: [
      {
        src: tableEditorScreenshot,
        alt: translate("Hộp thoại Sửa nội dung bảng trong CVAT với các ô có thể chỉnh sửa và nút Áp dụng"),
        caption: translate("CVAT · Sửa text trong từng ô bảng"),
        callouts: [{
          number: 1, x: 42, y: 35, label: translate("Chỉnh nội dung đúng ô, không nhập lệch hàng hoặc cột"),
        }, {
          number: 2, x: 91, y: 95, label: translate("Nhấn Áp dụng để cập nhật bảng trên canvas"),
        }, {
          number: 3, x: 8, y: 8, label: translate("Sau khi đóng hộp thoại, nhấn Save của CVAT"),
        }],
      },
    ],
  },
  {
    icon: GitCompareArrows,
    eyebrow: "REVIEWER · ADMIN",
    title: translate("Duyệt, trả lại và nghiệm thu phiên bản"),
    description:
       translate("Reviewer duyệt hoặc từ chối từng ảnh. Khi admin nghiệm thu hết job của đợt giao, Hub tự tạo một phiên bản đã duyệt; lỗi phát hành được hiển thị và tự thử lại."),
    note:
       translate("Lịch sử nhãn cho biết chính xác object nào được thêm, xóa hoặc sửa; dùng dữ liệu này thay vì chỉ nhìn trạng thái tổng."),
    screenshots: [
      {
        src: labelHistoryScreenshot,
        alt: translate("Màn hình lịch sử nhãn so sánh trước và sau với chi tiết một vùng được sửa"),
        caption: translate("Reviewer · Đối chiếu thay đổi nhãn trước và sau"),
        callouts: [{
          number: 1, x: 29, y: 52, label: translate("Ảnh và nhãn trước lần lưu"),
        }, {
          number: 2, x: 55, y: 52, label: translate("Ảnh và nhãn sau lần lưu"),
        }, {
          number: 3, x: 85, y: 70, label: translate("Chi tiết object đã thêm, xóa hoặc sửa"),
        }],
      },
      {
        src: adminApprovalScreenshot,
        alt: translate("Trang phiên bản với thông báo chờ admin duyệt, chuông thông báo và nút Duyệt phiên bản"),
        caption: translate("Admin · Duyệt phiên bản trước khi phát hành"),
        callouts: [{
          number: 1, x: 79, y: 4, label: translate("Mở danh sách phiên bản đang chờ duyệt"),
        }, {
          number: 2, x: 63, y: 87, label: translate("Duyệt phiên bản sau khi kiểm tra đủ job"),
        }, {
          number: 3, x: 82, y: 85, label: translate("Xác nhận thông báo tạo phiên bản thành công"),
        }],
      },
    ],
  },
];

const REVIEW_CONTROLS: GuideScreenshot = {
  src: reviewControlsScreenshot,
  alt: translate("Thanh công cụ CVAT có các nút Save, Gửi duyệt, trạng thái Đã đồng bộ và Lịch sử nhãn"),
  caption: translate("CVAT · Các nút lưu, đồng bộ và gửi kiểm duyệt"),
  layout: "toolbar",
  callouts: [{
    number: 1, x: 6.7, y: 50, label: translate("Save: lưu thay đổi nhãn hiện tại"),
  }, {
    number: 2, x: 12.2, y: 50, label: translate("Gửi duyệt: khóa lượt gán nhãn và chuyển job cho reviewer"),
  }, {
    number: 3, x: 17.8, y: 50, label: translate("Đã đồng bộ: Hub đã nhận lần Save mới nhất"),
  }, {
    number: 4, x: 24.4, y: 50, label: translate("Lịch sử nhãn: xem hoặc khôi phục các lần Save của ảnh"),
  }],
};

const JOB_STATES = [
  { label: "Chưa bắt đầu", actor: "Annotator", description: translate("Job đã được giao nhưng chưa mở làm việc.") },
  { label: "Đang gán nhãn", actor: "Annotator", description: translate("Có thể tạo, sửa nhãn và Save nhiều lần.") },
  { label: "Đang đồng bộ…", actor: translate("Hệ thống"), description: translate("Hub đang nhận nhãn; chưa nên gửi duyệt hoặc rời trang.") },
  {
    label: "Đã đồng bộ",
    actor: translate("Hệ thống"),
    description:
     translate("Lần Save mới nhất đã có trên Hub. Đây là điều kiện an toàn để gửi duyệt."),
  },
  {
    label: "Chờ đối tác duyệt",
    actor: "Reviewer",
    description:
     translate("Annotator đã gửi duyệt; reviewer mở job để kiểm tra nhãn và issue."),
  },
  {
    label: "Cần sửa",
    actor: "Annotator",
    description:
     translate("Reviewer yêu cầu sửa. Mở lại job, sửa, Save, chờ đồng bộ rồi gửi lại."),
  },
  {
    label: "Chờ nghiệm thu",
    actor: translate("Admin"),
    description:
     translate("Reviewer đã duyệt đủ ảnh; admin kiểm tra và nghiệm thu job."),
  },
  { label: "Đã nghiệm thu", actor: "Hoàn tất", description: translate("Job đã được admin nghiệm thu. Hub tự tạo phiên bản khi toàn bộ job của đợt giao đạt trạng thái này.") },
] as const;

const ROADMAP_GROUPS = [
  {
    status: "done",
    eyebrow: translate("Đã có"),
    title: translate("Nền tảng quản trị dữ liệu và gán nhãn"),
    description:
       translate("Các luồng chính đã có thể sử dụng xuyên suốt trong cùng hệ thống."),
    items:
       [translate("Đăng nhập dùng chung, ba vai trò Admin Hub, User Hub và Annotator"),
         translate("Ingest từ URL, upload bằng CLI, hỗ trợ dữ liệu ảnh và tài liệu nhiều trang"),
         translate("Lưu S3, checksum, dedup, metadata và lịch sử phiên tải lên"),
         translate("Gán nhãn bằng CVAT, phân công theo dataset, quota và luồng reviewer"),
         translate("Đóng băng, so sánh, khôi phục phiên bản ảnh, nhãn và metadata"),
         translate("Data Studio, tìm theo loại nhãn hoặc nội dung, tải ZIP hoặc CLI"),
         translate("Schema KIE theo dataset, nhãn cấp tài liệu và dataset nhiều task"),
         translate("Prelabel thử một ảnh, chạy cả bộ và tạo phiên bản kết quả"),
         translate("Training qua thiết lập hoặc script, eval, quản lý revision và triển khai IVP")],
  },
  {
    status: "active",
    eyebrow: translate("Đang hoàn thiện"),
    title: translate("Vận hành ổn định ở quy mô lớn"),
    description:
       translate("Tập trung làm rõ trạng thái, khả năng quan sát và trải nghiệm xử lý dữ liệu lớn."),
    items:
       [translate("Theo dõi upload và annotation shard ở quy mô hàng trăm nghìn đến hàng triệu file"),
         translate("Hoàn thiện báo cáo hiệu suất, tải công việc và nguyên nhân reject của annotator"),
         translate("Chuẩn hóa kiểm tra chất lượng cho KIE, QA và bảng nhiều ô"),
         translate("Bổ sung cảnh báo và hướng xử lý trực tiếp tại các tiến trình lỗi")],
  },
  {
    status: "next",
    eyebrow: translate("Kế tiếp"),
    title: translate("Tự động hóa và quản trị nâng cao"),
    description:
       translate("Các hạng mục sẽ được ưu tiên theo nhu cầu vận hành thực tế."),
    items:
       [translate("Dashboard chất lượng theo project, reviewer, annotator và loại tài liệu"),
         translate("Rule tự động kiểm tra nhãn trước khi gửi duyệt hoặc tạo phiên bản"),
         translate("Tìm kiếm toàn văn và tạo subset có thể lưu lại từ Data Studio"),
         translate("Mở rộng thông báo theo sự kiện và tự động hóa sau khi phát hành")],
  },
] as const;

function ScreenshotCallouts({ screenshot, preview }: { screenshot: GuideScreenshot; preview: boolean }): React.JSX
  .Element {
  return <>{screenshot.callouts?.map((callout) => <span className={`guide-callout${preview ? " preview" : ""}`} key=
    {callout.number} style={{ left: `${callout.x}%`, top: `${callout.y}%` }} aria-hidden="true">{callout.number}</
    span>)}</>;
}

function ScreenshotFigure({ screenshot, testId, onPreview }: { screenshot: GuideScreenshot; testId: string;
  onPreview: (value: GuideScreenshot) => void }): React.JSX.Element {
  return <figure className={`guide-annotated-figure${screenshot.layout ? ` ${screenshot.layout}` : ""}`}><button
    type="button" data-testid={testId} onClick={() => onPreview(screenshot)} aria-label={
      formatMessage("Phóng to: {0}", [String(screenshot.caption)])}><span className="guide-image-stage"><img src={screenshot.src} alt={
      screenshot.alt} loading="lazy" /><ScreenshotCallouts screenshot={screenshot} preview={false} /></span><span
      className="guide-zoom-label"><Maximize2 size={16} />{` ${translate("Phóng to")}`}</span></button><figcaption><strong>{
    screenshot.caption}</strong>{screenshot.callouts && <ol>{screenshot.callouts.map((callout) => <li key={
    callout.number}><span>{callout.number}</span>{callout.label}</li>)}</ol>}</figcaption></figure>;
}

function GuideContent({ onPreview }: { onPreview: (screenshot: GuideScreenshot) => void }): React.JSX.Element {
  return <>
    <section className="guide-overview" aria-labelledby="guide-overview-title">
      <div><span className="guide-kicker"><Route size={15} />{` ${translate("Luồng khuyến nghị")}`}</span><h2 id=
        "guide-overview-title">{translate("Từ dữ liệu thô đến phiên bản sẵn sàng sử dụng")}</
        h2><p>{translate("Dataset Hub quản lý dữ liệu, con người và phiên bản. CVAT là không gian gán nhãn nằm trong luồng đó.")}</
        p></div>
      <div className="guide-flow" aria-label={translate("Sáu bước sử dụng Dataset Hub")}>{[translate("Ingest"), translate("Kiểm tra"), translate("Phân công"),
        translate("Gán & duyệt"), translate("Đóng băng"), translate("Sử dụng")].map((label, index) => <span key={label}><strong>{index + 1}</
        strong>{label}{index < 5 && <ArrowRight size={14} aria-hidden="true" />}</span>)}</div>
    </section>
    <GuideWorkflows />
    <details className="guide-visual-walkthrough" data-testid="guide-visual-walkthrough"><summary>{translate("Hướng dẫn bằng hình ảnh")}</summary>
      <p>{translate("Các ảnh minh hoạ giúp nhận diện khu vực thao tác; giao diện có thể thay đổi. Dùng các bước hướng dẫn bên trên cho luồng hiện tại.")}</p>
      <section className="guide-step-grid" aria-label={translate("Hướng dẫn theo chức năng")}>{GUIDE_STEPS.map((step, index) => {
        const StepIcon = step.icon; return <article className="guide-step-card" key={step.title}>
          <div className="guide-step-copy"><div className="guide-step-card-heading"><span className=
            "guide-step-icon"><StepIcon size={20} /></span><span className="guide-step-number">{translate("BƯỚC 0")}{index + 1}</
            span></div><h3>{step.title}</h3><p>{step.description}</p><ul>{step.actions.map((action) => <li key={
            action}><Check size={14} />{action}</li>)}</ul></div>
          <div className={`guide-screenshot-grid${step.screenshots.length > 1 ? " multiple" : ""}`}>{
            step.screenshots.map((screenshot, screenshotIndex) => <ScreenshotFigure key={screenshot.src} screenshot={
              screenshot} testId={`guide-screenshot-${index + 1}-${screenshotIndex + 1}`} onPreview={onPreview} />)}</div>
        </article>;
      })}</section>
      <section className="guide-deep-dives" aria-labelledby="guide-deep-dives-title"><header><span className=
        "guide-kicker"><Sparkles size={15} />{` ${translate("Hướng dẫn chuyên sâu")}`}</span><h2 id=
        "guide-deep-dives-title">{translate("Đồng bộ, gán nhãn và kiểm duyệt trong thực tế")}</
        h2><p>{translate("Các điểm đánh số chỉ vị trí thao tác và nội dung cần kiểm tra theo từng vai trò.")}</p></
        header><article className="guide-review-controls"><div><h3>{translate("Trước khi bấm “Gửi duyệt”")}</
        h3><p>{`${translate("Thao tác theo đúng thứ tự")} `}<strong>{translate("Save → Đã đồng bộ → Gửi duyệt")}</
        strong>{translate(". Save lưu nhãn vào CVAT; “Đã đồng bộ” xác nhận Hub đã nhận dữ liệu; “Gửi duyệt” mới chuyển quyền xử lý sang reviewer.")}</p></div><ScreenshotFigure screenshot={REVIEW_CONTROLS} testId="guide-review-controls"
        onPreview={onPreview} /><div className="guide-job-states" aria-label={translate("Giải thích trạng thái job")}>{
        JOB_STATES.map((state) => <div key={state.label}><strong>{state.label}</strong><span>{state.actor}</span>
          <p>{state.description}</p></div>)}</div><aside><strong>{translate("Nếu hiện “Lỗi đồng bộ”")}</strong><p>{translate("Không bấm Gửi duyệt. Giữ nguyên job, xem nội dung lỗi, thử Save lại; nếu lỗi tiếp tục thì báo admin kèm mã task/job.")}</p>
      </aside></article>{DEEP_DIVES.map((section, sectionIndex) => {
        const SectionIcon = section.icon;
        return <article className="guide-deep-dive" key={section.title}><div className="guide-deep-dive-heading">
          <span className="guide-step-icon"><SectionIcon size={20} /></span><div><span>{section.eyebrow}</span><h3>{
            section.title}</h3><p>{section.description}</p></div></div><div className={
          `guide-deep-screenshots${section.screenshots.length === 1 ? " single" : ""}`}>{section.screenshots.map((
            screenshot, screenshotIndex) => <ScreenshotFigure key={screenshot.src} screenshot={screenshot} testId={
            `guide-deep-screenshot-${sectionIndex + 1}-${screenshotIndex + 1}`} onPreview={onPreview} />)}</div><aside>
          <strong>{translate("Cần nhớ")}</strong><p>{section.note}</p></aside></article>;
      })}</section></details>
    <aside className="guide-role-note"><LockKeyhole size={20} /><div><strong>{translate("Quyền truy cập theo vai trò")}</
      strong><p>{translate("Annotator chỉ thấy CVAT và job được giao. User Hub quản lý dataset được cấp quyền. Admin Hub quản trị tài khoản và toàn bộ dataset.")}</p></div></aside>
  </>;
}

function RoadmapContent(): React.JSX.Element {
  return <section className="roadmap-board" aria-label={translate("Roadmap Dataset Hub")}>{ROADMAP_GROUPS.map((group) => <article className={`roadmap-column ${group.status}`} key={group.status}><header><span className=
    "roadmap-status"><CircleDot size={15} />{group.eyebrow}</span><h2>{group.title}</h2><p>{group.description}</p></
    header><ul>{group.items.map((item) => <li key={item}><span>{group.status === "done" ? <Check size={14} /> :
    group.status === "active" ? <Sparkles size={14} /> : <Flag size={14} />}</span><p>{item}</p></li>)}</ul></
    article>)}</section>;
}

export default function GuideRoadmapPage(): React.JSX.Element {
  const [tab, setTab] = useState<GuideTab>("guide");
  const [preview, setPreview] = useState<GuideScreenshot | null>(null);
  const location = useLocation();
  useEffect(() => { if (location.hash) setTab("guide"); }, [location.hash]);
  useEffect(() => {
    if (tab !== "guide" || !location.hash) return;
    const target = document.getElementById(location.hash.slice(1));
    if (target instanceof HTMLDetailsElement) target.open = true;
    target?.scrollIntoView({ block: "start" });
  }, [location.hash, tab]);
  return <main className="hub-management-page guide-roadmap-page" data-testid="guide-page"><div className="guide-roadmap-shell">
    <DatasetTabHeader title={translate("Hướng dẫn & Roadmap")} description=
      {translate("Tìm hiểu luồng sử dụng và theo dõi hướng phát triển của Dataset Hub.")} actions={null} />
    <div className="guide-tabs" aria-label={translate("Nội dung hướng dẫn")} role="tablist">
      <button type="button" className={tab === "guide" ? "active" : ""} aria-selected={tab === "guide"} role="tab"
        data-testid="guide-tab" onClick={() => setTab("guide")}><BookOpen size={18} /><span><strong>{translate("Hướng dẫn sử dụng")}</
          strong><small>{translate("Hướng dẫn theo luồng công việc")}</small></span></button>
      <button type="button" className={tab === "roadmap" ? "active" : ""} aria-selected={tab === "roadmap"} role=
        "tab" data-testid="roadmap-tab" onClick={() => setTab("roadmap")}><Code2 size={18} /><span><strong>{translate("Roadmap")}</
          strong><small>{translate("Đã làm và kế hoạch tiếp theo")}</small></span></button>
    </div>
    <div className="guide-tab-content" role="tabpanel">{tab === "guide" ? <GuideContent onPreview={setPreview} /> :
      <RoadmapContent />}</div>
    <Modal open={preview !== null} getContainer={false} footer={null} width="min(94vw, 1440px)" title={preview?.caption} onCancel={() => setPreview(null)} destroyOnClose>
      {preview && <><div className="guide-preview-stage"><img className="guide-preview-image" src={preview.src} alt=
        {preview.alt} /><ScreenshotCallouts screenshot={preview} preview /></div>{preview.callouts && <ol className=
        "guide-preview-legend">{preview.callouts.map((callout) => <li key={callout.number}><span>{callout.number}</
          span>{callout.label}</li>)}</ol>}</>}
    </Modal>
  </div></main>;
}
