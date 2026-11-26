from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.db.models import Q

from .models import NotificationLog, NotificationTemplate, SupportConversation, SupportMessage
from .services import is_valid_sms_number, notify_custom
from userauths.models import User


class NotificationTemplateSelect(forms.Select):
    def __init__(self, *args, templates=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.templates = {str(template.pk): template for template in templates}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        template = self.templates.get(str(value))
        if template:
            option["attrs"].update({
                "data-subject": template.subject,
                "data-body": template.body,
                "data-channel": template.channel,
                "data-purpose": template.purpose,
            })
        return option


class ComposeNotificationForm(forms.Form):
    recipient_name = forms.CharField(max_length=255, required=False)
    email = forms.EmailField(required=False)
    phone = forms.CharField(max_length=30, required=False, help_text="Use international format, e.g. +2547XXXXXXXX.")
    channels = forms.MultipleChoiceField(
        choices=(("email", "Email"), ("sms", "SMS")),
        widget=forms.CheckboxSelectMultiple,
        initial=("email",),
    )
    customer = forms.ModelChoiceField(queryset=User.objects.none(), required=False, label="Customer (required for marketing messages)")
    template = forms.ModelChoiceField(
        queryset=NotificationTemplate.objects.none(), required=False, label="Message template"
    )
    subject = forms.CharField(max_length=255, required=False)
    message = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 7}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        templates = NotificationTemplate.objects.filter(active=True)
        self.fields["template"].queryset = templates
        self.fields["template"].widget = NotificationTemplateSelect(templates=templates)
        self.fields["customer"].queryset = User.objects.filter(
            Q(marketing_email_opt_in=True) | Q(marketing_sms_opt_in=True), is_active=True
        ).order_by("email")

    def clean(self):
        cleaned = super().clean()
        channels = cleaned.get("channels", [])
        template = cleaned.get("template")
        customer = cleaned.get("customer")
        if template:
            cleaned["subject"] = cleaned.get("subject") or template.subject
            cleaned["message"] = cleaned.get("message") or template.body
            if template.channel != "both":
                channels = [template.channel]
                cleaned["channels"] = channels
        if customer:
            cleaned["recipient_name"] = cleaned.get("recipient_name") or customer.get_full_name() or customer.username
            cleaned["email"] = cleaned.get("email") or customer.email
            cleaned["phone"] = cleaned.get("phone") or customer.phone_number
        if template and template.purpose == "marketing":
            if not customer:
                self.add_error("customer", "Select a customer who has opted in to marketing messages.")
            else:
                if "email" in channels and not customer.marketing_email_opt_in:
                    self.add_error("channels", "This customer has not opted in to marketing email.")
                if "sms" in channels and not customer.marketing_sms_opt_in:
                    self.add_error("channels", "This customer has not opted in to marketing SMS.")
        if "email" in channels and not cleaned.get("email"):
            self.add_error("email", "Enter an email address for email delivery.")
        if "sms" in channels:
            phone = cleaned.get("phone", "")
            if not is_valid_sms_number(phone):
                self.add_error("phone", "Enter a valid international phone number, e.g. +2547XXXXXXXX.")
        if "email" in channels and not cleaned.get("subject"):
            self.add_error("subject", "A subject is required for email.")
        if not cleaned.get("message"):
            self.add_error("message", "Enter a message or choose a template with a message.")
        return cleaned


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    change_list_template = "admin/notifications/notificationlog/change_list.html"
    list_display = ("created_at", "channel", "trigger", "recipient", "status_badge", "sent_by")
    list_filter = ("channel", "status", "trigger", "sent_by", "created_at")
    search_fields = ("recipient_name", "recipient_email", "recipient_phone", "provider_message_id", "subject", "body")
    readonly_fields = tuple(field.name for field in NotificationLog._meta.fields) + ("status_badge",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)
    list_per_page = 50

    @admin.display(description="Recipient")
    def recipient(self, obj):
        return obj.recipient_email or obj.recipient_phone or obj.recipient_name or "—"

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {"sent": "#198754", "delivered": "#0d6efd", "failed": "#dc3545", "skipped": "#fd7e14"}
        return format_html(
            '<span style="background:{};color:white;padding:4px 10px;border-radius:12px;font-weight:600">{}</span>',
            colors.get(obj.status, "#6c757d"), obj.get_status_display(),
        )

    def get_urls(self):
        return [path("compose/", self.admin_site.admin_view(self.compose_view), name="notifications_notificationlog_compose")] + super().get_urls()

    def compose_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = ComposeNotificationForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            results = notify_custom(
                recipient_name=data["recipient_name"], email=data["email"], phone=data["phone"],
                subject=data["subject"], message=data["message"], channels=data["channels"],
                sent_by=request.user.get_username(),
            )
            success = [channel for channel, sent in results.items() if sent]
            failed = [channel for channel, sent in results.items() if not sent]
            if success:
                self.message_user(request, f"Accepted for sending by: {', '.join(success)}.", messages.SUCCESS)
            if failed:
                self.message_user(request, f"Could not send through: {', '.join(failed)}. Check the notification log and provider setup.", messages.ERROR)
            if success:
                return TemplateResponse(request, "admin/notifications/notificationlog/compose.html", {
                    **self.admin_site.each_context(request), "opts": self.model._meta,
                    "form": ComposeNotificationForm(), "sent": True,
                    "changelist_url": reverse("admin:notifications_notificationlog_changelist"),
                })

        context = {
            **self.admin_site.each_context(request), "opts": self.model._meta, "form": form,
            "title": "Compose notification", "sent": False,
            "changelist_url": reverse("admin:notifications_notificationlog_changelist"),
        }
        return TemplateResponse(request, "admin/notifications/notificationlog/compose.html", context)

    def has_add_permission(self, request):
        return request.user.has_perm("notifications.add_notificationlog")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "purpose", "channel", "active", "updated_at", "updated_by")
    list_filter = ("purpose", "channel", "active")
    search_fields = ("name", "subject", "body")
    readonly_fields = ("updated_at", "updated_by")

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm("notifications.manage_notificationtemplate")
        )

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


class SupportMessageInline(admin.TabularInline):
    model = SupportMessage
    extra = 1
    fields = ("sender", "body", "created_at")
    readonly_fields = ("sender", "created_at")


@admin.register(SupportConversation)
class SupportConversationAdmin(admin.ModelAdmin):
    list_display = ("subject", "customer", "order", "status", "assigned_to", "updated_at")
    list_filter = ("status", "created_at", "updated_at")
    search_fields = ("subject", "customer__email", "customer__username", "order__invoice_no")
    list_select_related = ("customer", "order", "assigned_to")
    readonly_fields = ("customer", "order", "created_at", "updated_at")
    inlines = (SupportMessageInline,)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm("notifications.manage_supportconversation")
        )

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        customer_replies = []
        for instance in instances:
            if isinstance(instance, SupportMessage) and not instance.pk:
                instance.sender = request.user
                customer_replies.append(instance.conversation)
            instance.save()
        for instance in formset.deleted_objects:
            instance.delete()
        formset.save_m2m()
        for conversation in customer_replies:
            from django.db import transaction
            transaction.on_commit(
                lambda conversation_id=conversation.pk: _notify_customer_reply(conversation_id)
            )


def _notify_customer_reply(conversation_id):
    try:
        conversation = SupportConversation.objects.select_related("customer").get(pk=conversation_id)
        last_message = conversation.messages.order_by("-created_at").first()
        if not last_message or not conversation.customer.email:
            return
        from .services import notify_custom
        notify_custom(
            recipient_name=conversation.customer.get_full_name() or conversation.customer.username,
            email=conversation.customer.email,
            subject=f"Wooden support replied: {conversation.subject}",
            message=last_message.body,
            channels=("email",),
            sent_by="system",
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Could not send customer support reply notification")
