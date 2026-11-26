from django.urls import include, path
from django.conf import settings
from django.contrib.auth.views import LoginView
from . import views
from .forms import ProtectedAuthenticationForm



urlpatterns = [
    path("accounts/login/", LoginView.as_view(
        template_name="registration/login.html",
        authentication_form=ProtectedAuthenticationForm,
        extra_context={"social_login_providers": settings.SOCIAL_LOGIN_PROVIDERS},
    ), name="login"),
    path("accounts/register/", views.register_view, name="register"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("accounts/", include("allauth.urls")),
]
