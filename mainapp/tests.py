from django.test import TestCase
from django.contrib import admin

from .admin import ProductAdmin
from .models import Product
from userauths.models import User


class CartAjaxTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            category="furniture",
            title="Test chair",
            specs="Oak frame",
            stock=5,
        )
        self.ajax_headers = {
            "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
            "HTTP_ACCEPT": "application/json",
        }

    def test_add_to_cart_returns_json_and_updated_count_without_redirect(self):
        response = self.client.post(
            f"/add-to-cart/{self.product.pid}/",
            {"quantity": "2"},
            **self.ajax_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response.json()["cart_count"], 2)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(self.client.session["cart"][self.product.pid]["qty"], 2)

    def test_out_of_stock_add_returns_json_and_leaves_cart_unchanged(self):
        self.product.stock = 0
        self.product.save(update_fields=("stock",))

        response = self.client.post(
            f"/add-to-cart/{self.product.pid}/",
            {"quantity": "1"},
            **self.ajax_headers,
        )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.json()["ok"])
        self.assertEqual(response.json()["cart_count"], 0)

    def test_removing_last_item_deletes_only_cart_data_from_session(self):
        session = self.client.session
        session["cart"] = {self.product.pid: {"qty": 1}}
        session["unrelated_session_data"] = "preserve me"
        session.save()

        response = self.client.post(
            f"/remove-from-cart/{self.product.pid}/",
            {"next": "/cart/"},
        )

        self.assertEqual(response.status_code, 302)
        saved_session = self.client.session
        self.assertNotIn("cart", saved_session)
        self.assertEqual(saved_session["unrelated_session_data"], "preserve me")

    def test_removing_one_item_keeps_other_cart_items_persisted(self):
        second_product = Product.objects.create(
            category="furniture",
            title="Test table",
            specs="Oak frame",
            stock=3,
        )
        session = self.client.session
        session["cart"] = {
            self.product.pid: {"qty": 1},
            second_product.pid: {"qty": 2},
        }
        session.save()

        response = self.client.post(
            f"/remove-from-cart/{self.product.pid}/",
            {"next": "/cart/"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session["cart"], {second_product.pid: {"qty": 2}})


class CustomerDashboardTests(TestCase):
    def test_customer_can_open_account_dashboard(self):
        customer = User.objects.create_user(
            email="account@example.com", username="account", password="StrongPassword123!"
        )
        self.client.force_login(customer)

        response = self.client.get("/account/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "My orders and payments")


class ProductAdminStockLabelTests(TestCase):
    def test_available_stock_label_renders(self):
        product = Product.objects.create(
            category="furniture", title="Admin chair", specs="Oak frame", stock=30
        )

        label = ProductAdmin(Product, admin.site).stock_health_label(product)

        self.assertIn("Available", str(label))
