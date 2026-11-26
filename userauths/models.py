from django.db import models
from django.contrib.auth.models import AbstractUser

# Create your models here.


class User(AbstractUser):
    email = models.EmailField(unique=True, null=False, blank=False)
    username = models.CharField(unique=True, null=False, blank=False, max_length=20)
    password = models.CharField(max_length=128, null=False, blank=False)
    phone_number = models.CharField(max_length=30, blank=True)
    marketing_email_opt_in = models.BooleanField(default=False)
    marketing_sms_opt_in = models.BooleanField(default=False)


    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def __str__(self):
        return self.username
