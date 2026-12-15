from django.urls import path

from apps.users import views

urlpatterns = [
    path("auth/token/", views.LoginView.as_view(), name="token"),
    path("auth/token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("users/me/", views.ProfileView.as_view(), name="profile"),
    path("users/me/password/", views.PasswordChangeView.as_view(), name="password-change"),
]
