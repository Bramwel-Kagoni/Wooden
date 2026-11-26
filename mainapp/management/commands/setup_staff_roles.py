from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand


ROLE_PERMISSIONS = {
    "Store Managers": (
        "mainapp.view_business_dashboard",
        "mainapp.view_cartorder", "mainapp.change_cartorder", "mainapp.manual_verify_payment",
        "mainapp.view_product", "mainapp.add_product", "mainapp.change_product", "mainapp.delete_product",
        "mainapp.view_ordereditems", "mainapp.view_wishlist", "mainapp.view_profile",
        "payments.view_refundrequest", "payments.review_refundrequest",
        "delivery.manage_fulfilment", "delivery.view_county", "delivery.add_county", "delivery.change_county", "delivery.delete_county",
        "delivery.view_pickuppoint", "delivery.add_pickuppoint", "delivery.change_pickuppoint", "delivery.delete_pickuppoint",
        "notifications.manage_supportconversation", "notifications.manage_notificationtemplate",
        "notifications.view_notificationtemplate", "notifications.add_notificationtemplate", "notifications.change_notificationtemplate",
        "notifications.add_notificationlog", "notifications.view_notificationlog",
        "userauths.view_user", "userauths.change_user",
    ),
    "Catalog Managers": (
        "mainapp.view_business_dashboard",
        "mainapp.view_product", "mainapp.add_product", "mainapp.change_product", "mainapp.delete_product",
        "mainapp.view_wishlist",
    ),
    "Order Managers": (
        "mainapp.view_business_dashboard", "mainapp.view_cartorder", "mainapp.change_cartorder",
        "mainapp.manual_verify_payment", "mainapp.view_ordereditems", "mainapp.view_paymentverification",
        "payments.view_refundrequest", "payments.review_refundrequest", "delivery.manage_fulfilment",
    ),
    "Delivery Team": (
        "delivery.manage_fulfilment", "delivery.view_county", "delivery.view_pickuppoint",
    ),
    "Customer Support": (
        "mainapp.view_cartorder", "mainapp.view_ordereditems",
        "notifications.manage_supportconversation", "payments.view_refundrequest", "payments.review_refundrequest",
    ),
    "Communications Managers": (
        "notifications.manage_notificationtemplate", "notifications.view_notificationtemplate",
        "notifications.add_notificationtemplate", "notifications.change_notificationtemplate",
        "notifications.add_notificationlog", "notifications.view_notificationlog",
        "notifications.manage_supportconversation",
    ),
}


class Command(BaseCommand):
    help = "Create the standard Wooden staff role groups and assign their permissions."

    def handle(self, *args, **options):
        permission_map = {
            f"{permission.content_type.app_label}.{permission.codename}": permission
            for permission in Permission.objects.select_related("content_type").all()
        }
        for role_name, codenames in ROLE_PERMISSIONS.items():
            group, created = Group.objects.get_or_create(name=role_name)
            permissions = [permission_map[name] for name in codenames if name in permission_map]
            missing = sorted(set(codenames) - set(permission_map))
            group.permissions.set(permissions)
            state = "created" if created else "updated"
            self.stdout.write(f"{state}: {role_name} ({len(permissions)} permissions)")
            if missing:
                self.stdout.write(self.style.WARNING(f"  Permissions not available: {', '.join(missing)}"))
