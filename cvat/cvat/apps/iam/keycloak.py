# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from typing import Literal
from urllib.parse import urlencode

from allauth.account.internal.decorators import login_not_required
from allauth.socialaccount.models import SocialApp, SocialToken
from allauth.socialaccount.providers.oauth2.views import OAuth2CallbackView, OAuth2LoginView
from allauth.socialaccount.providers.openid_connect.views import OpenIDConnectOAuth2Adapter
from django.conf import settings
from django.http import Http404, HttpRequest, JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView


KEYCLOAK_ID_TOKEN_SESSION_KEY = "keycloak_id_token_hint"


class KeycloakOAuth2Adapter(OpenIDConnectOAuth2Adapter):
    def complete_login(
        self,
        request: HttpRequest,
        app: SocialApp,
        token: SocialToken,
        **kwargs,
    ):
        id_token = kwargs["response"].get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise ValueError("Keycloak did not return an ID token")

        request.session[KEYCLOAK_ID_TOKEN_SESSION_KEY] = id_token
        return super().complete_login(request, app, token, **kwargs)


@login_not_required
def login(request: HttpRequest, provider_id: str):
    if provider_id != "keycloak":
        raise Http404

    try:
        view = OAuth2LoginView.adapter_view(KeycloakOAuth2Adapter(request, provider_id))
        return view(request)
    except SocialApp.DoesNotExist as error:
        raise Http404 from error


@login_not_required
def callback(request: HttpRequest, provider_id: str):
    if provider_id != "keycloak":
        raise Http404

    try:
        view = OAuth2CallbackView.adapter_view(KeycloakOAuth2Adapter(request, provider_id))
        return view(request)
    except SocialApp.DoesNotExist as error:
        raise Http404 from error


def _validated_next_path(request: HttpRequest) -> str:
    next_path = request.query_params.get("next", "/datasets")
    if not url_has_allowed_host_and_scheme(next_path, allowed_hosts=set(), require_https=False):
        raise ValueError(f"Invalid post-login path: {next_path!r}")
    if not next_path.startswith("/") or next_path.startswith("//"):
        raise ValueError(f"Post-login path must be absolute within this application: {next_path!r}")
    return next_path


def _post_logout_uri(request: HttpRequest, mode: Literal["logout", "switch"], next_path: str) -> str:
    if mode == "logout":
        return request.build_absolute_uri("/auth/login")

    login_path = reverse("openid_connect_login", kwargs={"provider_id": "keycloak"})
    login_query = urlencode({"process": "login", "next": next_path})
    return request.build_absolute_uri(f"{login_path}?{login_query}")


class KeycloakEndSessionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: HttpRequest):
        mode = request.query_params.get("mode", "logout")
        if mode not in ("logout", "switch"):
            return JsonResponse({"detail": f"Unsupported logout mode: {mode!r}"}, status=400)

        if not settings.KEYCLOAK_SERVER_URL or not settings.KEYCLOAK_CLIENT_ID:
            return JsonResponse(
                {"detail": "Keycloak logout is unavailable because OIDC is not configured"},
                status=503,
            )

        try:
            next_path = _validated_next_path(request)
        except ValueError as error:
            return JsonResponse({"detail": str(error)}, status=400)

        parameters = {
            "client_id": settings.KEYCLOAK_CLIENT_ID,
            "post_logout_redirect_uri": _post_logout_uri(request, mode, next_path),
        }
        id_token = request.session.get(KEYCLOAK_ID_TOKEN_SESSION_KEY)
        if isinstance(id_token, str) and id_token:
            parameters["id_token_hint"] = id_token

        endpoint = f"{settings.KEYCLOAK_SERVER_URL}/protocol/openid-connect/logout"
        return JsonResponse({"url": f"{endpoint}?{urlencode(parameters)}"})

