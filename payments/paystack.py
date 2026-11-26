"""Server-side Paystack API calls and trusted payment reconciliation."""
import hashlib
import hmac
import json
import logging
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from notifications.logsafe import mask_sensitive_text

from mainapp.models import CartOrder, PaystackPaymentAttempt, PaymentVerification
from mainapp.inventory import deduct_stock_for_paid_order

logger = logging.getLogger(__name__)
PAYSTACK_API_BASE = "https://api.paystack.co"


class PaystackError(Exception):
    """A safe-to-display Paystack integration error."""


def api_request(path, method="GET", payload=None):
    secret = getattr(settings, "PAYSTACK_SECRET_KEY", "")
    if not secret:
        raise PaystackError("Paystack is not configured yet.")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        f"{PAYSTACK_API_BASE}{path}",
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            # urllib's default Python-urllib user agent can be rejected by
            # Cloudflare's browser-integrity rules. Identify this server app.
            "User-Agent": "WoodenFurnitureStore/1.0 (Django payment integration)",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raw_error = exc.read().decode("utf-8", errors="replace")
        try:
            error_data = json.loads(raw_error)
            detail = error_data.get("message", "") if isinstance(error_data, dict) else ""
        except ValueError:
            detail = ""
        detail = mask_sensitive_text(detail or raw_error or "Paystack returned an empty error response.")[:500]
        key = getattr(settings, "PAYSTACK_SECRET_KEY", "")
        key_kind = "restricted" if key.startswith("rk_") else "secret" if key.startswith("sk_") else "unrecognized"
        if exc.code == 403:
            logger.error("Paystack API returned HTTP 403 using a %s key: %s", key_kind, detail)
            lowered_detail = detail.casefold()
            if "browser_signature_banned" in lowered_detail or "cloudflare_error" in lowered_detail:
                hint = " Paystack's edge returned Cloudflare Error 1010. If it continues, contact Paystack support with the Ray ID from this log."
            elif key_kind == "restricted":
                hint = " The restricted key needs the transactions:write permission."
            elif key_kind == "secret":
                hint = " Check that the key belongs to an enabled integration and that its test/live mode matches this environment."
            else:
                hint = " Check that PAYSTACK_SECRET_KEY contains a server-side Paystack test or live secret key."
            raise PaystackError("Paystack denied the request." + hint) from exc
        logger.warning("Paystack API returned HTTP %s: %s", exc.code, detail)
        raise PaystackError("Paystack could not start or verify this payment. Please try again.") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        logger.exception("Paystack API request failed")
        raise PaystackError("Paystack is temporarily unreachable. Please try again shortly.") from exc
    if not isinstance(result, dict) or not result.get("status"):
        logger.warning("Paystack API returned an unsuccessful response")
        raise PaystackError("Paystack could not start or verify this payment. Please try again.")
    return result.get("data") or {}


def paystack_kes_amount(order):
    try:
        rate = Decimal(settings.PAYSTACK_USD_TO_KES_RATE)
    except (InvalidOperation, TypeError, AttributeError):
        raise PaystackError("Paystack needs a valid USD-to-KES conversion rate in your .env file.")
    if not rate.is_finite() or rate <= 0:
        raise PaystackError("Paystack needs a valid USD-to-KES conversion rate in your .env file.")
    amount = (Decimal(order.price) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount < Decimal("3.00"):
        raise PaystackError("Paystack payments must be at least KES 3.00.")
    return amount


def verify_webhook_signature(raw_body, signature_header):
    """Verify current timestamped Paystack-Signature and legacy X signature."""
    webhook_secret = getattr(settings, "PAYSTACK_WEBHOOK_SECRET", "")
    if signature_header and webhook_secret:
        timestamp = None
        signatures = []
        for part in signature_header.split(","):
            key, separator, value = part.strip().partition("=")
            if not separator:
                continue
            if key == "t":
                if timestamp is not None or not value.isdigit():
                    return False
                timestamp = int(value)
            elif key == "v1":
                _, colon, digest = value.partition(":")
                if colon:
                    signatures.append(digest)
        if timestamp is not None and abs(int(time.time()) - timestamp) <= 300 and signatures:
            signed_payload = str(timestamp).encode("ascii") + b"." + raw_body
            expected = hmac.new(webhook_secret.encode(), signed_payload, hashlib.sha512).hexdigest()
            if any(hmac.compare_digest(expected, digest) for digest in signatures):
                return True

    legacy_signature = signature_header or ""
    secret_key = getattr(settings, "PAYSTACK_SECRET_KEY", "")
    if legacy_signature and secret_key and "=" not in legacy_signature:
        expected = hmac.new(secret_key.encode(), raw_body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(expected, legacy_signature)
    return False


def reconcile_successful_attempt(attempt, transaction_data, source="callback"):
    """Only mark an order paid when verified Paystack data matches its saved attempt."""
    reference = str(transaction_data.get("reference", ""))
    if reference != attempt.reference or transaction_data.get("status") != "success":
        return False
    paid_subunits = transaction_data.get("amount")
    if isinstance(paid_subunits, bool) or not isinstance(paid_subunits, int):
        return False
    expected_subunits = int((attempt.amount * 100).to_integral_value())
    if paid_subunits != expected_subunits:
        logger.warning("Ignoring Paystack amount mismatch for %s", attempt.reference)
        return False
    if str(transaction_data.get("currency") or "").upper() != attempt.currency:
        logger.warning("Ignoring Paystack currency mismatch for %s", attempt.reference)
        return False
    metadata = transaction_data.get("metadata") or {}
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            return False
    if not isinstance(metadata, dict):
        return False

    try:
        with transaction.atomic():
            locked_attempt = PaystackPaymentAttempt.objects.select_for_update().select_related("order").get(pk=attempt.pk)
            order = CartOrder.objects.select_for_update().get(pk=locked_attempt.order_id)
            if str(metadata.get("order_id", "")) != str(order.pk):
                return False
            if str(metadata.get("invoice_no", "")) != str(order.invoice_no):
                return False

            locked_attempt.status = "success"
            locked_attempt.verified_at = timezone.now()
            locked_attempt.save(update_fields=("status", "verified_at"))
            if order.paid_status:
                if order.transaction_id == reference:
                    return True
                # Log a second actual charge for staff reconciliation without changing the paid order.
                PaymentVerification.objects.get_or_create(
                    transaction_id=reference,
                    defaults={
                        "order": order,
                        "amount": locked_attempt.amount,
                        "currency": locked_attempt.currency,
                        "receiver_email": "",
                        "method": "paystack",
                        "note": "Additional successful charge after this order was already paid; review for refund.",
                    },
                )
                return False
            if CartOrder.objects.filter(transaction_id=reference).exclude(pk=order.pk).exists():
                logger.warning("Ignoring Paystack reference reused for a different order")
                return False

            deduct_stock_for_paid_order(order)
            order.payment_provider = "paystack"
            order.payment_amount = locked_attempt.amount
            order.payment_currency = locked_attempt.currency
            order.paid_status = True
            order.transaction_id = reference
            order.payment_verification_method = "paystack"
            order.payment_verified_at = timezone.now()
            order.payment_verified_by = None
            order.save(update_fields=(
                "payment_provider", "payment_amount", "payment_currency", "paid_status",
                "transaction_id", "payment_verification_method", "payment_verified_at",
                "payment_verified_by",
            ))
            PaymentVerification.objects.get_or_create(
                transaction_id=reference,
                defaults={
                    "order": order,
                    "amount": locked_attempt.amount,
                    "currency": locked_attempt.currency,
                    "receiver_email": "",
                    "method": "paystack",
                    "note": f"Automatically verified by Paystack {source}.",
                },
            )
            transaction.on_commit(lambda order_id=order.pk: _send_order_paid_notification(order_id))
            return True
    except (PaystackPaymentAttempt.DoesNotExist, CartOrder.DoesNotExist):
        return False
    except IntegrityError:
        logger.warning("Paystack transaction reference already recorded: %s", reference)
        return False


def mark_attempt_failed(attempt):
    PaystackPaymentAttempt.objects.filter(pk=attempt.pk, status="initialized").update(status="failed")


def _send_order_paid_notification(order_id):
    try:
        from notifications.services import notify_order_paid
        notify_order_paid(order_id)
    except Exception:
        logger.exception("Could not send Paystack payment confirmation notifications for order %s", order_id)
