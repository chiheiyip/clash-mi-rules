# Clash Mi Rules

English | [中文文档](README_zh.md)

A refined, ready-to-use Clash Mi / Mihomo (Clash.Meta) routing configuration with **fine-grained traffic splitting**, stable `url-test` + `fallback` strategy, and 100% binary `.mrs` rule sets from [`MetaCubeX/meta-rules-dat`](https://github.com/MetaCubeX/meta-rules-dat).

## Features

- **Fine-grained splitting**: separate policy groups for AI, social, streaming, cloud, gaming, crypto, and testing.
- **Stable strategy**: `url-test` + `fallback` (no experimental `smart`/LightGBM), reliable on any Mihomo kernel including Clash Mi and OpenClash.
- **Three-tier region groups**: `手动 (manual) + 自动 (url-test) + 故转 (fallback)` for each region, with case-insensitive, word-boundary regex matching.
- **100% binary `.mrs` rule sets**: exclusively from `MetaCubeX/meta-rules-dat` — actively maintained daily, compact in router RAM/CPU, and zero GEO database downloads required at startup.
- **Single-source template + automated CI**: all three configs are generated from [`templates/base.yaml`](templates/base.yaml) via [`scripts/build_configs.py`](scripts/build_configs.py) and checked nightly in CI.

## Files

| File | Description |
|------|-------------|
| `clash-mi-detail.yaml` | General config for Clash Mi / Mihomo on mobile and desktop (`allow-lan: false`, `127.0.0.1` controller/DNS, IPv6 enabled). |
| `openclash.yaml` | **Router / OpenClash daily-use** config (no exit-node). IPv6 disabled, `find-process-mode: "off"`, `lan-allowed-ips` restricted to private networks, requires `router_self_proxy=0`. |
| `openclash-backnode.yaml` | **Router / OpenClash campus exit-node** config. Adds a local `127.0.0.1:10443` VLESS+WS listener (for Cloudflare Tunnel) guarded by `sub-rules.backnode-egress` to block loopback/LAN access. |
| `templates/base.yaml` | Single-source template used by `scripts/build_configs.py` to generate the three root YAML configs. |

### Campus-Network Portal & Connectivity Protection

All three configs exclude the campus authentication portal and OS connectivity probes from proxying (top-priority `直连` rules and `fake-ip-filter`):

- `fake-ip-filter`: `+.lan`, `+.local`, `rule-set:Private / Domain`, `rule-set:China / Domain`, `s.scut.edu.cn`, `captive.apple.com`, `connect.rom.miui.com`, `+.msftconnecttest.com`, `+.msftncsi.com`
- Top `rules:`: `DOMAIN,s.scut.edu.cn`, `IP-CIDR,202.38.210.131/32`, `DOMAIN,captive.apple.com`, `DOMAIN,connect.rom.miui.com`, `DOMAIN-SUFFIX,msftconnecttest.com`, `DOMAIN-SUFFIX,msftncsi.com` → `直连`

These probe rules are safe to keep on ordinary networks as well.

### Static DNS & Portability

- All three configs use fixed public DNS (`223.5.5.5` + `119.29.29.29`) for `default-nameserver`, `nameserver`, `proxy-server-nameserver`, and `direct-nameserver` — no `dhcp://`, `system`, or device-specific interface bindings (`#apclix0`), preventing DNS loops and keeping configs portable across any WAN type (`eth` / `pppoe` / `wwan` / `usb` / `apcli`).
- `enhanced-mode: fake-ip` lets proxied domains resolve remotely on the proxy exit, so no direct overseas DoT `fallback` or `GeoIP.metadb` is required at startup.
- **OpenClash runtime note**: if `/etc/openclash/openclash.yaml` shows `dhcp://...` after startup even though the source YAML has none, disable **DNS override / append WAN DNS** in OpenClash settings.
- **Optional interface binding on Cudy**: if your router's campus WAN egress is specifically `apclix0`, bind locally on the router (`'223.5.5.5#apclix0'`, `'119.29.29.29#apclix0'`) rather than modifying the portable template.

## Download Clash Mi

- Official site: <https://clashmi.app>
- GitHub Releases: <https://github.com/KaringX/clashmi/releases/latest>
- iOS App Store: <https://apps.apple.com/us/app/clash-mi/id6744321968>

> Only trust `clashmi.app`, the official GitHub Releases, or the official App Store listing.

## Quick Start

### General Client (Clash Mi / Mihomo)

1. Open `clash-mi-detail.yaml`.
2. In `proxy-providers`, replace `"机场A订阅地址"` / `"机场B订阅地址"` with your real subscription URL(s) (and rename `机场名称1` / `机场名称2`, or remove the unused second block).
3. Replace `secret: "CHANGE_ME_TO_A_LONG_RANDOM_SECRET"` with a strong random password.
4. Import into Clash Mi (or any Mihomo client).
   - By default, `clash-mi-detail.yaml` sets `allow-lan: false` and binds `external-controller` and DNS to `127.0.0.1` so devices on shared Wi-Fi cannot use your proxy or query the API. If you explicitly need LAN sharing, enable `allow-lan: true` together with `authentication` and `lan-allowed-ips`.

### Router / OpenClash

1. **Daily use (`openclash.yaml`)**: fill in `proxy-providers` and replace `secret` with a strong random password. In OpenClash settings, set UCI `router_self_proxy=0` and disable "DNS override / append WAN DNS".
2. **Campus exit-node (`openclash-backnode.yaml`)**: in addition to the above:
   - **Mandatory**: replace `"YOUR_VLESS_UUID_PLACEHOLDER"` with a newly generated random UUIDv4. Do **not** deploy with the placeholder — Mihomo maps arbitrary non-UUID strings into deterministic UUIDv5 IDs rather than rejecting them.
   - Point your Cloudflare Tunnel public hostname (e.g. `tunnel.example.com`) → HTTP → `127.0.0.1:10443` (leave path empty).
   - Client node settings: VLESS, host `tunnel.example.com:443`, transport WebSocket, path `/`, TLS on, SNI/Host `tunnel.example.com`, Flow empty, Reality off.
   - Inbound VLESS traffic is filtered by `sub-rules.backnode-egress`, which rejects `localhost`, `Private / Domain`, `0.0.0.0/8`, `127.0.0.0/8`, `169.254.0.0/16`, `192.168.0.0/16`, `::/128`, `::1/128`, `::ffff:0:0/96`, `fc00::/7`, and `fe80::/10` before routing the rest `直连`.
   - **Router management & LAN isolation note**: `10.0.0.0/8`, `172.16.0.0/12`, and `100.64.0.0/10` remain allowed by default for campus intranet services. If your router's own LAN subnet is outside `192.168.0.0/16`, or its campus WAN IP lies in `10.x` / `172.16.x`, add explicit reject rules for your router's LAN subnet and WAN IP (`/32`) in `backnode-egress` and bind `external-controller` to your router's LAN IP (rather than `0.0.0.0:9090`). When campus service subnets are known, prefer allowlisting those exact subnets first and rejecting the remaining `10.0.0.0/8`, `172.16.0.0/12`, and `100.64.0.0/10`.

## Group Layout

### Business Groups (31)

- **AI (5)**: `ChatGPT` / `Claude` / `Gemini` / `Grok` / `其他AI` (Groq, Meta AI, Copilot, Perplexity)
- **Standalone (2)**: `GitHub` / `LinuxDo`
- **Social (8)**: `X` / `Instagram` / `Telegram` / `WhatsApp` / `Facebook` / `TikTok` / `Discord` / `Reddit`
- **Streaming (4)**: `Netflix` / `YouTube` / `Spotify` / `Stream Media` (Disney, HBO, Prime Video, Anime/Crunchyroll)
- **Cloud & System (5)**: `Google` / `Microsoft` / `Apple` / `Nvidia` / `Cloud` (Adobe)
- **Gaming (1)**: `Games` (Steam, Epic, EA, Blizzard, Ubisoft, PlayStation, Nintendo)
- **Crypto (1)**: `Crypto` (OKX, Bybit, Binance, Kraken, Bybit EU, Ether.fi, Trading 212, Monese, Myfin, Altery)
- **Fallback & Test (5)**: `Test` / `国外` / `国内` / `其他` / `Block`

### Region / Strategy Groups

- Global: `所有-手动` / `所有-自动`
- Per region (`手动` + `自动` + `故转`): `香港` / `台湾` / `日本` / `新加坡` / `韩国` / `美国` / `英国` / `德国` / `其他`
- **AI fixed-egress & empty-group fail-closed protection**:
  - `ChatGPT`, `Claude`, `Gemini`, `Grok`, and `其他AI` use `&ai-default`, defaulting to `美国-手动` with `所有-自动`, Hong Kong groups, and `直连` excluded to avoid cold-start or subscription-rename fallback into unsupported regions.
  - Every dynamic filter group (`*-手动`, `*-自动`, `所有-手动`, `所有-自动`) sets `empty-fallback: REJECT`, which triggers whenever a group ends up empty (e.g., no nodes match the filter, or a subscription fetch fails with no usable local cache) so connections fail closed instead of silently falling back to `COMPATIBLE` (`DIRECT`). If a usable cached subscription exists, Mihomo can still continue serving cached nodes. **Kernel versions**: `empty-fallback` requires **Mihomo ≥ v1.19.27** (`≥ v1.19.28` adds validation against proxy-group targets; older kernels silently ignore it). The CI-verified recommended version for this repository is **Mihomo ≥ v1.19.34**.
  - When pinning `Claude` to a supported region (e.g. US/JP), also keep `国外`, `其他`, and `Google` on non-HK (or same-region) nodes so sign-in Turnstile/hCaptcha/Stripe/Google OAuth traffic does not split across regions.
  - For Claude Code CLI without TUN, configure `HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:7893` (SOCKS is unsupported). On dual-stack mobile networks, native apps can still enumerate local NIC IPv6 addresses outside proxy routing control (`openclash.yaml` disables IPv6 on the router by default).

## Routing Order

Rules match top-down (first match wins):

1. **Campus portal, OS connectivity checks, private IPs, and `Private / Domain`** → `直连`
2. **AI, GitHub/LinuxDo, Social** → dedicated groups (shared payment/login/CAPTCHA/CDN domains are intentionally kept out of single-service groups so they don't hijack unrelated sites; when pinning AI groups to a fixed region, point `国外`/`其他` to the same or another supported region as well)
3. **CN-subset block** (`microsoft@cn`, `apple@cn`, `apple-cn`, `steam@cn`, `amazon@cn`) → `国内` (placed after AI/Social and before Streaming/Cloud/Gaming so OS updates and Steam CN CDN stay direct)
4. **Streaming, Cloud/System, Gaming, Crypto, Overseas Speed/IP Test** → dedicated groups (mainland IP checkers like `ip111.cn` / `myip.ipip.net` / `ip138.com` stay on `国内` so domestic vs overseas split-routing checks remain clear)
5. **Direct whitelist & functional shared-service allowlist** (`ad.12306.cn`, Intercom, Statsig `featuregates.org` / `prodregistryv2.org`, `Synology / Domain`, `PT / Domain`, `Scholar-CN / Domain`, campus-licensed publishers such as ScienceDirect/Elsevier/Springer/IEEE) → `国内` / `国外` (placed **before** `Block / Domain` to avoid false-positive blocking)
6. **Ad-block & fallback funnel**:
   ```
   RULE-SET,Block / Domain,Block          # geosite/category-ads-all.mrs
   RULE-SET,Proxy / Domain,国外           # geosite/geolocation-!cn.mrs
   RULE-SET,China / Domain,国内           # geosite/cn.mrs
   RULE-SET,China / IP,国内,no-resolve    # geoip/cn.mrs
   MATCH,其他                             # catch-all
   ```

## Rule Sources & Mirror Switching

All rule sets are binary `.mrs` files from [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat), fetched via `gh-proxy.com` by default (backup mirror: `ghproxy.freeapp.tech`).

> **Security note**: third-party GitHub mirrors act as a reverse proxy for rule-set downloads and are not cryptographically signed by Mihomo. If your environment can reach GitHub directly (or via a trusted proxy), you can point `--mirror` to your own mirror or direct upstream.

Switch mirrors across all generated configs:

```bash
python3 scripts/build_configs.py --mirror backup   # switch to ghproxy.freeapp.tech
python3 scripts/build_configs.py --mirror primary  # switch back to gh-proxy.com
```

Or on a single downloaded YAML file (Linux & macOS compatible, skips comment lines):

```bash
sed -i.bak '/^[[:space:]]*#/!s|https://gh-proxy\.com|https://ghproxy.freeapp.tech|g' clash-mi-detail.yaml
```

## Development, CI & Releases

Edit [`templates/base.yaml`](templates/base.yaml) (or [`scripts/build_configs.py`](scripts/build_configs.py)) and regenerate all three configs:

```bash
pip install 'pyyaml>=6.0,<7'
python3 scripts/build_configs.py              # regenerate the 3 root configs
python3 scripts/build_configs.py --check      # verify configs match template
python3 scripts/validate.py                   # offline schema, referential & parity checks
python3 scripts/validate.py --strict my.yaml  # fail if any deployment placeholder remains
python3 scripts/check_rules.py                # online rule/GEO/health-check URL check
python3 scripts/audit_routes.py --config clash-mi-detail.yaml openclash.yaml openclash-backnode.yaml
bash scripts/mihomo_test.sh --bin ./bin/mihomo
```

### CI (`.github/workflows/ci.yml`)

Runs on pushes/PRs touching configs, templates, or scripts, plus a nightly schedule (03:17 UTC):

- **Template sync + YAML validation**: `build_configs.py --check` and `validate.py` (syntax, DNS recursion guard, portability, referential integrity, regex validation, per-variant security invariants, and three-config parity).
- **Mihomo config test & runtime probes**: runs `mihomo -t` on sanitized copies with GEO downloads blocked (proving all three configs start with zero GEO databases), followed by 6 live Mihomo runtime probes across all three configs using local mock subscriptions, inline rule-providers, and `dns`/`tun` disabled. These probes verify empty-group `empty-fallback: REJECT` handling, failing HTTP subscription behavior (with and without cache), real `mixed-port` request rejection, and `openclash-backnode.yaml` VLESS+WS egress isolation — they do **not** guarantee the absence of real-environment DNS leaks, IPv6 bypasses, or OpenClash startup overwrites. Runs against SHA-256-verified pinned `v1.19.34` (blocking) and `latest` (early warning).
- **Routing expectations**: downloads upstream `.list` files once (cached across configs) and asserts every entry in `scripts/route_expectations.txt`.
- **Rule URL availability**: checks every configured `rule-provider`, `geox-url`, and `health-check` URL with retry, HTML-error-page detection, and alternate-mirror fallback.

### Releases (`.github/workflows/release.yml`)

Tag pushes (`v*`) gate on offline validation + `mihomo -t`, then publish `clash-mi-rules-<version>.tar.gz` plus a verifiable `.sha256` file and `MANIFEST.txt`.

## License

[MIT](LICENSE)

---

**Disclaimer**: This project is for personal and lawful use only. Users are responsible for complying with local laws and regulations.
