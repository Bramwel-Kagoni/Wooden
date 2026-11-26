from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.utils.http import url_has_allowed_host_and_scheme
from mainapp.models import Product, NewsletterSubscriber

from myblog.models import BlogPost


# ---------------------------
# Helpers
# ---------------------------

def _get_cart(request):
    """Return cart dict: {pid: {"qty": int}}"""
    cart = request.session.get("cart", {})
    return cart if isinstance(cart, dict) else {}

def _set_cart(request, cart):
    """Persist non-empty carts and remove empty cart data from the session."""
    if cart:
        request.session["cart"] = cart
    else:
        request.session.pop("cart", None)
    request.session.modified = True

def _get_wishlist(request):
    """Return wishlist list"""
    wishlist = request.session.get("wishlist", [])
    return wishlist if isinstance(wishlist, list) else []

def _set_wishlist(request, wishlist):
    """Update wishlist list in session"""
    request.session["wishlist"] = wishlist
    request.session.modified = True


def _safe_next(request, fallback):
    """Only redirect to a same-site path supplied by a form."""
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return fallback


def _wants_ajax_json(request):
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def _shopping_counts(request):
    cart = _get_cart(request)
    cart_count = sum(
        max(int(item.get("qty", 0)), 0)
        for item in cart.values()
        if isinstance(item, dict) and str(item.get("qty", "0")).lstrip("+-").isdigit()
    )
    wishlist = _get_wishlist(request)
    return cart_count, len(wishlist)


def _action_response(request, *, ok, message, level, status=200):
    if _wants_ajax_json(request):
        cart_count, wishlist_count = _shopping_counts(request)
        return JsonResponse({
            "ok": ok,
            "message": message,
            "level": level,
            "cart_count": cart_count,
            "wishlist_count": wishlist_count,
        }, status=status)
    if level == "success":
        messages.success(request, message)
    elif level == "warning":
        messages.warning(request, message)
    elif level == "info":
        messages.info(request, message)
    else:
        messages.error(request, message)
    return redirect(_safe_next(request, "index"))


# ---------------------------
# Index Page
# ---------------------------

def index_view(request):
    products = Product.objects.all()
    posts = BlogPost.objects.all()[:3]
    if request.method == "POST" and "newsletter_submit" in request.POST:
        email = request.POST.get("email")
        if NewsletterSubscriber.objects.filter(email=email).exists():
            messages.warning(request, "You are already subscribed.")
        else:
            NewsletterSubscriber.objects.create(email=email)
            messages.success(request, "Subscribed successfully!")
        return redirect("index")
    context = {
        "products": products,
        "posts": posts,

    }

    return render(request, "index.html", context)


# ---------------------------
# Cart Views
# ---------------------------
@require_POST
def add_to_cart(request, pid):
    product = Product.objects.filter(pid=pid).first()
    if not product:
        return _action_response(request, ok=False, message="That product is no longer available.", level="error", status=404)
    if product.stock <= 0 or product.product_type == "out of stock":
        return _action_response(request, ok=False, message=f"{product.title} is sold out or out of stock.", level="error", status=409)
    cart = _get_cart(request)
    existing = cart.get(pid, {})
    try:
        quantity = max(0, int(existing.get("qty", 0)))
        requested_quantity = int(request.POST.get("quantity", "1"))
    except (AttributeError, TypeError, ValueError):
        return _action_response(request, ok=False, message="Please choose a valid quantity.", level="error", status=400)
    if requested_quantity < 1:
        return _action_response(request, ok=False, message="Please choose a quantity of at least one.", level="error", status=400)
    elif product.stock > 0 and quantity + requested_quantity > product.stock:
        return _action_response(request, ok=False, message=f"Only {product.stock - quantity} more of this item are available.", level="warning", status=409)
    else:
        cart[pid] = {"qty": quantity + requested_quantity}
        _set_cart(request, cart)
        if product.stock <= product.low_stock_threshold:
            message = (
                f"{requested_quantity} × {product.title} added. Only {product.stock} unit(s) are currently in stock; "
                "stock is reserved when you start payment."
            )
            level = "warning"
        else:
            message = f"{requested_quantity} × {product.title} added to your cart."
            level = "success"
        return _action_response(request, ok=True, message=message, level=level)


@require_POST
def remove_from_cart(request, pid):
    cart = _get_cart(request)
    cart.pop(pid, None)
    _set_cart(request, cart)
    messages.success(request, "Item removed from your cart.")
    return redirect(_safe_next(request, "cart"))


@require_POST
def update_cart(request, pid):
    cart = _get_cart(request)
    product = Product.objects.filter(pid=pid).first()
    if pid not in cart or not product:
        messages.error(request, "That cart item is no longer available.")
        return redirect("cart")
    try:
        qty = int(request.POST.get("quantity", ""))
    except (TypeError, ValueError):
        qty = 0
    if qty < 1:
        messages.error(request, "Enter a quantity of at least one.")
    elif product.stock <= 0 or product.product_type == "out of stock":
        cart.pop(pid, None)
        _set_cart(request, cart)
        messages.error(request, f"{product.title} is out of stock and was removed from your cart.")
    elif product.stock > 0 and qty > product.stock:
        cart[pid] = {"qty": product.stock}
        _set_cart(request, cart)
        messages.warning(request, f"Only {product.stock} of {product.title} are available; your cart was adjusted.")
    else:
        cart[pid] = {"qty": qty}
        _set_cart(request, cart)
        messages.success(request, "Cart quantity updated.")
    return redirect(_safe_next(request, "cart"))

def cart_view(request):
    cart = _get_cart(request)
    products = []
    total = 0
    cleaned_cart = {}

    for pid, item in cart.items():
        product = Product.objects.filter(pid=pid).first()
        if not product:
            messages.warning(request, "An unavailable product was removed from your cart.")
            continue
        try:
            qty = int(item.get("qty", 1))
        except (AttributeError, TypeError, ValueError):
            messages.warning(request, f"A valid quantity could not be read for {product.title}; it was removed from your cart.")
            continue
        if qty < 1:
            messages.warning(request, f"An invalid quantity for {product.title} was removed from your cart.")
            continue
        if product.stock <= 0 or product.product_type == "out of stock":
            messages.error(request, f"{product.title} is out of stock and has been removed from your cart.")
            continue
        if qty > product.stock:
            messages.warning(request, f"Only {product.stock} of {product.title} are available; your cart quantity was adjusted.")
            qty = product.stock
        elif product.stock <= product.low_stock_threshold:
            messages.warning(
                request,
                f"Only {product.stock} of {product.title} are currently in stock. Stock is reserved when you start payment.",
            )
        subtotal = product.new_price * qty
        total += subtotal
        products.append({
            "pid": product.pid,
            "title": product.title,
            "image": product.image.url if product.image else "",
            "price": product.new_price,
            "quantity": qty,
            "stock": product.stock,
            "low_stock_threshold": product.low_stock_threshold,
            "subtotal": subtotal,
        })
        cleaned_cart[pid] = {"qty": qty}
    _set_cart(request, cleaned_cart)
    return render(request, "cart.html", {
        "products": products,
        "total": total,
        "item_count": sum(item["quantity"] for item in products),
    })


# ---------------------------
# Wishlist Views
# ---------------------------

@require_POST
def add_to_wishlist(request, pid):
    wishlist = _get_wishlist(request)
    product = Product.objects.filter(pid=pid).first()
    if not product:
        return _action_response(request, ok=False, message="That product is no longer available.", level="error", status=404)
    elif pid not in wishlist:
        wishlist.append(pid)
        _set_wishlist(request, wishlist)
        if request.user.is_authenticated:
            from .models import Wishlist
            Wishlist.objects.get_or_create(user=request.user, product=product)
        return _action_response(request, ok=True, message=f"{product.title} saved to your wishlist.", level="success")
    else:
        return _action_response(request, ok=True, message="That item is already in your wishlist.", level="info")


@require_POST
def remove_from_wishlist(request, pid):
    wishlist = _get_wishlist(request)
    if pid in wishlist:
        wishlist.remove(pid)
        _set_wishlist(request, wishlist)
        if request.user.is_authenticated:
            from .models import Wishlist
            Wishlist.objects.filter(user=request.user, product__pid=pid).delete()
        messages.success(request, "Item removed from your saved pieces.")
    return redirect(_safe_next(request, "wishlist"))


def wishlist_view(request):
    wishlist = _get_wishlist(request)
    products = []
    cleaned_wishlist = []

    for pid in wishlist:
        product = Product.objects.filter(pid=pid).first()
        if product:
            products.append(product)
            cleaned_wishlist.append(pid)

    _set_wishlist(request, cleaned_wishlist)
    return render(request, "wishlist.html", {"products": products})
