#!/usr/bin/env bash
# clash-mi-rules Mihomo config-test harness.
#
# The shipped configs contain deployment placeholders (airport URLs, controller
# secret, VLESS UUID) that must be substituted on a temporary copy before
# running `mihomo -t`.
#
# Usage:
#   scripts/mihomo_test.sh [--bin /path/to/mihomo] [config.yaml ...]
#
# Requires a mihomo binary. CI fetches a verified one from the official GitHub
# release; locally, put `mihomo` on PATH or pass --bin.
set -euo pipefail

BIN="${MIHOMO_BIN:-}"
EXTRA=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --bin)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --bin requires a path argument" >&2
        exit 2
      fi
      BIN="$2"
      shift 2
      ;;
    *) EXTRA+=("$1") ;;
  esac
done

if [[ -z "$BIN" ]]; then
  BIN="$(command -v mihomo 2>/dev/null || true)"
fi
if [[ -z "$BIN" ]]; then
  echo "ERROR: no mihomo binary found (set MIHOMO_BIN or --bin)" >&2
  echo "TIP:  fetch one, e.g.:  --bin ./bin/mihomo  (or add mihomo to PATH)" >&2
  exit 2
fi

REPO="$(cd "$(dirname "$0")/.." && pwd)"
shopt -s nullglob
if [[ ${#EXTRA[@]} -eq 0 ]]; then
  EXTRA=("$REPO"/*.yaml)
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# GEO databases: each config runs in its own empty home directory with geox-url
# pointed at an unreachable loopback address, so any silent GEO dependency fails
# fast instead of downloading. geoip.metadb is only fetched if at least one
# tested config actually enables dns.fallback-filter.geoip.
GEOIP_SRC="$TMP/GeoIP.metadb.src"
GEOIP_READY=0

ensure_geoip() {
  if [[ "$GEOIP_READY" -eq 1 ]]; then
    return
  fi
  if [[ -n "${GEOIP_DAT:-}" ]]; then
    cp "$GEOIP_DAT" "$GEOIP_SRC"
  else
    curl -fsSL \
      "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/geoip.metadb" \
      -o "$GEOIP_SRC"
  fi
  GEOIP_READY=1
}

fail=0
ran=0
for src in "${EXTRA[@]}"; do
  [[ -f "$src" ]] || { echo "[skip ] missing: $src"; continue; }
  base="$(basename "$src")"
  out="$TMP/$base"
  python3 - "$src" "$out" <<'PY'
import re
import sys

src, out = sys.argv[1], sys.argv[2]
with open(src, encoding="utf-8") as fh:
    txt = fh.read()

txt = txt.replace("机场A订阅地址", "https://example.com/clash-mi-rules-ci/sub-a.yaml")
txt = txt.replace("机场B订阅地址", "https://example.com/clash-mi-rules-ci/sub-b.yaml")
txt = txt.replace("CHANGE_ME_TO_A_LONG_RANDOM_SECRET", "ci-sanitized-secret-please-ignore")
txt = txt.replace("YOUR_VLESS_UUID_PLACEHOLDER", "00000000-0000-4000-8000-000000000000")
# Block any GEO download regardless of which mirror prefix is configured.
txt = re.sub(
    r"https://[^/\s\"']+/github\.com/MetaCubeX/meta-rules-dat/releases/download/latest/",
    "http://127.0.0.1:9/geo-download-blocked-in-test/",
    txt,
)
with open(out, "w", encoding="utf-8") as fh:
    fh.write(txt)
PY
  home="$TMP/home-$base"
  mkdir -p "$home"
  needs_geoip="$(python3 - "$out" <<'PY'
import sys, yaml
with open(sys.argv[1], encoding="utf-8") as fh:
    d = yaml.safe_load(fh)
print("yes" if ((d.get("dns") or {}).get("fallback-filter") or {}).get("geoip") else "no")
PY
)"
  if [[ "$needs_geoip" == "yes" ]]; then
    ensure_geoip
    cp "$GEOIP_SRC" "$home/GeoIP.metadb"
  fi
  echo "[geo   ] $base: GeoIP mmdb provided=$needs_geoip, everything else absent"
  ran=$((ran + 1))
  echo "=== mihomo -t : $base ==="
  log="$TMP/${base}.log"
  if "$BIN" -t -d "$home" -f "$out" >"$log" 2>&1; then
    echo "[ok    ] $base"
  else
    echo "[BAD   ] $base"
    cat "$log"
    fail=1
  fi
done

if [[ $ran -eq 0 ]]; then
  echo "no config files tested"
  exit 2
fi

# Runtime probe: verify empty-fallback: REJECT actually activates in Mihomo
# (mihomo -t alone passes even on older kernels that silently ignore empty-fallback).
PROBE_SRC="$REPO/clash-mi-detail.yaml"
if [[ $fail -eq 0 && -f "$PROBE_SRC" ]]; then
  echo
  echo "=== runtime probe : empty-fallback: REJECT (empty & no-US subscriptions) ==="
  if python3 - "$BIN" "$PROBE_SRC" "$TMP" <<'PY'
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import yaml

mihomo_bin, src_path, tmp_dir = sys.argv[1], sys.argv[2], sys.argv[3]

with open(src_path, encoding="utf-8") as fh:
    base_cfg = yaml.safe_load(fh)

def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def run_probe(name: str, provider_proxies: list, expected_reject: list, expected_non_reject: dict) -> None:
    cfg = yaml.safe_load(yaml.safe_dump(base_cfg, sort_keys=False))
    ctrl_port = free_port()
    mix_port = free_port()
    work = os.path.join(tmp_dir, f"probe-{name}")
    os.makedirs(work, exist_ok=True)

    sub_file = os.path.join(work, "sub.yaml")
    with open(sub_file, "w", encoding="utf-8") as fh:
        yaml.safe_dump({"proxies": provider_proxies}, fh, allow_unicode=True)

    cfg["mixed-port"] = mix_port
    cfg["external-controller"] = f"127.0.0.1:{ctrl_port}"
    cfg["secret"] = "probe-secret"
    cfg["dns"] = {"enable": False}
    cfg["tun"] = {"enable": False}
    cfg["profile"] = {"store-selected": False, "store-fake-ip": False}
    cfg["proxy-providers"] = {
        "probe-sub": {"type": "file", "path": sub_file},
    }
    # Replace remote rule-providers with tiny inline sets so the probe never touches the network.
    for rp_name, rp_cfg in (cfg.get("rule-providers") or {}).items():
        behavior = (rp_cfg or {}).get("behavior", "domain")
        payload = ["192.0.2.0/24"] if behavior == "ipcidr" else ["probe.invalid"]
        cfg["rule-providers"][rp_name] = {
            "type": "inline",
            "behavior": behavior,
            "payload": payload,
        }

    cfg_path = os.path.join(work, "config.yaml")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)

    log_path = os.path.join(work, "mihomo.log")
    with open(log_path, "w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            [mihomo_bin, "-d", work, "-f", cfg_path],
            stdout=log_fh,
            stderr=subprocess.STDOUT,
        )
    try:
        url = f"http://127.0.0.1:{ctrl_port}/proxies"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer probe-secret"})
        proxies = None
        for _ in range(50):
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(req, timeout=1) as r:
                    cand = json.loads(r.read().decode("utf-8")).get("proxies") or {}
                    if "Claude" in cand and all(g in cand for g in expected_reject):
                        proxies = cand
                        break
            except Exception:
                pass
            time.sleep(0.1)
        if proxies is None:
            with open(log_path, encoding="utf-8") as fh:
                raise RuntimeError(f"probe {name}: mihomo controller or proxy-groups not ready:\n{fh.read()}")

        for g in expected_reject:
            info = proxies.get(g) or {}
            now = info.get("now")
            members = info.get("all") or []
            ef = info.get("emptyFallback")
            if ef != "REJECT" or now != "REJECT" or members != ["REJECT"]:
                raise AssertionError(
                    f"probe {name}: group {g!r} expected emptyFallback='REJECT', now='REJECT', all=['REJECT'], "
                    f"got emptyFallback={ef!r}, now={now!r}, all={members!r}"
                )
        for g, expected_member in expected_non_reject.items():
            info = proxies.get(g) or {}
            now = info.get("now")
            ef = info.get("emptyFallback")
            if ef != "REJECT" or now != expected_member:
                raise AssertionError(
                    f"probe {name}: group {g!r} expected emptyFallback='REJECT', now={expected_member!r}, "
                    f"got emptyFallback={ef!r}, now={now!r}"
                )
        # Verify Claude defaults to 美国-手动, which resolves to REJECT in both empty and no-US cases.
        claude_now = (proxies.get("Claude") or {}).get("now")
        if claude_now != "美国-手动":
            raise AssertionError(f"probe {name}: Claude expected now='美国-手动', got {claude_now!r}")
        print(f"[ok    ] runtime probe ({name}): empty groups resolve to REJECT (never COMPATIBLE/DIRECT)")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

# Scenario A: completely empty subscription (e.g. failed subscription fetch on startup)
run_probe(
    "empty-sub",
    provider_proxies=[],
    expected_reject=["美国-手动", "美国-自动", "日本-手动", "香港-手动", "所有-手动", "所有-自动"],
    expected_non_reject={},
)

# Scenario B: subscription has only HK + JP nodes (no US nodes)
run_probe(
    "no-us-nodes",
    provider_proxies=[
        {"name": "香港 01", "type": "socks5", "server": "127.0.0.1", "port": 1080},
        {"name": "日本 01", "type": "socks5", "server": "127.0.0.1", "port": 1081},
    ],
    expected_reject=["美国-手动", "美国-自动", "新加坡-手动", "英国-手动"],
    expected_non_reject={"香港-手动": "香港 01", "日本-手动": "日本 01"},
)
PY
  then
    :
  else
    echo "[BAD   ] runtime empty-fallback probe failed"
    fail=1
  fi
fi

echo
if [[ $fail -eq 0 ]]; then
  echo "mihomo -t + runtime probe: ALL PASSED ($ran configs + 2 runtime probes)"
else
  echo "mihomo -t + runtime probe: FAILED (see above)"
fi
exit $fail
