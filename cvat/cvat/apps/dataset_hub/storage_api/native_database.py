"""Return native ORM connections in the same thread that borrowed them.

Django handles its own request threads. FastAPI sync endpoints and Hub workers
run outside that lifecycle, so they must release native connections explicitly.
"""

import os
from collections.abc import Callable, Coroutine
from functools import wraps
from inspect import iscoroutinefunction
from typing import ParamSpec, TypeVar

from fastapi import Request, Response
from fastapi.routing import APIRoute

Parameters = ParamSpec("Parameters")
Result = TypeVar("Result")


def close_native_connections() -> None:
    if os.environ.get("DJANGO_SETTINGS_MODULE"):
        from django.db import close_old_connections

        close_old_connections()


def release_native_connection_for_http() -> None:
    if os.environ.get("DJANGO_SETTINGS_MODULE"):
        from django.db import connection

        if connection.in_atomic_block:
            raise RuntimeError("CVAT HTTP requests cannot run inside a native database transaction; read native state under the lock instead")
        close_native_connections()


def native_database_call(handler: Callable[Parameters, Result]) -> Callable[Parameters, Result]:
    @wraps(handler)
    def call(*args: Parameters.args, **kwargs: Parameters.kwargs) -> Result:
        close_native_connections()
        try:
            return handler(*args, **kwargs)
        finally:
            close_native_connections()
    return call


class NativeDatabaseRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[object, object, Response]]:
        if not iscoroutinefunction(self.dependant.call):
            self.endpoint = native_database_call(self.endpoint)
            self.dependant.call = self.endpoint
        return super().get_route_handler()
