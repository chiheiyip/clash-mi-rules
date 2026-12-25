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

# Runtime probes: verify empty-fallback: REJECT (data plane + control plane),
# unreachable HTTP subscriptions (with and without cache), and live VLESS+WS
# backnode-egress isolation across all three shipped configs.
PROBE_DETAIL="$REPO/clash-mi-detail.yaml"
PROBE_OPENCLASH="$REPO/openclash.yaml"
PROBE_BACKNODE="$REPO/openclash-backnode.yaml"
if [[ $fail -eq 0 && -f "$PROBE_DETAIL" && -f "$PROBE_OPENCLASH" && -f "$PROBE_BACKNODE" ]]; then
  echo
  echo "=== runtime probes : all 3 configs (empty-fallback, HTTP sub failure, real rejection & backnode isolation) ==="
  if python3 - "$BIN" "$PROBE_DETAIL" "$PROBE_OPENCLASH" "$PROBE_BACKNODE" "$TMP" <<'PY'
import base64
import http.server
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import yaml

mihomo_bin, detail_path, openclash_path, backnode_path, tmp_dir = sys.argv[1:6]

with open(detail_path, encoding="utf-8") as fh:
    detail_base = yaml.safe_load(fh)
with open(openclash_path, encoding="utf-8") as fh:
    openclash_base = yaml.safe_load(fh)
with open(backnode_path, encoding="utf-8") as fh:
    backnode_base = yaml.safe_load(fh)

# Local HTTP server returning 503 Service Unavailable so HTTP proxy-provider
# failure probes fail deterministically and quickly without long TCP backoff.
fail_http_hits = 0

class FailSubHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        global fail_http_hits
        fail_http_hits += 1
        self.send_response(503)
        self.end_headers()
        self.wfile.write(b"upstream subscription unavailable")

    def log_message(self, *args):
        pass

fail_http_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FailSubHandler)
fail_http_port = fail_http_srv.server_address[1]
threading.Thread(target=fail_http_srv.serve_forever, daemon=True).start()

def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def inline_rule_providers(cfg: dict) -> None:
    for rp_name, rp_cfg in (cfg.get("rule-providers") or {}).items():
        behavior = (rp_cfg or {}).get("behavior", "domain")
        if rp_name == "Claude / Domain":
            payload = ["+.claude.ai", "+.anthropic.com"]
        elif rp_name == "Private / Domain":
            payload = ["+.localhost", "+.lan", "+.local", "router.asus.com"]
        elif behavior == "ipcidr":
            payload = ["192.0.2.0/24"]
        else:
            payload = ["probe.invalid"]
        cfg["rule-providers"][rp_name] = {
            "type": "inline",
            "behavior": behavior,
            "payload": payload,
        }

def start_mihomo(cfg: dict, work: str, ctrl_port: int, required_groups: list):
    cfg_path = os.path.join(work, "config.yaml")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)
    log_path = os.path.join(work, "mihomo.log")
    log_fh = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [mihomo_bin, "-d", work, "-f", cfg_path],
        stdout=log_fh,
        stderr=subprocess.STDOUT,
    )
    headers = {"Authorization": "Bearer probe-secret"}
    proxies_req = urllib.request.Request(f"http://127.0.0.1:{ctrl_port}/proxies", headers=headers)
    rp_req = urllib.request.Request(f"http://127.0.0.1:{ctrl_port}/providers/rules", headers=headers)
    expected_rps = set((cfg.get("rule-providers") or {}).keys())
    proxies = None
    for _ in range(100):
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(proxies_req, timeout=1) as r:
                cand = json.loads(r.read().decode("utf-8")).get("proxies") or {}
            with urllib.request.urlopen(rp_req, timeout=1) as r:
                rps = json.loads(r.read().decode("utf-8")).get("providers") or {}
            rps_ready = all((rps.get(rp) or {}).get("ruleCount", 0) > 0 for rp in expected_rps)
            if all(g in cand for g in required_groups) and rps_ready:
                # Allow tunnel.OnRunning() to complete after providers finish initializing.
                time.sleep(0.15)
                with urllib.request.urlopen(proxies_req, timeout=1) as r:
                    proxies = json.loads(r.read().decode("utf-8")).get("proxies") or {}
                break
        except Exception:
            pass
        time.sleep(0.1)
    if proxies is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log_fh.close()
        with open(log_path, encoding="utf-8") as fh:
            raise RuntimeError(f"mihomo controller/groups not ready in {work}:\n{fh.read()}")
    return proc, log_fh, log_path, proxies

def stop_mihomo(proc, log_fh, log_path: str) -> str:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    log_fh.close()
    with open(log_path, encoding="utf-8") as fh:
        return fh.read()

def assert_claude_http_rejected(mix_port: int, probe_name: str) -> None:
    """Verify real requests to claude.ai (plain HTTP + HTTPS CONNECT) are rejected by Mihomo."""
    # 1) Plain HTTP proxy GET: Mihomo dials the tunnel before replying, so REJECT
    #    closes the socket or returns 502 (never an upstream 2xx/3xx/4xx response).
    with socket.create_connection(("127.0.0.1", mix_port), timeout=5) as s:
        s.settimeout(5)
        s.sendall(b"GET http://claude.ai/ HTTP/1.1\r\nHost: claude.ai\r\nConnection: close\r\n\r\n")
        try:
            resp = s.recv(512)
        except (ConnectionResetError, BrokenPipeError):
            resp = b""
        if resp and not (resp.startswith(b"HTTP/1.1 502") or resp.startswith(b"HTTP/1.0 502")):
            raise AssertionError(
                f"probe {probe_name}: GET http://claude.ai/ received unexpected response: {resp!r}"
            )

    # 2) HTTPS CONNECT: Mihomo immediately sends "200 Connection established" before
    #    running tunnel routing, then REJECT immediately closes the tunneled stream
    #    with EOF / reset without forwarding any upstream payload.
    with socket.create_connection(("127.0.0.1", mix_port), timeout=5) as s:
        s.settimeout(5)
        s.sendall(b"CONNECT claude.ai:443 HTTP/1.1\r\nHost: claude.ai:443\r\n\r\n")
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(512)
            if not chunk:
                break
            buf += chunk
        if b"\r\n\r\n" in buf:
            _, trailing = buf.split(b"\r\n\r\n", 1)
            if trailing:
                raise AssertionError(
                    f"probe {probe_name}: CONNECT claude.ai:443 returned upstream bytes: {trailing!r}"
                )
            try:
                s.sendall(b"\x16\x03\x01\x00\x05hello")
                after = s.recv(512)
            except (ConnectionResetError, BrokenPipeError):
                after = b""
            if after:
                raise AssertionError(
                    f"probe {probe_name}: CONNECT claude.ai:443 tunnel was not rejected (got {after!r})"
                )

def assert_claude_reject_logs(log_txt: str, probe_name: str) -> None:
    for target in ("claude.ai:80", "claude.ai:443"):
        lines = [ln for ln in log_txt.splitlines() if target in ln]
        if not lines or not any("REJECT" in ln for ln in lines):
            raise AssertionError(
                f"probe {probe_name}: expected {target} matched to REJECT in mihomo log:\n{log_txt}"
            )
        for ln in lines:
            if "DIRECT" in ln or "COMPATIBLE" in ln:
                raise AssertionError(
                    f"probe {probe_name}: {target} leaked via DIRECT/COMPATIBLE:\n{ln}"
                )

def run_config_probe(
    name: str,
    base_cfg: dict,
    proxy_providers_fn,
    expected_reject: list,
    expected_non_reject: dict,
    check_real_reject: bool = True,
) -> None:
    cfg = yaml.safe_load(yaml.safe_dump(base_cfg, sort_keys=False))
    ctrl_port = free_port()
    mix_port = free_port()
    work = os.path.join(tmp_dir, f"probe-{name}")
    os.makedirs(work, exist_ok=True)

    for k in ("port", "socks-port", "mixed-port", "redir-port", "tproxy-port"):
        cfg.pop(k, None)
    cfg["mixed-port"] = mix_port
    cfg["external-controller"] = f"127.0.0.1:{ctrl_port}"
    cfg["secret"] = "probe-secret"
    cfg["log-level"] = "debug"
    cfg["dns"] = {"enable": False}
    cfg["tun"] = {"enable": False}
    cfg["profile"] = {"store-selected": False, "store-fake-ip": False}
    cfg["proxy-providers"] = proxy_providers_fn(work)
    inline_rule_providers(cfg)

    proc, log_fh, log_path, proxies = start_mihomo(
        cfg, work, ctrl_port, ["Claude"] + expected_reject + list(expected_non_reject.keys())
    )
    try:
        for g in expected_reject:
            info = proxies.get(g) or {}
            if info.get("emptyFallback") != "REJECT" or info.get("now") != "REJECT" or info.get("all") != ["REJECT"]:
                raise AssertionError(
                    f"probe {name}: group {g!r} expected emptyFallback/now='REJECT', all=['REJECT'], "
                    f"got emptyFallback={info.get('emptyFallback')!r}, now={info.get('now')!r}, all={info.get('all')!r}"
                )
        for g, expected_member in expected_non_reject.items():
            info = proxies.get(g) or {}
            if info.get("emptyFallback") != "REJECT" or info.get("now") != expected_member:
                raise AssertionError(
                    f"probe {name}: group {g!r} expected emptyFallback='REJECT', now={expected_member!r}, "
                    f"got emptyFallback={info.get('emptyFallback')!r}, now={info.get('now')!r}"
                )
        if (proxies.get("Claude") or {}).get("now") != "美国-手动":
            raise AssertionError(f"probe {name}: Claude expected now='美国-手动', got {proxies.get('Claude')!r}")
        if check_real_reject:
            assert_claude_http_rejected(mix_port, name)
            time.sleep(0.15)
    finally:
        log_txt = stop_mihomo(proc, log_fh, log_path)

    if check_real_reject:
        assert_claude_reject_logs(log_txt, name)
    print(f"[ok    ] runtime probe ({name}): control-plane & real request fail-closed to REJECT")

def write_sub(work: str, filename: str, proxies_list: list, stale: bool = False) -> str:
    p = os.path.join(work, filename)
    with open(p, "w", encoding="utf-8") as fh:
        yaml.safe_dump({"proxies": proxies_list}, fh, allow_unicode=True)
    if stale:
        old = time.time() - 7200
        os.utime(p, (old, old))
    return p

HK_JP = [
    {"name": "香港 01", "type": "socks5", "server": "127.0.0.1", "port": 1080},
    {"name": "日本 01", "type": "socks5", "server": "127.0.0.1", "port": 1081},
]

# 6) openclash-backnode.yaml: empty-fallback + real rejected requests + live VLESS+WS backnode-egress isolation
def send_vless_ws_probe(vless_port: int, user_uuid: str, addr_type: int, addr_bytes: bytes, dst_port: int) -> None:
    """Open a real WebSocket + VLESS v0 TCP stream to vless-ws-in targeting a forbidden loopback/LAN destination."""
    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    handshake = (
        f"GET / HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{vless_port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")

    vless_hdr = (
        b"\x00"
        + uuid.UUID(user_uuid).bytes
        + b"\x00"
        + b"\x01"
        + struct.pack("!H", dst_port)
        + bytes([addr_type])
        + addr_bytes
        + b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
    )
    # Build a single masked client binary WebSocket frame (RFC 6455).
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(vless_hdr))
    n = len(vless_hdr)
    if n < 126:
        frame = bytes([0x82, 0x80 | n]) + mask + masked
    else:
        frame = bytes([0x82, 0x80 | 126]) + struct.pack("!H", n) + mask + masked

    with socket.create_connection(("127.0.0.1", vless_port), timeout=5) as s:
        s.settimeout(3)
        s.sendall(handshake)
        hdr = s.recv(1024)
        if b"101 Switching Protocols" not in hdr:
            raise AssertionError(f"backnode probe: WS upgrade failed: {hdr!r}")
        s.sendall(frame)
        try:
            resp = s.recv(512)
            if b"CANARY_LEAKED" in resp:
                raise AssertionError("backnode probe: VLESS tunnel reached loopback canary server!")
        except (ConnectionResetError, TimeoutError):
            pass

def run_backnode_isolation_probe() -> None:
    cfg = yaml.safe_load(yaml.safe_dump(backnode_base, sort_keys=False))
    ctrl_port = free_port()
    mix_port = free_port()
    vless_port = free_port()
    work = os.path.join(tmp_dir, "probe-backnode")
    os.makedirs(work, exist_ok=True)

    # Canary TCP server on 127.0.0.1: any incoming connection proves isolation failed.
    canary_hits = []
    canary_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    canary_sock.bind(("127.0.0.1", 0))
    canary_port = canary_sock.getsockname()[1]
    canary_sock.listen(5)
    canary_sock.settimeout(0.2)
    stop_canary = threading.Event()

    def serve_canary():
        while not stop_canary.is_set():
            try:
                conn, peer = canary_sock.accept()
                canary_hits.append(peer)
                conn.sendall(b"HTTP/1.1 200 OK\r\n\r\nCANARY_LEAKED")
                conn.close()
            except TimeoutError:
                continue
            except OSError:
                break

    t = threading.Thread(target=serve_canary, daemon=True)
    t.start()

    test_uuid = "00000000-0000-4000-8000-000000000000"
    for k in ("port", "socks-port", "mixed-port", "redir-port", "tproxy-port"):
        cfg.pop(k, None)
    cfg["mixed-port"] = mix_port
    cfg["external-controller"] = f"127.0.0.1:{ctrl_port}"
    cfg["secret"] = "probe-secret"
    cfg["log-level"] = "debug"
    cfg["dns"] = {"enable": False}
    cfg["tun"] = {"enable": False}
    cfg["profile"] = {"store-selected": False, "store-fake-ip": False}
    cfg["proxy-providers"] = {"probe-sub": {"type": "file", "path": write_sub(work, "sub.yaml", [])}}
    cfg["listeners"][0]["port"] = vless_port
    cfg["listeners"][0]["users"][0]["uuid"] = test_uuid
    inline_rule_providers(cfg)

    proc, log_fh, log_path, proxies = start_mihomo(cfg, work, ctrl_port, ["Claude", "美国-手动"])
    try:
        # Confirm empty-fallback: REJECT & real claude.ai rejection on openclash-backnode.yaml
        us_info = proxies.get("美国-手动") or {}
        if us_info.get("emptyFallback") != "REJECT" or us_info.get("now") != "REJECT":
            raise AssertionError(f"backnode probe: 美国-手动 expected REJECT, got {us_info!r}")
        assert_claude_http_rejected(mix_port, "backnode-isolation")

        # Probe loopback, localhost, router LAN 192.168.1.1, Private / Domain, and IPv6 ::1
        send_vless_ws_probe(vless_port, test_uuid, 0x01, socket.inet_aton("127.0.0.1"), canary_port)
        send_vless_ws_probe(vless_port, test_uuid, 0x01, socket.inet_aton("192.168.1.1"), 80)
        send_vless_ws_probe(vless_port, test_uuid, 0x02, b"\x09localhost", canary_port)
        send_vless_ws_probe(vless_port, test_uuid, 0x02, bytes([len("router.asus.com")]) + b"router.asus.com", 80)
        send_vless_ws_probe(vless_port, test_uuid, 0x03, socket.inet_pton(socket.AF_INET6, "::1"), canary_port)
        time.sleep(0.25)
    finally:
        log_txt = stop_mihomo(proc, log_fh, log_path)
        stop_canary.set()
        canary_sock.close()
        t.join(timeout=2)

    assert_claude_reject_logs(log_txt, "backnode-isolation")
    if canary_hits:
        raise AssertionError(f"backnode probe: VLESS tunnel reached loopback canary server: {canary_hits}")
    for needle in (
        f"127.0.0.1:{canary_port}",
        "192.168.1.1:80",
        f"localhost:{canary_port}",
        "router.asus.com:80",
        f"[::1]:{canary_port}",
    ):
        matching = [ln for ln in log_txt.splitlines() if needle in ln]
        if not matching or not any("拒绝" in ln for ln in matching):
            raise AssertionError(
                f"backnode probe: expected {needle!r} to be rejected by backnode-egress in log:\n{log_txt}"
            )
    print("[ok    ] runtime probe (backnode-isolation): empty-fallback + VLESS+WS loopback/LAN/localhost/Private/::1 all rejected")

try:
    # 1) clash-mi-detail.yaml: empty file subscription + real rejected requests to claude.ai
    run_config_probe(
        "detail-empty-sub",
        detail_base,
        lambda w: {"probe-sub": {"type": "file", "path": write_sub(w, "sub.yaml", [])}},
        expected_reject=["美国-手动", "美国-自动", "日本-手动", "香港-手动", "所有-手动", "所有-自动"],
        expected_non_reject={},
    )

    # 2) clash-mi-detail.yaml: no US nodes (only HK + JP) + real rejected requests to claude.ai
    run_config_probe(
        "detail-no-us-nodes",
        detail_base,
        lambda w: {"probe-sub": {"type": "file", "path": write_sub(w, "sub.yaml", HK_JP)}},
        expected_reject=["美国-手动", "美国-自动", "新加坡-手动", "英国-手动"],
        expected_non_reject={"香港-手动": "香港 01", "日本-手动": "日本 01"},
    )

    # 3) clash-mi-detail.yaml: HTTP subscription download failure (HTTP 503) with NO local cache file
    before_hits = fail_http_hits
    run_config_probe(
        "detail-http-sub-fail-no-cache",
        detail_base,
        lambda w: {
            "probe-http": {
                "type": "http",
                "url": f"http://127.0.0.1:{fail_http_port}/sub-no-cache.yaml",
                "path": os.path.join(w, "missing-cache.yaml"),
                "interval": 3600,
            }
        },
        expected_reject=["美国-手动", "美国-自动", "所有-手动", "所有-自动"],
        expected_non_reject={},
    )
    if fail_http_hits <= before_hits:
        raise AssertionError("probe detail-http-sub-fail-no-cache: Mihomo never attempted HTTP subscription fetch")

    # 4) clash-mi-detail.yaml: HTTP subscription download failure (HTTP 503) WITH stale HK+JP cache (no US nodes)
    before_hits = fail_http_hits
    run_config_probe(
        "detail-http-sub-fail-with-cache",
        detail_base,
        lambda w: {
            "probe-http": {
                "type": "http",
                "url": f"http://127.0.0.1:{fail_http_port}/sub-with-cache.yaml",
                "path": write_sub(w, "cached-sub.yaml", HK_JP, stale=True),
                "interval": 3600,
            }
        },
        expected_reject=["美国-手动", "美国-自动", "新加坡-手动"],
        expected_non_reject={"香港-手动": "香港 01", "日本-手动": "日本 01"},
    )
    if fail_http_hits <= before_hits:
        raise AssertionError("probe detail-http-sub-fail-with-cache: Mihomo never attempted stale-cache HTTP refresh")

    # 5) openclash.yaml: empty subscription + real rejected requests to claude.ai
    run_config_probe(
        "openclash-empty-sub",
        openclash_base,
        lambda w: {"probe-sub": {"type": "file", "path": write_sub(w, "sub.yaml", [])}},
        expected_reject=["美国-手动", "美国-自动", "所有-手动", "所有-自动"],
        expected_non_reject={},
    )

    # 6) openclash-backnode.yaml: empty-fallback + VLESS+WS backnode-egress isolation
    run_backnode_isolation_probe()
finally:
    fail_http_srv.shutdown()
    fail_http_srv.server_close()
PY
  then
    :
  else
    echo "[BAD   ] runtime probes failed"
    fail=1
  fi
fi

echo
if [[ $fail -eq 0 ]]; then
  echo "mihomo -t + runtime probes: ALL PASSED ($ran configs + 6 runtime probes)"
else
  echo "mihomo -t + runtime probes: FAILED (see above)"
fi
exit $fail
