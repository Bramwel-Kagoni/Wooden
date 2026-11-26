from django.contrib.auth.decorators import user_passes_test
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import render
from django.utils import timezone
from datetime import timedelta
from paypal.standard.ipn.models import PayPalIPN

from .models import CartOrder, OrderedItems, Product, Wishlist, PaymentVerification, PaystackPaymentAttempt
from delivery.models import OrderDelivery
from notifications.models import SupportConversation
from payments.models import RefundRequest
from mainapp.inventory import expire_stock_reservations
from userauths.models import User


def _can_view_dashboard(user):
    return user.is_authenticated and user.is_active and user.is_staff and (
        user.is_superuser or user.has_perm("mainapp.view_business_dashboard")
    )


@user_passes_test(_can_view_dashboard)
def staff_dashboard(request):
    expire_stock_reservations()
    paid_orders = CartOrder.objects.filter(paid_status=True)
    revenue_by_currency = paid_orders.values("payment_currency").annotate(
        total=Sum(ExpressionWrapper(
            Coalesce(F("payment_amount"), F("price")),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ))
    ).order_by("payment_currency")
    top_products = (
        OrderedItems.objects.filter(order__paid_status=True)
        .values("item__title", "item__pid")
        .annotate(units_sold=Sum("qty"), order_count=Count("order", distinct=True))
        .order_by("-units_sold")[:8]
    )
    most_wishlisted = (
        Wishlist.objects.filter(product__isnull=False)
        .values("product__title", "product__pid")
        .annotate(saves=Count("id"))
        .order_by("-saves")[:8]
    )
    context = {
        "paid_order_count": paid_orders.count(),
        "pending_payment_count": CartOrder.objects.filter(paid_status=False, payment_started=True).count(),
        "customer_count": User.objects.filter(is_staff=False).count(),
        "active_product_count": Product.objects.filter(stock__gt=0).exclude(product_type="out of stock").count(),
        "delivery_queue_count": OrderDelivery.objects.filter(status__in=("pending", "preparing", "ready", "dispatched", "issue")).count(),
        "pending_refund_count": RefundRequest.objects.filter(status="pending").count(),
        "open_conversation_count": SupportConversation.objects.filter(status="open").count(),
        "revenue_by_currency": revenue_by_currency,
        "top_products": top_products,
        "most_wishlisted": most_wishlisted,
        "recent_orders": CartOrder.objects.order_by("-order_date")[:8],
    }
    return render(request, "admin_dashboard.html", context)


@user_passes_test(_can_view_dashboard)
def payment_monitor(request):
    expire_stock_reservations()
    pending_orders = list(
        CartOrder.objects.filter(paid_status=False, payment_started=True)
        .select_related("user")
        .order_by("order_date")[:50]
    )
    for order in pending_orders:
        reservation = getattr(order, "stock_reservation", None)
        order.payment_started_at = reservation.created_at if reservation else order.order_date
    ipns = list(PayPalIPN.objects.order_by("-created_at", "-pk")[:30])
    invoice_numbers = {ipn.invoice for ipn in ipns if ipn.invoice}
    related_orders = {
        order.invoice_no: order
        for order in CartOrder.objects.filter(invoice_no__in=invoice_numbers)
    }
    for ipn in ipns:
        ipn.matched_order = related_orders.get(ipn.invoice)
        if ipn.flag:
            ipn.monitor_note = ipn.flag_info or "PayPal IPN validation flagged this notification."
            ipn.monitor_attention = True
        elif ipn.response == "VERIFIED" and ipn.payment_status == "Completed" and ipn.matched_order and not ipn.matched_order.paid_status:
            ipn.monitor_note = "PayPal verified this as completed, but the order is still unpaid. Check amount, currency, receiver and invoice/order reference matching."
            ipn.monitor_attention = True
        elif ipn.response == "VERIFIED":
            ipn.monitor_note = f"PayPal verified the notification. Provider status: {ipn.payment_status or 'not supplied'}."
            ipn.monitor_attention = False
        else:
            ipn.monitor_note = f"PayPal verification response: {ipn.response or 'not recorded'}."
            ipn.monitor_attention = True

    context = {
        "pending_orders": pending_orders,
        "recent_paypal_ipns": ipns,
        "recent_paystack_attempts": PaystackPaymentAttempt.objects.select_related(
            "order", "order__user"
        ).order_by("-created_at")[:30],
        "recent_verifications": PaymentVerification.objects.select_related(
            "order", "order__user", "verified_by"
        ).order_by("-verified_at")[:20],
        "pending_payment_count": len(pending_orders),
        "attention_count": sum(1 for ipn in ipns if ipn.monitor_attention),
        "stale_before": timezone.now() - timedelta(minutes=15),
    }
    return render(request, "admin_payment_monitor.html", context)
