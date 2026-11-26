from django.contrib import admin
from myblog.models import Comment, Author
from .models import BlogPost, Category, Tag



# Register your models here.




@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name",)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "category", "published_date", "reading_time")
    search_fields = ("title", "short_description", "content")
    list_filter = ("category", "tags", "published_date")
    prepopulated_fields = {"slug": ("title",)}
    date_hierarchy = "published_date"
    readonly_fields = ("published_date",)
    list_select_related = ("author", "category")


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'created_at')
    search_fields = ('name', 'email', 'comment')
    list_filter = ('created_at',)
    date_hierarchy = "created_at"
    readonly_fields = ("created_at",)

@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ('user',)



