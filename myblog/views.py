from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.template.loader import render_to_string
from .forms import CommentForm
from .models import Comment
from django.shortcuts import render, get_object_or_404, redirect
from .models import BlogPost, Category, Tag




# Create your views here.




def blog_detail(request, slug):
    post = get_object_or_404(BlogPost, slug=slug)
    related = post.related_posts()
    categories = Category.objects.all()
    tags = Tag.objects.all()
    blog = get_object_or_404(BlogPost, slug=slug)
    comments = blog.comments.filter(parent=None)  # top-level only
    form = CommentForm()

    if request.method == "POST":
        parent_id = request.POST.get("parent_id")

        if parent_id:  # Reply case
            if not request.user.is_authenticated:
                # Redirect to login if user not authenticated
                return redirect("login")

            reply_text = request.POST.get("comment")
            if reply_text.strip():
                Comment.objects.create(
                    blog=blog,
                    name=request.user.get_full_name() or request.user.username,
                    email=request.user.email or "noemail@example.com",
                    comment=reply_text,
                    parent_id=parent_id
                )
            return redirect("blog_detail", slug=slug)

        else:  # New top-level comment
            form = CommentForm(request.POST)
            if form.is_valid():
                new_comment = form.save(commit=False)
                new_comment.blog = blog
                new_comment.save()
                return redirect("blog_detail", slug=slug)

    return render(request, "blog_detail.html", {
        "blog": blog,
        "comments": comments,
        "form": form,
        "post": post,
        "categories": categories,
        "tags": tags,
        "related": related,
    })




def comments_section(request):
    sort = request.GET.get("sort", "newest")

    if sort == "oldest":
        comments = Comment.objects.filter(parent__isnull=True).order_by("created_at")
    elif sort == "popular":
        comments = Comment.objects.filter(parent__isnull=True).order_by("-likes")
    else:
        comments = Comment.objects.filter(parent__isnull=True).order_by("-created_at")

    form = CommentForm()
    return render(request, "blog_detail.html", {"comments": comments, "form": form})


@csrf_exempt
@require_POST
def submit_comment(request):
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save()

        # Render single comment/reply to HTML so AJAX can inject it
        html = render_to_string("blog_detail.html", {"comment": comment})

        return JsonResponse({
            "success": True,
            "html": html,
            "parent": comment.parent_id
        })

    return JsonResponse({"success": False, "errors": form.errors})


@csrf_exempt
@require_POST
def like_comment(request, comment_id):
    try:
        comment = Comment.objects.get(id=comment_id)
        comment.likes += 1
        comment.save()
        return JsonResponse({"success": True, "likes": comment.likes})
    except Comment.DoesNotExist:
        return JsonResponse({"success": False, "error": "Comment not found"})

