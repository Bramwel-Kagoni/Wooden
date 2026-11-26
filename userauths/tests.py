from django.test import TestCase
from django.test import override_settings
from django.test import RequestFactory
from django.urls import reverse

from .adapter import CustomAccountAdapter


class AccountAccessPageTests(TestCase):
    def test_social_signup_redirects_to_existing_customer_dashboard(self):
        request = RequestFactory().get("/accounts/google/login/callback/")

        redirect_url = CustomAccountAdapter().get_signup_redirect_url(request)

        self.assertEqual(redirect_url, reverse("customer-dashboard"))

    def test_login_page_renders_recaptcha(self):
        response = self.client.get("/accounts/login/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sign in")
        self.assertContains(response, "g-recaptcha")

    def test_registration_page_renders_recaptcha(self):
        response = self.client.get("/accounts/register/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Create your account")
        self.assertContains(response, "g-recaptcha")

    @override_settings(SOCIAL_LOGIN_PROVIDERS={"google": True, "facebook": False})
    def test_registration_page_shows_google_sign_in_link(self):
        response = self.client.get("/accounts/register/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Continue with Google")
        self.assertContains(response, "/accounts/google/login/")
        self.assertNotContains(response, "Continue with Facebook")

    def test_social_confirmation_page_uses_wooden_layout(self):
        response = self.client.get("/accounts/google/login/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Continue with Google")
        self.assertContains(response, "site-main")
        self.assertContains(response, "Cancel and return to Wooden")
