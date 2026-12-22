# Durrat Tarim (درة تريم)

Arabic-first RTL e-commerce catalog and WhatsApp concierge storefront for **Durrat Tarim**, a bridal pieces, fabrics, and women's fashion boutique in Tarim, Hadhramaut, Yemen.

**Live:** https://durrattarim.com  
**Stack:** Python 3.13 · Django 6.0.6 · PostgreSQL (Supabase) · Tailwind CSS v4 · ImageKit · Resend · Vercel / Docker

## Highlights

- **Hierarchical catalog** — arbitrary-depth `Category` tree with cycle/leaf guards and recursive CTE filtering (`_ActiveCategoryTreeFilter`).
- **Dual currency (SAR / YER)** — `Decimal` SAR pricing converted via cached, admin-editable exchange rates.
- **Arabic search** — bidirectional normalization across alef/hamza, yaa/alef maqsura, taa marbuta, and diacritics.
- **WhatsApp concierge** — pre-filled single-product and batch favorites (up to 20 items) inquiries reading dynamic `StoreSettings.whatsapp_number`.
- **Auth & security** — custom UUID `User` (email login), Google OAuth, mandatory email verification, enumeration-resistant signup, POST-only logout, and proxy-aware (`X-Forwarded-For`) rate limiting.
- **Support tickets** — contact form validating Yemeni (`70/71/73/77/78...`) and Saudi (`05...`) mobile numbers, honeypot, and cooldown/daily limits.
- **Observability** — fail-safe 5xx `ErrorLog` (stdout-first logging, secret scrubbing, UUID shown on `500.html`), staff `/dashboard/logs/` viewer with filters + Django `LogEntry` tab, and curated release notes.
- **Database & SEO** — automated Supabase RLS hardening (`harden_postgres_rls`), canonical redirects, XML sitemaps, JSON-LD, and `llms.txt`.

## Architecture

```mermaid
flowchart LR
    Browser["Browser (RTL Arabic)"] --> App["Django 6.0.6 (Vercel / Gunicorn)"]
    App --> DB["Supabase PostgreSQL (RLS)"]
    App --> Media["ImageKit CDN"]
    App --> Mail["Resend HTTP API"]
    App --> Cache["Redis / LocMemCache"]
    App --> WA["WhatsApp (wa.me)"]
```

## Local Development

Requires **Python 3.13+**, [`uv`](https://docs.astral.sh/uv/), and Node.js (only for CSS edits).

```bash
uv sync --frozen
cp .env.example .env

uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Rebuild Tailwind CSS after template edits:

```bash
npm run build
```

Run with Docker Compose (`ops`, `redis`, `local-db`, `full` profiles available):

```bash
docker compose up --build
```

## Testing & Operations

```bash
uv run ruff check .
uv run python manage.py makemigrations --check --dry-run
DJANGO_DEBUG=False uv run python manage.py check --deploy
uv run coverage run manage.py test && uv run coverage report --fail-under=85

# Operational commands
uv run python manage.py check_services
uv run python manage.py harden_postgres_rls
uv run python manage.py prune_error_logs --days 30 --dry-run
uv run python scripts/smoke_test.py --base-url https://durrattarim.com
```

GitHub Actions (`.github/workflows/ci.yml`) runs lint, migration/system/deploy checks, and the `>= 85%` coverage gate on pushes/PRs, then runs `migrate`, `harden_postgres_rls`, and `check_services` on `main`.

## Environment

Copy `.env.example` to `.env` for all variables:

- **Core:** `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `CANONICAL_DOMAIN`
- **Database:** `USE_REMOTE_DB=True` + `POSTGRES_USER` (`postgres.<ref>` on Supabase pooler), `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_PORT`
- **Media & Email (prod):** `IMAGEKIT_PRIVATE_KEY` + `IMAGEKIT_URL_ENDPOINT` (both required), `RESEND_API_KEY`, `RESEND_SENDER`
- **Optional:** `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, `REDIS_URL`, `INDEXNOW_KEY`

## License

Proprietary — All rights reserved.
