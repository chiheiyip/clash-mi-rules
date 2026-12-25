#!/usr/bin/env python3
"""clash-mi-rules offline validation harness.

Runs the deterministic offline checks that CI also runs:

  1. YAML syntax parse of every *.yaml at repo root.
  2. Structural & security checks (required keys, DNS recursion guard,
     portability guard, placeholder/secret warnings, OpenClash upload header).
  3. Referential integrity: every RULE-SET, fake-ip-filter rule-set, rule
     target, sub-rule target, listener target, and proxy-group reference must
     resolve; no unused rule-providers; valid regex syntax in filters.
  4. Three-config parity: openclash.yaml and openclash-backnode.yaml must
     match clash-mi-detail.yaml rule-by-rule and group-by-group except for
     documented per-variant differences.

URL reachability is validated separately by `check_rules.py` (network) — this
script is offline-only and never touches the network.

Usage:
    python3 scripts/validate.py [--strict] [config.yaml ...]

Exit code 0 = all checks pass. Non-zero = at least one check failed.
"""
import argparse
import copy
import glob
import os
import re
import sys

import yaml

from common import (
    DEPLOYMENT_PLACEHOLDERS,
    EXPECTED_CONFIGS,
    MIRROR_PREFIXES,
    REFERENCE_CONFIG,
    REPO,
    ROUTER_CONFIGS,
    SECRET_PLACEHOLDER,
    VLESS_UUID_PLACEHOLDER,
)

REQUIRED_TOP = {
    "proxy-providers",
    "proxies",
    "mixed-port",
    "allow-lan",
    "mode",
    "log-level",
    "unified-delay",
    "tcp-concurrent",
    "external-controller",
    "secret",
    "dns",
    "ipv6",
    "tun",
    "profile",
    "geox-url",
    "proxy-groups",
    "rules",
    "rule-providers",
}

BUILTIN_POLICIES = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"}

# DNS server lists may NOT contain dynamically-obtained upstreams (would loop).
FORBIDDEN_DNS_TOKENS = ("dhcp://", "system", "apclix0")
DNS_SERVER_KEYS = (
    "default-nameserver",
    "nameserver",
    "proxy-server-nameserver",
    "direct-nameserver",
    "fallback",
)

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Legitimate per-variant differences between clash-mi-detail.yaml and OpenClash configs
PARITY_SKIP_TOP = {
    "ipv6",
    "port",
    "socks-port",
    "redir-port",
    "tproxy-port",
    "allow-lan",
    "lan-allowed-ips",
    "find-process-mode",
    "external-controller",
    "listeners",
    "sub-rules",
}
PARITY_SKIP_DNS = {"ipv6", "listen"}
IPV6_ONLY_RULES = {
    "IP-CIDR6,::1/128,直连,no-resolve",
    "IP-CIDR6,fc00::/7,直连,no-resolve",
    "IP-CIDR6,fe80::/10,直连,no-resolve",
    "IP-CIDR6,2607:6bc0::/32,Claude,no-resolve",
}

errors = []
warnings = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


def load(path: str):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError as e:
        err(f"{path}: failed to read file: {e}")
        return None, None
    try:
        data = yaml.safe_load(raw)
    except Exception as e:  # noqa: BLE001
        err(f"{path}: YAML parse FAILED: {e}")
        return None, raw
    return data, raw


def _dns_server_entries(dns: dict):
    entries = []
    for k in DNS_SERVER_KEYS:
        val = dns.get(k)
        if isinstance(val, list):
            entries.extend(str(x) for x in val)
        elif isinstance(val, str):
            entries.append(val)
    policy = dns.get("nameserver-policy")
    if isinstance(policy, dict):
        for val in policy.values():
            if isinstance(val, list):
                entries.extend(str(x) for x in val)
            elif isinstance(val, str):
                entries.append(val)
    return entries


def _check_regex_list(path: str, label: str, expr: str) -> None:
    for part in expr.split("`"):
        try:
            re.compile(part)
        except re.error as e:
            err(f"{path}: invalid regex in {label}: {part!r} ({e})")


def _validate_rule_list(path: str, label: str, rule_list, valid_targets: set, rp: dict, used_rp: set) -> None:
    if not isinstance(rule_list, list):
        err(f"{path}: {label} must be a list")
        return
    for idx, rule in enumerate(rule_list, 1):
        if not isinstance(rule, str):
            err(f"{path}: {label}[{idx}] is not a string: {rule!r}")
            continue
        parts = [p.strip() for p in rule.split(",")]
        rtype = parts[0]
        if rtype == "MATCH":
            if len(parts) < 2:
                err(f"{path}: {label}[{idx}] malformed MATCH rule: {rule!r}")
                continue
            target = parts[1]
        else:
            if len(parts) < 3:
                err(f"{path}: {label}[{idx}] malformed rule: {rule!r}")
                continue
            target = parts[2]
            if rtype == "RULE-SET":
                provider = parts[1]
                if provider not in rp:
                    err(f"{path}: {label}[{idx}] references missing rule-provider {provider!r}: {rule}")
                else:
                    used_rp.add(provider)
        if target not in valid_targets:
            err(f"{path}: {label}[{idx}] references unknown target {target!r}: {rule}")


def check_yaml(path: str, data, raw: str, strict: bool = False) -> None:
    if data is None:
        return
    if not isinstance(data, dict):
        err(f"{path}: top-level is not a mapping")
        return

    report_placeholder = err if strict else warn
    base = os.path.basename(path)

    missing = REQUIRED_TOP - set(data.keys())
    if missing:
        err(f"{path}: missing top-level keys: {sorted(missing)}")

    # --- OpenClash upload header ---
    if base in ROUTER_CONFIGS and not raw.startswith("mode: rule\n"):
        err(f"{path}: start the file with 'mode: rule' for the OpenClash upload preview")

    # --- DNS recursion guard (check only server lists, not fake-ip-filter domains) ---
    dns = data.get("dns") or {}
    if not isinstance(dns, dict):
        err(f"{path}: dns must be a mapping")
        dns = {}
    for entry in _dns_server_entries(dns):
        for tok in FORBIDDEN_DNS_TOKENS:
            if re.search(r"(?<![\w./-])" + re.escape(tok), entry):
                err(f"{path}: DNS server {entry!r} contains forbidden dynamic upstream token: {tok!r}")

    # --- external-controller secret guard ---
    secret = data.get("secret")
    if not secret or secret == SECRET_PLACEHOLDER:
        report_placeholder(
            f"{path}: external-controller secret is still the default/placeholder — "
            "change it before deploying."
        )

    # --- portability: no hard-coded device interface binding in live (non-comment) lines ---
    live = "\n".join(ln for ln in raw.splitlines() if not ln.lstrip().startswith("#"))
    for m in re.finditer(r"([\w./-]+)#(apcli\w+|eth\w+|wwan\w+|pppoe\w+|usb\w+)", live):
        err(f"{path}: hard-coded interface binding in live config (breaks portability): {m.group(0)}")

    # --- deployment placeholders ---
    present = [m for m in DEPLOYMENT_PLACEHOLDERS if m in live]
    if present:
        report_placeholder(f"{path}: deployment placeholders still present (fill in before use): {present}")

    # --- proxy-providers regex sanity ---
    for pname, pcfg in (data.get("proxy-providers") or {}).items():
        pcfg = pcfg or {}
        for fk in ("filter", "exclude-filter"):
            if isinstance(pcfg.get(fk), str):
                _check_regex_list(path, f"proxy-providers.{pname}.{fk}", pcfg[fk])

    # --- rule-providers sanity ---
    rp = data.get("rule-providers") or {}
    for name, cfg in rp.items():
        cfg = cfg or {}
        provider_type = cfg.get("type")
        if provider_type == "http":
            url = cfg.get("url")
            if not url:
                err(f"{path}: HTTP rule-provider {name!r} has no url")
                continue
            if not url.startswith(MIRROR_PREFIXES):
                warn(f"{path}: rule-provider {name!r} url does not match known mirror prefix: {url}")
        elif provider_type == "inline":
            if not cfg.get("payload"):
                err(f"{path}: inline rule-provider {name!r} has an empty payload")
        else:
            err(f"{path}: rule-provider {name!r} has unsupported/missing type: {provider_type!r}")

    # --- geox-url mirror sanity ---
    for gname, gurl in (data.get("geox-url") or {}).items():
        if not isinstance(gurl, str) or not gurl.startswith(("https://", "http://")):
            err(f"{path}: geox-url.{gname} is not a valid URL: {gurl!r}")
        elif not gurl.startswith(MIRROR_PREFIXES):
            warn(f"{path}: geox-url.{gname} does not match known mirror prefix: {gurl}")

    # --- proxy-groups + proxies + referential integrity ---
    proxy_names = {
        p["name"] for p in (data.get("proxies") or []) if isinstance(p, dict) and "name" in p
    }
    group_names = []
    for g in data.get("proxy-groups") or []:
        if isinstance(g, dict) and "name" in g:
            group_names.append(g["name"])
    if len(group_names) != len(set(group_names)):
        err(f"{path}: duplicate proxy-group name(s) detected")

    valid_targets = proxy_names | set(group_names) | BUILTIN_POLICIES

    ai_groups = {"ChatGPT", "Claude", "Gemini", "Grok", "其他AI"}
    ai_forbidden = {"所有-自动", "香港-故转", "香港-手动", "直连"}
    group_name_set = set(group_names)

    for g in data.get("proxy-groups") or []:
        if not isinstance(g, dict):
            continue
        gname = g.get("name", "<unnamed>")
        gproxies = g.get("proxies") or []
        for ref in gproxies:
            if ref not in valid_targets:
                err(f"{path}: proxy-group {gname!r} references unknown proxy/group {ref!r}")
        if gname in ai_groups:
            if not gproxies or gproxies[0] != "美国-手动":
                err(f"{path}: AI proxy-group {gname!r} must default to '美国-手动' (got {gproxies[:1]!r})")
            bad_refs = sorted(set(gproxies) & ai_forbidden)
            if bad_refs:
                err(f"{path}: AI proxy-group {gname!r} must not include auto/HK/direct policies: {bad_refs}")
        is_dynamic = bool(
            g.get("include-all")
            or g.get("include-all-providers")
            or g.get("include-all-proxies")
            or g.get("use")
        )
        ef = g.get("empty-fallback")
        if ef is not None:
            if ef in group_name_set:
                err(f"{path}: proxy-group {gname!r} empty-fallback must not reference a proxy-group: {ef!r}")
            elif ef not in (proxy_names | BUILTIN_POLICIES):
                err(f"{path}: proxy-group {gname!r} empty-fallback references unknown proxy: {ef!r}")
        if is_dynamic and ef != "REJECT":
            err(f"{path}: dynamic proxy-group {gname!r} must set empty-fallback: REJECT (got {ef!r})")
        for fk in ("filter", "exclude-filter"):
            if isinstance(g.get(fk), str):
                _check_regex_list(path, f"proxy-groups[{gname}].{fk}", g[fk])

    used_rp = set()

    # --- fake-ip-filter rule-set references ---
    for entry in dns.get("fake-ip-filter") or []:
        if isinstance(entry, str) and entry.startswith("rule-set:"):
            for provider in entry[len("rule-set:"):].split(","):
                provider = provider.strip()
                if provider not in rp:
                    err(f"{path}: dns.fake-ip-filter references missing rule-provider {provider!r}")
                else:
                    used_rp.add(provider)

    # --- rules & sub-rules referential integrity ---
    main_rules = data.get("rules") or []
    _validate_rule_list(path, "rules", main_rules, valid_targets, rp, used_rp)
    for idx, rule in enumerate(main_rules, 1):
        if not isinstance(rule, str):
            continue
        parts = [p.strip() for p in rule.split(",")]
        if parts[0] in ("IP-CIDR", "IP-CIDR6"):
            if "no-resolve" not in parts[3:]:
                err(f"{path}: rules[{idx}] IP rule must include no-resolve to avoid local DNS leaks: {rule!r}")
            if len(parts) >= 2 and parts[1] == "34.8.0.0/16":
                err(f"{path}: rules[{idx}] must not route shared Google Cloud block 34.8.0.0/16: {rule!r}")

    sub_rules = data.get("sub-rules") or {}
    if not isinstance(sub_rules, dict):
        err(f"{path}: sub-rules must be a mapping")
        sub_rules = {}
    for sname, srules in sub_rules.items():
        _validate_rule_list(path, f"sub-rules.{sname}", srules, valid_targets, rp, used_rp)
    if "backnode-egress" in sub_rules:
        egress_list = [r.strip() for r in (sub_rules["backnode-egress"] or []) if isinstance(r, str)]
        required_egress = {
            "DOMAIN,localhost,拒绝",
            "RULE-SET,Private / Domain,拒绝",
            "IP-CIDR,0.0.0.0/8,拒绝",
            "IP-CIDR,127.0.0.0/8,拒绝",
            "IP-CIDR,169.254.0.0/16,拒绝",
            "IP-CIDR,192.168.0.0/16,拒绝",
            "IP-CIDR6,::/128,拒绝",
            "IP-CIDR6,::1/128,拒绝",
            "IP-CIDR6,::ffff:0:0/96,拒绝",
            "IP-CIDR6,fc00::/7,拒绝",
            "IP-CIDR6,fe80::/10,拒绝",
        }
        match_indices = [i for i, r in enumerate(egress_list) if r.startswith("MATCH,")]
        if match_indices != [len(egress_list) - 1] or not egress_list or egress_list[-1] != "MATCH,直连":
            err(
                f"{path}: sub-rules.backnode-egress must end with a single 'MATCH,直连' "
                f"(MATCH indices={match_indices}, last={egress_list[-1:]!r})"
            )
        first_allow_idx = None
        for i, r in enumerate(egress_list):
            parts = [p.strip() for p in r.split(",")]
            target = parts[1] if parts[0] == "MATCH" and len(parts) >= 2 else (parts[2] if len(parts) >= 3 else "")
            if target not in ("拒绝", "REJECT", "REJECT-DROP"):
                first_allow_idx = i
                break
        pos_map = {}
        for i, r in enumerate(egress_list):
            pos_map.setdefault(r, i)
        missing_egress = sorted(r for r in required_egress if r not in pos_map)
        if missing_egress:
            err(f"{path}: sub-rules.backnode-egress missing required isolation rule(s): {missing_egress}")
        if first_allow_idx is not None:
            shadowed = sorted(r for r in required_egress if r in pos_map and pos_map[r] >= first_allow_idx)
            if shadowed:
                err(
                    f"{path}: sub-rules.backnode-egress has required reject rule(s) placed at/after "
                    f"non-reject rule #{first_allow_idx + 1} ({egress_list[first_allow_idx]!r}): {shadowed}"
                )

    unused_rp = sorted(set(rp.keys()) - used_rp)
    if unused_rp:
        err(f"{path}: unused rule-provider(s): {unused_rp}")

    # --- listeners validation ---
    listeners = data.get("listeners") or []
    is_backnode_cfg = base == "openclash-backnode.yaml" or "backnode-egress" in sub_rules
    if is_backnode_cfg and not listeners:
        err(f"{path}: backnode config must define at least one listener bound to backnode-egress")
    for lst in listeners:
        if not isinstance(lst, dict):
            continue
        lname = lst.get("name", "<unnamed>")
        if lst.get("rule") and lst["rule"] not in sub_rules:
            err(f"{path}: listener {lname!r} references missing sub-rule {lst['rule']!r}")
        if lst.get("proxy") and lst["proxy"] not in valid_targets:
            err(f"{path}: listener {lname!r} references unknown proxy {lst['proxy']!r}")
        if is_backnode_cfg:
            if lst.get("rule") != "backnode-egress":
                err(f"{path}: backnode listener {lname!r} must bind rule: backnode-egress (got {lst.get('rule')!r})")
            if lst.get("proxy"):
                err(f"{path}: backnode listener {lname!r} must not set proxy: (would bypass backnode-egress)")
        for user in lst.get("users") or []:
            uuid = str((user or {}).get("uuid", ""))
            if uuid != VLESS_UUID_PLACEHOLDER and not UUID_RE.match(uuid):
                err(f"{path}: listener {lname!r} uuid is not a standard UUID: {uuid!r}")


def _normalize(data: dict) -> dict:
    """Drop documented per-variant differences so the remaining config can be compared."""
    d = copy.deepcopy(data)
    for k in PARITY_SKIP_TOP:
        d.pop(k, None)
    dns = d.get("dns")
    if isinstance(dns, dict):
        for k in PARITY_SKIP_DNS:
            dns.pop(k, None)
    d["rules"] = [r for r in d.get("rules") or [] if r not in IPV6_ONLY_RULES]
    return d


def _first_rule_diff(a: list, b: list) -> str:
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return f"rule #{i + 1}: {x!r} != {y!r}"
    return f"rule count {len(a)} != {len(b)}"


def check_parity(loaded: dict) -> None:
    """Verify per-variant invariants and full rule/group parity across all three configs."""
    by_name = {os.path.basename(p): (p, d) for p, d in loaded.items()}
    if REFERENCE_CONFIG not in by_name:
        return
    ref_path, ref = by_name[REFERENCE_CONFIG]

    # Reference (general client) invariants
    if ref.get("ipv6") is not True or (ref.get("dns") or {}).get("ipv6") is not True:
        err(f"{ref_path}: general config must set top-level ipv6 and dns.ipv6 to true")
    if ref.get("allow-lan") is not False:
        err(f"{ref_path}: general config must default allow-lan to false")
    if ref.get("external-controller") != "127.0.0.1:9090":
        err(f"{ref_path}: general config must bind external-controller to 127.0.0.1:9090")
    if (ref.get("dns") or {}).get("listen") != "127.0.0.1:7874":
        err(f"{ref_path}: general config must bind dns.listen to 127.0.0.1:7874")
    if "listeners" in ref or "sub-rules" in ref:
        err(f"{ref_path}: listeners/sub-rules belong only in openclash-backnode.yaml")

    ref_n = _normalize(ref)
    for name in ROUTER_CONFIGS:
        if name not in by_name:
            continue
        path, data = by_name[name]

        if data.get("ipv6") is not False or (data.get("dns") or {}).get("ipv6") is not False:
            err(f"{path}: router configs must set top-level ipv6 and dns.ipv6 to false")
        if data.get("find-process-mode") != "off":
            err(f"{path}: find-process-mode must be the quoted string \"off\" (got {data.get('find-process-mode')!r})")
        if not data.get("lan-allowed-ips"):
            err(f"{path}: router configs must define lan-allowed-ips when allow-lan is true")
        is_backnode = name == "openclash-backnode.yaml"
        if ("listeners" in data) != is_backnode or ("sub-rules" in data) != is_backnode:
            err(f"{path}: listeners and sub-rules belong only in openclash-backnode.yaml")

        cur_n = _normalize(data)
        for key in sorted(set(ref_n) | set(cur_n)):
            a, b = ref_n.get(key), cur_n.get(key)
            if a == b:
                continue
            if key == "rules" and isinstance(a, list) and isinstance(b, list):
                detail = _first_rule_diff(a, b)
            else:
                detail = "values differ"
            err(f"{path}: drift from {REFERENCE_CONFIG} in {key!r} ({detail})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--strict", action="store_true", help="Treat remaining deployment placeholders as errors")
    ap.add_argument("configs", nargs="*")
    args = ap.parse_args()

    paths = args.configs or sorted(glob.glob(os.path.join(REPO, "*.yaml")))
    if not paths:
        err("no *.yaml found at repo root")

    loaded = {}
    for p in paths:
        data, raw = load(p)
        if data is not None:
            check_yaml(p, data, raw, strict=args.strict)
            loaded[p] = data

    if not args.configs:
        actual = {os.path.basename(p) for p in paths}
        missing = set(EXPECTED_CONFIGS) - actual
        if missing:
            err(f"repository is missing expected config(s): {sorted(missing)}")

    check_parity(loaded)

    for w in warnings:
        print(f"[warn ] {w}")
    for e in errors:
        print(f"[error] {e}")

    print(f"\n{len(paths)} config(s) checked. {len(errors)} error(s), {len(warnings)} warning(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
