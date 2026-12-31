from django.urls import path

from checklist.export_view import ExportChecklistView

from . import views
from .report_export import export_reports
from .api_views import (
    attribute_transition_view,
    check_view,
    poll_view,
    report_procedure_view,
    uncheck_view,
)

from .auth_views import account_profile_view, delete_account_view
from .plugin_views import (
    plugin_check_next,
    plugin_report_miss,
    plugin_report_procedure,
    plugin_session,
    plugin_state,
)

app_name = "checklist"
urlpatterns = [
    path("", views.profile_view, name="start"),
    path("idle/", views.idle_view, name="idle"),
    path("procedures/", views.IndexView.as_view(), name="index"),
    path("<int:pk>/", views.procedure_detail, name="detailpk"),
    path("<slug:slug>", views.procedure_detail, name="detail"),
    path("<slug:slug>/reset/", views.procedure_reset_view, name="procedure_reset"),
    path("profile/", views.profile_view, name="profile"),
    path("export/", ExportChecklistView.as_view(), name="export"),
    path("update-session-role/", views.update_session_role, name="update_session_role"),
    path("account/", account_profile_view, name="account"),
    path("account/delete/", delete_account_view, name="delete_account"),
    path("api/poll/", poll_view, name="api_poll"),
    path("api/check/", check_view, name="api_check"),
    path("api/uncheck/", uncheck_view, name="api_uncheck"),
    path("api/attribute-transition/", attribute_transition_view, name="api_attribute_transition"),
    path("api/report-procedure/", report_procedure_view, name="api_report_procedure"),
    path("api/plugin/report-procedure/", plugin_report_procedure,
         name="api_plugin_report_procedure"),
    path("api/plugin/check-next/", plugin_check_next, name="api_plugin_check_next"),
    path("api/plugin/report-miss/", plugin_report_miss, name="api_plugin_report_miss"),
    path("api/plugin/session/", plugin_session, name="api_plugin_session"),
    path("api/plugin/state/", plugin_state, name="api_plugin_state"),
    path("api/ops/reports/", export_reports, name="api_export_reports"),
]
