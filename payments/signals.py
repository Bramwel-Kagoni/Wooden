import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.dispatch import receiver
from django.utils import timezone
from paypal.standard.ipn.signals import valid_ipn_received

from mainapp.models import CartOrder, PaymentVerification
from mainapp.inventory import deduct_stock_for_paid_order, release_stock_reservation

logger = logging.getLogger(__name__)


@receiver(valid_ipn_received)
def mark_order_paid_from_verified_ipn(sender, **kwargs):
    """Mark an order paid only after django-paypal verifies PayPal's IPN."""
    ipn = sender

    payment_status = getattr(ipn, "payment_status", "")
    if payment_status != "Completed":
        if payment_status in {"Denied", "Failed", "Voided", "Expired"}:
            invoice = (getattr(ipn, "invoice", "") or "").strip()
            failed_order = CartOrder.objects.filter(
                invoice_no=invoice, payment_provider="paypal", paid_status=False
            ).first()
            if failed_order:
                failed_order.payment_started = False
                failed_order.save(update_fields=("payment_started",))
                release_stock_reservation(failed_order)
        return

    receiver_email = (getattr(ipn, "receiver_email", "") or "").strip().casefold()
    expected_receiver = (getattr(settings, "PAYPAL_RECEIVER_EMAIL", "") or "").strip().casefold()
    if not expected_receiver or receiver_email != expected_receiver:
        logger.warning("Ignoring PayPal IPN with unexpected receiver")
        return

    if (getattr(ipn, "mc_currency", "") or "").upper() != "USD":
        logger.warning("Ignoring PayPal IPN with unexpected currency")
        return

    invoice = (getattr(ipn, "invoice", "") or "").strip()
    txn_id = (getattr(ipn, "txn_id", "") or "").strip()
    custom = (getattr(ipn, "custom", "") or "").strip()
    if not invoice or not txn_id or not custom:
        logger.warning("Ignoring PayPal IPN without invoice or transaction ID")
        return

    try:
        amount = Decimal(str(ipn.mc_gross)).quantize(Decimal("0.01"))
    except (AttributeError, InvalidOperation, TypeError):
        logger.warning("Ignoring PayPal IPN with invalid amount")
        return

    try:
        with transaction.atomic():
            order = CartOrder.objects.select_for_update().get(invoice_no=invoice)
            if order.payment_provider != "paypal":
                logger.warning("Ignoring PayPal IPN for an order assigned to another payment provider")
                return
            if custom != str(order.pk):
                logger.warning("Ignoring PayPal IPN with order reference mismatch")
                return
            expected_amount = Decimal(order.payment_amount or order.price).quantize(Decimal("0.01"))
            if amount != expected_amount:
                logger.warning("Ignoring PayPal IPN with amount mismatch for order %s", order.pk)
                return

            # Duplicate delivery for the same order is safe; a transaction may
            # never be attached to a different order.
            if order.paid_status:
                if order.transaction_id == txn_id:
                    return
                logger.warning("Ignoring second PayPal transaction for paid order %s", order.pk)
                return
            if CartOrder.objects.filter(transaction_id=txn_id).exists():
                logger.warning("Ignoring reused PayPal transaction ID")
                return

            deduct_stock_for_paid_order(order)
            order.paid_status = True
            order.payment_amount = expected_amount
            order.payment_currency = "USD"
            order.transaction_id = txn_id
            order.payment_verification_method = "paypal_ipn"
            order.payment_verified_at = timezone.now()
            order.payment_verified_by = None
            order.save(
                update_fields=[
                    "paid_status",
                    "payment_amount",
                    "payment_currency",
                    "transaction_id",
                    "payment_verification_method",
                    "payment_verified_at",
                    "payment_verified_by",
                ]
            )
            PaymentVerification.objects.create(
                order=order,
                transaction_id=txn_id,
                amount=amount,
                currency="USD",
                receiver_email=receiver_email,
                method="paypal_ipn",
                note="Automatically verified by PayPal IPN.",
            )
            transaction.on_commit(lambda order_id=order.pk: _send_order_paid_notification(order_id))
    except CartOrder.DoesNotExist:
        logger.warning("Ignoring PayPal IPN for unknown invoice %s", invoice)
    except IntegrityError:
        # The unique transaction ID constraint closes the race between duplicate
        # notifications being processed concurrently.
        logger.warning("Ignoring duplicate PayPal transaction ID")


def _send_order_paid_notification(order_id):
    try:
        from notifications.services import notify_order_paid
        notify_order_paid(order_id)
    except Exception:
        logger.exception("Could not send payment confirmation notifications for order %s", order_id)
