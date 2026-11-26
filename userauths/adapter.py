from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.shortcuts import resolve_url


class CustomAccountAdapter(DefaultAccountAdapter):
    def get_signup_redirect_url(self, request):
        return resolve_url("customer-dashboard")


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Use allauth's default secure social-account creation and email linking.

    Customer users do not have a separate profile relation or avatar field, so
    this adapter intentionally does not fetch external avatar URLs or change
    provider email-verification state.
    """
