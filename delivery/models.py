from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class County(models.Model):
    name = models.CharField(max_length=100, unique=True)
    home_delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    active = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ("display_order", "name")
        verbose_name_plural = "counties"

    def __str__(self):
        return self.name


class PickupPoint(models.Model):
    county = models.ForeignKey(County, on_delete=models.PROTECT, related_name="pickup_points")
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=255)
    directions = models.TextField(blank=True)
    pickup_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("county__name", "name")
        constraints = [models.UniqueConstraint(fields=("county", "name"), name="unique_pickup_point_per_county")]

    def __str__(self):
        return f"{self.name} · {self.county.name}"


class OrderDelivery(models.Model):
    METHOD_CHOICES = (("pickup", "Pickup point"), ("home", "Home delivery"))
    STATUS_CHOICES = (
        ("pending", "Awaiting fulfilment"),
        ("preparing", "Preparing order"),
        ("ready", "Ready for pickup"),
        ("dispatched", "Dispatched"),
        ("delivered", "Delivered"),
        ("completed", "Completed"),
        ("issue", "Delivery issue"),
    )

    order = models.OneToOneField("mainapp.CartOrder", on_delete=models.CASCADE, related_name="delivery")
    method = models.CharField(max_length=12, choices=METHOD_CHOICES)
    county = models.ForeignKey(County, on_delete=models.PROTECT, related_name="deliveries")
    pickup_point = models.ForeignKey(PickupPoint, on_delete=models.PROTECT, null=True, blank=True, related_name="deliveries")
    delivery_address = models.TextField(blank=True)
    recipient_name = models.CharField(max_length=160, blank=True)
    recipient_phone = models.CharField(max_length=30, blank=True)
    customer_instructions = models.TextField(blank=True)
    fee = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    courier_name = models.CharField(max_length=120, blank=True, help_text="Store team, Uber Boda, or another delivery partner.")
    tracking_reference = models.CharField(max_length=120, blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)
        permissions = (
            ("manage_fulfilment", "Can manage order fulfilment and delivery"),
        )

    def __str__(self):
        return f"{self.order.invoice_no} · {self.get_status_display()}"


class DeliveryEvent(models.Model):
    delivery = models.ForeignKey(OrderDelivery, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=20, choices=OrderDelivery.STATUS_CHOICES)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.delivery.order.invoice_no} · {self.get_status_display()}"
