# Changelog / 更新日志

All three configs (`clash-mi-detail.yaml`, `openclash.yaml`, `openclash-backnode.yaml`)
are generated from `templates/base.yaml` via `scripts/build_configs.py`; CI enforces
that they stay in sync.

三份配置由 `templates/base.yaml` 经 `scripts/build_configs.py` 统一生成，CI 会强制校验同步。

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
