from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from mainapp.models import CartOrder
from .models import SupportConversation, SupportMessage


@login_required
def support_list_view(request):
    conversations = SupportConversation.objects.filter(customer=request.user).select_related("order")
    return render(request, "account/support_list.html", {"conversations": conversations})


@login_required
@require_http_methods(["GET", "POST"])
def support_new_view(request):
    customer_orders = CartOrder.objects.filter(user=request.user, paid_status=True)
    if request.method == "POST":
        subject = (request.POST.get("subject") or "").strip()
        body = (request.POST.get("message") or "").strip()
        order_id = request.POST.get("order_id")
        order = customer_orders.filter(pk=order_id).first() if order_id else None
        if order_id and not order:
            messages.error(request, "Choose one of your own paid orders, or leave the order blank.")
        elif len(subject) < 4 or len(body) < 10:
            messages.error(request, "Enter a subject and a message with at least 10 characters.")
        else:
            conversation = SupportConversation.objects.create(customer=request.user, order=order, subject=subject)
            SupportMessage.objects.create(conversation=conversation, sender=request.user, body=body)
            _notify_store(conversation, body)
            messages.success(request, "Your message has been sent to the store.")
            return redirect("support-conversation", conversation_id=conversation.pk)
    return render(request, "account/support_form.html", {"orders": customer_orders, "form_title": "Contact the store"})


@login_required
@require_http_methods(["GET", "POST"])
def support_conversation_view(request, conversation_id):
    conversation = get_object_or_404(
        SupportConversation.objects.select_related("order").prefetch_related("messages__sender"),
        pk=conversation_id,
        customer=request.user,
    )
    if request.method == "POST":
        body = (request.POST.get("message") or "").strip()
        if conversation.status == "resolved":
            messages.error(request, "This conversation is resolved. Start a new message if you still need help.")
        elif len(body) < 3:
            messages.error(request, "Write a little more so we can help you.")
        else:
            SupportMessage.objects.create(conversation=conversation, sender=request.user, body=body)
            conversation.status = "open"
            conversation.save(update_fields=("status", "updated_at"))
            _notify_store(conversation, body)
            messages.success(request, "Your reply has been sent.")
            return redirect("support-conversation", conversation_id=conversation.pk)
    return render(request, "account/support_conversation.html", {"conversation": conversation})


def _notify_store(conversation, body):
    try:
        from .services import notify_admin_alert
        order_ref = f" for order {conversation.order.invoice_no}" if conversation.order else ""
        notify_admin_alert(
            f"Customer message{order_ref}: {conversation.subject}",
            f"From {conversation.customer.get_full_name() or conversation.customer.email}:\n\n{body}",
            trigger="custom",
            order=conversation.order,
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Could not notify staff of customer support message %s", conversation.pk)
