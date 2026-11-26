"""Email and Africa's Talking notifications with persistent, PII-aware logs."""
import logging
import re

import requests
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

from .logsafe import mask_email, mask_phone, mask_sensitive_text, sanitize_provider_response
from .models import NotificationLog

logger = logging.getLogger(__name__)
E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")


def is_valid_sms_number(phone):
    return bool(E164_PATTERN.fullmatch(str(phone or "").strip()))


def _log_fields(sent_by="system", order=None, product=None):
    return {
        "sent_by": sent_by or "system",
        "order": order,
        "product": product,
    }


def _send_email(recipient_email, subject, template_name, context, *, body="", recipient_name="", trigger="custom", sent_by="system", order=None, product=None):
    log = NotificationLog.objects.create(
        channel="email",
        status="failed",
        recipient_name=recipient_name or "",
        recipient_email=recipient_email or None,
        subject=subject or "",
        body=body or "",
        template_name=template_name or "",
        trigger=trigger,
        **_log_fields(sent_by, order, product),
    )
    if not recipient_email:
        log.status = "skipped"
        log.error_message = "No recipient email was provided."
        log.save(update_fields=("status", "error_message"))
        return False

    try:
        html_body = render_to_string(template_name, {**context, "subject": subject})
        plain_body = body or strip_tags(html_body)
        message = EmailMultiAlternatives(
            subject=subject,
            body=plain_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient_email],
        )
        message.attach_alternative(html_body, "text/html")
        sent_count = message.send(fail_silently=False)
        if sent_count != 1:
            raise RuntimeError("The configured email backend did not accept the message.")
        log.status = "sent"
        log.save(update_fields=("status",))
        logger.info("Notification email sent to %s", mask_email(recipient_email))
        return True
    except Exception as exc:
        log.status = "failed"
        log.error_message = mask_sensitive_text(exc)[:4000]
        log.save(update_fields=("status", "error_message"))
        logger.error("Notification email failed for %s: %s", mask_email(recipient_email), mask_sensitive_text(exc))
        return False


def _send_sms_africastalking(phone, message, *, recipient_name="", trigger="custom", sent_by="system", order=None, product=None):
    phone = str(phone or "").strip()
    log = NotificationLog.objects.create(
        channel="sms",
        status="failed",
        recipient_name=recipient_name or "",
        recipient_phone=phone or None,
        body=message or "",
        trigger=trigger,
        **_log_fields(sent_by, order, product),
    )
    if not phone or not is_valid_sms_number(phone):
        log.status = "failed"
        log.error_message = "Enter a phone number in international format, for example +2547XXXXXXXX."
        log.save(update_fields=("status", "error_message"))
        return False

    username = getattr(settings, "AT_USERNAME", "sandbox")
    api_key = getattr(settings, "AT_API_KEY", "")
    if not api_key:
        log.status = "failed"
        log.error_message = "AT_API_KEY is not configured."
        log.save(update_fields=("status", "error_message"))
        logger.warning("Africa's Talking SMS not sent: API key missing")
        return False

    is_sandbox = username.lower() == "sandbox"
    url = (
        "https://api.sandbox.africastalking.com/version1/messaging"
        if is_sandbox else "https://api.africastalking.com/version1/messaging"
    )
    headers = {
        "apiKey": api_key,
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    data = {"username": username, "to": phone, "message": message, "bulkSMSMode": 1}
    if is_sandbox:
        data["from"] = "51075"
    else:
        sender_id = getattr(settings, "AT_SENDER_ID", "")
        callback_url = getattr(settings, "AT_SMS_CALLBACK_URL", "")
        if sender_id:
            data["from"] = sender_id
        if callback_url:
            data["deliveryReportUrl"] = callback_url
            data["enqueue"] = 1

    # Respect the requested no-verify setting in the sandbox. Never disable
    # certificate verification for live credentials.
    verify_tls = True if not is_sandbox else bool(getattr(settings, "AT_VERIFY_TLS", False))
    if not verify_tls:
        logger.warning("Africa's Talking TLS certificate verification is disabled for sandbox SMS.")
    try:
        response = requests.post(url, headers=headers, data=data, timeout=30, verify=verify_tls)
        try:
            provider_data = response.json()
        except ValueError:
            provider_data = {"message": response.text}
        sms_data = provider_data.get("SMSMessageData", {}) if isinstance(provider_data, dict) else {}
        recipients = sms_data.get("Recipients", []) if isinstance(sms_data, dict) else []
        accepted = response.status_code in (200, 201) and bool(recipients) and all(
            str(recipient.get("statusCode")) == "101" for recipient in recipients if isinstance(recipient, dict)
        ) and all(isinstance(recipient, dict) for recipient in recipients)
        first_recipient = recipients[0] if recipients and isinstance(recipients[0], dict) else {}
        log.provider_message_id = first_recipient.get("messageId")
        log.provider_response = sanitize_provider_response(provider_data)
        log.status = "sent" if accepted else "failed"
        if not accepted:
            message_detail = sms_data.get("Message", "") if isinstance(sms_data, dict) else ""
            log.error_message = mask_sensitive_text(message_detail or f"Africa's Talking returned HTTP {response.status_code}.")[:4000]
        log.save(update_fields=("provider_message_id", "provider_response", "status", "error_message"))
        if accepted:
            logger.info("Africa's Talking SMS accepted for %s", mask_phone(phone))
            return True
        logger.warning("Africa's Talking SMS was not accepted for %s", mask_phone(phone))
        return False
    except requests.RequestException as exc:
        log.status = "failed"
        log.error_message = mask_sensitive_text(exc)[:4000]
        log.save(update_fields=("status", "error_message"))
        logger.error("Africa's Talking REST SMS failed for %s: %s", mask_phone(phone), mask_sensitive_text(exc))
        return False


def notify_custom(recipient_name, email=None, phone=None, subject="", message="", channels=None, sent_by="admin", payment_id=None, order=None, trigger="custom"):
    """Send a custom admin message to one or both channels; log each separately."""
    channels = list(dict.fromkeys(channels or ["email"]))
    if order is None and payment_id:
        from mainapp.models import CartOrder
        order = CartOrder.objects.filter(pk=payment_id).first()
    results = {}
    context = {"recipient_name": recipient_name or "there", "message": message, "subject": subject}
    if "email" in channels:
        results["email"] = _send_email(
            email, subject, "notifications/emails/custom_message.html", context,
            body=message, recipient_name=recipient_name, trigger=trigger, sent_by=sent_by, order=order,
        )
    if "sms" in channels:
        results["sms"] = _send_sms_africastalking(
            phone, message, recipient_name=recipient_name, trigger=trigger, sent_by=sent_by, order=order,
        )
    return results


def _admin_emails():
    recipients = []
    configured = getattr(settings, "STORE_ADMIN_EMAIL", "")
    if configured:
        recipients.append(configured)
    recipients.extend(email for _, email in getattr(settings, "ADMINS", ()) if email)
    if not recipients:
        from mainapp.models import Profile
        profile_email = Profile.objects.filter(email__isnull=False).exclude(email="").values_list("email", flat=True).first()
        if profile_email:
            recipients.append(profile_email)
    if not recipients:
        from userauths.models import User
        recipients.extend(User.objects.filter(is_superuser=True).exclude(email="").values_list("email", flat=True))
    return list(dict.fromkeys(recipients))


def notify_admin_alert(subject, body, *, trigger, order=None, product=None, order_id=None, product_id=None, context=None):
    if order is None and order_id:
        from mainapp.models import CartOrder
        order = CartOrder.objects.filter(pk=order_id).first()
    if product is None and product_id:
        from mainapp.models import Product
        product = Product.objects.filter(pk=product_id).first()
    template_map = {
        "low_stock": "notifications/emails/low_stock.html",
        "out_of_stock": "notifications/emails/out_of_stock.html",
        "inventory_shortage": "notifications/emails/inventory_shortage.html",
    }
    template_name = template_map.get(trigger, "notifications/emails/admin_alert.html")
    email_context = {"message": body, "product": product, "order": order, **(context or {})}
    email_results = [
        _send_email(
            email, subject, template_name, email_context, body=body,
            recipient_name="Store admin", trigger=trigger, order=order, product=product,
        )
        for email in _admin_emails()
    ]
    phone = getattr(settings, "STORE_ADMIN_PHONE", "")
    sms_result = None
    if phone:
        sms_result = _send_sms_africastalking(
            phone, f"{subject}: {body}", recipient_name="Store admin", trigger=trigger,
            sent_by="system", order=order, product=product,
        )
    if not email_results and not phone:
        logger.warning("No admin notification recipients configured for %s", trigger)
    return {"email": email_results, "sms": sms_result}


def notify_stock_change(product_id, previous_stock, current_stock):
    from mainapp.models import Product
    product = Product.objects.filter(pk=product_id).first()
    if not product:
        return {}
    if previous_stock > product.low_stock_threshold >= current_stock > 0:
        trigger = "low_stock"
        subject = f"Low stock: {product.title}"
        body = (
            f"{product.title} (SKU {product.sku}) has {current_stock} unit(s) remaining, "
            f"at or below its threshold of {product.low_stock_threshold}."
        )
    elif previous_stock > 0 and current_stock <= 0:
        trigger = "out_of_stock"
        subject = f"Out of stock: {product.title}"
        body = f"{product.title} (SKU {product.sku}) has sold out. Update its stock in Django Admin when replenished."
    else:
        return {}
    return notify_admin_alert(subject, body, trigger=trigger, product=product)


def notify_inventory_shortage(order_id, shortage_details):
    from mainapp.models import CartOrder
    order = CartOrder.objects.select_related("user").filter(pk=order_id).first()
    if not order:
        return {}
    subject = f"Inventory shortfall on paid order {order.invoice_no}"
    body = (
        f"Payment was confirmed for {order.invoice_no}, but current inventory cannot fulfill every item. "
        f"Please review the order.\n\n{shortage_details}"
    )
    return notify_admin_alert(subject, body, trigger="inventory_shortage", order=order)


def notify_order_paid(order_id):
    from mainapp.models import CartOrder
    order = CartOrder.objects.select_related("user").filter(pk=order_id, paid_status=True).first()
    if not order:
        return {}
    items = list(order.ordereditems_set.select_related("item").all())
    paid_amount = order.payment_amount or order.price
    currency = order.payment_currency or "USD"
    payment_method = order.get_payment_provider_display()
    delivery = getattr(order, "delivery", None)
    recipient_name = order.user.first_name or order.user.username
    plain_lines = [f"{line.item.title} × {line.qty} — USD {line.total}" for line in items]
    context = {
        "recipient_name": recipient_name,
        "order": order,
        "items": items,
        "paid_amount": paid_amount,
        "currency": currency,
        "payment_method": payment_method,
        "delivery": delivery,
    }
    body = (
        f"Hello {recipient_name}, your payment for order {order.invoice_no} is confirmed. "
        f"Paid amount: {currency} {paid_amount}.\n\n" + "\n".join(plain_lines)
    )
    if delivery:
        destination = delivery.pickup_point.name if delivery.pickup_point else delivery.delivery_address
        body += f"\n\nDelivery: {delivery.get_method_display()} · {delivery.county.name} · {destination} · USD {delivery.fee}."
    email_result = _send_email(
        order.user.email,
        f"Payment confirmed — {order.invoice_no}",
        "notifications/emails/payment_confirmed.html",
        context,
        body=body,
        recipient_name=recipient_name,
        trigger="payment_confirmed",
        order=order,
    )
    sms_result = None
    if order.sms_notifications_opt_in and order.customer_phone:
        sms_result = _send_sms_africastalking(
            order.customer_phone,
            f"Wooden: payment confirmed for {order.invoice_no}. Paid {currency} {paid_amount} via {payment_method}. Thank you.",
            recipient_name=recipient_name,
            trigger="payment_confirmed",
            order=order,
        )
    return {"email": email_result, "sms": sms_result}


def notify_delivery_update(delivery_id):
    from delivery.models import OrderDelivery
    delivery = OrderDelivery.objects.select_related(
        "order__user", "county", "pickup_point"
    ).filter(pk=delivery_id, order__paid_status=True).first()
    if not delivery:
        return {}

    customer = delivery.order.user
    if not customer.email and not (delivery.order.sms_notifications_opt_in and delivery.order.customer_phone):
        return {}

    destination = delivery.pickup_point.name if delivery.pickup_point else delivery.delivery_address
    if delivery.status == "ready" and delivery.method == "pickup":
        subject = f"Your order is ready for pickup · {delivery.order.invoice_no}"
        message = (
            f"Your order {delivery.order.invoice_no} is ready for collection at "
            f"{destination}, {delivery.county.name}. Please bring your order reference."
        )
    elif delivery.status == "dispatched":
        subject = f"Your order is on its way · {delivery.order.invoice_no}"
        message = (
            f"Your order {delivery.order.invoice_no} has been dispatched to "
            f"{destination}, {delivery.county.name}."
        )
    elif delivery.status == "delivered":
        subject = f"Your order was delivered · {delivery.order.invoice_no}"
        message = f"Your order {delivery.order.invoice_no} has been marked delivered. Please contact us if you need help."
    elif delivery.status == "completed":
        subject = f"Your order is complete · {delivery.order.invoice_no}"
        message = f"Your order {delivery.order.invoice_no} is complete. Thank you for shopping with Wooden."
    elif delivery.status == "issue":
        subject = f"We need to update you about delivery · {delivery.order.invoice_no}"
        message = f"There is an issue with delivery for order {delivery.order.invoice_no}. Our team will contact you shortly."
    else:
        return {}

    if delivery.tracking_reference:
        message += f" Tracking reference: {delivery.tracking_reference}."
    if delivery.courier_name:
        message += f" Delivery partner: {delivery.courier_name}."

    channels = ["email"] if customer.email else []
    if delivery.order.sms_notifications_opt_in and delivery.order.customer_phone:
        channels.append("sms")
    return notify_custom(
        recipient_name=customer.get_full_name() or customer.username,
        email=customer.email,
        phone=delivery.order.customer_phone,
        subject=subject,
        message=message,
        channels=channels,
        sent_by="system",
        order=delivery.order,
        trigger="delivery_update",
    )
