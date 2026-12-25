# Changelog / 更新日志

All three configs (`clash-mi-detail.yaml`, `openclash.yaml`, `openclash-backnode.yaml`)
are generated from `templates/base.yaml` via `scripts/build_configs.py`; CI enforces
that they stay in sync.

三份配置由 `templates/base.yaml` 经 `scripts/build_configs.py` 统一生成，CI 会强制校验同步。

## v0.2.3 (2026-12-25)

### Validation, Runtime Probes & Docs / 校验、运行时探针与文档校准
- **Order-aware `backnode-egress` validation**: replace `set()` check in
  `scripts/validate.py` with ordered checks enforcing a single final
  `MATCH,直连`, all mandatory reject rules ahead of any allow/`MATCH` rule, and
  explicit `rule: backnode-egress` (with no `proxy:` override) on
  `openclash-backnode.yaml` listeners.
- **Expanded live Mihomo runtime probes (`scripts/mihomo_test.sh`)**: cover all
  three configs (`clash-mi-detail.yaml`, `openclash.yaml`,
  `openclash-backnode.yaml`) with 6 runtime probes — real `mixed-port` HTTP
  `GET` + HTTPS `CONNECT` rejection against `claude.ai`, failing HTTP 503
  subscription probes (without cache and with stale HK+JP cache refresh), and a
  live VLESS+WebSocket isolation probe verifying `openclash-backnode.yaml`
  rejects loopback (`127.0.0.1`), router LAN (`192.168.1.1`), `localhost`,
  `Private / Domain`, and `[::1]`.
- **Kernel compatibility & docs accuracy**: correct `empty-fallback` minimum
  kernel version to **Mihomo ≥ v1.19.27** (`≥ v1.19.28` for proxy-group guard)
  while distinguishing the CI-verified recommended version (**v1.19.34+**);
  document router LAN/WAN self-IP isolation guidance and precise campus-subnet
  allowlist pattern for `openclash-backnode.yaml`; replace the overly specific
  Android Sift SDK statement with a neutral dual-stack IPv6 note.

## v0.2.2 (2026-12-25)

### Security & Fail-Closed Protection / 安全与空组防泄漏
- **Fail-closed empty proxy groups (`empty-fallback: REJECT`)**: set
  `empty-fallback: REJECT` on all dynamic (`include-all: true`) region and
  global groups so missing regions (e.g. a subscription with no US nodes) or
  failed subscription fetches fail closed instead of silently falling back to
  `COMPATIBLE` (`DIRECT`). Requires Mihomo ≥ v1.19.30; verified at runtime via
  `/proxies` API probes in `scripts/mihomo_test.sh` and enforced offline in
  `scripts/validate.py`.
- **`openclash-backnode.yaml` isolation**: add `RULE-SET,Private / Domain,拒绝`,
  `0.0.0.0/8`, `::/128`, and `::ffff:0:0/96` to `sub-rules.backnode-egress`,
  and drop `no-resolve` from its `IP-CIDR6` rules while keeping `10.0.0.0/8`,
  `172.16.0.0/12`, and `100.64.0.0/10` documented as optional comments for
  campus intranet access.
- **Shared-service allowlist & regression guards**: unify `intercomassets.com`,
  `intercom-messenger.com`, and `prodregistryv2.org` on `国外` before
  `Block / Domain`; guard all 22 core Claude/Anthropic domains plus shared
  non-hijack checks (`us.sentry.io`, `us5.datadoghq.com`, `app.datadoghq.com`,
  `fcmtoken.googleapis.com`, `r.stripe.com`) in `scripts/route_expectations.txt`;
  enforce `no-resolve` and ban `34.8.0.0/16` on main IP rules in `validate.py`;
  clarify AI fixed-egress and kernel requirements in `README.md` / `README_zh.md`.

## v0.2.1 (2026-12-08)

### Claude & AI Routing / Claude 与 AI 分流加固
- **AI proxy-group region safety (`&ai-default`)**: switch `ChatGPT`, `Claude`,
  `Gemini`, `Grok`, and `其他AI` off `&default` to a dedicated `&ai-default`
  template defaulting to `美国-手动`, with `所有-自动`, Hong Kong groups, and
  `直连` removed to prevent cold-start latency selection or subscription-rename
  fallback into unsupported regions. Enforced offline by `scripts/validate.py`.
- **Claude routing completeness**: add Anthropic's second official inbound IPv4
  range (`153.61.224.0/22`), Claude Code's error-reporting host
  (`browser-intake-us5-datadoghq.com`), GCP Anthropic-managed gateway
  (`claude.googleapis.com`), `anthropic.skilljar.com`,
  `modelcontextprotocol.io`, and `cdn.usefathom.com`; expand
  `scripts/route_expectations.txt` to guard 16 critical Claude endpoints in CI.

## v0.2.0 (2026-12-08)

### Security / 安全加固
- **`clash-mi-detail.yaml` (mobile/desktop)**: default `allow-lan: false`, bind
  `external-controller` (`127.0.0.1:9090`) and `dns.listen` (`127.0.0.1:7874`) to
  loopback only, and expose only `mixed-port: 7893` to avoid open proxy / API
  exposure on shared Wi-Fi.
- **`openclash.yaml` & `openclash-backnode.yaml`**: add `lan-allowed-ips`
  restricted to loopback + RFC1918 + CGNAT ranges.
- **`openclash-backnode.yaml`**: replace direct `proxy: 直连` on the VLESS
  listener with `rule: backnode-egress` (`sub-rules.backnode-egress`) that blocks
  `localhost`, `127.0.0.0/8`, `169.254.0.0/16`, `192.168.0.0/16`, and IPv6
  loopback/ULA/link-local before forwarding the rest direct; redact personal
  tunnel hostname to `tunnel.example.com`; warn that Mihomo maps arbitrary strings
  via UUIDv5 so `YOUR_VLESS_UUID_PLACEHOLDER` must always be replaced.
- **CI / Release**: add `permissions: contents: read` and `concurrency` to
  `ci.yml`, pin GitHub Actions to commit SHAs, verify SHA-256 of pinned Mihomo
  binary (`v1.19.34`), pass release version via `env:` instead of shell
  interpolation, and fix `sha256sum` relative paths in `MANIFEST.txt` and
  `.tar.gz.sha256` so `sha256sum -c` works out of the box.

### Routing & Performance / 分流修复与性能
- **100% binary `.mrs` migration**: replace all 9 archived
  `blackmatrix7/ios_rule_script` text `.list` providers with daily-maintained
  binary `.mrs` sets from `MetaCubeX/meta-rules-dat` (`whatsapp`, `blizzard`,
  `nintendo`, `speedtest`, `synology`, `category-pt`, `category-scholar-cn`,
  `category-ads-all`, `geolocation-!cn`), cutting ~326k classical text rules
  (~10.6 MB) down to compact binary `.mrs` for router RAM/CPU efficiency.
- **Eliminate cross-group hijacks**: drop `Apple-Custome` (`Apple.list` hijacked
  `akadns.net` Akamai CDN plus macOS `netbiosd`/`trustd`), drop `AdobeActivation`
  (activation blocker misrouted to `Cloud` with shared CDN domains), and migrate
  `WhatsApp` off `Whatsapp.list` (which hijacked `graph.facebook.com` and 1.3M
  AWS IPs).
- **Direct whitelist before `Block / Domain`**: move `ad.12306.cn`, Synology
  DDNS, PT, CN scholar, and campus-licensed academic publishers ahead of ad
  blocking so anti-false-positive whitelists are never shadowed.
- **Region regexes**: make all 8 region filters case-insensitive (`(?i)`) with
  ASCII letter boundaries `(?<![a-z])...(?![a-z])`, remove ambiguous triggers
  (`坡`, `英`, `🇨🇳`), and switch `所有-*` / `其他-*` to native Mihomo
  `exclude-filter`.
- **Health checks**: standardize `https://www.gstatic.com/generate_204` and
  `interval: 300` across `proxy-providers`, `url-test`, and `fallback` groups.
- **DNS & `fake-ip-filter`**: drop direct DoT `fallback` from
  `clash-mi-detail.yaml` (all three configs now start with zero GEO databases
  and avoid mainland/campus port-853 timeouts); add `rule-set:Private / Domain`
  and `captive.apple.com` to `fake-ip-filter` and top-priority `直连`.
- **Test / IP-check**: remove mainland IP checkers (`myip.ipip.net`, `ip138.com`,
  `ip111.cn`, `ip.3322.net`) from `Test` so domestic vs overseas split-routing
  diagnostics remain accurate; add `speed.cloudflare.com`.
- **Deduplicate Claude rules**: remove 7 hand-written domains already present in
  `geosite/anthropic.mrs`, drop the contradictory commented-out telemetry block,
  and omit `IP-CIDR6` from IPv6-disabled OpenClash configs.

### Architecture, Tooling & Docs / 架构与工具改进
- **Single-source template**: introduce `templates/base.yaml`,
  `scripts/build_configs.py` (`--check`, `--mirror`), and `scripts/common.py`.
- **`validate.py`**: single-pass YAML parse, full referential integrity checks
  (`fake-ip-filter` rule-sets, rule/sub-rule/listener/group targets, unused
  providers, regex compilation), `--strict` mode, and removal of redundant
  `check_consistency()`.
- **`audit_routes.py`**: exact Mihomo domain semantics (`.domain` vs `+.domain`
  vs `*.domain`, case-insensitive), multi-config download cache, and expanded
  `scripts/route_expectations.txt`.
- **`check_rules.py`**: dynamically collect health-check URLs from YAML, fail on
  YAML parse errors, detect HTTP 200 HTML error pages, and support bidirectional
  mirror fallback.
- **`mihomo_test.sh`**: lazy-download `geoip.metadb` only when needed, sanitize
  `YOUR_VLESS_UUID_PLACEHOLDER`, and block all mirror prefixes in `geox-url`.
- **Docs & License**: add `LICENSE` (MIT), align `README.md` / `README_zh.md`
  with actual routing order and placeholders, fix self-corrupting mirror-switch
  `sed` comments, and fix `Nintend` / `Apple-Custome` / `Popcorn` inaccuracies.

## v0.1.0

Baseline release as of commit `fdb50fe`.
