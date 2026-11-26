import uuid

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mainapp", "0011_cartorder_transaction_id_unique"),
    ]

    operations = [
        migrations.AddField(
            model_name="cartorder",
            name="checkout_key",
            field=models.UUIDField(blank=True, default=uuid.uuid4, editable=False, null=True, unique=True),
        ),
    ]
