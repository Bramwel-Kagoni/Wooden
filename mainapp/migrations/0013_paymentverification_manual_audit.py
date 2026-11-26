import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mainapp", "0012_cartorder_checkout_key"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="cartorder",
            name="payment_verification_method",
            field=models.CharField(
                blank=True,
                choices=[
                    ("paypal_ipn", "Verified automatically by PayPal IPN"),
                    ("manual", "Manually verified by staff"),
                ],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="cartorder",
            name="payment_verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="cartorder",
            name="payment_verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="manually_verified_payments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterModelOptions(
            name="cartorder",
            options={
                "permissions": (
                    ("manual_verify_payment", "Can manually verify payments"),
                ),
                "verbose_name_plural": "Cart Orders",
            },
        ),
        migrations.CreateModel(
            name="PaymentVerification",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("transaction_id", models.CharField(max_length=100, unique=True)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=10)),
                ("currency", models.CharField(default="USD", max_length=3)),
                ("receiver_email", models.EmailField(max_length=254)),
                (
                    "method",
                    models.CharField(
                        choices=[
                            ("paypal_ipn", "PayPal IPN"),
                            ("manual", "Manual staff verification"),
                        ],
                        max_length=20,
                    ),
                ),
                ("note", models.TextField(blank=True)),
                ("verified_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payment_verifications",
                        to="mainapp.cartorder",
                    ),
                ),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="payment_verification_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Payment verification record",
                "verbose_name_plural": "Payment verification records",
                "ordering": ("-verified_at",),
            },
        ),
    ]
