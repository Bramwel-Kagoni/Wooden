from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.urls import reverse
from paypal.standard.forms import PayPalPaymentsForm
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from urllib.parse import urlparse
from uuid import uuid4
from decimal import Decimal
from django.db.models import Sum
import json
import logging
import re

from mainapp.models import Product, CartOrder, OrderedItems, PaystackPaymentAttempt
from mainapp.inventory import (
    StockReservationError,
    expire_stock_reservations,
    release_stock_reservation,
    reserve_stock_for_order,
)
from delivery.models import County
from .paystack import (
    PaystackError,
    api_request as paystack_api_request,
    mark_attempt_failed,
    paystack_kes_amount,
    reconcile_successful_attempt,
    verify_webhook_signature,
)
from .models import RefundRequest, RefundRequestItem


# Create your views here.
logger = logging.getLogger(__name__)


def _current_checkout_order(request):
    checkout_key = request.session.get("checkout_key")
    if not checkout_key or not request.user.is_authenticated:
        return None
    return CartOrder.objects.filter(checkout_key=checkout_key, user=request.user).first()


def _save_checkout_contact(request, order):
    phone = (request.POST.get("customer_phone") or "").strip()
    sms_opt_in = request.POST.get("sms_notifications_opt_in") == "1"
    if phone and not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        messages.error(request, "Enter the phone number in international format, for example +2547XXXXXXXX.")
        return False
    if sms_opt_in and not phone:
        messages.error(request, "Enter a phone number before choosing SMS payment updates.")
        return False
    order.customer_phone = phone
    order.sms_notifications_opt_in = sms_opt_in
    return True

@login_required
def checkout_view(request):
    # Keep expired holds tidy during normal checkout traffic; availability is
    # already computed from expires_at, so this updates admin-visible status.
    expire_stock_reservations()
    cart = request.session.get('cart', {})
    if not isinstance(cart, dict):
        cart = {}
        request.session.pop("cart", None)
    if not cart:
        messages.warning(request, "🛒 Your cart is empty.")
        return redirect('cart')

    products, total = [], 0
    cart_changed = False
    for pid, cart_item in list(cart.items()):
        product = Product.objects.filter(pid=pid).first()
        if not product:
            cart.pop(pid, None)
            cart_changed = True
            messages.warning(request, "An unavailable product was removed from your cart.")
            continue
        try:
            qty = int(cart_item.get("qty", 1))
        except (AttributeError, TypeError, ValueError):
            cart.pop(pid, None)
            cart_changed = True
            messages.warning(request, f"A valid quantity could not be read for {product.title}; it was removed from your cart.")
            continue
        if qty < 1:
            cart.pop(pid, None)
            cart_changed = True
            messages.warning(request, f"An invalid quantity for {product.title} was removed from your cart.")
            continue
        if product.stock <= 0 or product.product_type == "out of stock":
            cart.pop(pid, None)
            cart_changed = True
            messages.error(request, f"{product.title} is out of stock and was removed from your cart.")
            continue
        if qty > product.stock:
            cart[pid] = {"qty": product.stock}
            cart_changed = True
            messages.warning(request, f"Only {product.stock} of {product.title} are available; your cart was adjusted.")
        elif product.stock <= product.low_stock_threshold:
            messages.warning(
                request,
                f"Only {product.stock} of {product.title} are currently in stock. Stock is reserved when you start payment.",
            )
    if cart_changed:
        if cart:
            request.session["cart"] = cart
        else:
            request.session.pop("cart", None)
        request.session.modified = True
        return redirect("cart")

    products, total = [], 0
    for pid, cart_item in cart.items():
        product = Product.objects.get(pid=pid)
        qty = int(cart_item["qty"])
        subtotal = product.new_price * qty
        total += subtotal

        products.append({
            'pid': product.pid,
            'title': product.title,
            'image': product.image.url if product.image else '',
            'price': product.new_price,
            'quantity': qty,
            'stock': product.stock,
            'low_stock_threshold': product.low_stock_threshold,
            'subtotal': subtotal,
        })

    if total == 0:
        messages.warning(request, "Your cart has no available items.")
        return redirect('cart')

    if not settings.PAYPAL_RECEIVER_EMAIL and not settings.PAYSTACK_SECRET_KEY:
        messages.error(request, "Online payments are temporarily unavailable.")
        return redirect('cart')

    # A stable key in the user's session makes refreshes and retries reuse one
    # unpaid order. A changed cart gets a new key and a new price snapshot.
    fingerprint = ";".join(
        f"{item['pid']}:{item['quantity']}:{item['price']}" for item in sorted(products, key=lambda x: x['pid'])
    )
    if request.session.get("checkout_fingerprint") != fingerprint:
        request.session["checkout_fingerprint"] = fingerprint
        request.session["checkout_key"] = str(uuid4())
    checkout_key = request.session.get("checkout_key")
    if not checkout_key:
        checkout_key = str(uuid4())
        request.session["checkout_key"] = checkout_key

    with transaction.atomic():
        order, created = CartOrder.objects.get_or_create(
            checkout_key=checkout_key,
            defaults={
                "user": request.user,
                "price": total,
                "paid_status": False,
                "product_status": "pending",
                "payment_provider": "paypal",
                "payment_started": False,
            },
        )
        if order.user_id != request.user.id:
            # Never allow a session key copied from elsewhere to access an order.
            request.session["checkout_key"] = str(uuid4())
            order, created = CartOrder.objects.get_or_create(
                checkout_key=request.session["checkout_key"],
                defaults={"user": request.user, "price": total, "paid_status": False, "product_status": "pending"},
            )
        if order.paid_status:
            messages.success(request, "This order has already been paid.")
            return redirect("invoice", order_id=order.id)
        if created:
            for product_data in products:
                product = Product.objects.get(pid=product_data['pid'])
                qty = product_data['quantity']
                OrderedItems.objects.create(
                    order=order,
                    invoice_no=order.invoice_no,
                    product_status="pending",
                    item=product,
                    qty=qty,
                    price=product_data['price'],
                    total=product_data['subtotal'],
                )

    delivery = getattr(order, "delivery", None)
    reservation = getattr(order, "stock_reservation", None)
    reservation_active = bool(
        reservation and reservation.status == "reserved" and reservation.expires_at > timezone.now()
    )
    payment_reservation_expired = bool(
        order.payment_started and not order.paid_status and not reservation_active
    )

    paypal_form = None
    if order.payment_started and order.payment_provider == "paypal":
        if not settings.PAYPAL_RECEIVER_EMAIL:
            messages.error(request, "PayPal is not configured. Return to your cart and contact support.")
            return redirect("cart")
        ipn_path = reverse('paypal-ipn')
        notify_base_url = settings.PAYPAL_NOTIFY_BASE_URL.rstrip("/")
        if notify_base_url.endswith(ipn_path.rstrip("/")):
            # Accept either the public site root or the full listener URL in
            # configuration, avoiding /paypal-ipn/paypal-ipn/ mistakes.
            notify_url = f"{notify_base_url}/"
        elif notify_base_url:
            notify_url = f"{notify_base_url}{ipn_path}"
        else:
            notify_url = request.build_absolute_uri(ipn_path)
        paypal_dict = {
            "business": settings.PAYPAL_RECEIVER_EMAIL,
            "amount": f"{order.price:.2f}",
            "item_name": f"Cart Purchase - {len(products)} items",
            "invoice": order.invoice_no,
            "currency_code": "USD",
            "custom": str(order.id),
            "notify_url": notify_url,
            "return_url": request.build_absolute_uri(reverse('paypal-complete', kwargs={"order_id": order.id})),
            "cancel_return": request.build_absolute_uri(reverse('failed_paypal', kwargs={"order_id": order.id})),
        }
        paypal_form = PayPalPaymentsForm(initial=paypal_dict)

    paystack_enabled = bool(settings.PAYSTACK_SECRET_KEY)
    paystack_amount_display = None
    try:
        paystack_amount_display = paystack_kes_amount(order)
    except PaystackError:
        paystack_enabled = False
    return render(request, "checkout.html", {
        "paypal_form": paypal_form,
        "products": products,
        "total": order.price,
        "order": order,
        "paypal_enabled": bool(settings.PAYPAL_RECEIVER_EMAIL),
        "paystack_enabled": paystack_enabled,
        "paystack_kes_amount_display": paystack_amount_display,
        "counties": County.objects.filter(active=True).prefetch_related("pickup_points"),
        "delivery": delivery,
        "reservation_active": reservation_active,
        "payment_reservation_expired": payment_reservation_expired,
        "reservation_minutes": settings.STOCK_RESERVATION_MINUTES,
        "item_subtotal": sum((line.total for line in order.ordereditems_set.all()), Decimal("0.00")),
    })


@login_required
@require_POST
def paypal_start_view(request):
    order = _current_checkout_order(request)
    if not order or order.paid_status:
        messages.error(request, "Your checkout session has expired. Please review your cart again.")
        return redirect("cart")
    if not getattr(order, "delivery", None):
        messages.error(request, "Choose a delivery method before continuing to payment.")
        return redirect("checkout")
    if not settings.PAYPAL_RECEIVER_EMAIL:
        messages.error(request, "PayPal is not configured at the moment.")
        return redirect("checkout")
    if order.payment_started and order.payment_provider != "paypal":
        messages.error(request, "A Paystack payment is already in progress for this order. Please finish or resolve it before switching methods.")
        return redirect("checkout")
    if not _save_checkout_contact(request, order):
        return redirect("checkout")
    try:
        reserve_stock_for_order(order)
    except StockReservationError as exc:
        messages.error(request, "We couldn’t reserve all items for payment: " + " ".join(exc.shortages))
        return redirect("checkout")
    order.payment_provider = "paypal"
    order.payment_started = True
    order.payment_amount = order.price
    order.payment_currency = "USD"
    order.save(update_fields=(
        "payment_provider", "payment_started", "payment_amount", "payment_currency",
        "customer_phone", "sms_notifications_opt_in",
    ))
    return redirect(f"{reverse('checkout')}?gateway=paypal")


@login_required
@require_POST
def paystack_initialize_view(request):
    order = _current_checkout_order(request)
    if not order or order.paid_status:
        messages.error(request, "Your checkout session has expired. Please review your cart again.")
        return redirect("cart")
    if not getattr(order, "delivery", None):
        messages.error(request, "Choose a delivery method before continuing to payment.")
        return redirect("checkout")
    if order.payment_started and order.payment_provider != "paystack":
        messages.error(request, "A PayPal payment is already in progress for this order. Please finish or resolve it before switching methods.")
        return redirect("checkout")
    if not request.user.email:
        messages.error(request, "Add an email address to your account before paying with Paystack.")
        return redirect("checkout")
    if not _save_checkout_contact(request, order):
        return redirect("checkout")

    try:
        amount = paystack_kes_amount(order)
    except PaystackError as exc:
        messages.error(request, str(exc))
        return redirect("checkout")

    try:
        reserve_stock_for_order(order)
    except StockReservationError as exc:
        messages.error(request, "We couldn’t reserve all items for payment: " + " ".join(exc.shortages))
        return redirect("checkout")

    order.payment_provider = "paystack"
    order.payment_started = True
    order.payment_amount = amount
    order.payment_currency = settings.PAYSTACK_CURRENCY
    order.save(update_fields=(
        "payment_provider", "payment_started", "payment_amount", "payment_currency",
        "customer_phone", "sms_notifications_opt_in",
    ))

    prior_attempt = order.paystack_attempts.filter(status="initialized", authorization_url__gt="").first()
    if prior_attempt:
        parsed_url = urlparse(prior_attempt.authorization_url)
        if parsed_url.scheme == "https" and parsed_url.netloc == "checkout.paystack.com":
            return redirect(prior_attempt.authorization_url)

    attempt = PaystackPaymentAttempt.objects.create(
        order=order,
        reference=f"WOODEN{uuid4().hex.upper()}",
        amount=amount,
        currency=settings.PAYSTACK_CURRENCY,
    )
    callback_url = request.build_absolute_uri(
        reverse("paystack-callback", kwargs={"order_id": order.pk})
    )
    try:
        result = paystack_api_request("/transaction/initialize", method="POST", payload={
            "email": request.user.email,
            "amount": int((amount * 100).to_integral_value()),
            "currency": settings.PAYSTACK_CURRENCY,
            "reference": attempt.reference,
            "callback_url": callback_url,
            "channels": ["card", "mobile_money"],
            "metadata": {"order_id": order.pk, "invoice_no": order.invoice_no},
        })
        authorization_url = result.get("authorization_url", "")
        parsed_url = urlparse(authorization_url)
        if result.get("reference") != attempt.reference or parsed_url.scheme != "https" or parsed_url.netloc != "checkout.paystack.com":
            raise PaystackError("Paystack returned an invalid checkout link. Please try again.")
        attempt.authorization_url = authorization_url
        attempt.save(update_fields=("authorization_url",))
    except PaystackError as exc:
        mark_attempt_failed(attempt)
        order.payment_started = False
        order.save(update_fields=("payment_started",))
        release_stock_reservation(order)
        messages.error(request, str(exc))
        return redirect("checkout")
    return redirect(authorization_url)


@login_required
def paystack_callback_view(request, order_id):
    order = get_object_or_404(CartOrder, pk=order_id, user=request.user)
    reference = (request.GET.get("reference") or "").strip()
    attempt = order.paystack_attempts.filter(reference=reference).first()
    if not attempt or not reference:
        messages.error(request, "We could not match this Paystack payment to your order.")
        return redirect("invoice", order_id=order.pk)
    try:
        result = paystack_api_request(f"/transaction/verify/{reference}")
    except PaystackError as exc:
        messages.warning(request, f"Payment confirmation is delayed. {exc}")
        return redirect("invoice", order_id=order.pk)

    if result.get("status") == "success":
        if reconcile_successful_attempt(attempt, result, source="verification API"):
            messages.success(request, "Paystack confirmed your payment.")
            if str(order.checkout_key or "") == str(request.session.get("checkout_key", "")):
                request.session.pop("cart", None)
                request.session.pop("checkout_key", None)
                request.session.pop("checkout_fingerprint", None)
        else:
            messages.error(request, "Paystack returned payment details that did not match this order. Please contact support.")
    else:
        status = (result.get("status") or "").lower()
        if status in {"failed", "abandoned", "timeout", "reversed"}:
            mark_attempt_failed(attempt)
            if order.payment_provider == "paystack":
                order.payment_started = False
                order.save(update_fields=("payment_started",))
                release_stock_reservation(order)
            messages.warning(request, "Paystack did not confirm the payment. You can return to checkout and try again.")
        else:
            messages.info(request, "Paystack is still processing your payment. Your order will update when Paystack confirms it.")
    return redirect("invoice", order_id=order.pk)


@csrf_exempt
@require_POST
def paystack_webhook_view(request):
    signature = request.headers.get("Paystack-Signature") or request.headers.get("x-paystack-signature", "")
    if not verify_webhook_signature(request.body, signature):
        return HttpResponse("Invalid signature", status=401)
    try:
        event = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return HttpResponse("Invalid JSON", status=400)
    if not isinstance(event, dict) or event.get("event") != "charge.success":
        return HttpResponse(status=200)
    data = event.get("data") or {}
    if not isinstance(data, dict):
        return HttpResponse(status=200)
    reference = str(data.get("reference", ""))
    attempt = PaystackPaymentAttempt.objects.select_related("order").filter(reference=reference).first()
    if not attempt:
        logger.warning("Paystack webhook received an unknown reference")
        return HttpResponse(status=200)
    reconcile_successful_attempt(attempt, data, source="signed webhook")
    return HttpResponse(status=200)


@login_required
def refund_request_view(request, order_id):
    order = get_object_or_404(
        CartOrder.objects.prefetch_related("ordereditems_set__item", "refund_requests__items"),
        pk=order_id,
        user=request.user,
        paid_status=True,
    )
    currency = order.payment_currency or "USD"
    blocking_statuses = ("pending", "approved", "refunded")
    active_refunds = list(order.refund_requests.filter(status__in=blocking_statuses).prefetch_related("items"))
    reserved_amount = Decimal("0.00")
    used_quantities = {}
    for refund in active_refunds:
        reserved_amount += refund.refunded_amount if refund.status == "refunded" and refund.refunded_amount else refund.requested_amount
        for refund_line in refund.items.all():
            used_quantities[refund_line.ordered_item_id] = used_quantities.get(refund_line.ordered_item_id, 0) + refund_line.quantity

    paid_total = order.payment_amount or order.price
    remaining_amount = max(Decimal("0.00"), paid_total - reserved_amount)
    lines = list(order.ordereditems_set.all())
    remaining_lines = []
    for line in lines:
        remaining = max(0, line.qty - used_quantities.get(line.pk, 0))
        if remaining:
            remaining_lines.append({"line": line, "remaining": remaining})

    if request.method == "POST":
        reason = (request.POST.get("reason") or "").strip()
        if len(reason) < 10:
            messages.error(request, "Please explain the reason for your refund request in at least 10 characters.")
            return render(request, "account/refund_request.html", {
                "order": order, "lines": remaining_lines, "currency": currency,
                "remaining_amount": remaining_amount,
            })
        if remaining_amount <= 0:
            messages.error(request, "This order has no remaining refundable amount recorded.")
            return redirect("customer-dashboard")

        selected_lines = []
        if request.POST.get("full_order") == "1":
            selected_lines = [(entry["line"], entry["remaining"]) for entry in remaining_lines]
            requested_amount = remaining_amount
        else:
            requested_amount = Decimal("0.00")
            for entry in remaining_lines:
                line = entry["line"]
                try:
                    quantity = int(request.POST.get(f"quantity_{line.pk}", "0"))
                except (TypeError, ValueError):
                    quantity = 0
                if quantity < 0 or quantity > entry["remaining"]:
                    messages.error(request, f"Choose a valid remaining quantity for {line.item.title}.")
                    return render(request, "account/refund_request.html", {
                        "order": order, "lines": remaining_lines, "currency": currency,
                        "remaining_amount": remaining_amount,
                    })
                if quantity:
                    selected_lines.append((line, quantity))
                    requested_amount += line.price * quantity
        if not selected_lines and request.POST.get("full_order") != "1":
            messages.error(request, "Select the whole order or at least one item quantity to refund.")
            return render(request, "account/refund_request.html", {
                "order": order, "lines": remaining_lines, "currency": currency,
                "remaining_amount": remaining_amount,
            })
        if requested_amount <= 0 or requested_amount > remaining_amount:
            messages.error(request, "The requested refund exceeds the remaining refundable payment.")
            return render(request, "account/refund_request.html", {
                "order": order, "lines": remaining_lines, "currency": currency,
                "remaining_amount": remaining_amount,
            })

        with transaction.atomic():
            locked_order = CartOrder.objects.select_for_update().get(pk=order.pk, user=request.user, paid_status=True)
            latest_refunds = list(locked_order.refund_requests.filter(status__in=blocking_statuses).prefetch_related("items"))
            latest_reserved = Decimal("0.00")
            latest_used = {}
            for previous in latest_refunds:
                latest_reserved += previous.refunded_amount if previous.status == "refunded" and previous.refunded_amount else previous.requested_amount
                for previous_line in previous.items.all():
                    latest_used[previous_line.ordered_item_id] = latest_used.get(previous_line.ordered_item_id, 0) + previous_line.quantity
            latest_balance = max(Decimal("0.00"), (locked_order.payment_amount or locked_order.price) - latest_reserved)
            locked_lines = list(locked_order.ordereditems_set.select_related("item"))
            if request.POST.get("full_order") == "1":
                selected_lines = [
                    (line, max(0, line.qty - latest_used.get(line.pk, 0)))
                    for line in locked_lines
                    if line.qty - latest_used.get(line.pk, 0) > 0
                ]
                requested_amount = latest_balance
            else:
                selected_lines = []
                requested_amount = Decimal("0.00")
                for line in locked_lines:
                    available = max(0, line.qty - latest_used.get(line.pk, 0))
                    try:
                        quantity = int(request.POST.get(f"quantity_{line.pk}", "0"))
                    except (TypeError, ValueError):
                        quantity = 0
                    if quantity < 0 or quantity > available:
                        messages.error(request, "Another refund request changed the available quantities. Please review the order again.")
                        return redirect("refund-request", order_id=locked_order.pk)
                    if quantity:
                        selected_lines.append((line, quantity))
                        requested_amount += line.price * quantity
            if requested_amount <= 0 or requested_amount > latest_balance:
                messages.error(request, "Another refund request changed the remaining refundable balance. Please review the order again.")
                return redirect("refund-request", order_id=locked_order.pk)
            refund = RefundRequest.objects.create(
                order=locked_order,
                customer=request.user,
                reason=reason,
                requested_amount=requested_amount,
                currency=currency,
            )
            RefundRequestItem.objects.bulk_create([
                RefundRequestItem(
                    refund_request=refund,
                    ordered_item=line,
                    quantity=quantity,
                    amount=line.price * quantity,
                )
                for line, quantity in selected_lines
            ])
            transaction.on_commit(lambda refund_id=refund.pk: _notify_refund_request(refund_id))
        messages.success(request, "Your refund request has been sent to the store for review.")
        return redirect("customer-dashboard")

    return render(request, "account/refund_request.html", {
        "order": order, "lines": remaining_lines, "currency": currency,
        "remaining_amount": remaining_amount,
    })


@login_required
@require_POST
def cancel_refund_request(request, refund_id):
    refund = get_object_or_404(RefundRequest, pk=refund_id, customer=request.user, status="pending")
    refund.status = "cancelled"
    refund.save(update_fields=("status",))
    messages.success(request, "Your refund request was cancelled.")
    return redirect("customer-dashboard")


def _notify_refund_request(refund_id):
    try:
        refund = RefundRequest.objects.select_related("order", "customer").get(pk=refund_id)
        from notifications.services import notify_admin_alert
        notify_admin_alert(
            f"Refund request for {refund.order.invoice_no}",
            f"{refund.customer.get_full_name() or refund.customer.email} requested {refund.requested_amount} {refund.currency}. Reason: {refund.reason}",
            trigger="custom",
            order=refund.order,
        )
    except Exception:
        logger.exception("Could not notify store about refund request %s", refund_id)


@login_required
def invoice_view(request, order_id):
    order = get_object_or_404(CartOrder, id=order_id, user=request.user)
    items = order.ordereditems_set.all()

    # IPN can arrive after PayPal redirects the customer back. Clear this
    # session's purchased cart the next time the paid invoice is opened.
    if order.paid_status and str(order.checkout_key or "") == str(request.session.get("checkout_key", "")):
        request.session.pop("cart", None)
        request.session.pop("checkout_key", None)
        request.session.pop("checkout_fingerprint", None)

    # Auto-generate invoice number if missing
    if not any(item.invoice_no for item in items):
        for idx, item in enumerate(items, start=1):
            item.invoice_no = f"INV-{order.id}-{idx}"
            item.save()

    context = {
        "order": order,
        "items": items,
    }
    return render(request, "invoice.html", context)


@login_required
@require_GET
def order_payment_status_view(request, order_id):
    """Return only the current user's order payment state for the invoice poller."""
    order = get_object_or_404(CartOrder, pk=order_id, user=request.user)
    response = JsonResponse({
        "paid": order.paid_status,
        "verified_at": order.payment_verified_at.isoformat() if order.payment_verified_at else None,
    })
    response["Cache-Control"] = "no-store"
    return response



@login_required
def paypal_failed_view(request, order_id):
    order = get_object_or_404(CartOrder, id=order_id, user=request.user)
    if not order.paid_status and order.payment_provider == "paypal":
        order.payment_started = False
        order.save(update_fields=("payment_started",))
        release_stock_reservation(order)

    context = {
        "transaction_id": request.GET.get("tx", "N/A"),  # PayPal may or may not send this
        "amount": f"${order.price:.2f} USD" if order else "N/A",
        "date": timezone.now(),
        "reason": request.GET.get("reason", "Payment cancelled or failed"),
        "order": order,
    }
    return render(request, "paypal_failed.html", context)


@login_required
def paypal_complete_view(request, order_id):
    """
    Called when PayPal redirects back after approval.
    Payment is finalized by IPN.
    """
    order = get_object_or_404(CartOrder, id=order_id, user=request.user)
    if order.paid_status:
        messages.success(request, "Payment confirmed.")
        request.session.pop("cart", None)
        request.session.pop("checkout_key", None)
        request.session.pop("checkout_fingerprint", None)
    else:
        messages.info(request, "Payment is still being confirmed. This page will show the latest order status.")
    return redirect("invoice", order_id=order.id)

