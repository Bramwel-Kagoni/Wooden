from django import forms
from django.contrib import admin
from django.db import transaction
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import RefundRequest, RefundRequestItem


class RefundRequestForm(forms.ModelForm):
    class Meta:
        model = RefundRequest
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and self.instance.status == "refunded" and cleaned.get("status") != "refunded":
            self.add_error("status", "A recorded provider refund cannot be reversed here. Add an audit note and contact a superuser if correction is needed.")
        if cleaned.get("status") == "refunded":
            if not cleaned.get("external_refund_reference"):
                self.add_error("external_refund_reference", "Enter the refund reference from PayPal or Paystack.")
            amount = cleaned.get("refunded_amount")
            if not amount:
                self.add_error("refunded_amount", "Enter the amount confirmed refunded by the provider.")
            elif amount > cleaned.get("requested_amount", amount):
                self.add_error("refunded_amount", "The recorded refund cannot exceed the amount requested.")
        return cleaned


class RefundRequestItemInline(admin.TabularInline):
    model = RefundRequestItem
    extra = 0
    can_delete = False
    fields = ("ordered_item", "quantity", "amount")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(RefundRequest)
class RefundRequestAdmin(admin.ModelAdmin):
    form = RefundRequestForm
    list_display = ("order", "customer", "requested_amount", "currency", "status", "requested_at", "reviewed_by", "refunded_by")
    list_filter = ("status", "currency", "requested_at", "reviewed_at")
    search_fields = ("order__invoice_no", "customer__email", "customer__username", "external_refund_reference")
    list_select_related = ("order", "customer", "reviewed_by", "refunded_by")
    readonly_fields = ("order", "customer", "reason", "requested_amount", "currency", "requested_at", "reviewed_at", "reviewed_by", "refunded_at", "refunded_by")
    inlines = (RefundRequestItemInline,)
    fieldsets = (
        ("Customer request", {"fields": ("order", "customer", "reason", "requested_amount", "currency", "requested_at")}),
        ("Review", {"fields": ("status", "admin_note", "reviewed_at", "reviewed_by")}),
        ("Provider refund record", {"fields": ("external_refund_reference", "refunded_amount", "refunded_at", "refunded_by")}),
    )

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm("payments.review_refundrequest")
        )

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if not change:
            return
        original = RefundRequest.objects.get(pk=obj.pk)
        if obj.status != original.status and obj.status in ("approved", "rejected"):
            obj.reviewed_at = timezone.now()
            obj.reviewed_by = request.user
        if obj.status == "refunded" and original.status != "refunded":
            obj.reviewed_at = obj.reviewed_at or timezone.now()
            obj.reviewed_by = obj.reviewed_by or request.user
            obj.refunded_at = timezone.now()
            obj.refunded_by = request.user
        super().save_model(request, obj, form, change)
        if original.status != obj.status:
            transaction.on_commit(lambda refund_id=obj.pk: _notify_customer_refund_status(refund_id))


def _notify_customer_refund_status(refund_id):
    try:
        refund = RefundRequest.objects.select_related("customer", "order").get(pk=refund_id)
        if not refund.customer.email:
            return
        from notifications.services import notify_custom
        message = f"Your refund request for order {refund.order.invoice_no} is now {refund.get_status_display()}."
        if refund.status == "refunded":
            message += f" We recorded {refund.refunded_amount} {refund.currency} refunded by the payment provider."
        if refund.admin_note:
            message += f" Store note: {refund.admin_note}"
        channels = ["email"]
        if refund.order.sms_notifications_opt_in and refund.order.customer_phone:
            channels.append("sms")
        notify_custom(
            recipient_name=refund.customer.get_full_name() or refund.customer.username,
            email=refund.customer.email,
            phone=refund.order.customer_phone,
            subject=f"Refund update · {refund.order.invoice_no}",
            message=message,
            channels=channels,
            sent_by="system",
            order=refund.order,
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Could not notify customer about refund %s", refund_id)
