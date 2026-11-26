from django.test import TestCase
from django.test import override_settings
from delivery.models import County, OrderDelivery, PickupPoint
from mainapp.models import CartOrder
from userauths.models import User

from .admin import ComposeNotificationForm
from .models import NotificationLog, NotificationTemplate
from .services import notify_delivery_update


class MarketingConsentTests(TestCase):
    def test_marketing_template_requires_customer_opt_in(self):
        customer = User.objects.create_user(
            email="no-opt-in@example.com", username="no-opt-in", password="StrongPassword123!"
        )
        template = NotificationTemplate.objects.create(
            name="Promotion test", channel="email", purpose="marketing",
            subject="An offer", body="A promotional message.",
        )
        form = ComposeNotificationForm(data={
            "customer": str(customer.pk),
            "template": str(template.pk),
            "channels": ["email"],
        })

        self.assertFalse(form.is_valid())
        self.assertIn("customer", form.errors)

    def test_marketing_template_accepts_customer_email_opt_in(self):
        customer = User.objects.create_user(
            email="opt-in@example.com", username="opt-in", password="StrongPassword123!",
            marketing_email_opt_in=True,
        )
        template = NotificationTemplate.objects.create(
            name="Promotion email test", channel="email", purpose="marketing",
            subject="An offer", body="A promotional message.",
        )
        form = ComposeNotificationForm(data={
            "customer": str(customer.pk),
            "template": str(template.pk),
            "channels": ["email"],
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["email"], customer.email)


class DeliveryNotificationTests(TestCase):
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_ready_for_pickup_sends_customer_email_and_logs_delivery_trigger(self):
        customer = User.objects.create_user(
            email="pickup@example.com", username="pickup", password="StrongPassword123!"
        )
        order = CartOrder.objects.create(user=customer, price="22.00", paid_status=True)
        county = County.objects.create(name="Test County")
        point = PickupPoint.objects.create(
            county=county, name="Town Centre", address="1 Market Road"
        )
        delivery = OrderDelivery.objects.create(
            order=order, method="pickup", county=county, pickup_point=point,
            fee="2.00", status="ready",
        )

        result = notify_delivery_update(delivery.pk)

        self.assertTrue(result["email"])
        log = NotificationLog.objects.get(order=order, trigger="delivery_update", channel="email")
        self.assertEqual(log.status, "sent")
        self.assertIn("ready for collection", log.body)

    def test_delivery_notification_waits_until_order_is_paid(self):
        customer = User.objects.create_user(
            email="unpaid@example.com", username="unpaid", password="StrongPassword123!"
        )
        order = CartOrder.objects.create(user=customer, price="22.00", paid_status=False)
        county = County.objects.create(name="Unpaid County")
        delivery = OrderDelivery.objects.create(
            order=order, method="home", county=county, delivery_address="1 Main Road",
            fee="2.00", status="dispatched",
        )

        result = notify_delivery_update(delivery.pk)

        self.assertEqual(result, {})
        self.assertFalse(NotificationLog.objects.filter(order=order, trigger="delivery_update").exists())
