from django.urls import path

from apps.accounts.views import (
    LoginView,
    InvitationAcceptView,
    InvitationCreateView,
    LogoutView,
    MeView,
    RefreshView,
    RegisterView,
    SwitchDefaultOrganizationView,
)

app_name = "accounts"

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/", LoginView.as_view(), name="login"),
    path("refresh/", RefreshView.as_view(), name="refresh"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("invitations/", InvitationCreateView.as_view(), name="invitation-create"),
    path("invitations/accept/", InvitationAcceptView.as_view(), name="invitation-accept"),
    path("me/", MeView.as_view(), name="me"),
    path(
        "switch-organization/",
        SwitchDefaultOrganizationView.as_view(),
        name="switch-organization",
    ),
]
