from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.users import views

router = SimpleRouter()
router.register("users", views.UserViewSet, basename="user")

urlpatterns = [
    path("auth/token/", views.LoginView.as_view(), name="token"),
    path("auth/token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("users/me/", views.ProfileView.as_view(), name="profile"),
    path("users/me/password/", views.PasswordChangeView.as_view(), name="password-change"),
    path("roles/", views.RoleListView.as_view(), name="roles"),
    path("permissions/", views.PermissionListView.as_view(), name="permissions"),
    *router.urls,
]
