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
echo
if [[ $fail -eq 0 ]]; then
  echo "mihomo -t: ALL PASSED ($ran)"
else
  echo "mihomo -t: FAILED (see above)"
fi
exit $fail
