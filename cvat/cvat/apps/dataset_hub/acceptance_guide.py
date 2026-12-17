"""How-to email for an acceptance pool member: working the desk, and reviewing labels with Claude through MCP.

One message per person, so each can carry that person's own job count and a job number they actually hold for
the example prompts. Every recipient counts against the daily SMTP quota.
"""

import html
from dataclasses import dataclass


@dataclass(frozen=True)
class GuideFacts:
    name: str
    dataset_name: str
    partner_name: str
    open_jobs: int
    open_images: int
    example_job: int | None
    desk_url: str
    mcp_url: str
    sender: str


def number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def holding(facts: GuideFacts) -> str:
    if not facts.open_jobs:
        return "Hiện bạn chưa giữ job nào; admin sẽ chia job cho bạn."
    return f"Hiện bạn đang giữ {number(facts.open_jobs)} job ({number(facts.open_images)} ảnh) chờ nghiệm thu."


def desk_steps(facts: GuideFacts) -> list[str]:
    return [
        f"Mở trang Nghiệm thu (mục \"Nghiệm thu\" trên thanh đầu trang của Hub) và chọn đợt giao {facts.dataset_name}.",
        ("Ở khung \"Mẫu kiểm tra\", bấm \"Lấy mẫu từ … job của tôi\". Hub lấy ngẫu nhiên ảnh trong các job bạn giữ "
        "theo tỉ lệ bạn đặt (mặc định 5%, ít nhất 20 ảnh)."),
        ("Xem từng ảnh mẫu và bấm Đạt hoặc Lỗi. Khi bấm Lỗi, ghi rõ sai ở đâu để bên kiểm duyệt sửa. "
        "Bấm vào ảnh để mở đúng ảnh đó trong CVAT."),
        ("Xem hết mẫu thì bấm \"Nghiệm thu … job\" cho các job không có ảnh lỗi. Với job có ảnh lỗi, bấm "
        "\"Trả #… về kiểm duyệt\": job quay về bước kiểm duyệt của đối tác, kèm ghi chú của bạn."),
        "Không kịp làm thì ở bảng \"Job chờ nghiệm thu\", chọn job rồi \"Chuyển cho…\" người khác trong nhóm.",
    ]


def prompts(facts: GuideFacts) -> list[str]:
    job = str(facts.example_job) if facts.example_job is not None else "12345"
    return [f"Review job {job}", f"Review job {job}, nếu không có lỗi thì nhận job",
        f"Review job {job} rồi trả job kèm các lỗi tìm được",
        f"Liệt kê các ảnh còn phải sửa của dataset {facts.dataset_name}"]


def install_command(facts: GuideFacts) -> str:
    return (f"claude mcp add --scope user --transport http dataset-hub {facts.mcp_url} "
            "--header \"X-API-Key: <token MCP của bạn>\"")


CLAUDE_INTRO = ("Claude xem ảnh và nhãn của job rồi liệt kê chỗ sai kèm link CVAT. Bạn cần cài Claude Code và một token "
    "MCP của riêng bạn: vào Dataset Hub → Hồ sơ → Mật khẩu & API key, thẻ Token MCP tạm thời, bấm Tạo token "
    "(token dùng 7 ngày; không đưa token cho người khác).")
CLAUDE_CHECK = ("Mở phiên Claude Code mới, chạy claude mcp list: thấy dataset-hub báo Connected là xong. "
    "Dùng app Claude Desktop thay cho Claude Code thì làm theo phần Claude Desktop hiện ngay dưới token vừa tạo.")
CLAUDE_NOTES = ("Claude chỉ nhận hoặc trả job khi bạn nói rõ, và Claude Code hỏi bạn trước khi gửi. Claude có thể sai: "
    "đọc kết quả trước khi đồng ý. Ảnh được gửi lên Anthropic để Claude xem. Bạn chỉ nhận hoặc trả được job mình đang giữ.")


def guide_subject(facts: GuideFacts) -> str:
    return f"[Dataset Hub] Hướng dẫn nghiệm thu {facts.dataset_name}"


def guide_text(facts: GuideFacts) -> str:
    lines = [f"Chào {facts.name},", "",
        f"Bạn đang ở nhóm nghiệm thu của đợt giao {facts.dataset_name} · {facts.partner_name}. {holding(facts)}",
        f"Trang Nghiệm thu: {facts.desk_url}", "", "1. Nghiệm thu trên Hub"]
    lines += [f"   {index}) {step}" for index, step in enumerate(desk_steps(facts), 1)]
    lines += ["", "2. Nhờ Claude review nhãn (không bắt buộc)", f"   {CLAUDE_INTRO}", "   Cài một lần trong terminal:",
        f"   {install_command(facts)}", f"   {CLAUDE_CHECK}", "   Câu lệnh mẫu:"]
    lines += [f"   - {prompt}" for prompt in prompts(facts)]
    lines += [f"   {CLAUDE_NOTES}", "", f"Email này do {facts.sender} gửi từ Dataset Hub."]
    return "\n".join(lines)


def guide_html(facts: GuideFacts) -> str:
    e = html.escape
    steps = "".join(f"<li style=\"margin:0 0 8px\">{e(step)}</li>" for step in desk_steps(facts))
    examples = "".join(f"<li style=\"margin:0 0 4px\">&ldquo;{e(prompt)}&rdquo;</li>" for prompt in prompts(facts))
    heading = "margin:28px 0 10px;font-size:16px;color:#111827"
    return f"""<!DOCTYPE html><html lang="vi"><body style="margin:0;padding:24px;background:#f9fafb;
font-family:Arial,Helvetica,sans-serif;color:#1f2937;font-size:14px;line-height:1.55">
<div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:8px;padding:28px">
<p style="margin:0 0 4px;color:#6b7280;font-size:12px;letter-spacing:.04em;text-transform:uppercase">Dataset Hub · Nghiệm thu</p>
<h1 style="margin:0 0 16px;font-size:20px;color:#111827">Hướng dẫn nghiệm thu {e(facts.dataset_name)}</h1>
<p style="margin:0 0 8px">Chào {e(facts.name)},</p>
<p style="margin:0 0 20px">Bạn đang ở nhóm nghiệm thu của đợt giao <strong>{e(facts.dataset_name)}</strong>
· {e(facts.partner_name)}. {e(holding(facts))}</p>
<p style="margin:0"><a href="{e(facts.desk_url)}" style="display:inline-block;padding:10px 18px;border-radius:6px;
background:#e60028;color:#ffffff;font-weight:600;text-decoration:none">Mở trang Nghiệm thu</a></p>
<h2 style="{heading}">1. Nghiệm thu trên Hub</h2>
<ol style="margin:0;padding-left:20px">{steps}</ol>
<h2 style="{heading}">2. Nhờ Claude review nhãn <span style="font-weight:400;color:#6b7280">(không bắt buộc)</span></h2>
<p style="margin:0 0 10px">{e(CLAUDE_INTRO)}</p>
<p style="margin:0 0 6px">Cài một lần trong terminal:</p>
<pre style="margin:0 0 10px;padding:12px;border-radius:6px;background:#f3f4f6;font-family:Consolas,monospace;font-size:12px;
white-space:pre-wrap;overflow-wrap:anywhere">{e(install_command(facts))}</pre>
<p style="margin:0 0 10px">{e(CLAUDE_CHECK)}</p>
<p style="margin:0 0 6px">Câu lệnh mẫu:</p>
<ul style="margin:0 0 12px;padding-left:20px">{examples}</ul>
<p style="margin:0;padding:10px 12px;border-left:3px solid #f59e0b;background:#fffbeb;font-size:13px">{e(CLAUDE_NOTES)}</p>
<p style="margin:24px 0 0;font-size:12px;color:#6b7280">Email này do {e(facts.sender)} gửi từ Dataset Hub.</p>
</div></body></html>"""
