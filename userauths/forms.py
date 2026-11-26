from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV2Checkbox
from userauths.models import User



class UserRegisterForm(UserCreationForm):
    captcha = ReCaptchaField(widget=ReCaptchaV2Checkbox, label="Confirm you’re human")
    username = forms.CharField(widget=forms.TextInput(attrs={'placeholder': 'Username','required': 'true','autocomplete': 'off'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'placeholder': 'email','required': 'true','autocomplete': 'off'}))
    password1 = forms.CharField(widget=forms.PasswordInput(attrs={'placeholder': 'password','required': 'true','autocomplete': 'new-password','class': 'form-control custom-input'}))
    password2 = forms.CharField(widget=forms.PasswordInput(attrs={'placeholder': 'confirm password','required': 'true','autocomplete': 'confirm-password','class': 'form-control custom-input'}))

    class Meta:
        model = User
        fields = ['username', 'email']


class ProtectedAuthenticationForm(AuthenticationForm):
    captcha = ReCaptchaField(widget=ReCaptchaV2Checkbox, label="Confirm you’re human")
