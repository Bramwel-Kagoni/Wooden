from django.db import models
from django.conf import settings


class NotificationLog(models.Model):
    CHANNEL_CHOICES = (("email", "Email"), ("sms", "SMS"))
    STATUS_CHOICES = (
        ("sent", "Accepted by provider"),
        ("delivered", "Delivered"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    )
    TRIGGER_CHOICES = (
        ("custom", "Custom admin message"),
        ("payment_confirmed", "Payment confirmed"),
        ("delivery_update", "Delivery update"),
        ("low_stock", "Low stock"),
        ("out_of_stock", "Out of stock"),
        ("inventory_shortage", "Paid order stock shortfall"),
    )

    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="failed")
    trigger = models.CharField(max_length=50, choices=TRIGGER_CHOICES, default="custom")
    recipient_name = models.CharField(max_length=255, blank=True)
    recipient_email = models.EmailField(blank=True, null=True)
    recipient_phone = models.CharField(max_length=30, blank=True, null=True)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField(blank=True)
    template_name = models.CharField(max_length=120, blank=True)
    sent_by = models.CharField(
        max_length=100,
        default="system",
        help_text="System for automatic messages, or the admin username for manual messages.",
    )
    order = models.ForeignKey(
        "mainapp.CartOrder", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="notification_logs",
    )
    product = models.ForeignKey(
        "mainapp.Product", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="notification_logs",
    )
    provider_message_id = models.CharField(max_length=255, blank=True, null=True)
    provider_response = models.JSONField(blank=True, null=True)
    error_message = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Notification log"
        verbose_name_plural = "Notification logs"
        indexes = [
            models.Index(fields=("trigger", "status")),
            models.Index(fields=("recipient_phone", "channel")),
            models.Index(fields=("created_at",)),
        ]

    def __str__(self):
        recipient = self.recipient_email or self.recipient_phone or self.recipient_name or "unknown recipient"
        return f"{self.get_trigger_display()} · {self.channel} · {recipient} · {self.status}"

    @property
    def is_successful(self):
        return self.status in ("sent", "delivered")


class NotificationTemplate(models.Model):
    CHANNEL_CHOICES = (("email", "Email"), ("sms", "SMS"), ("both", "Email and SMS"))
    PURPOSE_CHOICES = (("service", "Service update"), ("marketing", "Marketing"))
    name = models.CharField(max_length=120, unique=True)
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, default="email")
    purpose = models.CharField(max_length=12, choices=PURPOSE_CHOICES, default="service")
    subject = models.CharField(max_length=255, blank=True, help_text="Used for email; SMS ignores the subject.")
    body = models.TextField(help_text="Message text. Keep SMS messages concise.")
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ("name",)
        permissions = (("manage_notificationtemplate", "Can manage message templates"),)

    def __str__(self):
        return self.name


class SupportConversation(models.Model):
    STATUS_CHOICES = (("open", "Open"), ("waiting", "Waiting for customer"), ("resolved", "Resolved"))
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="support_conversations")
    order = models.ForeignKey("mainapp.CartOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="support_conversations")
    subject = models.CharField(max_length=180)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="open")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_support_conversations")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)
        permissions = (("manage_supportconversation", "Can manage customer support conversations"),)

    def __str__(self):
        return f"{self.subject} · {self.customer}"


class SupportMessage(models.Model):
    conversation = models.ForeignKey(SupportConversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at",)

    def __str__(self):
        return f"Message in {self.conversation_id} at {self.created_at:%Y-%m-%d %H:%M}"
