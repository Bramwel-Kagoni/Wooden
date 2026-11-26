from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    CartOrder,
    NewsletterSubscriber,
    OrderedItems,
    PaystackPaymentAttempt,
    PaymentVerification,
    Product,
    Profile,
    StockReservation,
    Wishlist,
)
from .inventory import deduct_stock_for_paid_order, notify_stock_level_change, stock_health


def _send_payment_notification(order_id):
    try:
        from notifications.services import notify_order_paid
        notify_order_paid(order_id)
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Could not send manual payment confirmation notifications for order %s", order_id
        )


class ManualPaymentVerificationForm(forms.Form):
    transaction_id = forms.CharField(max_length=100, label="Payment transaction reference")
    invoice_no = forms.CharField(max_length=50, label="Invoice ID")
    order_reference = forms.CharField(max_length=20, label="Order reference")
    amount = forms.DecimalField(max_digits=12, decimal_places=2, label="Paid amount")
    currency = forms.ChoiceField(choices=(("USD", "USD"), ("KES", "KES")))
    receiver_email = forms.EmailField(label="PayPal receiver email", required=False)
    note = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Record where you checked the payment and any relevant details.",
    )
    confirmed_completed = forms.BooleanField(
        label="I confirmed this transaction is completed in the payment provider account, for this invoice and order, and for the stated amount."
    )

    def __init__(self, *args, order, **kwargs):
        self.order = order
        super().__init__(*args, **kwargs)
        expected_currency = order.payment_currency or "USD"
        expected_amount = order.payment_amount or order.price
        self.fields["amount"].label = f"Paid amount ({expected_currency})"
        self.fields["currency"].initial = expected_currency
        if order.payment_provider == "paystack":
            self.fields["transaction_id"].label = "Paystack transaction reference"
            self.fields["receiver_email"].widget = forms.HiddenInput()
        else:
            self.fields["confirmed_completed"].label = (
                "I checked the PayPal Business account and confirmed this transaction is Completed, "
                "for this invoice and order, for the stated amount, and paid to this receiver."
            )
        if not self.is_bound:
            self.initial.setdefault("invoice_no", order.invoice_no)
            self.initial.setdefault("order_reference", str(order.pk))
            self.initial.setdefault("amount", expected_amount)
            if order.payment_provider == "paypal":
                self.initial.setdefault("receiver_email", settings.PAYPAL_RECEIVER_EMAIL)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("invoice_no") != self.order.invoice_no:
            self.add_error("invoice_no", "The invoice does not match this order.")
        if cleaned.get("order_reference") != str(self.order.pk):
            self.add_error("order_reference", "The order reference does not match this order.")
        expected_currency = self.order.payment_currency or "USD"
        expected_amount = self.order.payment_amount or self.order.price
        if cleaned.get("currency") != expected_currency:
            self.add_error("currency", "The currency must match the selected payment method.")
        if cleaned.get("amount") is not None and cleaned["amount"] != expected_amount:
            self.add_error("amount", "The payment amount must exactly match the order total.")
        if not (cleaned.get("note") or "").strip():
            self.add_error("note", "Add a short note about how you verified the payment.")

        if self.order.payment_provider == "paypal":
            configured_receiver = (settings.PAYPAL_RECEIVER_EMAIL or "").strip().casefold()
            entered_receiver = (cleaned.get("receiver_email") or "").strip().casefold()
            if not configured_receiver:
                self.add_error("receiver_email", "PAYPAL_RECEIVER_EMAIL is not configured.")
            elif entered_receiver != configured_receiver:
                self.add_error("receiver_email", "The receiver must match the configured PayPal account.")
        return cleaned


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "location", "updated_at")
    search_fields = ("name", "email", "location")
    readonly_fields = ("updated_at",)


class StockHealthFilter(admin.SimpleListFilter):
    title = "stock health"
    parameter_name = "stock_health"

    def lookups(self, request, model_admin):
        return (("out", "Out of stock"), ("low", "Low stock"), ("available", "Available"))

    def queryset(self, request, queryset):
        if self.value() == "out":
            return queryset.filter(Q(stock__lte=0) | Q(product_type="out of stock"))
        if self.value() == "low":
            return queryset.filter(stock__gt=0, stock__lte=F("low_stock_threshold")).exclude(product_type="out of stock")
        if self.value() == "available":
            return queryset.filter(stock__gt=F("low_stock_threshold")).exclude(product_type="out of stock")
        return queryset


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "image_preview",
        "category",
        "product_type",
        "new_price",
        "stock",
        "low_stock_threshold",
        "stock_health_label",
    )
    list_filter = ("category", "product_type", StockHealthFilter)
    search_fields = ("title", "pid", "sku", "description")
    readonly_fields = ("pid", "sku", "image_preview")
    list_per_page = 25
    fieldsets = (
        ("Product", {"fields": ("title", "category", "product_type", "tags")}),
        ("Pricing and stock", {"fields": ("new_price", "old_price", "stock", "low_stock_threshold")}),
        ("Description", {"fields": ("description", "specs")}),
        ("Image", {"fields": ("image", "image_preview")}),
        ("Identifiers", {"fields": ("pid", "sku"), "classes": ("collapse",)}),
    )

    @admin.display(description="Image")
    def image_preview(self, obj):
        if not obj or not obj.image:
            return "—"
        return format_html(
            '<img src="{}" alt="{}" style="height:48px;width:64px;object-fit:cover;border-radius:6px;" />',
            obj.image.url,
            obj.title,
        )

    @admin.display(description="Stock status", ordering="stock")
    def stock_health_label(self, obj):
        health = stock_health(obj)
        if health == "out":
            return format_html('<strong style="color:#9b2c2c">Out of stock</strong>')
        if health == "low":
            return format_html('<strong style="color:#a05a00">Low · {} left</strong>', obj.stock)
        return format_html('<span style="color:#356b45">{}</span>', "Available")

    def save_model(self, request, obj, form, change):
        previous_stock = None
        if change:
            previous_stock = Product.objects.filter(pk=obj.pk).values_list("stock", flat=True).first()
        super().save_model(request, obj, form, change)
        if previous_stock is not None and previous_stock != obj.stock:
            notify_stock_level_change(obj, previous_stock, obj.stock)


class OrderedItemsInline(admin.TabularInline):
    model = OrderedItems
    extra = 0
    can_delete = False
    fields = ("item", "qty", "price", "total", "invoice_no", "product_status")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class PaymentVerificationInline(admin.TabularInline):
    model = PaymentVerification
    extra = 0
    can_delete = False
    fields = (
        "transaction_id",
        "amount",
        "currency",
        "receiver_email",
        "method",
        "verified_by",
        "verified_at",
        "note",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class PaystackPaymentAttemptInline(admin.TabularInline):
    model = PaystackPaymentAttempt
    extra = 0
    can_delete = False
    fields = ("reference", "amount", "currency", "status", "created_at", "verified_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class StockReservationInline(admin.TabularInline):
    model = StockReservation
    extra = 0
    can_delete = False
    fields = ("status", "expires_at", "created_at", "updated_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.has_perm("mainapp.view_cartorder")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CartOrder)
class CartOrderAdmin(admin.ModelAdmin):
    list_display = (
        "invoice_no",
        "user",
        "price",
        "payment_provider",
        "payment_started",
        "payment_amount",
        "payment_currency",
        "paid_status",
        "inventory_status",
        "product_status",
        "order_date",
        "transaction_id",
        "payment_verification_method",
        "payment_verified_by",
        "manual_verification_action",
    )
    list_filter = ("paid_status", "inventory_status", "payment_provider", "product_status", "order_date")
    search_fields = ("invoice_no", "transaction_id", "user__email", "user__username")
    date_hierarchy = "order_date"
    ordering = ("-order_date",)
    list_per_page = 25
    readonly_fields = (
        "user",
        "price",
        "paid_status",
        "inventory_status",
        "invoice_no",
        "transaction_id",
        "checkout_key",
        "payment_provider",
        "payment_amount",
        "payment_currency",
        "failure_reason",
        "payment_verification_method",
        "payment_verified_at",
        "payment_verified_by",
        "manual_verification_action",
        "order_date",
        "created_at",
    )
    fieldsets = (
        ("Order", {"fields": ("user", "invoice_no", "price", "product_status", "paid_status", "inventory_status")}),
        (
            "Payment verification",
            {
                "fields": (
                    "transaction_id",
                    "payment_provider",
                    "payment_started",
                    "payment_amount",
                    "payment_currency",
                    "payment_verification_method",
                    "payment_verified_at",
                    "payment_verified_by",
                    "manual_verification_action",
                    "failure_reason",
                )
            },
        ),
        ("Internal identifiers", {"fields": ("checkout_key",), "classes": ("collapse",)}),
        ("Dates", {"fields": ("order_date", "created_at"), "classes": ("collapse",)}),
    )
    inlines = (OrderedItemsInline, PaymentVerificationInline, PaystackPaymentAttemptInline, StockReservationInline)

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if obj and not obj.paid_status and "product_status" not in readonly_fields:
            readonly_fields.append("product_status")
        return tuple(readonly_fields)

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/manual-verify/",
                self.admin_site.admin_view(self.manual_verify_view),
                name="mainapp_cartorder_manual_verify",
            )
        ]
        return custom_urls + super().get_urls()

    @admin.display(description="Manual payment review")
    def manual_verification_action(self, obj):
        if obj.paid_status:
            return "Already verified"
        url = reverse("admin:mainapp_cartorder_manual_verify", args=(obj.pk,))
        return format_html(
            '<a class="btn btn-warning" href="{}">Verify payment manually</a>', url
        )

    def manual_verify_view(self, request, object_id):
        order = get_object_or_404(
            CartOrder.objects.select_related("user"), pk=object_id
        )
        can_verify = request.user.is_superuser or request.user.has_perm(
            "mainapp.manual_verify_payment"
        )
        if not can_verify or not self.has_change_permission(request, order):
            raise PermissionDenied

        if order.paid_status:
            messages.info(request, "This order is already verified as paid.")
            return redirect("admin:mainapp_cartorder_change", object_id=order.pk)

        form = ManualPaymentVerificationForm(request.POST or None, order=order)
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    locked_order = get_object_or_404(
                        CartOrder.objects.select_for_update(), pk=order.pk
                    )
                    if locked_order.paid_status:
                        messages.info(request, "This order was verified while you were reviewing it.")
                        return redirect(
                            "admin:mainapp_cartorder_change", object_id=locked_order.pk
                        )
                    txn_id = form.cleaned_data["transaction_id"].strip()
                    if CartOrder.objects.filter(transaction_id=txn_id).exists():
                        form.add_error(
                            "transaction_id",
                            "This payment transaction is already attached to an order.",
                        )
                    else:
                        stock_deducted = deduct_stock_for_paid_order(locked_order)
                        PaymentVerification.objects.create(
                            order=locked_order,
                            transaction_id=txn_id,
                            amount=form.cleaned_data["amount"],
                            currency=form.cleaned_data["currency"],
                            receiver_email=(form.cleaned_data.get("receiver_email") or "").strip(),
                            method="manual",
                            verified_by=request.user,
                            note=form.cleaned_data["note"].strip(),
                        )
                        locked_order.paid_status = True
                        locked_order.transaction_id = txn_id
                        locked_order.payment_verification_method = "manual"
                        locked_order.payment_verified_at = timezone.now()
                        locked_order.payment_verified_by = request.user
                        locked_order.save(
                            update_fields=[
                                "paid_status",
                                "transaction_id",
                                "payment_verification_method",
                                "payment_verified_at",
                                "payment_verified_by",
                            ]
                        )
                        transaction.on_commit(lambda order_id=locked_order.pk: _send_payment_notification(order_id))
                        messages.success(
                            request,
                            f"Payment for {locked_order.invoice_no} was manually verified by you.",
                        )
                        if not stock_deducted:
                            messages.warning(
                                request,
                                "Payment is recorded, but inventory was insufficient. This order is flagged for immediate stock review.",
                            )
                        return redirect(
                            "admin:mainapp_cartorder_change", object_id=locked_order.pk
                        )
            except IntegrityError:
                form.add_error(
                    "transaction_id",
                    "This transaction ID has already been recorded.",
                )

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "original": order,
            "title": f"Manually verify payment for {order.invoice_no}",
            "form": form,
            "media": self.media,
        }
        return TemplateResponse(
            request, "admin/mainapp/cartorder/manual_verify.html", context
        )


@admin.register(PaymentVerification)
class PaymentVerificationAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_id",
        "order",
        "amount",
        "currency",
        "method",
        "verified_by",
        "verified_at",
    )
    list_filter = ("method", "currency", "verified_at")
    search_fields = (
        "transaction_id",
        "order__invoice_no",
        "receiver_email",
        "verified_by__email",
    )
    date_hierarchy = "verified_at"
    readonly_fields = tuple(field.name for field in PaymentVerification._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(OrderedItems)
class OrderedItemsAdmin(admin.ModelAdmin):
    list_display = ("invoice_no", "order", "item", "qty", "price", "total", "product_status")
    list_filter = ("product_status",)
    search_fields = ("invoice_no", "order__invoice_no", "item__title", "order__user__email")
    list_select_related = ("order", "item", "order__user")
    readonly_fields = ("order", "item", "qty", "price", "total", "invoice_no", "product_status")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Wishlist)
class WishlistAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "date")
    list_filter = ("date",)
    search_fields = ("user__email", "user__username", "product__title")
    list_select_related = ("user", "product")


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ("email", "subscribed_at")
    search_fields = ("email",)
    ordering = ("-subscribed_at",)
    readonly_fields = ("email", "subscribed_at")

    def has_add_permission(self, request):
        return False
