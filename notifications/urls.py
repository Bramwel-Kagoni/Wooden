from django.urls import path
from . import views



urlpatterns = [
    path("account/support/", views.support_list_view, name="support-list"),
    path("account/support/new/", views.support_new_view, name="support-new"),
    path("account/support/<int:conversation_id>/", views.support_conversation_view, name="support-conversation"),
]
