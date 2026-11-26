from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import County, DeliveryEvent, OrderDelivery, PickupPoint


@admin.register(County)
class CountyAdmin(admin.ModelAdmin):
    list_display = ("name", "home_delivery_fee", "active", "display_order")
    list_editable = ("home_delivery_fee", "active", "display_order")
    search_fields = ("name",)
    list_filter = ("active",)


@admin.register(PickupPoint)
class PickupPointAdmin(admin.ModelAdmin):
    list_display = ("name", "county", "address", "pickup_fee", "active")
    list_filter = ("county", "active")
    search_fields = ("name", "address", "county__name")
    list_select_related = ("county",)


class DeliveryEventInline(admin.TabularInline):
    model = DeliveryEvent
    extra = 0
    can_delete = False
    readonly_fields = ("status", "note", "changed_by", "created_at")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


class OrderDeliveryAdminForm(forms.ModelForm):
    class Meta:
        model = OrderDelivery
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        if (
            self.instance.pk
            and cleaned.get("status") != self.instance.status
            and not self.instance.order.paid_status
        ):
            raise ValidationError("Delivery status can only change after the order payment is confirmed.")
        return cleaned


@admin.register(OrderDelivery)
class OrderDeliveryAdmin(admin.ModelAdmin):
    form = OrderDeliveryAdminForm
    list_display = ("order", "customer_name", "method", "county", "status", "courier_name", "updated_at")
    list_filter = ("method", "status", "county", "updated_at")
    search_fields = ("order__invoice_no", "order__user__email", "recipient_name", "recipient_phone", "tracking_reference")
    list_select_related = ("order", "order__user", "county", "pickup_point")
    readonly_fields = ("order", "method", "county", "pickup_point", "delivery_address", "recipient_name", "recipient_phone", "customer_instructions", "fee", "updated_at")
    inlines = (DeliveryEventInline,)
    actions = ("mark_delivered", "mark_completed")

    @admin.display(description="Customer", ordering="order__user__username")
    def customer_name(self, obj):
        return obj.recipient_name or obj.order.user.get_full_name() or obj.order.user.email

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm("delivery.manage_fulfilment")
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
        old_status = None
        if change:
            old_status = OrderDelivery.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
        if obj.status == "delivered" and not obj.delivered_at:
            obj.delivered_at = timezone.now()
        if obj.status == "completed" and not obj.completed_at:
            obj.completed_at = timezone.now()
        super().save_model(request, obj, form, change)
        if old_status != obj.status:
            DeliveryEvent.objects.create(delivery=obj, status=obj.status, changed_by=request.user, note="Status updated in staff admin.")
            transaction.on_commit(lambda delivery_id=obj.pk: _notify_customer_delivery(delivery_id))

    @admin.action(description="Mark selected deliveries as delivered")
    def mark_delivered(self, request, queryset):
        eligible = queryset.filter(order__paid_status=True)
        skipped = queryset.count() - eligible.count()
        for delivery in eligible.exclude(status__in=("delivered", "completed")):
            delivery.status = "delivered"
            delivery.delivered_at = timezone.now()
            delivery.save(update_fields=("status", "delivered_at", "updated_at"))
            DeliveryEvent.objects.create(delivery=delivery, status="delivered", changed_by=request.user, note="Marked delivered in bulk staff action.")
            transaction.on_commit(lambda delivery_id=delivery.pk: _notify_customer_delivery(delivery_id))
        if skipped:
            self.message_user(request, f"Skipped {skipped} unpaid order(s).", level=messages.WARNING)

    @admin.action(description="Mark selected deliveries as completed")
    def mark_completed(self, request, queryset):
        eligible = queryset.filter(order__paid_status=True)
        skipped = queryset.count() - eligible.count()
        for delivery in eligible.exclude(status="completed"):
            delivery.status = "completed"
            delivery.completed_at = timezone.now()
            delivery.save(update_fields=("status", "completed_at", "updated_at"))
            DeliveryEvent.objects.create(delivery=delivery, status="completed", changed_by=request.user, note="Marked completed in bulk staff action.")
            transaction.on_commit(lambda delivery_id=delivery.pk: _notify_customer_delivery(delivery_id))
        if skipped:
            self.message_user(request, f"Skipped {skipped} unpaid order(s).", level=messages.WARNING)


def _notify_customer_delivery(delivery_id):
    try:
        from notifications.services import notify_delivery_update
        notify_delivery_update(delivery_id)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Could not notify customer about delivery %s", delivery_id)
