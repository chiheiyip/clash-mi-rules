#!/usr/bin/env python3
"""clash-mi-rules rule-source URL availability check.

Scans every *.yaml at repo root, extracts all rule-provider URLs, geox-url
entries, and health-check probe URLs (from proxy-providers and proxy-groups),
and verifies each returns HTTP 2xx/3xx with non-HTML content for rule/GEO files.

gh-proxy.com occasionally rate-limits CI runners (403). Each URL is therefore
retried with backoff; if the configured mirror still fails, the same path is
tried on the alternate mirror. A URL that only works on the alternate mirror is
reported as a warning but does not fail the run.

Usage:
    python3 scripts/check_rules.py [--timeout 15] [--retries 3] [config.yaml ...]

Exit code 0 = every URL reachable (possibly via the alternate mirror).
Non-zero = parse error or at least one URL unreachable on every mirror.
"""
import argparse
import concurrent.futures as cf
import glob
import os
import sys
import time
import urllib.error
import urllib.request

import yaml

from common import BACKUP_MIRROR, PRIMARY_MIRROR, REPO, USER_AGENT

PRIMARY_PREFIX = PRIMARY_MIRROR + "/"
BACKUP_PREFIX = BACKUP_MIRROR + "/"
RETRYABLE_HTTP = {403, 408, 429, 500, 502, 503, 504}
HEAD_FALLBACK_CODES = {400, 403, 405, 501}
DATA_EXTENSIONS = (".mrs", ".list", ".yaml", ".yml", ".dat", ".mmdb", ".metadb")

UA = f"{USER_AGENT} (rule-source availability check)"
IN_GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


def collect_urls(paths: list):
    urls = set()
    parse_errors = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except Exception as e:  # noqa: BLE001
            parse_errors.append(f"{p}: YAML parse failed: {e}")
            continue
        if not isinstance(data, dict):
            parse_errors.append(f"{p}: top-level YAML is not a mapping")
            continue

        for cfg in (data.get("rule-providers") or {}).values():
            u = (cfg or {}).get("url")
            if isinstance(u, str) and u.startswith(("https://", "http://")):
                urls.add(u)
        for u in (data.get("geox-url") or {}).values():
            if isinstance(u, str) and u.startswith(("https://", "http://")):
                urls.add(u)
        for pcfg in (data.get("proxy-providers") or {}).values():
            hc = (pcfg or {}).get("health-check") or {}
            u = hc.get("url")
            if isinstance(u, str) and u.startswith(("https://", "http://")):
                urls.add(u)
        for g in data.get("proxy-groups") or []:
            u = (g or {}).get("url")
            if isinstance(u, str) and u.startswith(("https://", "http://")):
                urls.add(u)
    return urls, parse_errors


def _looks_like_html_error(url: str, headers) -> bool:
    """Catch mirrors returning HTTP 200 HTML block/captcha pages for data files."""
    path_part = url.split("?", 1)[0].lower()
    if not path_part.endswith(DATA_EXTENSIONS):
        return False
    ctype = (headers.get("Content-Type") or "").lower()
    return "text/html" in ctype


def probe_once(url: str, timeout: int):
    """One HEAD (falling back to a 1-byte ranged GET). Returns (ok, info, retryable)."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if _looks_like_html_error(url, r.headers):
                return False, f"{r.status} text/html (unexpected HTML)", True
            return r.status < 400, f"{r.status}", False
    except urllib.error.HTTPError as e:
        if e.code not in HEAD_FALLBACK_CODES:
            return False, f"HTTP {e.code}", e.code in RETRYABLE_HTTP
        try:
            g = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-0"})
            with urllib.request.urlopen(g, timeout=timeout) as r:
                if _looks_like_html_error(url, r.headers):
                    return False, f"GET {r.status} text/html (unexpected HTML)", True
                return r.status < 400, f"GET {r.status}", False
        except urllib.error.HTTPError as e2:
            return False, f"HEAD {e.code} / GET {e2.code}", e2.code in RETRYABLE_HTTP
        except Exception as e2:  # noqa: BLE001
            return False, f"HEAD {e.code} / GET {type(e2).__name__}", True
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}", True


def probe(url: str, timeout: int, retries: int):
    info = ""
    for attempt in range(retries):
        ok, info, retryable = probe_once(url, timeout)
        if ok or not retryable:
            return ok, info
        if attempt + 1 < retries:
            time.sleep(2 ** (attempt + 1))
    return False, info


def _alternate_mirror_url(url: str):
    if url.startswith(PRIMARY_PREFIX):
        return BACKUP_PREFIX + url[len(PRIMARY_PREFIX):], BACKUP_PREFIX
    if url.startswith(BACKUP_PREFIX):
        return PRIMARY_PREFIX + url[len(BACKUP_PREFIX):], PRIMARY_PREFIX
    return None, None


def check(url: str, timeout: int, retries: int):
    """Returns (url, status, info, alt_prefix) with status in {'ok', 'backup', 'bad'}."""
    ok, info = probe(url, timeout, retries)
    if ok:
        return url, "ok", info, ""
    alt, alt_prefix = _alternate_mirror_url(url)
    if alt:
        alt_ok, alt_info = probe(alt, timeout, retries)
        if alt_ok:
            return url, "backup", f"configured: {info}; alternate: {alt_info}", alt_prefix
        return url, "bad", f"configured: {info}; alternate: {alt_info}", alt_prefix
    return url, "bad", info, ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--timeout", type=int, default=15)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("configs", nargs="*")
    args = ap.parse_args()

    paths = args.configs or sorted(glob.glob(os.path.join(REPO, "*.yaml")))
    urls, parse_errors = collect_urls(paths)
    if parse_errors:
        for msg in parse_errors:
            print(f"[error] {msg}", file=sys.stderr)
        return 1
    urls = sorted(urls)
    if not urls:
        print("no URLs found to check")
        return 1

    counts = {"ok": 0, "backup": 0, "bad": 0}
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(check, u, args.timeout, args.retries) for u in urls]
        for fut in cf.as_completed(futs):
            url, status, info, alt_prefix = fut.result()
            counts[status] += 1
            label = {"ok": "ok    ", "backup": "BACKUP", "bad": "BAD   "}[status]
            print(f"[{label}] {url}  ({info})")
            if IN_GITHUB_ACTIONS and status == "backup":
                print(f"::warning title=Primary mirror failed::{url} only reachable via {alt_prefix}")
            elif IN_GITHUB_ACTIONS and status == "bad":
                print(f"::error title=Rule source unreachable::{url} ({info})")

    print(
        f"\n{counts['ok']} OK / {counts['backup']} via alternate mirror / "
        f"{counts['bad']} BAD of {len(urls)} URL(s)"
    )
    return 1 if counts["bad"] else 0


if __name__ == "__main__":
    sys.exit(main())
