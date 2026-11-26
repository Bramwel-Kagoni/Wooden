from django.db import models
import uuid
from shortuuid.django_fields import ShortUUIDField
from django.utils.html import mark_safe
from userauths.models import User
from ckeditor_uploader.fields import RichTextUploadingField
from taggit.managers import TaggableManager
from django.utils import timezone

# Create your models here.


PRODUCT_TYPES = (
    ('new', 'New'),
    ('hot', 'Hot'),
    ('out of stock', 'Out of Stock'),

)
PRODUCT_STATUS = (
    ('sold', 'sold'),
    ('shipped', 'shipped'),
    ("pending", "pending"),
)
def user_directory_path(instance, filename):
    return 'user_{0}/{1}'.format(instance.user.id, filename)


class Profile(models.Model):
    name = models.CharField(max_length=100, help_text="Your Name", null=False, blank=False)
    logo = models.ImageField(upload_to='Profile/', help_text="Upload your Logo", null=False, blank=False)
    location = models.CharField(max_length=100, blank=False, null=False)
    info = models.TextField(blank=False, null=False)
    email = models.EmailField(blank=True, null=True)
    facebook = models.URLField(blank=False, null=False)
    instagram = models.URLField(blank=True, null=True)
    twitter = models.URLField(blank=True, null=True)
    ad = models.URLField(help_text="Enter a video URL (YouTube embed or direct link)")
    whatsapp_number = models.CharField(max_length=20,help_text="WhatsApp Number (e.g., +2547XXXXXX)")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "My Profile"
        verbose_name_plural = "My Profile"

    def __str__(self):
        return self.name
class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    subscribed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email


class Product(models.Model):
    CATEGORY_CHOICES = [
        ('accessory', 'accessory'),
        ('decoration', 'decoration'),
        ('furniture', 'furniture'),
    ]
    pid = ShortUUIDField(unique=True, length=10, max_length=20, prefix='prod', alphabet="abcdefgh12345" ,editable=False)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    title = models.CharField(max_length=100, default="Product Name")
    image = models.ImageField(default="product.jpg")
    description =models.TextField(null=True, blank=True, default='This is the product')
    new_price = models.DecimalField(decimal_places=2, max_digits=9999999999, default=1.00)
    old_price = models.DecimalField(decimal_places=2, max_digits=9999999999, null=True, blank=True)
    specs = models.TextField(max_length=255, help_text="Separate Features and Specifications by comma")
    sku = ShortUUIDField(unique=True, length=10, max_length=20, prefix='sku', alphabet="12345abcdef", editable=False)
    product_type = models.CharField(max_length=30,choices=PRODUCT_TYPES, default="New",null=True, blank=True)
    tags = TaggableManager(blank=True)
    stock = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(
        default=20,
        help_text="Notify the store when available stock falls to this quantity or below.",
    )
    class Meta:
        verbose_name_plural = 'Products'

    def product_image(self):
        return mark_safe('<img src="%s" width="50" height="50" />' % (self.image.url))

    def __str__(self):
        return self.title

    def get_percentage(self):
        if self.old_price and self.old_price > self.new_price:
            discount = ((self.old_price - self.new_price) / self.old_price) * 100
            return round(discount)
        return None


class CartOrder(models.Model):
    PAYMENT_PROVIDER_CHOICES = (
        ("paypal", "PayPal"),
        ("paystack", "Paystack"),
    )
    PAYMENT_VERIFICATION_CHOICES = (
        ("paypal_ipn", "Verified automatically by PayPal IPN"),
        ("paystack", "Verified automatically by Paystack"),
        ("manual", "Manually verified by staff"),
    )
    INVENTORY_STATUS_CHOICES = (
        ("pending", "Not yet checked"),
        ("deducted", "Stock deducted"),
        ("review", "Needs stock review"),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    price = models.DecimalField(decimal_places=2, max_digits=10, default=1.00)
    paid_status = models.BooleanField(default=False)
    order_date = models.DateTimeField(auto_now_add=True)
    product_status = models.CharField(choices=PRODUCT_STATUS, max_length=20, default="processing")
    invoice_no = models.CharField(max_length=50, unique=True, blank=True, null=True)
    transaction_id = models.CharField(max_length=100, blank=True, null=True, unique=True)
    checkout_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, null=True, blank=True)
    payment_provider = models.CharField(max_length=20, choices=PAYMENT_PROVIDER_CHOICES, default="paypal")
    payment_started = models.BooleanField(default=False)
    inventory_status = models.CharField(max_length=20, choices=INVENTORY_STATUS_CHOICES, default="pending")
    payment_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    payment_currency = models.CharField(max_length=3, blank=True, default="USD")
    customer_phone = models.CharField(max_length=30, blank=True)
    sms_notifications_opt_in = models.BooleanField(default=False)
    payment_verification_method = models.CharField(
        max_length=20, choices=PAYMENT_VERIFICATION_CHOICES, blank=True
    )
    payment_verified_at = models.DateTimeField(null=True, blank=True)
    payment_verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manually_verified_payments",
    )
    failure_reason = models.TextField(blank=True, null=True)  # 🆕
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name_plural = 'Cart Orders'
        permissions = (
            ("manual_verify_payment", "Can manually verify payments"),
            ("view_business_dashboard", "Can view business dashboard and reports"),
        )

    def save(self, *args, **kwargs):
        if not self.invoice_no:
            self.invoice_no = f"INV-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Order {self.invoice_no} - {self.user.username}"

class Wishlist(models.Model):
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True,related_name='wishlists')
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'product')  # prevent duplicates
        verbose_name_plural = 'Wishlists'
    def __str__(self):
        return f"{self.user.username} → {self.product.title}"

class OrderedItems(models.Model):
    order = models.ForeignKey(CartOrder, on_delete=models.CASCADE)
    invoice_no = models.CharField(max_length=200)
    product_status = models.CharField(max_length=200)
    item = models.ForeignKey(Product, on_delete=models.CASCADE)
    qty = models.IntegerField(default=0)
    price = models.DecimalField(decimal_places=2, max_digits=9999999999, default=1.00)
    total = models.DecimalField(decimal_places=2, max_digits=9999999999, default=1.00)

    class Meta:
        verbose_name_plural = 'Cart Order Items'


    def order_image(self):
        return mark_safe('<img src="/media/%s" width="50" height="50" />' % (self.image))


class StockReservation(models.Model):
    STATUS_CHOICES = (
        ("reserved", "Reserved for payment"),
        ("consumed", "Committed to paid order"),
        ("released", "Released after cancellation or failure"),
        ("expired", "Reservation expired"),
    )

    order = models.OneToOneField(CartOrder, on_delete=models.CASCADE, related_name="stock_reservation")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="reserved")
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("expires_at",)

    def __str__(self):
        return f"{self.order.invoice_no} · {self.get_status_display()} · until {self.expires_at:%Y-%m-%d %H:%M}"


class PaymentVerification(models.Model):
    METHOD_CHOICES = (
        ("paypal_ipn", "PayPal IPN"),
        ("paystack", "Paystack server verification"),
        ("manual", "Manual staff verification"),
    )

    order = models.ForeignKey(
        CartOrder, on_delete=models.PROTECT, related_name="payment_verifications"
    )
    transaction_id = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="USD")
    receiver_email = models.EmailField(blank=True)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_verification_events",
    )
    note = models.TextField(blank=True)
    verified_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("-verified_at",)
        verbose_name = "Payment verification record"
        verbose_name_plural = "Payment verification records"

    def __str__(self):
        return f"{self.order.invoice_no} — {self.get_method_display()} — {self.transaction_id}"


class PaystackPaymentAttempt(models.Model):
    STATUS_CHOICES = (
        ("initialized", "Initialized"),
        ("success", "Successful"),
        ("failed", "Failed or incomplete"),
    )

    order = models.ForeignKey(
        CartOrder, on_delete=models.PROTECT, related_name="paystack_attempts"
    )
    reference = models.CharField(max_length=100, unique=True)
    authorization_url = models.URLField(max_length=500, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="KES")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="initialized")
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.reference} — {self.order.invoice_no} — {self.get_status_display()}"


