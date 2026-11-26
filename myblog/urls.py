from django.urls import path
from . import views

urlpatterns = [
    path("submit-comment/", views.submit_comment, name="submit_comment"),
    path("blog-detail/<slug:slug>/", views.blog_detail, name="blog_detail"),
    path("like-comment/<int:comment_id>/", views.like_comment, name="like_comment"),
]