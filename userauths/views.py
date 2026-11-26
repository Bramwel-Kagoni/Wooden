from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import UserRegisterForm


def register_view(request):
    if request.user.is_authenticated:
        return redirect("customer-dashboard")
    form = UserRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Your account is ready. Welcome to Wooden.")
        next_url = request.POST.get("next", "")
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(next_url)
        return redirect("customer-dashboard")
    return render(request, "registration/register.html", {
        "form": form,
        "social_login_providers": settings.SOCIAL_LOGIN_PROVIDERS,
        "recaptcha_enabled": settings.RECAPTCHA_REQUIRED,
    })
