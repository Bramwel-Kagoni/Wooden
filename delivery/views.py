from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from mainapp.models import CartOrder
from .models import County, DeliveryEvent, OrderDelivery, PickupPoint


@login_required
@require_POST
def select_checkout_delivery(request):
    checkout_key = request.session.get("checkout_key")
    order = get_object_or_404(
        CartOrder.objects.select_related("user"),
        checkout_key=checkout_key,
        user=request.user,
        paid_status=False,
    )
    if order.payment_started:
        messages.error(request, "Delivery details cannot be changed after payment has started. Contact the store if they need correcting.")
        return redirect("checkout")

    method = request.POST.get("method", "")
    county = County.objects.filter(pk=request.POST.get("county_id"), active=True).first()
    if method not in ("pickup", "home") or not county:
        messages.error(request, "Choose an available delivery method and county.")
        return redirect("checkout")

    pickup = None
    address = ""
    if method == "pickup":
        pickup = PickupPoint.objects.filter(
            pk=request.POST.get("pickup_point_id"), county=county, active=True
        ).first()
        if not pickup:
            messages.error(request, "Choose an available pickup point in the selected county.")
            return redirect("checkout")
        fee = pickup.pickup_fee
    else:
        address = (request.POST.get("delivery_address") or "").strip()
        if len(address) < 8:
            messages.error(request, "Enter the home delivery address, including area and directions.")
            return redirect("checkout")
        fee = county.home_delivery_fee

    instructions = (request.POST.get("customer_instructions") or "").strip()[:2000]
    with transaction.atomic():
        delivery, created = OrderDelivery.objects.get_or_create(
            order=order,
            defaults={
                "method": method,
                "county": county,
                "pickup_point": pickup,
                "delivery_address": address,
                "recipient_name": request.user.get_full_name() or request.user.username,
                "recipient_phone": order.customer_phone,
                "customer_instructions": instructions,
                "fee": fee,
            },
        )
        if not created:
            delivery.method = method
            delivery.county = county
            delivery.pickup_point = pickup
            delivery.delivery_address = address
            delivery.recipient_name = request.user.get_full_name() or request.user.username
            delivery.recipient_phone = order.customer_phone
            delivery.customer_instructions = instructions
            delivery.fee = fee
            delivery.status = "pending"
            delivery.delivered_at = None
            delivery.completed_at = None
            delivery.save()
            DeliveryEvent.objects.create(
                delivery=delivery,
                status="pending",
                changed_by=request.user,
                note="Customer updated delivery selection before payment.",
            )

        item_subtotal = sum((line.total for line in order.ordereditems_set.all()), Decimal("0.00"))
        order.price = item_subtotal + fee
        order.payment_amount = None
        order.payment_currency = "USD"
        order.save(update_fields=("price", "payment_amount", "payment_currency"))

    messages.success(request, "Delivery details saved. Review your total and choose a payment method.")
    return redirect("checkout")
