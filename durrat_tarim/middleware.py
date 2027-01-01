import re
import time

from django.conf import settings
from django.http import HttpResponsePermanentRedirect
from django.utils.cache import patch_vary_headers

SECONDARY_PRODUCTION_HOSTS = frozenset(
    {
        "www.durrattarim.com",
        "durrat-tarim.com",
        "www.durrat-tarim.com",
    }
)

PRIVATE_NOINDEX_PREFIXES = (
    "/admin/",
    "/auth/",
    "/dashboard/",
    "/favorites/",
    "/health/",
)

_CRAWLER_STATIC_PATHS = frozenset({"/robots.txt", "/llms.txt", "/sitemap.xml"})
_SITEMAP_SECTION_RE = re.compile(r"^/sitemap-[^/]+\.xml$")
_PUBLIC_CATEGORY_RE = re.compile(r"^/products/types/[^/]+/$")
_PUBLIC_PRODUCT_RE = re.compile(r"^/products/items/\d+/$")


def _public_cache_tier(path: str) -> str:
    """Return 'crawler', 'storefront', or '' for public CDN caching eligibility."""
    if path in _CRAWLER_STATIC_PATHS or _SITEMAP_SECTION_RE.match(path):
        return "crawler"
    if (
        path in ("/", "/products/", "/products/types/")
        or _PUBLIC_CATEGORY_RE.match(path)
        or _PUBLIC_PRODUCT_RE.match(path)
    ):
        return "storefront"
    return ""


def _strip_vary_cookie(response) -> None:
    """Remove Cookie from Vary header while preserving all other Vary tokens."""
    vary = response.headers.get("Vary")
    if not vary:
        return
    tokens = [token.strip() for token in vary.split(",") if token.strip()]
    filtered = [token for token in tokens if token.lower() != "cookie"]
    if filtered:
        response.headers["Vary"] = ", ".join(filtered)
    else:
        del response.headers["Vary"]


def is_noindex_host(request) -> bool:
    """Return True when the incoming host is a .vercel.app or dev/staging
    subdomain and ALLOW_VERCEL_APP_INDEXING is disabled."""
    host = request.get_host().split(":", 1)[0].lower()
    if host.startswith(("dev.", "staging.")):
        return True
    if host.endswith(".vercel.app") and not getattr(
        settings, "ALLOW_VERCEL_APP_INDEXING", False
    ):
        return True
    return False


def _private_robots_directive(path: str) -> str:
    """Return an X-Robots-Tag directive for private, search, or action routes,
    or empty string for normal indexable storefront routes."""
    if path.startswith(PRIVATE_NOINDEX_PREFIXES):
        return "noindex, nofollow"
    if path.startswith("/products/items/") and path.endswith(
        ("/whatsapp/", "/favorite/", "/unfavorite/")
    ):
        return "noindex, nofollow"
    if path in ("/search/", "/products/search/"):
        return "noindex, follow"
    return ""


class SeoHeadersMiddleware:
    """Enforce single canonical domain on secondary production aliases and emit
    X-Robots-Tag headers on staging hosts and private/action endpoints."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":", 1)[0].lower()
        canonical_domain = getattr(settings, "CANONICAL_DOMAIN", "").strip().lower()
        if (
            canonical_domain
            and host != canonical_domain
            and host in SECONDARY_PRODUCTION_HOSTS
            and request.method in ("GET", "HEAD")
        ):
            return HttpResponsePermanentRedirect(
                f"https://{canonical_domain}{request.get_full_path()}"
            )

        response = self.get_response(request)
        if "X-Robots-Tag" not in response.headers:
            if is_noindex_host(request):
                response.headers["X-Robots-Tag"] = "noindex, nofollow"
            else:
                directive = _private_robots_directive(request.path)
                if directive:
                    response.headers["X-Robots-Tag"] = directive
        return response


class PublicEdgeCacheMiddleware:
    """Attach Server-Timing and enable CDN edge caching strictly for anonymous
    read-only public storefront and crawler routes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        duration_ms = (time.perf_counter() - start) * 1000.0
        if "Server-Timing" not in response.headers:
            response.headers["Server-Timing"] = f"app;dur={duration_ms:.1f}"

        if request.method not in ("GET", "HEAD") or response.status_code != 200:
            return response

        tier = _public_cache_tier(request.path)
        if not tier:
            return response

        is_authenticated = bool(
            hasattr(request, "user") and request.user.is_authenticated
        )
        has_session_cookie = "sessionid" in request.COOKIES
        has_messages_cookie = "messages" in request.COOKIES

        if is_authenticated or has_session_cookie:
            if tier == "storefront":
                response.headers["Cache-Control"] = "private, no-cache"
                patch_vary_headers(response, ("Cookie",))
            return response

        has_set_cookie = bool(response.cookies) or "Set-Cookie" in response.headers
        existing_cc = response.headers.get("Cache-Control", "").lower()
        already_uncacheable = "private" in existing_cc or "no-store" in existing_cc
        if has_messages_cookie or has_set_cookie or already_uncacheable:
            return response

        if tier == "crawler":
            response.headers["Cache-Control"] = (
                "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400"
            )
            cdn_value = "public, s-maxage=3600, stale-while-revalidate=86400"
        else:
            response.headers["Cache-Control"] = (
                "public, max-age=60, s-maxage=300, stale-while-revalidate=3600"
            )
            cdn_value = "public, s-maxage=300, stale-while-revalidate=3600"

        response.headers["Vercel-CDN-Cache-Control"] = cdn_value
        response.headers["CDN-Cache-Control"] = cdn_value
        _strip_vary_cookie(response)
        return response
