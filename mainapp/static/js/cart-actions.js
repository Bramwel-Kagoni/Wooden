"use strict";

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  if (!form.matches('form[action*="/add-to-cart/"], form[action*="/add-to-wishlist/"]')) return;

  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  const originalDisabled = button?.disabled ?? false;
  if (button) button.disabled = true;

  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: new FormData(form),
      headers: {
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json",
      },
      credentials: "same-origin",
    });
    const result = await response.json();

    const cartCount = document.getElementById("cart-count");
    const wishlistCount = document.getElementById("wishlist-count");
    if (cartCount && Number.isFinite(result.cart_count)) cartCount.textContent = result.cart_count;
    if (wishlistCount && Number.isFinite(result.wishlist_count)) wishlistCount.textContent = result.wishlist_count;

    if (window.Swal) {
      await Swal.fire({
        toast: true,
        position: "top-end",
        icon: result.level || (result.ok ? "success" : "error"),
        title: result.message || "Your request could not be completed.",
        showConfirmButton: false,
        timer: 2600,
        timerProgressBar: true,
      });
    } else {
      window.alert(result.message || "Your request could not be completed.");
    }
  } catch (error) {
    if (window.Swal) {
      Swal.fire({
        toast: true,
        position: "top-end",
        icon: "error",
        title: "We couldn’t update your bag. Please try again.",
        showConfirmButton: false,
        timer: 3000,
      });
    } else {
      window.alert("We couldn’t update your bag. Please try again.");
    }
  } finally {
    if (button) button.disabled = originalDisabled;
  }
});
