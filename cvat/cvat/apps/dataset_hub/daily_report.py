"""End-of-day labeling progress email for one engagement (Báo cáo cuối ngày).

Figures are cumulative for the whole engagement, with the day's share beside
them. "Labeled" counts a page once it has saved work (edit or confirmation)
or a review decision, so pages a reviewer accepted without an annotator edit
are not missed. Times are judged in Vietnam time: the team reads the report
there, whatever TZ the server runs in.
"""

import html
import logging
import os
import unicodedata
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.mail import EmailMultiAlternatives, get_connection
from django.db.models import Count, Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from pydantic import BaseModel, Field

from cvat.apps.dataset_hub.dataset_jobs import dataset_annotation_jobs
from cvat.apps.engine.models import (
    HubDatasetEngagement, HubEngagementReport, HubFrameProgress, HubFrameReview, HubPartnerMember,
)

logger = logging.getLogger(__name__)
REPORT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
# A failed send (SMTP down, bad recipient) is retried after this pause, not every poll.
RETRY_AFTER = timedelta(minutes=15)


class MailNotConfigured(RuntimeError):
    pass


class ReportFigures(BaseModel):
    dataset_name: str
    partner_name: str
    report_date: date
    total: int = Field(ge=0)
    labeled: int = Field(ge=0)
    accepted: int = Field(ge=0)
    rejected: int = Field(ge=0)
    annotators: int = Field(ge=0)
    active_annotators: int = Field(ge=0)
    today_labeled: int = Field(ge=0)
    today_accepted: int = Field(ge=0)
    today_rejected: int = Field(ge=0)
    today_active_annotators: int = Field(ge=0)


def local_day_start(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(REPORT_TIMEZONE).date(), time(0), REPORT_TIMEZONE)


def report_figures(database, engagement: HubDatasetEngagement, now: datetime) -> ReportFigures:
    with database.comparison_connection() as connection:
        dataset = connection.execute("""SELECT d.pretty_name, r.n_assets FROM datasets d
            JOIN dataset_readiness r USING(dataset_id) WHERE d.dataset_id=%s""", (engagement.dataset_id,)).fetchone()
    if dataset is None:
        raise ValueError(f"Dataset {engagement.dataset_id} is unavailable; cannot report engagement #{engagement.pk}")
    generation = database.working_state(engagement.dataset_id).generation
    job_ids = list(dataset_annotation_jobs(database, engagement.dataset_id).values_list("pk", flat=True))
    start = local_day_start(now)
    progress = HubFrameProgress.objects.filter(job_id__in=job_ids).filter(
        Q(edited_at__isnull=False) | Q(confirmed_at__isnull=False))
    reviews = HubFrameReview.objects.filter(job_id__in=job_ids, workspace_generation=generation,
        reviewed_at__gte=engagement.created_at)
    labeled = progress.values_list("job_id", "frame").union(reviews.values_list("job_id", "frame")).count()
    today_labeled = progress.filter(Q(edited_at__gte=start) | Q(confirmed_at__gte=start)).count()
    decisions = reviews.aggregate(
        accepted=Count("id", filter=Q(decision="accepted")), rejected=Count("id", filter=Q(decision="rejected")),
        today_accepted=Count("id", filter=Q(decision="accepted", reviewed_at__gte=start)),
        today_rejected=Count("id", filter=Q(decision="rejected", reviewed_at__gte=start)))
    annotators = set(HubPartnerMember.objects.filter(partner_id=engagement.partner_id, user__is_active=True,
        reviewer=False, administrator=False).values_list("user_id", flat=True))
    contributors = set(progress.annotate(person=Coalesce("edited_by", "confirmed_by"))
        .values_list("person", flat=True).distinct())
    today_contributors = set(progress.filter(edited_at__gte=start).values_list("edited_by", flat=True)) | set(
        progress.filter(confirmed_at__gte=start).values_list("confirmed_by", flat=True))
    return ReportFigures(dataset_name=dataset[0], partner_name=engagement.partner.name,
        report_date=now.astimezone(REPORT_TIMEZONE).date(), total=dataset[1], labeled=labeled,
        accepted=decisions["accepted"], rejected=decisions["rejected"],
        annotators=len(annotators), active_annotators=len(annotators & contributors),
        today_labeled=today_labeled, today_accepted=decisions["today_accepted"],
        today_rejected=decisions["today_rejected"], today_active_annotators=len(annotators & today_contributors))


def number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def percent(part: int, whole: int) -> str:
    if whole == 0:
        return "—"
    return f"{part * 100 / whole:.1f}%".replace(".", ",")


def report_rows(figures: ReportFigures) -> list[tuple[str, str, str, str]]:
    """(metric, cumulative, share, today) — shared by the HTML and plain-text bodies."""
    reviewed = figures.accepted + figures.rejected
    return [
        ("Tổng số trang", number(figures.total), "100%", ""),
        ("Đã gán nhãn", number(figures.labeled), percent(figures.labeled, figures.total), number(figures.today_labeled)),
        ("Chưa gán nhãn", number(max(figures.total - figures.labeled, 0)),
            percent(max(figures.total - figures.labeled, 0), figures.total), ""),
        ("Đối tác đã duyệt (đạt)", number(figures.accepted), percent(figures.accepted, figures.total), number(figures.today_accepted)),
        ("Bị từ chối (trả sửa)", number(figures.rejected), percent(figures.rejected, figures.total),
            number(figures.today_rejected)),
        ("Tỉ lệ đạt trên số đối tác đã kiểm tra", f"{number(figures.accepted)}/{number(reviewed)}",
            percent(figures.accepted, reviewed), ""),
        ("Annotator đã hoạt động", f"{number(figures.active_annotators)}/{number(figures.annotators)}",
            percent(figures.active_annotators, figures.annotators), number(figures.today_active_annotators)),
    ]


def report_subject(figures: ReportFigures) -> str:
    return f"[Dataset Hub] Báo cáo gán nhãn {figures.dataset_name} - {figures.report_date:%d/%m/%Y}"


def report_text(figures: ReportFigures) -> str:
    lines = [f"Báo cáo gán nhãn cuối ngày {figures.report_date:%d/%m/%Y}",
        f"Dataset: {figures.dataset_name} · Đối tác: {figures.partner_name}", ""]
    for metric, value, share, today in report_rows(figures):
        lines.append(f"- {metric}: {value} ({share})" + (f" · hôm nay: {today}" if today else ""))
    lines += ["", "Số liệu cộng dồn từ đầu đợt giao; cột \"hôm nay\" tính từ 00:00 giờ Việt Nam.",
        "Annotator đã hoạt động: thành viên annotator có ít nhất một trang đã lưu hoặc xác nhận."]
    return "\n".join(lines)


def report_html(figures: ReportFigures) -> str:
    cell = "padding:8px 12px;border-bottom:1px solid #e5e7eb;"
    rows = "".join(
        f"<tr><td style=\"{cell}\">{html.escape(metric)}</td>"
        f"<td style=\"{cell}text-align:right;font-weight:600\">{html.escape(value)}</td>"
        f"<td style=\"{cell}text-align:right\">{html.escape(share)}</td>"
        f"<td style=\"{cell}text-align:right;color:#4b5563\">{html.escape(today)}</td></tr>"
        for metric, value, share, today in report_rows(figures))
    head = "padding:8px 12px;text-align:right;font-weight:600;color:#4b5563;border-bottom:2px solid #d1d5db;"
    return f"""<!DOCTYPE html><html lang="vi"><body style="margin:0;padding:24px;background:#f9fafb;
font-family:Arial,Helvetica,sans-serif;color:#111827">
<div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:8px;padding:24px">
<h1 style="margin:0 0 4px;font-size:20px">Báo cáo gán nhãn cuối ngày {figures.report_date:%d/%m/%Y}</h1>
<p style="margin:0 0 20px;color:#4b5563">Dataset <strong>{html.escape(figures.dataset_name)}</strong>
· Đối tác <strong>{html.escape(figures.partner_name)}</strong></p>
<table style="width:100%;border-collapse:collapse;font-size:14px">
<thead><tr><th style="{head}text-align:left">Chỉ số</th><th style="{head}">Số lượng</th>
<th style="{head}">Tỉ lệ</th><th style="{head}">Hôm nay</th></tr></thead>
<tbody>{rows}</tbody></table>
<p style="margin:20px 0 0;font-size:12px;color:#6b7280">Số liệu cộng dồn từ đầu đợt giao; cột "Hôm nay" tính từ
00:00 giờ Việt Nam. Annotator đã hoạt động: thành viên annotator có ít nhất một trang đã lưu hoặc xác nhận.</p>
</div></body></html>"""


def mail_setting(name: str) -> str:
    """Values pasted from chats or terminals pick up invisible padding (NBSP, word joiner); drop it at the ends."""
    value = os.environ.get(name, "")
    while value and (value[0].isspace() or unicodedata.category(value[0]) == "Cf"):
        value = value[1:]
    while value and (value[-1].isspace() or unicodedata.category(value[-1]) == "Cf"):
        value = value[:-1]
    return value


def mail_configured() -> bool:
    return bool(mail_setting("SMTP_HOST") and mail_setting("MAIL_FROM"))


def mail_connection():
    host = mail_setting("SMTP_HOST")
    if not host or not mail_setting("MAIL_FROM"):
        raise MailNotConfigured("Chưa cấu hình gửi mail: thiếu SMTP_HOST hoặc MAIL_FROM trong biến môi trường server")
    port = int(mail_setting("SMTP_PORT") or 587)
    # Default by port: 465 is implicit TLS, 25 a plain relay, anything else STARTTLS (SES uses 587).
    security = mail_setting("SMTP_TLS") or {465: "ssl", 25: "none"}.get(port, "starttls")
    if security not in ("ssl", "starttls", "none"):
        raise MailNotConfigured(f"SMTP_TLS phải là ssl, starttls hoặc none, không phải {security!r}")
    return get_connection("django.core.mail.backends.smtp.EmailBackend", host=host, port=port,
        username=mail_setting("SMTP_USER") or None, password=mail_setting("SMTP_PASS") or None,
        use_ssl=security == "ssl", use_tls=security == "starttls", timeout=30, fail_silently=False)


def report_recipients(report: HubEngagementReport) -> list[str]:
    return sorted(set(report.recipients.filter(is_active=True).exclude(email="").values_list("email", flat=True)))


def send_report(database, report: HubEngagementReport, now: datetime) -> list[str]:
    recipients = report_recipients(report)
    if not recipients:
        raise ValueError("Không có người nhận nào còn hoạt động và có email")
    figures = report_figures(database, report.engagement, now)
    message = EmailMultiAlternatives(report_subject(figures), report_text(figures), mail_setting("MAIL_FROM"),
        recipients, connection=mail_connection())
    message.attach_alternative(report_html(figures), "text/html")
    message.send()
    return recipients


def claim_report(report_id: int, now: datetime) -> bool:
    """One conditional UPDATE decides which server process sends today's report."""
    today = now.astimezone(REPORT_TIMEZONE).date()
    return HubEngagementReport.objects.filter(pk=report_id, enabled=True, engagement__closed_at=None).filter(
        Q(last_sent_on=None) | Q(last_sent_on__lt=today)).filter(
        Q(claimed_at=None) | Q(claimed_at__lt=now - RETRY_AFTER)).update(claimed_at=now) == 1


def due_report_ids(now: datetime) -> list[int]:
    local = now.astimezone(REPORT_TIMEZONE)
    return list(HubEngagementReport.objects.filter(enabled=True, engagement__closed_at=None,
        send_at__lte=local.time()).filter(Q(last_sent_on=None) | Q(last_sent_on__lt=local.date()))
        .values_list("pk", flat=True))


def send_due_reports(database, now: datetime | None = None) -> None:
    now = now or timezone.now()
    for report_id in due_report_ids(now):
        if not claim_report(report_id, now):
            continue
        report = HubEngagementReport.objects.select_related("engagement__partner").get(pk=report_id)
        try:
            recipients = send_report(database, report, now)
        except Exception as error:
            HubEngagementReport.objects.filter(pk=report_id).update(last_error=f"{type(error).__name__}: {error}"[:2000])
            logger.exception("Daily report failed; retrying later", extra={"engagement_id": report_id})
            continue
        HubEngagementReport.objects.filter(pk=report_id).update(
            last_sent_on=now.astimezone(REPORT_TIMEZONE).date(), claimed_at=None, last_error="")
        logger.info("Daily report sent", extra={"engagement_id": report_id, "recipients": len(recipients)})
