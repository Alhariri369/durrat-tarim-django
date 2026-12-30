import os
from pathlib import Path

import dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
dotenv.load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set")

DEBUG = os.getenv("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = [
    ".vercel.app",
    ".durrattarim.com",
    "durrattarim.com",
    "www.durrattarim.com",
    "dev.durrattarim.com",
    ".durrat-tarim.com",
    "durrat-tarim.com",
    "www.durrat-tarim.com",
    "127.0.0.1",
    "localhost",
]

CANONICAL_DOMAIN = os.getenv("CANONICAL_DOMAIN", "durrattarim.com")
ALLOW_VERCEL_APP_INDEXING = (
    os.getenv("ALLOW_VERCEL_APP_INDEXING", "False") == "True"
)
GOOGLE_SITE_VERIFICATION = os.getenv(
    "GOOGLE_SITE_VERIFICATION",
    "Nw2fa1L4QIRwROBucFvq9n1e796Zsbk0XyTbAPx4nyw",
)
INDEXNOW_KEY = os.getenv("INDEXNOW_KEY", "").strip()

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "accounts",
    "catalog",
    "dashboard",
    "support",
]

SITE_ID = 1

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "durrat_tarim.middleware.SeoHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "durrat_tarim.middleware.PublicEdgeCacheMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "dashboard.middleware.ErrorLoggingMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "durrat_tarim.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "durrat_tarim.context_processors.site_context",
            ],
        },
    },
]

WSGI_APPLICATION = "durrat_tarim.wsgi.application"

USE_REMOTE_DB = os.getenv("USE_REMOTE_DB", "False") == "True"
if USE_REMOTE_DB and all(
    os.getenv(key)
    for key in ["POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_DB"]
):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB"),
            "USER": os.getenv("POSTGRES_USER"),
            "HOST": os.getenv("POSTGRES_HOST"),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 300,
            "CONN_HEALTH_CHECKS": os.getenv(
                "POSTGRES_CONN_HEALTH_CHECKS",
                "False" if os.getenv("VERCEL") else "True",
            )
            == "True",
            "DISABLE_SERVER_SIDE_CURSORS": True,
            "OPTIONS": {
                "prepare_threshold": None,
                "keepalives": 1,
                "keepalives_idle": 20,
                "keepalives_interval": 10,
                "keepalives_count": 3,
            },
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# old stuff
# DEFAULT_FILE_STORAGE = "storages.backends.s3.S3Storage"
# AWS_S3_ENDPOINT_URL = os.getenv("SUPABASE_S3_URL")  # from Supabase dashboard
# AWS_ACCESS_KEY_ID = os.getenv("SUPABASE_S3_KEY")
# AWS_SECRET_ACCESS_KEY = os.getenv("SUPABASE_S3_SECRET")
# AWS_STORAGE_BUCKET_NAME = "product-images"


# new stuff: Media storage (ImageKit)
# Server-side auth needs only the private key; the public key is only for
# client-side uploads, which this project doesn't use.
IMAGEKIT_PRIVATE_KEY = os.getenv("IMAGEKIT_PRIVATE_KEY", "")
IMAGEKIT_URL_ENDPOINT = os.getenv(
    "IMAGEKIT_URL_ENDPOINT", ""
)  # e.g. https://ik.imagekit.io/your_id

STORAGES = {
    "default": {
        "BACKEND": "catalog.imagekit_storage.ImageKitStorage",
    }
    if (IMAGEKIT_PRIVATE_KEY and IMAGEKIT_URL_ENDPOINT)
    else {
        # Local development fallback: MEDIA_ROOT (uploads/)
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

# ---------- Email ----------


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _resolve_email_backend(
    *,
    explicit_backend: str,
    debug: bool,
    resend_api_key: str,
    email_host: str,
) -> str:
    if explicit_backend:
        return explicit_backend
    if debug:
        return "django.core.mail.backends.console.EmailBackend"
    if resend_api_key:
        return "durrat_tarim.email_backend.ResendEmailBackend"
    if email_host:
        return "django.core.mail.backends.smtp.EmailBackend"
    return "durrat_tarim.email_backend.ResendEmailBackend"


RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
RESEND_SENDER = os.getenv("RESEND_SENDER", "noreply@durrattarim.com").strip()
RESEND_TIMEOUT = _env_int("RESEND_TIMEOUT", 10)

# Optional Django SMTP configuration (works with Resend SMTP, Brevo, Zoho, SES, etc.)
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = _env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True") == "True"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False") == "True"
EMAIL_TIMEOUT = _env_int("EMAIL_TIMEOUT", 10)

EMAIL_BACKEND = _resolve_email_backend(
    explicit_backend=os.getenv("DJANGO_EMAIL_BACKEND", "").strip(),
    debug=DEBUG,
    resend_api_key=RESEND_API_KEY,
    email_host=EMAIL_HOST,
)

DEFAULT_FROM_EMAIL = (
    os.getenv("DEFAULT_FROM_EMAIL", "").strip()
    or RESEND_SENDER
    or EMAIL_HOST_USER
    or "noreply@durrattarim.com"
)
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# ---------- django-allauth ----------

ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED = False
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 3
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_PREVENT_ENUMERATION = True
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
ACCOUNT_RATE_LIMITS = {"login_failed": "5/300s"}
ACCOUNT_ADAPTER = "accounts.adapter.AccountAdapter"
SOCIALACCOUNT_ADAPTER = "accounts.adapter.SocialAccountAdapter"

# ---------- Social authentication (Google) ----------

_google_apps = None
if os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"):
    _google_apps = [
        {
            "client_id": os.getenv("GOOGLE_CLIENT_ID"),
            "secret": os.getenv("GOOGLE_CLIENT_SECRET"),
            "key": "",
        }
    ]

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "VERIFIED_EMAIL": True,
    }
}
if _google_apps:
    SOCIALACCOUNT_PROVIDERS["google"]["APPS"] = _google_apps

# One-click redirect to Google (no intermediate confirmation page)
SOCIALACCOUNT_LOGIN_ON_GET = True
# Log into an existing account when the Google email already matches one
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
# Trust Google-verified emails without redundant confirmation prompts;
# site-created email+password accounts remain mandatory via ACCOUNT_EMAIL_VERIFICATION.
SOCIALACCOUNT_EMAIL_VERIFICATION = "none"

# Vercel terminates TLS at the proxy — detect https from the forwarded header
if os.getenv("VERCEL"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.getenv("DJANGO_SECURE_SSL_REDIRECT", "True") == "True"
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

CSRF_TRUSTED_ORIGINS = [
    "https://*.vercel.app",
    "https://durrattarim.com",
    "https://www.durrattarim.com",
    "https://dev.durrattarim.com",
    "https://*.durrattarim.com",
    "https://durrat-tarim.com",
    "https://www.durrat-tarim.com",
]
# ---------- Password validation ----------

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------- i18n ----------

LANGUAGE_CODE = "ar"
TIME_ZONE = "Asia/Riyadh"
USE_I18N = True
USE_TZ = True

# ---------- Static & Media ----------

# STATIC_ROOT = BASE_DIR / "static"
# STATIC_URL = "/static/"
# STATICFILES_DIRS = []
STATIC_ROOT = BASE_DIR / "staticfiles"
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Allow WhiteNoise to serve directly from STATICFILES_DIRS & app static dirs
# on Vercel (where legacy vercel.json `builds` skips collectstatic).
WHITENOISE_USE_FINDERS = True
WHITENOISE_MAX_AGE = _env_int("WHITENOISE_MAX_AGE", 86400)
CATALOG_CACHE_TTL = _env_int("CATALOG_CACHE_TTL", 60 if USE_REMOTE_DB else 0)

# AWS_QUERYSTRING_AUTH = False  # no signed URLs — bucket must be public

MEDIA_URL = os.getenv("MEDIA_URL", "/uploads/")
MEDIA_ROOT = Path(
    os.getenv(
        "MEDIA_ROOT",
        "/tmp/uploads" if os.getenv("VERCEL") else BASE_DIR / "uploads",
    )
)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False


def _build_caches(redis_url: str) -> dict:
    if redis_url:
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": redis_url,
            }
        }
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }


REDIS_URL = os.getenv("REDIS_URL", "").strip()
CACHES = _build_caches(REDIS_URL)

# ---------- Logging ----------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}
