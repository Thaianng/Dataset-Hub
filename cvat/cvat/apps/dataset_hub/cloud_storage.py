"""Bind annotation media to the server-managed Hub object store."""

import os

from django.db import connection, transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.engine.models import CloudStorage
from cvat.apps.engine.serializers import CloudStorageWriteSerializer


@api_view(["POST"])
@permission_classes([IsAdminUser])
def bind_storage(request: Request) -> Response:
    """Accept no client configuration; serialize creation across server workers."""
    if request.data:
        raise ValidationError("Cloud storage configuration is managed by the server; request body must be empty")
    bucket = os.environ["S3_BUCKET"]
    prefix = os.environ["S3_KEY_PREFIX"].strip("/") + "/"
    attributes = "&".join((
        f"endpoint_url={os.environ['S3_INTERNAL_ENDPOINT']}",
        f"region={os.environ['S3_REGION']}",
        f"prefix={prefix}",
    ))
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('dataset-hub-fixed-storage'))")
        existing = CloudStorage.objects.filter(display_name="Dataset Hub Viettel S3").first()
        if existing is None:
            serializer = CloudStorageWriteSerializer(data={
                "provider_type": "AWS_S3_BUCKET", "resource": bucket,
                "display_name": "Dataset Hub Viettel S3",
                "credentials_type": "KEY_SECRET_KEY_PAIR",
                "key": os.environ["S3_ACCESS_KEY_ID"],
                "secret_key": os.environ["S3_SECRET_ACCESS_KEY"],
                "specific_attributes": attributes,
            })
            serializer.is_valid(raise_exception=True)
            existing = serializer.save(owner=request.user, organization=None)
        elif existing.resource != bucket or existing.specific_attributes != attributes:
            raise ValidationError("Stored Hub cloud binding differs from the server S3 configuration; reconcile the binding before provisioning")
    return Response({"id": existing.pk, "bucket": bucket, "prefix": prefix})
