from django.urls import path
from . import views

urlpatterns = [
    path("account/orders/<int:order_id>/refund/", views.refund_request_view, name="refund-request"),
    path("account/refunds/<int:refund_id>/cancel/", views.cancel_refund_request, name="cancel-refund-request"),
    path('checkout/', views.checkout_view, name='checkout'),
    path('invoice/<int:order_id>/', views.invoice_view, name='invoice'),
    path('invoice/<int:order_id>/payment-status/', views.order_payment_status_view, name='order-payment-status'),
    path('paypal/failed/<int:order_id>/', views.paypal_failed_view, name='failed_paypal'),
    path('paypal/complete/<int:order_id>/', views.paypal_complete_view, name='paypal-complete'),
    path('paypal/start/', views.paypal_start_view, name='paypal-start'),
    path('paystack/initialize/', views.paystack_initialize_view, name='paystack-initialize'),
    path('paystack/callback/<int:order_id>/', views.paystack_callback_view, name='paystack-callback'),
    path('paystack/webhook/', views.paystack_webhook_view, name='paystack-webhook'),
]
