import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .models import CartOrder, PaymentVerification, Wishlist
from userauths.models import User
from payments.models import RefundRequest
from notifications.models import SupportConversation


class MarketingPreferencesForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("phone_number", "marketing_email_opt_in", "marketing_sms_opt_in")
        widgets = {"phone_number": forms.TelInput(attrs={"placeholder": "+2547XXXXXXXX"})}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("marketing_sms_opt_in") and not re.fullmatch(r"\+[1-9]\d{7,14}", cleaned.get("phone_number", "").strip()):
            self.add_error("phone_number", "Enter your phone in international format before opting in to marketing SMS.")
        return cleaned


@login_required
def customer_dashboard(request):
    orders = (
        CartOrder.objects.filter(user=request.user)
        .prefetch_related("ordereditems_set__item", "refund_requests", "delivery__events")
        .order_by("-order_date")
    )
    verifications = PaymentVerification.objects.filter(order__user=request.user).select_related("order")
    refunds = RefundRequest.objects.filter(customer=request.user).select_related("order")
    conversations = SupportConversation.objects.filter(customer=request.user)
    wishlist_count = Wishlist.objects.filter(user=request.user).count()
    return render(request, "account/dashboard.html", {
        "orders": orders,
        "payments": verifications,
        "refunds": refunds,
        "conversations": conversations[:5],
        "wishlist_count": wishlist_count,
        "paid_order_count": orders.filter(paid_status=True).count(),
        "open_refund_count": refunds.filter(status__in=("pending", "approved")).count(),
    })


@login_required
def notification_preferences(request):
    form = MarketingPreferencesForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your email and SMS marketing preferences have been saved.")
        return redirect("notification-preferences")
    return render(request, "account/notification_preferences.html", {"form": form})
