"""Serve the Hub API and Django from one CVAT ASGI application."""

from collections.abc import Awaitable, Callable

from starlette.types import Receive, Scope, Send

from storage_api.app import app as hub_application


def integrated_application(django_application: Callable[[Scope, Receive, Send], Awaitable[None]]) -> Callable[[Scope, Receive, Send], Awaitable[None]]:
    async def application(scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "lifespan" or path == "/v1" or path.startswith("/v1/") or path in {"/health", "/openapi.json"}:
            await hub_application(scope, receive, send)
        else:
            await django_application(scope, receive, send)

    return application
