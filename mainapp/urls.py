from django.urls import path
from . import views
from . import account_views
from . import staff_views

urlpatterns = [
    # Main
    path("", views.index_view, name="index"),

    # Cart
    path("cart/", views.cart_view, name="cart"),
    path("add-to-cart/<str:pid>/", views.add_to_cart, name="add_to_cart"),
    path("remove-from-cart/<str:pid>/", views.remove_from_cart, name="remove_from_cart"),
    path("update-cart/<str:pid>/", views.update_cart, name="update_cart"),

    # Wishlist
    path("wishlist/", views.wishlist_view, name="wishlist"),
    path("account/", account_views.customer_dashboard, name="customer-dashboard"),
    path("account/preferences/", account_views.notification_preferences, name="notification-preferences"),
    path("staff/dashboard/", staff_views.staff_dashboard, name="staff-dashboard"),
    path("staff/payments/", staff_views.payment_monitor, name="payment-monitor"),
    path("add-to-wishlist/<str:pid>/", views.add_to_wishlist, name="add_to_wishlist"),
    path("remove-from-wishlist/<str:pid>/", views.remove_from_wishlist, name="remove_from_wishlist"),
]
