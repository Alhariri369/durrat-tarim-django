from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("logs/", views.logs_view, name="dashboard-logs"),
    path(
        "logs/<uuid:error_id>/toggle-resolved/",
        views.toggle_error_resolved,
        name="dashboard-error-toggle-resolved",
    ),
]
