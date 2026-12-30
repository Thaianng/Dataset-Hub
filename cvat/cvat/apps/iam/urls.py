from cvat.apps.dataset_hub import daily_report_views, partner_group_views, partner_redistribution_views
from cvat.apps.dataset_hub.partner_portal import create_partner_account, create_partner_administrator, portal_team, delete_portal_member, reset_portal_member_password, provision_engagement, engagement_label_options
# Copyright (C) 2021-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from allauth.account import app_settings as allauth_settings
from dj_rest_auth.views import (
    LogoutView,
    PasswordChangeView,
    PasswordResetConfirmView,
    PasswordResetView,
)
from django.conf import settings
from django.urls import path, re_path
from django.urls.conf import include
from django.utils.module_loading import import_string

from cvat.apps.iam.views import ConfirmEmailViewEx, LoginViewEx, RulesView
from cvat.apps.iam.keycloak import KeycloakEndSessionView, callback as keycloak_callback, login as keycloak_login
from cvat.apps.iam.dataset_hub import proxy as dataset_hub_proxy, create_account, update_account, update_account_password, update_own_email
from cvat.apps.dataset_hub.cloud_storage import bind_storage
from cvat.apps.dataset_hub.progress_views import progress as frame_progress
from cvat.apps.dataset_hub import capture_guard, job_alerts, questions, viewing_guard
from cvat.apps.dataset_hub.frame_review_views import frame_review
from cvat.apps.dataset_hub.frame_orientation import frame_orientation
from cvat.apps.dataset_hub.work_notification_views import inbox, read_notification, read_inbox
from cvat.apps.dataset_hub.partner_views import partners, engagements, manage_engagement, person_quota
from cvat.apps.dataset_hub.partner_activity import engagement_activity, engagement_activity_people
from cvat.apps.dataset_hub import audit_views, partner_sprints, dataset_examples
from cvat.apps.dataset_hub.document_context import document_context
from cvat.apps.dataset_hub.export_views import download as dataset_zip_download
from cvat.apps.dataset_hub import acceptance_desk
from cvat.apps.dataset_hub import acceptance_returns

BASIC_LOGIN_PATH_NAME = "rest_login"
BASIC_REGISTER_PATH_NAME = "rest_register"

urlpatterns = [
    path("login", LoginViewEx.as_view(), name=BASIC_LOGIN_PATH_NAME),
    path("logout", LogoutView.as_view(), name="rest_logout"),
    path("rules", RulesView.as_view(), name="rules"),
]

if settings.KEYCLOAK_ENABLED:
    urlpatterns += [
        path("oidc/keycloak/login/", keycloak_login, {"provider_id": "keycloak"}, name="openid_connect_login"),
        path("oidc/keycloak/login/callback/", keycloak_callback, {"provider_id": "keycloak"}, name="openid_connect_callback"),
        path("oidc/keycloak/end-session/", KeycloakEndSessionView.as_view(), name="keycloak_end_session"),
    ]

if settings.IAM_TYPE == "BASIC":
    urlpatterns += [
    ]

    password_change_view_kwargs = {}

    if "cvat.apps.access_tokens" in settings.INSTALLED_APPS:
        from cvat.apps.access_tokens.authentication import AccessTokenAuthentication

        no_access_token_auth_classes = []
        for auth_class_path in settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"]:
            auth_class = import_string(auth_class_path)

            if not issubclass(auth_class, AccessTokenAuthentication):
                no_access_token_auth_classes.append(auth_class)

        password_change_view_kwargs["authentication_classes"] = no_access_token_auth_classes

    urlpatterns += [
        # password
        path("password/reset", PasswordResetView.as_view(), name="rest_password_reset"),
        path(
            "password/reset/confirm",
            PasswordResetConfirmView.as_view(),
            name="rest_password_reset_confirm",
        ),
        path(
            "password/change",
            PasswordChangeView.as_view(**password_change_view_kwargs),
            name="rest_password_change",
        ),
    ]

    if allauth_settings.EMAIL_VERIFICATION != allauth_settings.EmailVerificationMethod.NONE:
        # emails
        urlpatterns += [
            re_path(
                r"^account-confirm-email/(?P<key>[-:\w]+)/$",
                ConfirmEmailViewEx.as_view(),
                name="account_confirm_email",
            ),
        ]

urlpatterns = [
    path("auth/", include(urlpatterns)),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/frames/<int:frame>/progress", frame_progress),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/frames/<int:frame>/review", frame_review),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/frames/<int:frame>/orientation", frame_orientation),
    path("dataset-hub/v1/work-notifications", inbox),
    path("dataset-hub/v1/work-notifications/read", read_inbox),
    path("dataset-hub/v1/work-notifications/<int:notification_id>/read", read_notification),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/questions", questions.job_questions),
    path("dataset-hub/v1/questions", questions.questions),
    path("dataset-hub/v1/questions/<int:question_id>", questions.question),
    path("dataset-hub/v1/questions/<int:question_id>/messages", questions.question_messages),
    path("dataset-hub/v1/partners", partners),
    path("dataset-hub/v1/partners/create-account", create_partner_account),
    path("dataset-hub/v1/partners/<int:partner_id>/administrator", create_partner_administrator),
    path("dataset-hub/v1/partner-portal/groups", partner_group_views.groups),
    path("dataset-hub/v1/partner-portal/groups/<int:group_id>", partner_group_views.manage_group),
    path("dataset-hub/v1/engagements/<int:engagement_id>/groups", partner_group_views.bind_jobs),
    path("dataset-hub/v1/engagements/<int:engagement_id>/redistribution/preview", partner_redistribution_views.preview),
    path("dataset-hub/v1/engagements/<int:engagement_id>/redistribution", partner_redistribution_views.execute),
    path("dataset-hub/v1/partner-sprints", partner_sprints.sprints),
    path("dataset-hub/v1/partner-sprints/<int:sprint_id>", partner_sprints.update_sprint),
    path("dataset-hub/v1/partner-sprints/<int:sprint_id>/activity", partner_sprints.sprint_activity),
    path("dataset-hub/v1/partner-sprints/<int:sprint_id>/performance", partner_sprints.sprint_performance),
    path("dataset-hub/v1/view-pauses", viewing_guard.view_pauses),
    path("dataset-hub/v1/view-pauses/<int:user_id>", viewing_guard.lift_view_pause),
    path("dataset-hub/v1/job-alerts", job_alerts.job_alerts),
    path("dataset-hub/v1/job-alerts/resolve", job_alerts.resolve_job_alerts),
    path("dataset-hub/v1/audit-logs", audit_views.audit_logs),
    path("dataset-hub/v1/audit-logs/people", audit_views.audit_people),
    path("dataset-hub/v1/partner-portal/team", portal_team),
    path("dataset-hub/v1/partner-portal/team/<int:user_id>", delete_portal_member),
    path("dataset-hub/v1/partner-portal/team/<int:user_id>/password", reset_portal_member_password),
    path("dataset-hub/v1/engagements/<int:engagement_id>/provision", provision_engagement),
    path("dataset-hub/v1/engagements/<int:engagement_id>/label-options", engagement_label_options),
    path("dataset-hub/v1/engagements", engagements),
    path("dataset-hub/v1/engagements/<int:engagement_id>", manage_engagement),
    path("dataset-hub/v1/engagements/<int:engagement_id>/quota", person_quota),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance", acceptance_desk.acceptance),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/accepted", acceptance_desk.accepted),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/returned", acceptance_returns.returned),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/distribute", acceptance_desk.distribute),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/guide", acceptance_desk.send_guide),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/transfer", acceptance_desk.transfer),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/samples", acceptance_desk.create_sample),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/samples/<int:sample_id>", acceptance_desk.sample),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/samples/<int:sample_id>/accept", acceptance_desk.accept_sample),
    path("dataset-hub/v1/engagements/<int:engagement_id>/acceptance/samples/<int:sample_id>/return", acceptance_desk.return_job),
    path("dataset-hub/v1/acceptance/desks", acceptance_desk.my_desks),
    path("dataset-hub/v1/engagements/<int:engagement_id>/activity", engagement_activity),
    path("dataset-hub/v1/engagements/<int:engagement_id>/activity/people", engagement_activity_people),
    path("dataset-hub/v1/engagements/<int:engagement_id>/daily-report", daily_report_views.daily_report),
    path("dataset-hub/v1/engagements/<int:engagement_id>/daily-report/preview", daily_report_views.daily_report_preview),
    path("dataset-hub/v1/engagements/<int:engagement_id>/daily-report/send", daily_report_views.send_daily_report),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/frames/<int:frame>/document-labels", document_context),
    path("dataset-hub/v1/datasets/<uuid:dataset_id>/exports/<uuid:export_id>/download", dataset_zip_download),
    path("dataset-hub/v1/datasets/<uuid:dataset_id>/examples", dataset_examples.examples),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/example-library", dataset_examples.job_library),
    path("dataset-hub/v1/cvat/jobs/<int:job_id>/capture-attempt", capture_guard.capture_attempt),
    path("dataset-hub/v1/datasets/<uuid:dataset_id>/examples/<str:content_hash>", dataset_examples.example),
    path("dataset-hub/v1/datasets/<uuid:dataset_id>/examples/<str:content_hash>/image", dataset_examples.example_image),
    path("dataset-hub/v1/profile/email", update_own_email),
    path("dataset-hub/v1/<path:path>", dataset_hub_proxy),
    path("dataset-hub/accounts", create_account),
    path("dataset-hub/accounts/<int:user_id>", update_account),
    path("dataset-hub/accounts/<int:user_id>/password", update_account_password),
    path("dataset-hub/storage", bind_storage),
]
