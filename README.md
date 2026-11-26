# Wooden Furniture Store

Wooden is a Django ecommerce site for browsing and buying furniture. It includes a customer storefront, online checkout, order and delivery management, customer support, and staff dashboards.

## What the site does

### Customer experience

- Browse furniture, save items to a wishlist, and add products to a session-backed cart without a full-page refresh.
- Create an account with email and password, or continue with Google. Facebook sign-in is available when Facebook OAuth credentials are configured.
- Select a county and either a pickup point or home delivery. Delivery charges are configured by staff and added to the order before payment.
- Pay using PayPal or Paystack. Paystack amounts are converted from catalog USD prices to KES using the configured exchange rate.
- See order, payment, and delivery progress from **My account** (`/account/`).
- Contact the store, manage marketing preferences, and request a full or item-specific refund.

### Store operations

- Manage products, stock, orders, pickup points, counties, delivery fees, customer messages, and notification templates through Django Admin (`/admin/`).
- Follow sales and order activity from the staff dashboard (`/staff/dashboard/`).
- Investigate pending payments, PayPal IPN notifications, Paystack attempts, and payment verification records at `/staff/payments/`.
- Review or manually verify a payment after confirming it in the payment provider's account. Refund money through PayPal or Paystack, then record the result and provider reference in the site.
- Update delivery status and tracking information. Paid customers can receive delivery updates by email and, if they opted in at checkout, SMS.
- Assign staff to role groups for store management, catalog, orders, delivery, customer support, or communications.

## Payment and stock behavior

An order is not considered paid just because the customer returns from a payment provider. PayPal orders are confirmed from a verified IPN sent to `/paypal-ipn/`. Paystack payments are checked server-side through the verification API and signed webhook. The site checks the order reference, amount, currency, and receiver before recording an automatic confirmation.

When a customer starts payment, requested stock is reserved for `STOCK_RESERVATION_MINUTES` (15 minutes by default). Other checkouts cannot reserve those same units while the hold is active. A successful payment consumes the reservation; cancelled or failed payments release it. If a provider reports success after the hold expired and stock is no longer available, the order is flagged for staff review rather than silently overselling.

The command `python manage.py expire_stock_reservations` marks expired holds in the database. Normal checkout and staff dashboard traffic also performs this cleanup automatically; the command is available for manual maintenance.

Refunds are managed as requests and audit records in Wooden. The actual transfer of money is performed in the PayPal or Paystack dashboard, then staff record the amount and external reference in Wooden.

## Run locally on Windows

Use Python 3.12 or newer. From the project root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` before running the site. Keep `.env` private; it is excluded by `.gitignore`. For local development, SQLite is used by default.

At minimum, set a Django secret key and keep debug mode enabled only for local development:

```dotenv
DJANGO_SECRET_KEY=your-long-random-secret
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
```

Then create the database tables, an administrator, and standard staff groups:

```powershell
python manage.py migrate
python manage.py createsuperuser
python manage.py setup_staff_roles
python manage.py runserver
```

Open the storefront at `http://127.0.0.1:8000/` and Django Admin at `http://127.0.0.1:8000/admin/`.

In Django Admin, add products and configure active counties and pickup points before testing checkout. Assign staff users to the relevant groups under **Users and Groups**. The groups grant permissions; they do not assign themselves to staff accounts.

## Configure payment providers

### PayPal Sandbox

1. Set `PAYPAL_RECEIVER_EMAIL` to the email address of the PayPal Sandbox **Business** account.
2. Keep `PAYPAL_TEST=True` while testing.
3. For a local site, run an HTTPS tunnel such as ngrok and set `PAYPAL_NOTIFY_BASE_URL` to the tunnel's **site root**, for example `https://your-name.ngrok-free.dev`. Do not add `/paypal-ipn/`; Wooden appends that path.
4. Keep the tunnel running during a payment test. PayPal must be able to send its IPN request to the public HTTPS address.

### Paystack

Set `PAYSTACK_SECRET_KEY` and `PAYSTACK_WEBHOOK_SECRET` in `.env`. Configure Paystack to send webhooks to:

```text
https://your-public-domain/paystack/webhook/
```

Set `PAYSTACK_USD_TO_KES_RATE` to the conversion rate the store will use for each USD 1.00 of catalog price. The rate must be set before Paystack checkout can start. Keep secret keys on the server; never put them in templates or browser JavaScript.

## Configure social sign-in and reCAPTCHA

Google buttons appear when both a Google client ID and secret are set. The current `.env.example` uses `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`; Wooden also accepts the existing `OAUTH_GOOGLE_CLIENT_ID` and `OAUTH_GOOGLE_SECRET` names. In Google Cloud Console, authorize the callback URL for each environment, for example:

```text
http://127.0.0.1:8000/accounts/google/login/callback/
```

Facebook buttons appear when both Facebook credentials are configured. Its callback path is `/accounts/facebook/login/callback/`. Do not display a provider button until that provider's credentials and callback are configured.

Set `RECAPTCHA_SITE_KEY` and `RECAPTCHA_SECRET_KEY` for the login and registration checkbox. Google test keys are for development only; use keys registered for the real site before launch.

## Email, SMS, and customer notices

Configure the SMTP values in `.env` to send email. Configure Africa's Talking values to send SMS; sandbox SMS uses the Africa's Talking sandbox account. Customer payment and delivery SMS is sent only when the customer supplies a phone number and opts in at checkout. Marketing email and SMS use separate customer preferences.

Notification attempts are recorded in Django Admin under **Notification logs**. A message marked as accepted by the provider is not necessarily proof that the recipient opened it or that an SMS reached the handset.

## Useful URLs and commands

| Purpose | URL or command |
| --- | --- |
| Storefront | `/` |
| Cart and checkout | `/cart/`, `/checkout/` |
| Customer account | `/account/` |
| Customer support | `/account/support/` |
| Staff dashboard | `/staff/dashboard/` |
| Payment monitor | `/staff/payments/` |
| Django Admin | `/admin/` |
| PayPal IPN listener | `/paypal-ipn/` |
| Paystack webhook | `/paystack/webhook/` |
| Apply migrations | `python manage.py migrate` |
| Create staff role groups | `python manage.py setup_staff_roles` |
| Mark expired stock holds | `python manage.py expire_stock_reservations` |
| Run tests | `python manage.py test` |

## Project layout

- `mainapp/` — products, cart, wishlists, orders, stock reservations, customer and staff dashboards.
- `payments/` — checkout, PayPal and Paystack confirmation, invoices, payment monitoring, and refund requests.
- `delivery/` — counties, pickup points, delivery pricing, tracking, and fulfilment events.
- `notifications/` — email/SMS delivery, templates, notification logs, and customer support conversations.
- `userauths/` — custom user model, login and registration, social-login adapters, and account templates.
- `myblog/` — journal/blog content.
- `woodshop/` — Django project settings and root URL configuration.

## Before production

The built-in `runserver` command and the default SQLite database are for local development. Before launching, configure a production WSGI/ASGI server and database, set `DJANGO_DEBUG=False`, generate a unique `DJANGO_SECRET_KEY`, configure HTTPS and trusted origins, use production payment credentials and provider callbacks, and replace all reCAPTCHA test credentials. Review Django's deployment checklist for the final hosting environment.
