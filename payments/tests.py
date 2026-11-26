import io
import json
from decimal import Decimal
from datetime import timedelta
from unittest.mock import patch
from urllib.error import HTTPError

from django.test import SimpleTestCase, override_settings
from django.test import TestCase
from django.urls import reverse
from paypal.standard.ipn.models import PayPalIPN

from delivery.models import County, PickupPoint
from mainapp.models import CartOrder, OrderedItems, Product, StockReservation
from mainapp.inventory import (
    StockReservationError,
    deduct_stock_for_paid_order,
    expire_stock_reservations,
    reserve_stock_for_order,
)
from userauths.models import User

from .paystack import PaystackError, api_request
from .models import RefundRequest


class PaystackRequestTests(SimpleTestCase):
    @override_settings(PAYSTACK_SECRET_KEY="sk_test_example")
    @patch("payments.paystack.urlopen")
    def test_api_request_sends_descriptive_user_agent(self, mocked_urlopen):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps({"status": True, "data": {"ok": True}}).encode()

        mocked_urlopen.return_value = FakeResponse()

        result = api_request("/balance")

        self.assertEqual(result, {"ok": True})
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(
            request.get_header("User-agent"),
            "WoodenFurnitureStore/1.0 (Django payment integration)",
        )

    @override_settings(PAYSTACK_SECRET_KEY="sk_test_example")
    @patch("payments.paystack.urlopen")
    def test_cloudflare_1010_response_gets_specific_safe_error(self, mocked_urlopen):
        body = json.dumps({
            "status": 403,
            "error_code": 1010,
            "error_name": "browser_signature_banned",
            "ray_id": "test-ray-id",
        }).encode()
        mocked_urlopen.side_effect = HTTPError(
            "https://api.paystack.co/transaction/initialize",
            403,
            "Forbidden",
            None,
            io.BytesIO(body),
        )

        with self.assertRaisesMessage(PaystackError, "Cloudflare Error 1010"):
            api_request("/transaction/initialize", method="POST", payload={"amount": 100})


class DeliveryAndRefundFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="customer@example.com", username="customer", password="StrongPassword123!"
        )
        self.product = Product.objects.create(
            category="furniture", title="Oak chair", specs="Oak frame",
            stock=8, new_price="45.00",
        )
        self.client.force_login(self.user)

    def test_customer_can_poll_own_payment_status(self):
        order = CartOrder.objects.create(user=self.user, price="45.00", paid_status=False)

        response = self.client.get(reverse("order-payment-status", args=(order.pk,)))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["paid"])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_customer_cannot_poll_another_users_order(self):
        other_user = User.objects.create_user(
            email="other@example.com", username="other", password="StrongPassword123!"
        )
        order = CartOrder.objects.create(user=other_user, price="45.00", paid_status=False)

        response = self.client.get(reverse("order-payment-status", args=(order.pk,)))

        self.assertEqual(response.status_code, 404)

    def test_checkout_delivery_fee_is_saved_before_payment(self):
        session = self.client.session
        session["cart"] = {self.product.pid: {"qty": 1}}
        session.save()
        self.assertEqual(self.client.get(reverse("checkout")).status_code, 200)
        session = self.client.session
        order = CartOrder.objects.get(checkout_key=session.get("checkout_key"))
        county = County.objects.create(name="Nairobi", home_delivery_fee="9.00")
        point = PickupPoint.objects.create(
            county=county, name="Westlands Point", address="Westlands",
            pickup_fee="2.50",
        )

        response = self.client.post(reverse("select-checkout-delivery"), {
            "method": "pickup", "county_id": county.pk, "pickup_point_id": point.pk,
        })

        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.price, Decimal("47.50"))
        self.assertEqual(order.delivery.pickup_point, point)
        self.assertEqual(order.delivery.fee, Decimal("2.50"))

    def test_refund_request_can_select_one_order_item_quantity(self):
        order = CartOrder.objects.create(
            user=self.user,
            price="90.00",
            paid_status=True,
            payment_amount="90.00",
            payment_currency="USD",
            payment_provider="paypal",
        )
        line = OrderedItems.objects.create(
            order=order, invoice_no=order.invoice_no, product_status="sold",
            item=self.product, qty=2, price="45.00", total="90.00",
        )

        response = self.client.post(reverse("refund-request", args=(order.pk,)), {
            f"quantity_{line.pk}": "1",
            "reason": "One chair arrived with damage.",
        })

        self.assertEqual(response.status_code, 302)
        refund = RefundRequest.objects.get(order=order, customer=self.user)
        self.assertEqual(refund.requested_amount, Decimal("45.00"))
        self.assertEqual(refund.items.get().quantity, 1)


class StockReservationTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            category="furniture", title="Limited chair", specs="Oak", stock=1,
            new_price="20.00",
        )

    def make_order(self, username, quantity=1):
        customer = User.objects.create_user(
            email=f"{username}@example.com", username=username, password="StrongPassword123!"
        )
        order = CartOrder.objects.create(user=customer, price=Decimal("20.00") * quantity)
        OrderedItems.objects.create(
            order=order, invoice_no=order.invoice_no, product_status="pending",
            item=self.product, qty=quantity, price=self.product.new_price,
            total=self.product.new_price * quantity,
        )
        return order

    def test_one_order_reserves_the_last_unit_against_another_checkout(self):
        first_order = self.make_order("first")
        second_order = self.make_order("second")
        reserve_stock_for_order(first_order)

        with self.assertRaises(StockReservationError):
            reserve_stock_for_order(second_order)

    def test_expired_reservation_releases_stock_for_next_customer(self):
        first_order = self.make_order("first")
        second_order = self.make_order("second")
        reservation = reserve_stock_for_order(first_order)

        expired_at = reservation.expires_at + timedelta(seconds=1)
        self.assertEqual(expire_stock_reservations(now=expired_at), 1)
        reserve_stock_for_order(second_order, now=expired_at)

        first_order.stock_reservation.refresh_from_db()
        self.assertEqual(first_order.stock_reservation.status, "expired")
        self.assertEqual(second_order.stock_reservation.status, "reserved")

    def test_confirmed_payment_deducts_stock_and_consumes_reservation(self):
        order = self.make_order("paid")
        reserve_stock_for_order(order)

        self.assertTrue(deduct_stock_for_paid_order(order))

        self.product.refresh_from_db()
        order.stock_reservation.refresh_from_db()
        self.assertEqual(self.product.stock, 0)
        self.assertEqual(order.stock_reservation.status, "consumed")

    def test_unreserved_late_payment_cannot_take_stock_held_for_another_order(self):
        reserved_order = self.make_order("reserved")
        late_order = self.make_order("late", quantity=1)
        self.product.stock = 2
        self.product.save(update_fields=("stock",))
        reserve_stock_for_order(reserved_order)
        late_order.ordereditems_set.update(qty=2, total=Decimal("40.00"))
        late_order.price = Decimal("40.00")
        late_order.save(update_fields=("price",))

        self.assertFalse(deduct_stock_for_paid_order(late_order))

        late_order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(late_order.inventory_status, "review")
        self.assertEqual(self.product.stock, 2)


class PaymentMonitoringTests(TestCase):
    def test_staff_monitor_highlights_verified_paypal_ipn_for_pending_order(self):
        staff_user = User.objects.create_user(
            email="manager@example.com", username="manager", password="StrongPassword123!",
            is_staff=True, is_superuser=True,
        )
        customer = User.objects.create_user(
            email="buyer@example.com", username="buyer", password="StrongPassword123!"
        )
        order = CartOrder.objects.create(
            user=customer, price="22.00", payment_started=True, payment_provider="paypal"
        )
        PayPalIPN.objects.create(
            invoice=order.invoice_no, txn_id="TEST-IPN-001", payment_status="Completed",
            mc_currency="USD", mc_gross=Decimal("22.00"), response="VERIFIED", flag=False,
        )
        self.client.force_login(staff_user)

        response = self.client.get(reverse("payment-monitor"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "PayPal verified this as completed, but the order is still unpaid")
        self.assertContains(response, order.invoice_no)
