from .models import Profile

def profile_context(request):
    try:
        profile = Profile.objects.first()
    except Profile.DoesNotExist:
        profile = None
    return {'profile': profile}


def shopping_counts(request):
    cart = request.session.get("cart", {})
    cart_count = 0
    if isinstance(cart, dict):
        for item in cart.values():
            try:
                quantity = int(item.get("qty", 0)) if isinstance(item, dict) else 0
            except (TypeError, ValueError):
                quantity = 0
            cart_count += max(quantity, 0)
    wishlist = request.session.get("wishlist", [])
    return {"cart_count": cart_count, "wishlist_count": len(wishlist) if isinstance(wishlist, list) else 0}
