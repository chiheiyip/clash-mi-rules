#!/usr/bin/env python3
"""clash-mi-rules routing audit: simulate Mihomo first-match against real upstream lists.

Downloads the current content of every domain / classical rule-provider in the
config(s), replays the `rules:` list top-down for each domain in
scripts/route_expectations.txt, and fails if any domain lands in an unexpected
group.

Only domain matching is simulated (DOMAIN, DOMAIN-SUFFIX, DOMAIN-KEYWORD and
domain/classical rule sets). IP rules in these configs carry no-resolve, so
they never apply to connections that have a domain.

Usage:
    python3 scripts/audit_routes.py [--config cfg1.yaml [cfg2.yaml ...]]
                                    [--expect scripts/route_expectations.txt]

Exit code 0 = every expectation holds across every config.
Non-zero = mismatch or download failure.
"""
import argparse
import concurrent.futures as cf
import os
import re
import sys
import time
import urllib.request

import yaml

from common import MIRROR_PREFIXES, REPO, USER_AGENT

MRS_RE = re.compile(r"/meta-rules-dat/raw/refs/heads/meta/geo/(geosite|geoip)/(.+)\.mrs$")
UA = f"{USER_AGENT} (routing audit)"


def raw_url(url: str) -> str:
    """Map a configured provider URL to a plain-text source on raw.githubusercontent.com."""
    m = MRS_RE.search(url)
    if m:  # binary .mrs -> the .list text file published next to it
        return f"https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/{m.group(1)}/{m.group(2)}.list"
    for p in MIRROR_PREFIXES:
        if url.startswith(p):
            rest = url[len(p):]
            if rest.startswith(("https://", "http://")):
                return rest
            return "https://" + rest
    return url


def fetch(url: str, retries: int = 3, timeout: int = 60) -> str:
    err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            err = e
            if attempt + 1 < retries:
                time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"{url}: {err}")


def parse(text: str, behavior: str):
    """Parse Mihomo domain or classical rule-set text.

    Mihomo domain syntax:
      - `example.com`   -> exact match
      - `+.example.com` -> domain + any subdomain
      - `.example.com`  -> subdomains ONLY (not apex)
      - `*.example.com` -> single-level subdomain ONLY (a.example.com)
    """
    exact, suffix, sub_only, wild_single, keyword = set(), set(), set(), set(), []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or ln.startswith("payload"):
            continue
        if behavior == "domain":
            low = ln.lower()
            if low.startswith("+."):
                suffix.add(low[2:])
            elif low.startswith("*."):
                wild_single.add(low[2:])
            elif low.startswith("."):
                sub_only.add(low[1:])
            else:
                exact.add(low)
        else:  # classical
            parts = [p.strip() for p in ln.split(",")]
            if len(parts) < 2:
                continue
            t, v = parts[0], parts[1].lower()
            if t == "DOMAIN":
                exact.add(v)
            elif t == "DOMAIN-SUFFIX":
                suffix.add(v)
            elif t == "DOMAIN-KEYWORD":
                keyword.append(v)
    return exact, suffix, sub_only, wild_single, keyword


def build_rules(cfg: dict, download_cache: dict) -> list:
    providers = cfg.get("rule-providers") or {}
    needed = {}
    for r in cfg.get("rules") or []:
        parts = [p.strip() for p in r.split(",")]
        if parts[0] == "RULE-SET" and len(parts) >= 2:
            p = providers[parts[1]]
            if p.get("behavior") in ("domain", "classical"):
                needed[parts[1]] = p

    to_fetch = {
        raw_url(p["url"])
        for p in needed.values()
        if raw_url(p["url"]) not in download_cache
    }
    if to_fetch:
        with cf.ThreadPoolExecutor(6) as pool:
            futs = {u: pool.submit(fetch, u) for u in to_fetch}
            for u, fut in futs.items():
                download_cache[u] = fut.result()

    parsed_providers = {}
    for name, p in needed.items():
        parsed_providers[name] = parse(download_cache[raw_url(p["url"])], p["behavior"])

    rules = []
    for r in cfg.get("rules") or []:
        parts = [p.strip() for p in r.split(",")]
        t = parts[0]
        exact, suffix, sub_only, wild_single, keyword = set(), set(), set(), set(), []
        if t == "MATCH":
            target = parts[1]
        else:
            if len(parts) < 3:
                continue
            target = parts[2]
            if t == "RULE-SET" and parts[1] in parsed_providers:
                exact, suffix, sub_only, wild_single, keyword = parsed_providers[parts[1]]
            elif t == "DOMAIN":
                exact.add(parts[1].lower())
            elif t == "DOMAIN-SUFFIX":
                suffix.add(parts[1].lower())
            elif t == "DOMAIN-KEYWORD":
                keyword.append(parts[1].lower())
        rules.append({
            "text": r,
            "type": t,
            "target": target,
            "exact": exact,
            "suffix": suffix,
            "sub_only": sub_only,
            "wild_single": wild_single,
            "keyword": keyword,
        })
    return rules


def first_match(rules: list, domain: str) -> int:
    d = domain.lower()
    labels = d.split(".")
    # all suffixes including apex (for +.)
    all_suffixes = {".".join(labels[k:]) for k in range(len(labels))}
    # strict parent suffixes excluding apex (for .domain)
    parent_suffixes = {".".join(labels[k:]) for k in range(1, len(labels))}
    # immediate parent only (for *.domain)
    immediate_parent = ".".join(labels[1:]) if len(labels) >= 2 else ""

    for i, ru in enumerate(rules):
        if ru["type"] == "MATCH":
            return i
        if (
            d in ru["exact"]
            or (all_suffixes & ru["suffix"])
            or (parent_suffixes & ru["sub_only"])
            or (immediate_parent and immediate_parent in ru["wild_single"])
            or any(k in d for k in ru["keyword"])
        ):
            return i
    return len(rules) - 1


def load_expectations(path: str) -> list:
    items = []
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.split("#", 1)[0].strip()
            if not ln:
                continue
            domain, expected = ln.split(None, 1)
            expected = expected.strip()
            allowed = {g.strip() for g in expected.split("|")}
            items.append((domain, expected, allowed))
    return items


def audit_config(config_path: str, expectations: list, download_cache: dict) -> int:
    with open(config_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    rules = build_rules(cfg, download_cache)
    if not rules:
        print(f"[error] {config_path}: empty rules list")
        return 1

    bad = 0
    for domain, expected, allowed in expectations:
        i = first_match(rules, domain)
        got = rules[i]["target"]
        if got in allowed:
            print(f"[ok    ] {domain:42s} -> {got}")
        else:
            bad += 1
            print(
                f"[WRONG ] {domain:42s} -> {got}  "
                f"(expected {expected}; matched rule #{i + 1}: {rules[i]['text']})"
            )
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(
                    f"::error title=Routing expectation failed::{config_path}: "
                    f"{domain} -> {got} (expected {expected}) via {rules[i]['text']}"
                )
    print(f"\n{config_path}: {len(expectations) - bad}/{len(expectations)} routing expectations hold.")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--config",
        nargs="+",
        default=[os.path.join(REPO, "clash-mi-detail.yaml")],
        help="One or more config YAML files to audit (downloads are cached across configs)",
    )
    ap.add_argument("--expect", default=os.path.join(REPO, "scripts", "route_expectations.txt"))
    args = ap.parse_args()

    expectations = load_expectations(args.expect)
    download_cache = {}
    rc = 0
    for cfg_path in args.config:
        if len(args.config) > 1:
            print(f"=== {cfg_path}")
        try:
            if audit_config(cfg_path, expectations, download_cache) != 0:
                rc = 1
        except RuntimeError as e:
            print(f"[error] could not download a rule list: {e}")
            return 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
