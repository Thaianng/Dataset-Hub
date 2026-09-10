"""Forward CVAT sessions to Hub after DRF authentication and CSRF checks."""

import json
import os
from collections.abc import AsyncIterator

import httpx
from asgiref.sync import async_to_sync
from storage_api.app import app as hub_application
from django.http import HttpResponse
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.db import transaction
from django.conf import settings
from django.contrib.auth.models import Group
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.validators import UniqueValidator
from cvat.apps.iam.models import User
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
    """Create a password account without replacing the administrator's session."""
    serializer = HubAccountSerializer(data=request.data)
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
    with transaction.atomic():
        user.save()
    return Response({"id": user.pk}, status=201)


class HubAccountSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, validators=[UniqueValidator(queryset=User.objects.all()), UnicodeUsernameValidator()])
    email = serializers.EmailField(allow_blank=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=256)
    is_admin = serializers.BooleanField()


class HubAccountUpdateSerializer(serializers.Serializer):
    transfer_to = serializers.IntegerField(required=False, min_value=1)
    is_active = serializers.BooleanField(required=False)
    is_admin = serializers.BooleanField(required=False)


@api_view(["PATCH"])
@permission_classes([IsAdminUser])
def update_account(request: Request, user_id: int) -> Response:
    """Mirror Hub account lifecycle into the annotation subsystem."""
    serializer = HubAccountUpdateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    with transaction.atomic():
        user = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if values.get("is_active") is False:
            from cvat.apps.engine.models import Project, Task, Job
            from rest_framework.authtoken.models import Token

            recipient_id = values.get("transfer_to")
            if recipient_id is None or recipient_id == user_id:
                raise serializers.ValidationError("Disabling an account requires a different receiving admin")
            recipient = get_object_or_404(User.objects.select_for_update(), pk=recipient_id, is_active=True, is_superuser=True)
            for model in (Project, Task):
                model.objects.filter(owner_id=user_id).update(owner_id=recipient.pk)
                model.objects.filter(assignee_id=user_id).update(assignee_id=recipient.pk)
            Job.objects.filter(assignee_id=user_id).update(assignee_id=recipient.pk)
            Token.objects.filter(user_id=user_id).delete()
            user.groups.clear()
        if "is_active" in values:
            user.is_active = values["is_active"]
        if "is_admin" in values:
            user.is_staff = values["is_admin"]
            user.is_superuser = values["is_admin"]
            admin_group = Group.objects.get(name=settings.IAM_ADMIN_ROLE)
            if values["is_admin"]:
                user.groups.add(admin_group)
            else:
                user.groups.remove(admin_group)
        user.save()
    return Response({"id": user.pk})
