"""Account and provisioning operations scoped to one external annotation partner."""

from uuid import uuid4
from django.db import transaction
from django.shortcuts import get_object_or_404
from psycopg.types.json import Jsonb
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError, APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application
from storage_api.cvat_client import CVATError, CVATRequestError
from storage_api.errors import ConflictError
from storage_api.task_contracts import CVAT_FORMATS
from storage_api.routers.cvat_provision import ProvisionRunConfig
from storage_api.cvat_provision_labels import label_options, validate_label_names
from storage_api.cvat_annotations import CVATAnnotationError
from cvat.apps.engine.models import HubAnnotationPartner, HubPartnerMember, HubDatasetEngagement, HubEngagementQuota
from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.partner_scope import partner_membership
from cvat.apps.dataset_hub.partner_views import administrator, require_reviewer
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, capacity_transaction


class AccountDraft(serializers.Serializer):
    display_name = serializers.CharField(max_length=150)
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    email = serializers.EmailField(allow_blank=True)


class PartnerAccountDraft(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    account = AccountDraft()


class TeamAccountDraft(AccountDraft):
    reviewer = serializers.BooleanField()


class ProvisionDraft(serializers.Serializer):
    task = serializers.ChoiceField(choices=sorted(CVAT_FORMATS))
    labels = serializers.ListField(child=serializers.CharField(max_length=200), max_length=500)
    target_jobs = serializers.IntegerField(min_value=1, max_value=1000)
    images_per_job = serializers.IntegerField(min_value=1, max_value=10000, required=False, allow_null=True, default=None)


def create_external_account(display_name: str, username: str, password: str, email: str) -> int:
    database = hub_application.state.storage.database
    identifier = uuid4()
    try:
        database.create_password_user(identifier, display_name, b"", False, username, password, email, True)
    except ConflictError as error:
        raise CapacityConflict(str(error)) from error
    except CVATRequestError as error:
        if error.status_code == 400:
            raise ValidationError(str(error)) from error
        raise APIException(str(error)) from error
    except CVATError as error:
        raise APIException(str(error)) from error
    native_id = database.cvat_user_id(identifier)
    if native_id is None:
        raise APIException(f"Account {username!r} was created without a CVAT identity; ask the administrator to repair the account before retrying")
    return native_id


def member_rows(partner: HubAnnotationPartner) -> list[dict[str, str | int | bool]]:
    return [{"id": member.user_id, "name": member.user.username, "reviewer": member.reviewer,
        "administrator": member.administrator, "active": member.user.is_active}
        for member in partner.hubpartnermember_set.select_related("user").order_by("user__username")]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_partner_account(request: Request) -> Response:
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators may create partners")
    body = PartnerAccountDraft(data=request.data)
    body.is_valid(raise_exception=True)
    values = body.validated_data
    # Reserve the partner name before creating the linked account on the other database.
    with capacity_transaction():
        if HubAnnotationPartner.objects.filter(name=values["name"]).exists():
            raise CapacityConflict("Partner name already exists")
        partner = HubAnnotationPartner.objects.create(name=values["name"])
        native_id = create_external_account(**values["account"])
        HubPartnerMember.objects.create(partner=partner, user_id=native_id, reviewer=True, administrator=True)
        audit.record(request, "access", "partner.created", partner_id=partner.pk, subject_id=native_id, target=partner.name,
            detail={"administrator": {"user_id": native_id, "username": values["account"]["username"]}})
    return Response({"id": partner.pk, "name": partner.name, "members": member_rows(partner)}, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_partner_administrator(request: Request, partner_id: int) -> Response:
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators may provision partner administrators")
    partner = get_object_or_404(HubAnnotationPartner, pk=partner_id)
    body = AccountDraft(data=request.data)
    body.is_valid(raise_exception=True)
    with transaction.atomic():
        native_id = create_external_account(**body.validated_data)
        HubPartnerMember.objects.create(partner=partner, user_id=native_id, reviewer=True, administrator=True)
        audit.record(request, "access", "partner.member_added", partner_id=partner.pk, subject_id=native_id,
            target=body.validated_data["username"], detail={"role": "administrator"})
    return Response({"id": partner.pk, "name": partner.name, "members": member_rows(partner)}, status=201)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def portal_team(request: Request) -> Response:
    member = partner_membership(request.user.pk)
    if member is None:
        raise PermissionDenied("This account is not assigned to an annotation partner")
    if request.method == "POST":
        if not member.administrator:
            raise PermissionDenied("Only your partner administrator may create team accounts")
        body = TeamAccountDraft(data=request.data)
        body.is_valid(raise_exception=True)
        values = body.validated_data
        with transaction.atomic():
            native_id = create_external_account(values["display_name"], values["username"], values["password"], values["email"])
            HubPartnerMember.objects.create(partner=member.partner, user_id=native_id, reviewer=values["reviewer"], administrator=False)
            audit.record(request, "access", "partner.member_added", partner_id=member.partner_id, subject_id=native_id,
                target=values["username"], detail={"role": "reviewer" if values["reviewer"] else "annotator"})
    return Response({"id": member.partner_id, "name": member.partner.name,
        "role": "administrator" if member.administrator else "reviewer" if member.reviewer else "annotator",
        "members": member_rows(member.partner) if member.reviewer else [], "tasks": sorted(CVAT_FORMATS)})


class MemberPasswordDraft(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=256)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def reset_portal_member_password(request: Request, user_id: int) -> Response:
    """Let a partner administrator set a new password for an ordinary member of their own team."""
    from cvat.apps.iam.dataset_hub import set_account_password

    actor = partner_membership(request.user.pk)
    if actor is None or not actor.administrator:
        raise PermissionDenied("Chỉ quản trị đối tác được đặt lại mật khẩu cho thành viên trong đội ngũ của mình.")
    body = MemberPasswordDraft(data=request.data)
    body.is_valid(raise_exception=True)
    target = get_object_or_404(HubPartnerMember.objects.select_related("user"), partner_id=actor.partner_id, user_id=user_id,
        user__is_active=True)
    if target.administrator or target.user.is_staff or target.user.is_superuser or user_id == request.user.pk:
        raise PermissionDenied("Không thể đặt lại mật khẩu cho quản trị đối tác hoặc quản trị hệ thống. "
            "Đổi mật khẩu của chính bạn trong Hồ sơ.")
    if HubPartnerMember.objects.filter(user_id=user_id).exclude(pk=target.pk).exists():
        raise PermissionDenied("Tài khoản thuộc nhiều đối tác. Nhờ quản trị Hub đặt lại mật khẩu.")
    set_account_password(target.user, body.validated_data["password"])
    audit.record(request, "access", "partner.member_password_reset", partner_id=actor.partner_id, subject_id=user_id,
        target=target.user.username, detail={"reviewer": target.reviewer})
    return Response(status=204)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def delete_portal_member(request: Request, user_id: int) -> Response:
    """Delete a partner login without changing job content, decisions or issues."""
    from cvat.apps.iam.dataset_hub import revoke_sessions
    from cvat.apps.iam.keycloak_admin import delete_identity, KeycloakProvisioningError
    from django.conf import settings

    database = hub_application.state.storage.database
    with capacity_transaction(), database.comparison_connection() as db:
        actor = partner_membership(request.user.pk)
        if actor is None or not actor.administrator:
            raise PermissionDenied("Chỉ quản trị đối tác được xóa thành viên trong đội ngũ của mình.")
        owner = database.resolve_cvat_user(request.user.pk)
        if owner is None:
            raise PermissionDenied("Tài khoản quản trị đối tác đã bị thu hồi quyền truy cập.")
        target = get_object_or_404(HubPartnerMember.objects.select_for_update().select_related("user"),
            partner_id=actor.partner_id, user_id=user_id)
        if target.administrator or target.user.is_staff or target.user.is_superuser or user_id == request.user.pk:
            raise CapacityConflict("Không thể xóa tài khoản quản trị đối tác hoặc quản trị hệ thống.")
        if HubPartnerMember.objects.filter(user_id=user_id).exclude(pk=target.pk).exists():
            raise CapacityConflict("Tài khoản thuộc nhiều đối tác. Nhờ quản trị Hub xử lý liên kết trước khi xóa.")
        account = db.execute("SELECT user_id,is_admin,is_annotator,keycloak_subject FROM users WHERE cvat_user_id=%s FOR UPDATE",
            (user_id,)).fetchone()
        if account is None or account[1] or not account[2]:
            raise CapacityConflict("Tài khoản chưa có liên kết annotator hợp lệ. Nhờ quản trị Hub kiểm tra trước khi xóa.")
        if db.execute("SELECT 1 FROM datasets WHERE owner_id=%s LIMIT 1", (account[0],)).fetchone():
            raise CapacityConflict("Tài khoản còn sở hữu dataset. Nhờ quản trị Hub bàn giao dataset trước khi xóa.")
        if settings.KEYCLOAK_ENABLED and account[3] is not None:
            try:
                delete_identity(account[3])
            except KeycloakProvisioningError as error:
                raise APIException(str(error)) from error
        revoke_sessions(user_id)
        HubEngagementQuota.objects.filter(user_id=user_id).delete()
        target.delete()
        # Native SET_NULL relations retain jobs, issues and comments; review history stores scalar actor IDs.
        target.user.delete()
        audit.record(request, "access", "partner.member_removed", partner_id=actor.partner_id, subject_id=user_id,
            target=target.user.username, detail={"reviewer": target.reviewer})
        # Keep only an anonymous audit key for metadata foreign keys, with no usable credentials or profile.
        db.execute("""UPDATE users SET display_name=%s,disabled_at=coalesce(disabled_at,clock_timestamp()),
            api_key_hash=NULL,keycloak_subject=NULL,cvat_disabled_at=clock_timestamp() WHERE user_id=%s""",
            (f"deleted-account:{account[0]}", account[0]))
    return Response(status=204)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engagement_label_options(request: Request, engagement_id: int) -> Response:
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
    require_reviewer(request, engagement)
    try:
        return Response(label_options(hub_application.state.storage, engagement.dataset_id).model_dump())
    except CVATAnnotationError as error:
        raise ValidationError(str(error)) from error
    except CVATError as error:
        raise APIException(str(error)) from error


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def provision_engagement(request: Request, engagement_id: int) -> Response:
    body = ProvisionDraft(data=request.data)
    body.is_valid(raise_exception=True)
    values = body.validated_data
    storage = hub_application.state.storage
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
    require_reviewer(request, engagement)
    # Queuing takes no dataset lock: the synchronizer holds it for tens of seconds per saved task while partners
    # annotate. The provision worker re-checks deletion, restore and the engagement under the lock before
    # creating anything, and the synchronizer yields to the queued run.
    try:
        validate_label_names(storage, engagement.dataset_id, values["task"], values["labels"])
    except CVATAnnotationError as error:
        raise ValidationError({"labels": str(error)}) from error
    except CVATError as error:
        raise APIException(str(error)) from error
    with capacity_transaction():
        engagement.refresh_from_db()
        if engagement.closed_at is not None or engagement.released_version is not None:
            raise CapacityConflict("This engagement has finished. Ask the Hub administrator for a new engagement.")
        if storage.database.cvat_assignment_deletion(engagement.dataset_id) is not None:
            raise CapacityConflict("Wait for the dataset's assignment deletion to finish before creating jobs")
        dataset = storage.database.dataset(engagement.dataset_id)
        if dataset is None:
            raise ValidationError("Assigned dataset no longer exists")
        with storage.database.comparison_connection() as db:
            previous = db.execute("SELECT state,configuration FROM cvat_provision_runs WHERE dataset_id=%s", (engagement.dataset_id,)).fetchone()
            if previous and previous[0] == "queued":
                raise CapacityConflict("Job creation is already queued; wait for it to finish")
            plan = ProvisionRunConfig(**values, initial_task_count=len(storage.database.cvat_tasks(engagement.dataset_id)), engagement_id=engagement.pk)
            if previous and previous[0] == "failed":
                failed = ProvisionRunConfig.model_validate(previous[1])
                if failed.engagement_id == engagement.pk and failed.task == plan.task and failed.labels == plan.labels and failed.target_jobs == plan.target_jobs \
                        and failed.images_per_job == plan.images_per_job:
                    plan = failed
            # Without the dataset lock, the upsert itself refuses to replace a run queued meanwhile.
            queued = db.execute("""INSERT INTO cvat_provision_runs(dataset_id,configuration,cvat_user_id,actor,state,error)
                VALUES(%s,%s,%s,%s,'queued',NULL) ON CONFLICT(dataset_id) DO UPDATE SET
                configuration=EXCLUDED.configuration,cvat_user_id=EXCLUDED.cvat_user_id,
                actor=EXCLUDED.actor,state='queued',error=NULL,updated_at=now()
                WHERE cvat_provision_runs.state <> 'queued' RETURNING 1""",
                (engagement.dataset_id, Jsonb(plan.model_dump()), engagement.created_by, f"partner:{engagement.partner_id}:user:{request.user.pk}")).fetchone()
            if queued is None:
                raise CapacityConflict("Job creation is already queued; wait for it to finish")
        audit.record(request, "workflow", "engagement.jobs_requested", partner_id=engagement.partner_id,
            target=f"engagement #{engagement.pk}", detail={"task": plan.task, "labels": plan.labels,
                "target_jobs": plan.target_jobs, "images_per_job": plan.images_per_job})
    return Response({"state": "queued"}, status=202)
