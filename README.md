# Durrat Tarim (درة تريم)

An Arabic-first RTL Django e-commerce catalog and WhatsApp concierge storefront for **Durrat Tarim**, a bridal pieces, fabrics, and women's fashion boutique in Tarim, Hadhramaut, Yemen (`https://durrattarim.com`).

Built with **Python 3.13**, **Django 6.0.6**, **PostgreSQL (Supabase)**, **Tailwind CSS v4.3.3**, **ImageKit CDN**, **Resend**, and **Vercel**.

---

## Key Features

| Area | Details |
| --- | --- |
| **Catalog & Hierarchy** | Arbitrary-depth hierarchical `Category` tree with cycle detection and leaf-only product placement guards. Storefront filtering uses a recursive CTE (`_ActiveCategoryTreeFilter`) so inactive parents hide descendant products cleanly. |
| **Dual Currency (SAR / YER)** | Canonical `Decimal` SAR pricing (`Product.price_sar`) converted to YER using a cached, admin-editable `StoreSettings.sar_to_yer_rate`. |
| **Arabic Search** | Bidirectional Arabic normalization (`catalog.utils.normalize_arabic` + SQL `Replace` expressions) across hamza/alef variants, yaa/alef maqsura, taa marbuta, and diacritics. |
| **WhatsApp Concierge** | Pre-filled single-product and batch favorites inquiries using the dynamic `StoreSettings.whatsapp_number` (with fallback to `WHATSAPP_NUMBER`) and click tracking via the `product_whatsapp_clicked` signal. |
| **Authentication** | Custom UUID `User` model (`email` login, no username), Google OAuth and mandatory email verification via `django-allauth`, Arabic error messaging, enumeration-resistant signup, POST-only logout, password reset flow, and proxy-aware (`X-Forwarded-For`) login lockout. |
| **Favorites** | Authenticated + primary-verified users can save products and send up to 20 selected items in one WhatsApp message. |
| **Support & Contact** | Contact form (`support.forms.ContactForm`) with Yemeni (`70/71/73/77/78...`, `+967...`) and Saudi (`05...`, `+9665...`) mobile validation, Arabic name validation, honeypot field, cooldown + daily rate limits, and `Ticket` status tracking. |
| **Media Storage** | Pillow validation (extension, size, dimensions, content-type) and atomic replacement/cleanup. Uses custom `ImageKitStorage` in production (enforcing both `IMAGEKIT_PRIVATE_KEY` and `IMAGEKIT_URL_ENDPOINT`). |
| **Email** | Custom `ResendEmailBackend` wrapping the Resend HTTP API in production, with console/locmem fallback in dev and CI. |
| **SEO & AI Discovery** | Dynamic XML sitemaps (`static`, `categories`, `products`), `robots.txt`, `llms.txt`, IndexNow verification route, `SeoHeadersMiddleware` (canonical redirects + `noindex` on preview hosts), Open Graph tags, and JSON-LD (`Store`, `Product`, `BreadcrumbList`, `FAQPage`). |
| **Observability & Admin Logs** | Fail-safe 5xx `ErrorLog` (UUID correlation ID on `500.html` + `X-Error-ID`, secret scrubbing, stdout-first logging), dedicated staff `/dashboard/logs/` page with filters (date, user, error type, UUID) and Django `LogEntry` activity tab, curated Arabic release notes, build SHA badge, and `prune_error_logs` command. |
| **Security & DB Hardening** | HTTPS/HSTS/secure cookies when `DEBUG=False`, open-redirect guards, console `LOGGING`, and `harden_postgres_rls` management command to enforce RLS and revoke `anon`/`authenticated` privileges on Supabase Postgres. |

---

## Architecture

```mermaid
flowchart LR
    Browser["Customer Browser (RTL Arabic)"] --> Vercel["Vercel / Gunicorn (Django 6.0.6)"]
    Vercel --> Middleware["SeoHeadersMiddleware + WhiteNoise"]
    Middleware --> Apps["catalog / accounts / support / dashboard"]
    Apps --> Postgres["Supabase PostgreSQL (Pooler + RLS)"]
    Apps --> ImageKit["ImageKit CDN (Product & Category Media)"]
    Apps --> Resend["Resend HTTP API (Verification & Reset Emails)"]
    Apps --> WhatsApp["WhatsApp Concierge (wa.me)"]
    Apps --> Cache["Redis (REDIS_URL) or LocMemCache"]
```

### Repository Layout

```text
durrat_tarim/          # settings.py, urls.py, middleware.py, context_processors.py, email_backend.py
accounts/              # Custom UUID User, allauth adapters, auth views, redirects, signals
catalog/               # Models, views, recursive CTE filter, currency, whatsapp, imagekit_storage, admin, sitemaps
dashboard/             # Staff dashboard, curated release log, /dashboard/logs/, 5xx ErrorLog & pruning command
support/               # ContactForm (Yemeni/Saudi phone + Arabic name validation), Ticket model, rate limits
scripts/smoke_test.py  # Post-deploy live smoke checks
templates/             # RTL base layout, partials, storefront pages, auth & email templates
static/                # Tailwind CSS v4 input/output, JS modules, brand assets
docker/                # Container entrypoint scripts
.github/workflows/     # ci.yml (CI Release Gate + migrate-prod job)
```

---

## Core Data Models

- **`accounts.User`**: UUID primary key, unique `email` (`USERNAME_FIELD`), `full_name`, `is_staff`, `is_active`.
- **`catalog.Category`**: `parent` (self-FK, `PROTECT`), `name_ar`, `name_en`, `slug`, `image`, `is_active`, `display_order`.
- **`catalog.Product`**: `name_ar`, `name_en`, `description_ar`, `description_en`, `slug`, `category` (leaf-only FK, `PROTECT`), `price_sar` (`Decimal`, non-negative check constraint), `image`, `is_active`.
- **`catalog.ProductImage`**: Additional gallery images per product (`display_order`, `alt_text`).
- **`catalog.Favorite`**: Unique `(user, product)` constraint.
- **`catalog.FeaturedProduct`**: Homepage slider entries supporting `SlideType.PRODUCT` or `SlideType.BANNER` with DB consistency check constraint.
- **`catalog.StoreSettings`**: Singleton configuration (`sar_to_yer_rate`, `local_phone`, `whatsapp_number`, `address_ar`/`address_en`, `contact_cooldown_seconds`, `contact_daily_limit`, and 10 CSS color tokens). Note: `dark_color_*` tokens and `static/js/theme.js` are intentionally retained for optional future dark-mode re-enablement (currently disabled in `templates/base.html`).
- **`support.Ticket`**: `user` (nullable snapshot-safe FK), `user_name_snapshot`, `user_email_snapshot`, `name`, `phone`, `subject`, `details`, `assigned_to`, `status` (`new`, `in_progress`, `completed`, `rejected_spam`).

---

## Local Development (`uv`)

### Prerequisites

- Python **3.13+**
- [`uv`](https://docs.astral.sh/uv/)
- Node.js + npm (only if modifying Tailwind CSS templates)

### Setup

```bash
uv sync --frozen
cp .env.example .env

# Run migrations and start dev server (SQLite when USE_REMOTE_DB=False)
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

### Build CSS

```bash
npm run build
```

This compiles `static/css/input.css` into minified `static/css/output.css` using Tailwind CSS v4.3.3.

---

## Environment Variables

| Variable | Required | Description |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Yes | Django signing key (startup fails if unset). |
| `DJANGO_DEBUG` | No | `True` or `False` (default: `False`). |
| `USE_REMOTE_DB` | No | `True` to connect to PostgreSQL via `POSTGRES_*`; otherwise SQLite. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_HOST` / `POSTGRES_DB` / `POSTGRES_PORT` | Prod | Remote PostgreSQL credentials (Supabase pooler user format: `postgres.<project-ref>`). |
| `IMAGEKIT_PRIVATE_KEY` | Prod | ImageKit server-side upload private key. |
| `IMAGEKIT_URL_ENDPOINT` | Prod | ImageKit endpoint URL (e.g. `https://ik.imagekit.io/<id>`). Both ImageKit vars are required for durable `/tmp`-safe storage. |
| `RESEND_API_KEY` | Prod | Resend HTTP API key for transactional auth emails. |
| `RESEND_SENDER` | No | Sender address (default: `noreply@durrattarim.com`). |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Optional | Google OAuth app credentials for `django-allauth`. |
| `REDIS_URL` | Optional | Enables shared `RedisCache` for rate limiting and settings cache across workers/instances (defaults to `LocMemCache`). |
| `CANONICAL_DOMAIN` | No | Default: `durrattarim.com`. |
| `INDEXNOW_KEY` | Optional | Serves `/<INDEXNOW_KEY>.txt` for IndexNow verification. |
| `VERCEL` | Auto on Vercel | Enables proxy SSL header handling and `/tmp/uploads` fallback check. |

---

## Docker Compose

```bash
# Default web app (mounts uploads_data volume at /app/uploads)
docker compose up --build

# Run migrations explicitly
docker compose --profile ops run --rm migrate

# Start with local PostgreSQL + Redis
docker compose --profile full up --build
```

Available profiles: `ops` (`migrate`), `redis`, `local-db`, and `full`.

---

## Testing, Linting & CI/CD

### Local Checks

```bash
uv run ruff check .
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py check
DJANGO_DEBUG=False DJANGO_SECRET_KEY="ci-deploy-check-key-0123456789-abcdefghijklmnopqrstuv" uv run python manage.py check --deploy
uv run coverage run manage.py test
uv run coverage report --fail-under=85
```

### Operational Commands

```bash
# Verify DB, cache, email, and storage configuration
uv run python manage.py check_services

# Enforce RLS and revoke public anon/authenticated grants on Supabase Postgres
uv run python manage.py harden_postgres_rls

# Prune old ErrorLog rows (default: older than 30 days)
uv run python manage.py prune_error_logs --days 30 --dry-run

# Smoke-test a live deployment
uv run python scripts/smoke_test.py --base-url https://durrattarim.com
```

### GitHub Actions (`.github/workflows/ci.yml`)

- **`test-and-lint`** (on push/PR to `main`, `dev/integration`, `dev/*`): `uv sync --frozen`, `ruff check .`, `makemigrations --check --dry-run`, `manage.py check`, `manage.py check --deploy`, and test suite with `>= 85%` coverage gate.
- **`migrate-prod`** (on push to `main`, `environment: production`): runs `migrate --noinput`, `harden_postgres_rls`, `check_services`, and triggers `VERCEL_DEPLOY_HOOK_URL` when configured.

---

## Engineering Tradeoffs

- **WhatsApp Concierge vs. Cart/Gateway**: Tailored to local Yemeni boutique buying habits (size confirmation, fabric availability, cash/exchange transfer). Zero payment PCI footprint while preserving high-intent conversion links.
- **Keep-It-Simple Media Validation + ImageKit**: Direct server-side Pillow validation and ImageKit uploads avoid S3 bucket IAM overhead (`django-storages` removed).
- **In-Process Cache Default**: Uses `LocMemCache` out of the box for low-cost serverless deploys; setting `REDIS_URL` switches transparently to Redis for cross-instance rate limiting.

---

## License

Proprietary — All rights reserved.
