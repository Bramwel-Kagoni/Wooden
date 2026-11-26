from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class RefundRequest(models.Model):
    STATUS_CHOICES = (
        ("pending", "Awaiting review"),
        ("approved", "Approved for provider refund"),
        ("refunded", "Refund recorded as completed"),
        ("rejected", "Declined"),
        ("cancelled", "Cancelled by customer"),
    )

    order = models.ForeignKey("mainapp.CartOrder", on_delete=models.PROTECT, related_name="refund_requests")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refund_requests")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    reason = models.TextField()
    requested_amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    currency = models.CharField(max_length=3)
    admin_note = models.TextField(blank=True)
    external_refund_reference = models.CharField(max_length=120, blank=True)
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0.01)])
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_refund_requests")
    refunded_at = models.DateTimeField(null=True, blank=True)
    refunded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="processed_refund_requests")

    class Meta:
        ordering = ("-requested_at",)
        permissions = (("review_refundrequest", "Can review and record provider refunds"),)

    def __str__(self):
        return f"{self.order.invoice_no} · {self.get_status_display()} · {self.requested_amount} {self.currency}"


class RefundRequestItem(models.Model):
    refund_request = models.ForeignKey(RefundRequest, on_delete=models.CASCADE, related_name="items")
    ordered_item = models.ForeignKey("mainapp.OrderedItems", on_delete=models.PROTECT, related_name="refund_lines")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=("refund_request", "ordered_item"), name="unique_refund_line_per_request")]

    def __str__(self):
        return f"{self.quantity} × {self.ordered_item.item.title}"
