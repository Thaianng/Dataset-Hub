"""Hub administrators configure, preview and test-send an engagement's daily report."""

import smtplib

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.daily_report import (
    MailNotConfigured, mail_configured, report_figures, report_html, report_subject, send_report,
)
from cvat.apps.dataset_hub.partner_views import administrator
from cvat.apps.engine.models import HubDatasetEngagement, HubEngagementReport

MAX_RECIPIENTS = 200


class ReportSettings(serializers.Serializer):
    enabled = serializers.BooleanField()
    send_at = serializers.TimeField(input_formats=["%H:%M", "%H:%M:%S"])
    recipient_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=True,
        max_length=MAX_RECIPIENTS)


def require_administrator(request: Request) -> None:
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators manage the daily report")


def report_state(engagement: HubDatasetEngagement) -> dict:
    report = HubEngagementReport.objects.filter(engagement=engagement).first()
    people = get_user_model().objects.filter(is_active=True).order_by("username").values("id", "username", "email")
    return {
        "enabled": report.enabled if report else False,
        "send_at": (report.send_at if report else HubEngagementReport._meta.get_field("send_at").default).strftime("%H:%M"),
        "recipient_ids": sorted(report.recipients.values_list("pk", flat=True)) if report else [],
        "last_sent_on": report.last_sent_on.isoformat() if report and report.last_sent_on else None,
        "last_error": report.last_error if report else "",
        "mail_configured": mail_configured(),
        "candidates": [{"id": row["id"], "username": row["username"], "email": row["email"]} for row in people],
    }


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def daily_report(request: Request, engagement_id: int) -> Response:
    require_administrator(request)
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id)
    if request.method == "PUT":
        draft = ReportSettings(data=request.data)
        draft.is_valid(raise_exception=True)
        values = draft.validated_data
        wanted = set(values["recipient_ids"])
        people = list(get_user_model().objects.filter(pk__in=wanted, is_active=True).exclude(email=""))
        missing = wanted - {person.pk for person in people}
        if missing:
            raise ValidationError({"recipient_ids": f"Người nhận phải là tài khoản đang hoạt động và có email: {sorted(missing)}"})
        if values["enabled"] and not people:
            raise ValidationError({"recipient_ids": "Chọn ít nhất một người nhận trước khi bật báo cáo"})
        report, _ = HubEngagementReport.objects.update_or_create(engagement=engagement, defaults={
            "enabled": values["enabled"], "send_at": values["send_at"], "updated_by": request.user.pk})
        report.recipients.set(people)
        audit.record(request, "workflow", "engagement.daily_report_changed", partner_id=engagement.partner_id,
            target=f"engagement #{engagement.pk}", detail={"enabled": values["enabled"],
                "send_at": values["send_at"].strftime("%H:%M"), "recipients": sorted(person.username for person in people)})
    return Response(report_state(engagement))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def daily_report_preview(request: Request, engagement_id: int) -> Response:
    require_administrator(request)
    engagement = get_object_or_404(HubDatasetEngagement.objects.select_related("partner"), pk=engagement_id)
    figures = report_figures(hub_application.state.storage.database, engagement, timezone.now())
    return Response({"subject": report_subject(figures), "html": report_html(figures), "figures": figures.model_dump(mode="json")})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_daily_report(request: Request, engagement_id: int) -> Response:
    """Send now to the saved recipients; the scheduled send for today still happens."""
    require_administrator(request)
    report = HubEngagementReport.objects.select_related("engagement__partner").filter(engagement_id=engagement_id).first()
    if report is None:
        raise ValidationError("Lưu cấu hình báo cáo trước khi gửi thử")
    try:
        recipients = send_report(hub_application.state.storage.database, report, timezone.now())
    except (MailNotConfigured, ValueError) as error:
        raise ValidationError(str(error)) from error
    except (smtplib.SMTPException, OSError) as error:
        return Response({"detail": f"Máy chủ mail không gửi được: {type(error).__name__}: {error}"}, status=502)
    audit.record(request, "workflow", "engagement.daily_report_sent", partner_id=report.engagement.partner_id,
        target=f"engagement #{engagement_id}", detail={"recipients": len(recipients)})
    return Response({"recipients": recipients})
