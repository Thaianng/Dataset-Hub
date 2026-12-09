"""Forward CVAT sessions to Hub after DRF authentication and CSRF checks."""

import json
import os
from collections.abc import AsyncIterator, Mapping
from uuid import UUID

import httpx
from asgiref.sync import async_to_sync
from storage_api.app import app as hub_application
from django.http import HttpResponse
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.db import close_old_connections, transaction
from django.conf import settings
from django.contrib.auth.models import Group
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from cvat.apps.iam.models import User
from allauth.socialaccount.models import SocialAccount
from cvat.apps.iam.keycloak_admin import (
    KeycloakProvisioningError,
    delete_identity,
    disable_identity,
    provision_identity,
    set_identity_email,
    set_identity_password,
)
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request

async def request_chunks(stream: httpx.SyncByteStream) -> AsyncIterator[bytes]:
    for chunk in stream:
        yield chunk


async def invoke_hub(prepared: httpx.Request) -> httpx.Response:
    if not isinstance(prepared.stream, httpx.SyncByteStream):
        raise TypeError("Hub request preparation requires a synchronous body stream")
    forwarded = httpx.Request(prepared.method, prepared.url, headers=prepared.headers, content=request_chunks(prepared.stream))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=hub_application)) as client:
        return await client.send(forwarded)



@api_view(["GET", "POST", "PUT", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def proxy(request: Request, path: str) -> HttpResponse:
    headers = {
        "X-CVAT-Proxy-Secret": os.environ["CVAT_PROXY_SECRET"],
        "X-CVAT-User-ID": str(request.user.pk),
        "Content-Type": request.headers.get("Content-Type", "application/json"),
    }
    if path == "me/cvat-link":
        headers["X-API-Key"] = request.headers.get("X-API-Key", "")
    if request.content_type.split(";", 1)[0] == "multipart/form-data":
        headers.pop("Content-Type")
        files = [(key, (upload.name, upload.file, upload.content_type)) for key, uploads in request.FILES.lists() for upload in uploads]
    else:
        body = json.dumps(request.data).encode() if request.data else b""
        files = None
    query = request.META.get("QUERY_STRING", "")
    url = f"http://dataset-hub/v1/{path}"
    if query:
        url = f"{url}?{query}"
    if files is None:
        prepared = httpx.Request(request.method, url, headers=headers, content=body)
    else:
        fields = {key: request.data.getlist(key) for key in request.data if key not in request.FILES}
        prepared = httpx.Request(request.method, url, headers=headers, data=fields, files=files)
    # The Hub handler borrows its own connection in a different worker thread.
    close_old_connections()
    response = async_to_sync(invoke_hub)(prepared)
    result = HttpResponse(response.content, status=response.status_code)
    for name in ("Content-Type", "Content-Disposition", "Location"):
        if name in response.headers:
            result[name] = response.headers[name]
    result["Cache-Control"] = "no-store"
    return result



@api_view(["POST"])
@permission_classes([IsAdminUser])
def create_account(request: Request) -> Response:
    """Create a CVAT password account and provision SSO only when enabled."""
    return create_native_account(request.data)


def create_native_account(values: Mapping[str, object]) -> Response:
    """Shared provisioning interface for authenticated CVAT and trusted Hub callers."""
    serializer = HubAccountSerializer(data=values)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    user = User(username=values["username"], email=values["email"])
    try:
        validate_password(values["password"], user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({"password": error.messages}) from error
    user.set_password(values["password"])
    user.is_staff = values["is_admin"]
    user.is_superuser = values["is_admin"]
    if not settings.KEYCLOAK_ENABLED:
        if User.objects.filter(username=values["username"]).exists():
            raise serializers.ValidationError({"username": "A user with that username already exists"})
        user.save()
        return Response({"id": user.pk, "keycloak_subject": None}, status=201)
    role = "annotator" if values["is_annotator"] else "hub-admin" if values["is_admin"] else "hub-user"
    try:
        identity = provision_identity(values["hub_user_id"], values["username"], values["password"],
                                      values["email"], values["display_name"], role)
    except KeycloakProvisioningError as error:
        raise serializers.ValidationError({"keycloak": str(error)}) from error
    linked_account = SocialAccount.objects.filter(
        provider="keycloak", uid=str(identity.subject),
    ).select_related("user").first()
    if linked_account is not None:
        if linked_account.user.username != values["username"]:
            raise serializers.ValidationError({"username": "Keycloak identity is linked to another CVAT username"})
        return Response({"id": linked_account.user.pk, "keycloak_subject": str(identity.subject)}, status=200)
    if not identity.created:
        raise serializers.ValidationError({"username": "This username already exists in Viettel SSO and is not linked to Dataset Hub"})
    if User.objects.filter(username=values["username"]).exists():
        if identity.created:
            delete_identity(identity.subject)
        raise serializers.ValidationError({"username": "A user with that username already exists"})
    try:
        with transaction.atomic():
            user.save()
            SocialAccount.objects.create(user=user, provider="keycloak", uid=str(identity.subject), extra_data={})
    except Exception:
        if identity.created:
            delete_identity(identity.subject)
        raise
    return Response({"id": user.pk, "keycloak_subject": str(identity.subject)}, status=201)


class HubAccountSerializer(serializers.Serializer):
    hub_user_id = serializers.UUIDField()
    display_name = serializers.CharField(max_length=150)
    username = serializers.CharField(max_length=150, validators=[UnicodeUsernameValidator()])
    email = serializers.EmailField(allow_blank=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=256)
    is_admin = serializers.BooleanField()
    is_annotator = serializers.BooleanField()


class HubAccountUpdateSerializer(serializers.Serializer):
    transfer_to = serializers.IntegerField(required=False, min_value=1)
    is_active = serializers.BooleanField(required=False)
    is_admin = serializers.BooleanField(required=False)
    email = serializers.EmailField(required=False, allow_blank=True)


class HubAccountPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=256)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def update_account_password(request: Request, user_id: int) -> Response:
    serializer = HubAccountPasswordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = get_object_or_404(User, pk=user_id, is_active=True)
    set_account_password(user, serializer.validated_data["password"])
    return Response(status=204)


def set_account_password(user: User, password: str) -> None:
    """Set a login password on CVAT and the linked Keycloak identity, then end the account's open sessions."""
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({"password": error.messages}) from error
    if settings.KEYCLOAK_ENABLED:
        social_account = SocialAccount.objects.filter(user_id=user.pk, provider="keycloak").first()
        if social_account is not None:
            try:
                set_identity_password(UUID(social_account.uid), password)
            except KeycloakProvisioningError as error:
                raise serializers.ValidationError({"keycloak": str(error)}) from error
    user.set_password(password)
    user.save(update_fields=["password"])
    revoke_sessions(user.pk)


def set_account_email(user: User, email: str) -> None:
    """Change the address on CVAT, allauth and the linked Keycloak identity (the caller saves the user).

    Keycloak goes first: it is the side that can refuse (address already taken),
    and the surrounding transaction then leaves CVAT unchanged.
    """
    from allauth.account.models import EmailAddress

    # Users sign in with username OR email (ACCOUNT_LOGIN_METHODS), so two active
    # accounts must never share an address.
    if email and User.objects.filter(is_active=True, email__iexact=email).exclude(pk=user.pk).exists():
        raise serializers.ValidationError({"email": f"Email {email} đã được tài khoản khác sử dụng"})
    if settings.KEYCLOAK_ENABLED:
        social_account = SocialAccount.objects.filter(user_id=user.pk, provider="keycloak").first()
        if social_account is not None:
            try:
                set_identity_email(UUID(social_account.uid), email)
            except KeycloakProvisioningError as error:
                raise serializers.ValidationError({"email": str(error)}) from error
    # allauth keeps its own copy (superusers get one on creation); follow the new address.
    EmailAddress.objects.filter(user_id=user.pk, primary=False).delete()
    if email:
        EmailAddress.objects.filter(user_id=user.pk).update(email=email)
    else:
        EmailAddress.objects.filter(user_id=user.pk).delete()
    user.email = email


class OwnEmailSerializer(serializers.Serializer):
    email = serializers.EmailField(allow_blank=True)


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def update_own_email(request: Request) -> Response:
    """Profile page: a signed-in user changes their own address through the same sync as the admin page."""
    from cvat.apps.dataset_hub import audit

    serializer = OwnEmailSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    email = serializer.validated_data["email"]
    with transaction.atomic():
        user = get_object_or_404(User.objects.select_for_update(), pk=request.user.pk, is_active=True)
        previous = user.email
        if email != previous:
            set_account_email(user, email)
            user.save(update_fields=["email"])
            audit.record(request, "access", "user.email_changed", subject_id=user.pk, target=user.username,
                         detail={"email": {"before": previous, "after": email}})
    return Response({"email": user.email})


def revoke_sessions(user_id: int) -> None:
    """Cắt các phiên đăng nhập đang mở của một tài khoản vừa bị vô hiệu hoá.

    is_active=False chỉ chặn ĐĂNG NHẬP MỚI — AuthenticationMiddleware không đọc
    lại cờ đó trên từng request, nên một session cookie còn hạn vẫn dùng được
    bình thường sau khi khoá tài khoản. Xoá DRF Token là chưa đủ vì UI CVAT
    chạy bằng session.

    django_session không có index theo user (user id nằm trong payload đã mã
    hoá), nên phải giải mã từng dòng; giới hạn ở các phiên chưa hết hạn để
    không quét cả đống rác đã quá hạn.
    """
    from django.contrib.sessions.models import Session
    from django.utils import timezone

    target = str(user_id)
    expired: list[str] = []
    for session in Session.objects.filter(expire_date__gte=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == target:
            expired.append(session.session_key)
    if expired:
        Session.objects.filter(session_key__in=expired).delete()


@api_view(["PATCH"])
@permission_classes([IsAdminUser])
def update_account(request: Request, user_id: int) -> Response:
    """Mirror Hub account lifecycle into the annotation subsystem."""
    serializer = HubAccountUpdateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    keycloak_subject = None
    with transaction.atomic():
        user = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if values.get("is_active") is False:
            from cvat.apps.engine.models import Project, Task, Job
            from cvat.apps.organizations.models import Membership, Organization
            from rest_framework.authtoken.models import Token

            recipient_id = values.get("transfer_to")
            if recipient_id is None or recipient_id == user_id:
                raise serializers.ValidationError("Disabling an account requires a different receiving admin")
            recipient = get_object_or_404(User.objects.select_for_update(), pk=recipient_id, is_active=True, is_superuser=True)
            for model in (Project, Task):
                model.objects.filter(owner_id=user_id).update(owner_id=recipient.pk)
                model.objects.filter(assignee_id=user_id).update(assignee_id=recipient.pk)
            Job.objects.filter(assignee_id=user_id).update(assignee_id=recipient.pk)
            # Organization.owner là SET_NULL: bỏ qua thì tổ chức mồ côi, không ai
            # quản được nữa. Bàn giao theo cùng người nhận như Project/Task.
            Organization.objects.filter(owner_id=user_id).update(owner_id=recipient.pk)
            # Invitation.membership là CASCADE, xoá Membership là hết lời mời treo.
            Membership.objects.filter(user_id=user_id).delete()
            Token.objects.filter(user_id=user_id).delete()
            user.groups.clear()
            revoke_sessions(user_id)
            social_account = SocialAccount.objects.filter(user_id=user_id, provider="keycloak").first()
            keycloak_subject = UUID(social_account.uid) if social_account is not None else None
        if "is_active" in values:
            user.is_active = values["is_active"]
        if "email" in values and values["email"] != user.email:
            set_account_email(user, values["email"])
        if "is_admin" in values:
            user.is_staff = values["is_admin"]
            user.is_superuser = values["is_admin"]
            admin_group = Group.objects.get(name=settings.IAM_ADMIN_ROLE)
            if values["is_admin"]:
                user.groups.add(admin_group)
            else:
                user.groups.remove(admin_group)
        user.save()
    if settings.KEYCLOAK_ENABLED and keycloak_subject is not None:
        try:
            disable_identity(keycloak_subject)
        except KeycloakProvisioningError as error:
            raise serializers.ValidationError({"keycloak": str(error)}) from error
    return Response({"id": user.pk})
