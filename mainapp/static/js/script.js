'use strict';

/**
 * Utility: Add event listener to single or multiple elements
 */
const addEventOnElem = function (elem, type, callback) {
  if (!elem) return;
  if (elem instanceof NodeList || Array.isArray(elem)) {
    for (let i = 0; i < elem.length; i++) {
      elem[i].addEventListener(type, callback);
    }
  } else {
    elem.addEventListener(type, callback);
  }
};

/* ============================
 * NAVBAR TOGGLE
 * ============================ */
const navbar = document.querySelector("[data-navbar]");
const navbarLinks = document.querySelectorAll("[data-nav-link]");
const navTogglers = document.querySelectorAll("[data-nav-toggler]");
const overlay = document.querySelector("[data-overlay]");

const toggleNavbar = function () {
  navbar.classList.toggle("active");
  overlay.classList.toggle("active");
  document.body.classList.toggle("active");
};

addEventOnElem(navTogglers, "click", toggleNavbar);

const closeNavbar = function () {
  navbar.classList.remove("active");
  overlay.classList.remove("active");
  document.body.classList.remove("active");
};

addEventOnElem(navbarLinks, "click", closeNavbar);

/* ============================
 * HEADER & BACK TO TOP
 * ============================ */
const header = document.querySelector("[data-header]");
const backTopBtn = document.querySelector("[data-back-top-btn]");

const showElemOnScroll = function () {
  if (window.scrollY > 100) {
    if (header) header.classList.add("active");
    if (backTopBtn) backTopBtn.classList.add("active");
  } else {
    if (header) header.classList.remove("active");
    if (backTopBtn) backTopBtn.classList.remove("active");
  }
};

addEventOnElem(window, "scroll", showElemOnScroll);

/* ============================
 * PRODUCT DETAILS MODAL
 * ============================ */
document.addEventListener("DOMContentLoaded", () => {
  /* ============================
   * MODAL (PRODUCT DETAILS)
   * ============================ */
  const modal = document.getElementById("productModal");
  if (!modal) return;

  const closeModalBtn = document.querySelector(".close-modal");
  const modalTitle = modal.querySelector(".modal-title");
  const modalImage = modal.querySelector(".modal-image img");
  const modalPrice = modal.querySelector(".modal-price");
  const modalDescription = modal.querySelector(".modal-description");
  const modalFeatures = modal.querySelector(".modal-features ul");
  const quantityInput = document.getElementById("quantity");
  const modalCartForm = document.getElementById("modal-cart-form");
  const modalWishlistForm = document.getElementById("modal-wishlist-form");
  const modalQuantity = document.getElementById("modal-quantity-hidden");
  let activeProductId = null;

  // View details
  document.querySelectorAll(".view-details-btn").forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      modalTitle.textContent = btn.dataset.title;
      modalImage.src = btn.dataset.image;
      modalPrice.textContent = `$${btn.dataset.price}`;
      modalDescription.textContent = btn.dataset.description;
      activeProductId = btn.dataset.productId;
      modalCartForm.action = `/add-to-cart/${activeProductId}/`;
      modalWishlistForm.action = `/add-to-wishlist/${activeProductId}/`;
      modalQuantity.value = "1";

      modalFeatures.innerHTML = "";
      if (btn.dataset.specs) {
        btn.dataset.specs.split(",").forEach(spec => {
          modalFeatures.innerHTML += `<li><ion-icon name="checkmark-circle-outline"></ion-icon> ${spec.trim()}</li>`;
        });
      }

      quantityInput.value = 1;
      modal.style.display = "block";
      document.body.style.overflow = "hidden";
    });
  });

  // Quantity controls
  document.querySelector(".quantity-btn.minus")?.addEventListener("click", () => {
    let value = parseInt(quantityInput.value);
    if (value > 1) quantityInput.value = value - 1;
    modalQuantity.value = quantityInput.value;
  });

  document.querySelector(".quantity-btn.plus")?.addEventListener("click", () => {
    let value = parseInt(quantityInput.value);
    quantityInput.value = value + 1;
    modalQuantity.value = quantityInput.value;
  });
  quantityInput?.addEventListener("input", () => {
    modalQuantity.value = quantityInput.value;
  });

  // Close modal
  function closeModal() {
    modal.style.display = "none";
    document.body.style.overflow = "auto";
  }
  closeModalBtn?.addEventListener("click", closeModal);
  window.addEventListener("click", (event) => { if (event.target === modal) closeModal(); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
});

/* ============================
 * CATEGORY FILTER
 * ============================ */
document.addEventListener("DOMContentLoaded", () => {
  const filterButtons = document.querySelectorAll("[data-filter-btn]");
  const products = document.querySelectorAll(".product-item");

  filterButtons.forEach(button => {
    button.addEventListener("click", (e) => {
      e.preventDefault();
      filterButtons.forEach(btn => btn.classList.remove("active"));
      button.classList.add("active");

      const category = button.getAttribute("data-filter-btn");
      products.forEach(product => {
        if (category === "all" || product.dataset.category === category) {
          product.style.display = "block";
        } else {
          product.style.display = "none";
        }
      });
    });
  });
});
