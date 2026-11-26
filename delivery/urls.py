from django.urls import path

from . import views

urlpatterns = [
    path("checkout/delivery/", views.select_checkout_delivery, name="select-checkout-delivery"),
]
