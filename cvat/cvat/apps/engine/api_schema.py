"""OpenAPI schema served at /api/schema/.

The UI fetches the schema on every page load. drf-spectacular rebuilds it from
scratch each time, and it resolves its extension classes lazily: two requests
building it at once can crash with ``'NoneType' object has no attribute
'startswith'`` (one thread sets ``target_class`` to None while another reads
it). The schema only changes with a deploy, so it is built once per process
and language, under a lock, and reused.
"""

import threading

from django.utils import translation
from drf_spectacular.views import SpectacularAPIView
from rest_framework.response import Response

HUB_PATH_PREFIX = "/api/dataset-hub/"


class CachedSchemaView(SpectacularAPIView):
    _lock = threading.Lock()
    _schemas: dict = {}

    def _get_schema_response(self, request):
        version = self.api_version or request.version or self._get_version_parameter(request)
        key = (version, translation.get_language())
        with self._lock:
            schema = self._schemas.get(key)
            if schema is None:
                generator = self.generator_class(
                    urlconf=self.urlconf, api_version=version, patterns=self.patterns
                )
                schema = generator.get_schema(request=request, public=self.serve_public)
                self._schemas[key] = schema
        return Response(
            data=schema,
            headers={
                "Content-Disposition": f'inline; filename="{self._get_filename(request, version)}"'
            },
        )


def exclude_hub_endpoints(endpoints, **kwargs):
    """Leave the Dataset Hub function views out of the schema.

    They are plain function views with no serializer, which drf-spectacular
    cannot describe (it logs "unable to guess serializer" for each one on
    every build), and no client reads them from the schema.
    """
    return [endpoint for endpoint in endpoints if not endpoint[0].startswith(HUB_PATH_PREFIX)]
