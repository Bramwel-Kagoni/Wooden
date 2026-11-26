"""Stock checks, payment-time deductions, and low-stock admin notifications."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import CartOrder, OrderedItems, Product, StockReservation

logger = logging.getLogger(__name__)


class StockReservationError(Exception):
    def __init__(self, shortages):
        self.shortages = shortages
        super().__init__("Some items are no longer available in the requested quantities.")


def _active_reserved_quantities(product_ids, *, exclude_order_id=None, now=None):
    now = now or timezone.now()
    lines = OrderedItems.objects.filter(
        item_id__in=product_ids,
        order__stock_reservation__status="reserved",
        order__stock_reservation__expires_at__gt=now,
    )
    if exclude_order_id is not None:
        lines = lines.exclude(order_id=exclude_order_id)
    return {
        row["item_id"]: row["reserved_qty"]
        for row in lines.values("item_id").annotate(reserved_qty=Sum("qty"))
    }


def reserve_stock_for_order(order, *, now=None):
    """Atomically hold stock for a short payment window before leaving for a provider."""
    now = now or timezone.now()
    expires_at = now + timedelta(minutes=settings.STOCK_RESERVATION_MINUTES)
    with transaction.atomic():
        locked_order = CartOrder.objects.select_for_update().get(pk=order.pk)
        if locked_order.paid_status:
            raise StockReservationError(["This order is already paid."])

        reservation = StockReservation.objects.select_for_update().filter(order=locked_order).first()
        if reservation and reservation.status == "reserved" and reservation.expires_at > now:
            return reservation

        lines = list(locked_order.ordereditems_set.all())
        quantities = {}
        for line in lines:
            quantities[line.item_id] = quantities.get(line.item_id, 0) + line.qty
        if not quantities:
            raise StockReservationError(["This order has no items to reserve."])

        products = list(Product.objects.select_for_update().filter(pk__in=quantities).order_by("pk"))
        product_by_id = {product.pk: product for product in products}
        reserved_elsewhere = _active_reserved_quantities(
            quantities, exclude_order_id=locked_order.pk, now=now
        )
        shortages = []
        for product_id, quantity in quantities.items():
            product = product_by_id.get(product_id)
            available = max(0, product.stock - reserved_elsewhere.get(product_id, 0)) if product else 0
            if quantity <= 0 or not product or product.product_type == "out of stock" or quantity > available:
                shortages.append(
                    f"{product.title if product else 'An item'}: requested {quantity}, available {available}."
                )
        if shortages:
            raise StockReservationError(shortages)

        if reservation:
            reservation.status = "reserved"
            reservation.expires_at = expires_at
            reservation.save(update_fields=("status", "expires_at", "updated_at"))
        else:
            reservation = StockReservation.objects.create(
                order=locked_order, status="reserved", expires_at=expires_at
            )
        return reservation


def release_stock_reservation(order, *, now=None):
    now = now or timezone.now()
    reservation = StockReservation.objects.filter(order=order, status="reserved").first()
    if not reservation:
        return False
    reservation.status = "expired" if reservation.expires_at <= now else "released"
    reservation.save(update_fields=("status", "updated_at"))
    return True


def expire_stock_reservations(*, now=None):
    now = now or timezone.now()
    return StockReservation.objects.filter(
        status="reserved", expires_at__lte=now, order__paid_status=False
    ).update(status="expired", updated_at=now)


def _notify_stock_change_safely(product_id, previous_stock, current_stock):
    try:
        from notifications.services import notify_stock_change
        notify_stock_change(product_id, previous_stock, current_stock)
    except Exception:
        logger.exception("Could not send stock-level notification for product %s", product_id)


def stock_health(product):
    if product.stock <= 0 or product.product_type == "out of stock":
        return "out"
    if product.stock <= product.low_stock_threshold:
        return "low"
    return "available"


def _notify_store_admin(subject, body, trigger, *, order_id=None):
    try:
        from notifications.services import notify_admin_alert
        notify_admin_alert(subject, body, trigger=trigger, order_id=order_id)
    except Exception:
        logger.exception("Could not send inventory notification")


def notify_stock_level_change(product, previous_stock, current_stock):
    threshold = product.low_stock_threshold
    if previous_stock > threshold >= current_stock > 0:
        title = f"Low stock: {product.title}"
        body = (
            f"{product.title} (SKU {product.sku}) has {current_stock} unit(s) remaining, "
            f"at or below its low-stock threshold of {threshold}."
        )
    elif previous_stock > 0 and current_stock == 0:
        title = f"Out of stock: {product.title}"
        body = f"{product.title} (SKU {product.sku}) has sold out. Update its stock in Django Admin when replenished."
    else:
        return
    transaction.on_commit(
        lambda: _notify_stock_change_safely(product.pk, previous_stock, current_stock)
    )


def deduct_stock_for_paid_order(order):
    """Deduct every line once, or flag the paid order for staff review on a shortfall.

    Call inside the same atomic block that marks the order paid. A cart does not
    reserve stock; payment confirmation is the point where inventory is committed.
    """
    now = timezone.now()
    reservation = StockReservation.objects.select_for_update().filter(order=order).first()
    has_live_reservation = bool(
        reservation and reservation.status == "reserved" and reservation.expires_at > now
    )
    quantities = {}
    for item in order.ordereditems_set.all():
        quantities[item.item_id] = quantities.get(item.item_id, 0) + item.qty

    products = list(
        Product.objects.select_for_update().filter(pk__in=quantities).order_by("pk")
    )
    product_by_id = {product.pk: product for product in products}
    reserved_elsewhere = _active_reserved_quantities(
        quantities,
        exclude_order_id=order.pk if has_live_reservation else None,
        now=now,
    )
    shortages = []
    if not quantities:
        shortages.append("No order items are recorded")
    for product_id, quantity in quantities.items():
        product = product_by_id.get(product_id)
        if quantity <= 0:
            title = product.title if product else f"Product ID {product_id}"
            shortages.append(f"{title}: invalid ordered quantity {quantity}")
        elif (
            not product
            or product.stock <= 0
            or product.product_type == "out of stock"
            or product.stock - reserved_elsewhere.get(product_id, 0) < quantity
        ):
            title = product.title if product else f"Product ID {product_id}"
            available = max(0, product.stock - reserved_elsewhere.get(product_id, 0)) if product else 0
            shortages.append(f"{title}: ordered {quantity}, available {available}")

    if shortages:
        if reservation and reservation.status == "reserved":
            reservation.status = "consumed"
            reservation.save(update_fields=("status", "updated_at"))
        order.inventory_status = "review"
        shortage_summary = "Paid order needs inventory review: " + "; ".join(shortages)
        order.failure_reason = "; ".join(part for part in (order.failure_reason, shortage_summary) if part)
        order.save(update_fields=("inventory_status", "failure_reason"))
        subject = f"Inventory shortfall on paid order {order.invoice_no}"
        body = f"Payment was confirmed, but stock was insufficient for order {order.invoice_no}.\n\n" + "\n".join(shortages)
        transaction.on_commit(
            lambda: _notify_store_admin(subject, body, "inventory_shortage", order_id=order.pk)
        )
        return False

    for product_id, quantity in quantities.items():
        product = product_by_id[product_id]
        old_stock = product.stock
        product.stock -= quantity
        product.save(update_fields=("stock",))
        notify_stock_level_change(product, old_stock, product.stock)

    order.inventory_status = "deducted"
    order.save(update_fields=("inventory_status",))
    if reservation and reservation.status == "reserved":
        reservation.status = "consumed"
        reservation.save(update_fields=("status", "updated_at"))
    return True
