"""Reusable HTTP speed benchmark script for Durrat Tarim deployments.

Measures DNS/TCP/TLS/TTFB/total latency, compressed payload size, and key
CDN/caching headers via curl, with optional multi-region probes via Globalping.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://durrattarim.com"
DEFAULT_RUNS = 3
DEFAULT_TIMEOUT = 25.0

BENCHMARK_PATHS = (
    "/",
    "/products/",
    "/products/types/",
    "/health/",
    "/robots.txt",
    "/sitemap.xml",
    "/static/css/output.css",
    "/static/images/hero-bg.webp",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark TTFB, total time, payload size, and caching headers."
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Target origin URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=DEFAULT_RUNS,
        help=f"Sequential probes per endpoint (default: {DEFAULT_RUNS})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"Per-request timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument(
        "--globalping",
        action="store_true",
        help="Also run multi-region Globalping probes for '/' and '/health/'.",
    )
    return parser.parse_args(argv)


def _curl_probe(url: str, timeout: float) -> dict[str, object]:
    marker = "SPEED_METRICS|"
    cmd = [
        "curl",
        "-sS",
        "--compressed",
        "-o",
        "/dev/null",
        "-D",
        "-",
        "--max-time",
        str(timeout),
        "-w",
        (
            f"\n{marker}"
            "dns=%{time_namelookup}|conn=%{time_connect}|tls=%{time_appconnect}"
            "|ttfb=%{time_starttransfer}|total=%{time_total}|size=%{size_download}"
            "|code=%{http_code}"
        ),
        url,
    ]
    out = subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT)
    headers: dict[str, str] = {}
    metrics: dict[str, str] = {}
    for line in out.splitlines():
        if line.startswith(marker):
            for part in line[len(marker) :].split("|"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    metrics[k] = v
        elif ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    return {
        "code": int(metrics.get("code", "0")),
        "dns_ms": round(float(metrics.get("dns", "0")) * 1000, 1),
        "conn_ms": round(float(metrics.get("conn", "0")) * 1000, 1),
        "tls_ms": round(float(metrics.get("tls", "0")) * 1000, 1),
        "ttfb_ms": round(float(metrics.get("ttfb", "0")) * 1000, 1),
        "total_ms": round(float(metrics.get("total", "0")) * 1000, 1),
        "size_bytes": int(metrics.get("size", "0")),
        "x_vercel_cache": headers.get("x-vercel-cache", "-"),
        "x_vercel_id": headers.get("x-vercel-id", "-"),
        "cache_control": headers.get("cache-control", "-"),
        "vercel_cdn_cc": headers.get("vercel-cdn-cache-control", "-"),
        "vary": headers.get("vary", "-"),
        "server_timing": headers.get("server-timing", "-"),
        "has_set_cookie": "set-cookie" in headers,
    }


def _globalping_probe(target_host: str, path: str) -> list[dict[str, object]]:
    payload = {
        "type": "http",
        "target": target_host,
        "measurementOptions": {
            "request": {
                "path": path,
                "method": "GET",
                "headers": {"Accept-Encoding": "br, gzip"},
            },
            "protocol": "HTTPS",
        },
        "locations": [
            {"country": "US", "state": "VA", "limit": 1},
            {"country": "DE", "limit": 1},
            {"country": "AE", "limit": 1},
            {"country": "SA", "limit": 1},
            {"country": "SG", "limit": 1},
        ],
    }
    req = urllib.request.Request(
        "https://api.globalping.io/v1/measurements",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "durrat-tarim-speed-test/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        mid = json.loads(resp.read().decode("utf-8"))["id"]

    data: dict[str, object] = {}
    for _ in range(25):
        time.sleep(1.5)
        with urllib.request.urlopen(
            f"https://api.globalping.io/v1/measurements/{mid}", timeout=20
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") != "in-progress":
            break

    rows = []
    for item in data.get("results", []):  # type: ignore[union-attr]
        probe = item.get("probe", {})
        result = item.get("result", {})
        timings = result.get("timings", {})
        hdrs = {k.lower(): v for k, v in (result.get("headers") or {}).items()}
        rows.append(
            {
                "loc": f"{probe.get('country')}/{probe.get('city')}",
                "status": result.get("statusCode"),
                "dns_ms": timings.get("dns"),
                "tcp_ms": timings.get("tcp"),
                "tls_ms": timings.get("tls"),
                "ttfb_ms": timings.get("firstByte"),
                "total_ms": timings.get("total"),
                "cache": hdrs.get("x-vercel-cache", "-"),
                "id": hdrs.get("x-vercel-id", "-"),
            }
        )
    return rows


def run_benchmark(
    base_url: str, runs: int, timeout: float, use_globalping: bool
) -> int:
    base = base_url.rstrip("/")
    print(f"Benchmarking {base} ({runs} run(s) per endpoint)\n")
    header = (
        f"{'Path':<30} {'Code':>4} {'TTFB(ms)':>14} {'Total(ms)':>10} "
        f"{'Size(KB)':>8} {'Cache':>6} {'Cookie':>6} {'Vary':<12} {'Server-Timing'}"
    )
    print(header)
    print("-" * max(len(header), 110))

    failures = 0
    for path in BENCHMARK_PATHS:
        url = base + path
        results = []
        for _ in range(max(1, runs)):
            try:
                results.append(_curl_probe(url, timeout))
            except subprocess.CalledProcessError as exc:
                print(f"{path:<30} ERROR: {exc.output.strip()}")
                failures += 1
        if not results:
            continue
        last = results[-1]
        ttfbs = [r["ttfb_ms"] for r in results]
        ttfb_label = f"{min(ttfbs):.0f}-{max(ttfbs):.0f}" if len(ttfbs) > 1 else f"{ttfbs[0]:.0f}"
        print(
            f"{path:<30} {last['code']:>4} {ttfb_label:>14} {last['total_ms']:>10.1f} "
            f"{last['size_bytes']/1024:>8.1f} {last['x_vercel_cache']:>6} "
            f"{'YES' if last['has_set_cookie'] else 'no':>6} "
            f"{str(last['vary'])[:12]:<12} {last['server_timing']}"
        )
        print(
            f"   CC={last['cache_control']} | VCDN={last['vercel_cdn_cc']} | ID={last['x_vercel_id']}"
        )

    if use_globalping:
        host = urllib.parse.urlsplit(base).hostname or base
        for path in ("/", "/health/"):
            print(f"\nGlobalping: https://{host}{path}")
            try:
                for row in _globalping_probe(host, path):
                    print(
                        f"  {row['loc']:<22} code={row['status']} dns={row['dns_ms']}ms "
                        f"tcp={row['tcp_ms']}ms tls={row['tls_ms']}ms ttfb={row['ttfb_ms']}ms "
                        f"total={row['total_ms']}ms cache={row['cache']} id={row['id']}"
                    )
            except Exception as exc:  # noqa: BLE001
                print(f"  Globalping error: {exc}", file=sys.stderr)
                failures += 1

    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run_benchmark(
        base_url=args.base_url,
        runs=args.runs,
        timeout=args.timeout,
        use_globalping=args.globalping,
    )


if __name__ == "__main__":
    raise SystemExit(main())
