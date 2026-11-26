from django.core.management.base import BaseCommand

from mainapp.inventory import expire_stock_reservations


class Command(BaseCommand):
    help = "Release unpaid stock reservations whose payment window has expired."

    def handle(self, *args, **options):
        expired_count = expire_stock_reservations()
        self.stdout.write(self.style.SUCCESS(f"Expired {expired_count} stock reservation(s)."))
