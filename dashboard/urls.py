from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    # Products
    path("products/", views.products_list, name="dashboard-products"),
    path("products/create/", views.product_create, name="dashboard-product-create"),
    path("products/<int:pk>/", views.product_detail, name="dashboard-product-detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="dashboard-product-edit"),
    path(
        "products/<int:pk>/delete/",
        views.product_delete,
        name="dashboard-product-delete",
    ),
    path(
        "products/<int:pk>/toggle-active/",
        views.product_toggle_active,
        name="dashboard-product-toggle-active",
    ),
    path(
        "products/<int:pk>/images/add/",
        views.product_image_add,
        name="dashboard-product-image-add",
    ),
    path(
        "products/<int:pk>/images/<int:image_pk>/delete/",
        views.product_image_delete,
        name="dashboard-product-image-delete",
    ),
    # Categories
    path("categories/", views.categories_list, name="dashboard-categories"),
    path("categories/create/", views.category_create, name="dashboard-category-create"),
    path(
        "categories/<int:pk>/",
        views.category_detail,
        name="dashboard-category-detail",
    ),
    path(
        "categories/<int:pk>/edit/",
        views.category_edit,
        name="dashboard-category-edit",
    ),
    path(
        "categories/<int:pk>/delete/",
        views.category_delete,
        name="dashboard-category-delete",
    ),
    path(
        "categories/<int:pk>/toggle-active/",
        views.category_toggle_active,
        name="dashboard-category-toggle-active",
    ),
    # Featured Slides
    path("featured/", views.featured_list, name="dashboard-featured"),
    path("featured/create/", views.featured_create, name="dashboard-featured-create"),
    path("featured/<int:pk>/", views.featured_detail, name="dashboard-featured-detail"),
    path(
        "featured/<int:pk>/edit/",
        views.featured_edit,
        name="dashboard-featured-edit",
    ),
    path(
        "featured/<int:pk>/delete/",
        views.featured_delete,
        name="dashboard-featured-delete",
    ),
    path(
        "featured/<int:pk>/toggle-hidden/",
        views.featured_toggle_hidden,
        name="dashboard-featured-toggle-hidden",
    ),
    # Support Tickets
    path("tickets/", views.tickets_list, name="dashboard-tickets"),
    path("tickets/create/", views.ticket_create, name="dashboard-ticket-create"),
    path("tickets/<int:pk>/", views.ticket_detail, name="dashboard-ticket-detail"),
    path("tickets/<int:pk>/edit/", views.ticket_edit, name="dashboard-ticket-edit"),
    path(
        "tickets/<int:pk>/delete/",
        views.ticket_delete,
        name="dashboard-ticket-delete",
    ),
    path(
        "tickets/<int:pk>/status/",
        views.ticket_quick_status,
        name="dashboard-ticket-status",
    ),
    # Users
    path("users/", views.users_list, name="dashboard-users"),
    path("users/create/", views.user_create, name="dashboard-user-create"),
    path("users/<uuid:pk>/", views.user_detail, name="dashboard-user-detail"),
    path("users/<uuid:pk>/edit/", views.user_edit, name="dashboard-user-edit"),
    path("users/<uuid:pk>/delete/", views.user_delete, name="dashboard-user-delete"),
    # Store Settings
    path("settings/", views.settings_view, name="dashboard-settings"),
    path("settings/edit/", views.settings_edit, name="dashboard-settings-edit"),
    # System Logs
    path("logs/", views.logs_view, name="dashboard-logs"),
    path(
        "logs/<uuid:error_id>/toggle-resolved/",
        views.toggle_error_resolved,
        name="dashboard-error-toggle-resolved",
    ),
]
