# Clash Mi Rules

[English](README.md) | 中文文档

为 **Clash Mi / Mihomo (Clash.Meta)** 内核调校的细化分流配置。采用稳定的 `url-test` + `fallback` 策略，规则集全部采用 [`MetaCubeX/meta-rules-dat`](https://github.com/MetaCubeX/meta-rules-dat) 官方二进制 `.mrs` 格式，开箱即用。

## 特性

- **细化分流**：AI / 社交 / 流媒体 / 云与系统 / 游戏 / Crypto / 测速各自独立分组。
- **稳定策略**：仅使用 `url-test` + `fallback`，不依赖实验性 `smart`/LightGBM，兼容任意 Mihomo 内核（Clash Mi、OpenClash 等）。
- **三层地区策略组**：每个地区提供 `手动 + 自动(url-test) + 故转(fallback)`；正则支持忽略大小写与字母边界，避免误匹配与漏匹配。
- **100% 二进制 `.mrs` 规则集**：全部来自持续日更的 `MetaCubeX/meta-rules-dat`，大幅降低路由器内存与 CPU 占用，且三份配置启动时均**无需下载任何 GEO 数据库**。
- **单源模板 + 自动化 CI**：三份配置由 [`templates/base.yaml`](templates/base.yaml) 通过 [`scripts/build_configs.py`](scripts/build_configs.py) 统一生成，CI 每晚自动校验可用性与分流预期。

## 文件说明

| 文件 | 说明 |
|------|------|
| `clash-mi-detail.yaml` | 通用客户端配置（手机/电脑 Clash Mi / Mihomo）。默认 `allow-lan: false`、控制口与 DNS 仅监听 `127.0.0.1`，开启 IPv6。 |
| `openclash.yaml` | **路由器 OpenClash 日常配置**（无出口节点）。关闭 IPv6、`find-process-mode: "off"`、`lan-allowed-ips` 限制仅放行私网，需配合 `router_self_proxy=0`。 |
| `openclash-backnode.yaml` | **路由器 OpenClash 校园网出口节点配置**。在 `openclash.yaml` 基础上增加本机 `127.0.0.1:10443` VLESS+WS Listener（对接 Cloudflare Tunnel），并通过 `sub-rules.backnode-egress` 禁止访问路由器回环与 LAN 内网。 |
| `templates/base.yaml` | 单源配置模板，修改后运行 `python3 scripts/build_configs.py` 即可同步生成三份成品配置。 |

### 校园网认证与联网检测保护

三份配置均将校园网认证 Portal 与系统联网探测排除在代理与 Fake-IP 之外（最高优先级 `直连`）：

- `fake-ip-filter`：`+.lan`、`+.local`、`rule-set:Private / Domain`、`rule-set:China / Domain`、`s.scut.edu.cn`、`captive.apple.com`、`connect.rom.miui.com`、`+.msftconnecttest.com`、`+.msftncsi.com`
- `rules:` 顶部：`DOMAIN,s.scut.edu.cn`、`IP-CIDR,202.38.210.131/32`、`DOMAIN,captive.apple.com`、`DOMAIN,connect.rom.miui.com`、`DOMAIN-SUFFIX,msftconnecttest.com`、`DOMAIN-SUFFIX,msftncsi.com` → `直连`

这些条目在普通家庭/移动网络下同样安全，不会影响正常联网。

### 静态 DNS 与可移植原则

- 三份配置的 `default-nameserver`、`nameserver`、`proxy-server-nameserver`、`direct-nameserver` 统一使用固定公网 DNS（`223.5.5.5` + `119.29.29.29`），不写 `dhcp://`、`system` 或硬编码设备接口（如 `#apclix0`），避免 DNS 递归回环，并可跨手机 / PC / 任意路由器 WAN 类型直接复用。
- 在 `enhanced-mode: fake-ip` 模式下，代理域名由远端节点解析，本地仅解析内网/国内白名单域名，因此不需要直连境外 DoT `fallback`，也无需在首次启动时拉取 `GeoIP.metadb`。
- **OpenClash 运行时提示**：如果源 YAML 中没有 `dhcp://`，但 `/etc/openclash/openclash.yaml` 启动后出现 `dhcp://...`，请到 OpenClash 设置中关闭 **“DNS 覆写 / 追加 WAN DNS”**。
- **Cudy 指定接口绑定（可选）**：若你的路由器校园网出口固定为 `apclix0` 且需要强制 DNS 从该口发出，部署时在本地将上游改为 `'223.5.5.5#apclix0'` / `'119.29.29.29#apclix0'` 即可，无需改动仓库模板。

## 下载 Clash Mi

- 官网：<https://clashmi.app>
- GitHub Releases：<https://github.com/KaringX/clashmi/releases/latest>
- iOS App Store：<https://apps.apple.com/us/app/clash-mi/id6744321968>

> 请仅认准 `clashmi.app`、官方 GitHub Releases 或官方 App Store 页面。

## 快速开始

### 通用客户端（Clash Mi / Mihomo）

1. 打开 `clash-mi-detail.yaml`。
2. 在 `proxy-providers` 中，把 `"机场A订阅地址"` / `"机场B订阅地址"` 换成你的真实订阅链接，按需重命名 `机场名称1` / `机场名称2`（只有一个机场可删掉第二个块）。
3. **务必**把 `secret: "CHANGE_ME_TO_A_LONG_RANDOM_SECRET"` 改成高强度随机密码。
4. 导入 Clash Mi 或其他 Mihomo 客户端即可使用。
   - 默认关闭 `allow-lan` 并将控制口/DNS 仅监听 `127.0.0.1`，防止在校园网等公共 Wi-Fi 被同网段设备蹭网或读取 API。若确实需要局域网共享，再开启 `allow-lan: true` 并配置 `authentication` 和 `lan-allowed-ips`。

### 路由器 / OpenClash

1. **日常使用（`openclash.yaml`）**：填入机场订阅并修改 `secret` 为强密码；在 OpenClash 设置中配置 UCI `router_self_proxy=0`，关闭“DNS 覆写 / 追加 WAN DNS”。
2. **校园网出口节点（`openclash-backnode.yaml`）**：在完成上述步骤之外：
   - **必改**：将 `"YOUR_VLESS_UUID_PLACEHOLDER"` 替换为新生成的随机 UUIDv4。切勿带着占位符上线——Mihomo 不会对非 UUID 字符串报错，而是会用 UUIDv5 静默映射成一个公开可算出的合法 ID。
   - 在 Cloudflare Tunnel 中将你的公开域名（如 `tunnel.example.com`）转发至 HTTP `127.0.0.1:10443`（路径留空）。
   - 客户端节点配置：VLESS、地址 `tunnel.example.com:443`、传输 WebSocket、路径 `/`、开启 TLS、SNI/Host `tunnel.example.com`、Flow 留空、关闭 Reality。
   - 入站流量由 `sub-rules.backnode-egress` 过滤，拒绝访问 `localhost`、`Private / Domain`、`0.0.0.0/8`、`127.0.0.0/8`、`169.254.0.0/16`、`192.168.0.0/16`、`::/128`、`::1/128`、`::ffff:0:0/96`、`fc00::/7`、`fe80::/10`，其余走 `直连` 出校园网 WAN。
   - **内网与路由器管理口隔离提示**：默认保留 `10.0.0.0/8`、`172.16.0.0/12`、`100.64.0.0/10` 放行以兼容校园网内部服务。如果你的路由器 LAN 不在 `192.168.0.0/16`，或路由器校园网 WAN 口 IP 位于 `10.x` / `172.16.x`，请务必在 `backnode-egress` 中显式拒绝路由器自身 LAN 网段与 WAN IP（`/32`），并将 `external-controller` 绑定到路由器 LAN IP（避免监听在校园网 WAN 口）；若已知校内服务子网，更推荐先精确放行校内子网再拒绝整个 `10.0.0.0/8` / `172.16.0.0/12` / `100.64.0.0/10`。

## 分组结构

### 业务分流组（31）

- **AI（5）**：`ChatGPT` / `Claude` / `Gemini` / `Grok` / `其他AI`（Groq、Meta AI、Copilot、Perplexity）
- **独立站点（2）**：`GitHub` / `LinuxDo`
- **社交（8）**：`X` / `Instagram` / `Telegram` / `WhatsApp` / `Facebook` / `TikTok` / `Discord` / `Reddit`
- **流媒体（4）**：`Netflix` / `YouTube` / `Spotify` / `Stream Media`（Disney、HBO、Prime Video、Anime/Crunchyroll）
- **云与系统（5）**：`Google` / `Microsoft` / `Apple` / `Nvidia` / `Cloud`（Adobe）
- **游戏（1）**：`Games`（Steam、Epic、EA、Blizzard、Ubisoft、PlayStation、Nintendo）
- **Crypto（1）**：`Crypto`（OKX、Bybit、Binance、Kraken、Bybit EU、Ether.fi、Trading 212、Monese、Myfin、Altery）
- **测速与兜底（5）**：`Test` / `国外` / `国内` / `其他` / `Block`

### 地区与策略组

- 全局：`所有-手动` / `所有-自动`
- 分地区（每组 `手动 + 自动 + 故转`）：`香港` / `台湾` / `日本` / `新加坡` / `韩国` / `美国` / `英国` / `德国` / `其他`
- **AI 固定出口与空组防泄漏**：
  - `ChatGPT` / `Claude` / `Gemini` / `Grok` / `其他AI` 使用 `&ai-default`，默认锁定 `美国-手动`，剔除 `所有-自动`、香港组与 `直连`，避免冷启动测速或订阅改名回退到封禁地区。
  - 所有动态过滤组（`*-手动` / `*-自动` / `所有-手动` / `所有-自动`）均配置了 `empty-fallback: REJECT`，当筛选后无匹配节点，或订阅拉取失败且无可用本地缓存导致策略组为空时拒绝连接，避免静默回退到 `COMPATIBLE`（即 `DIRECT` 直连）；若本地仍存在可用缓存，Mihomo 仍可能继续使用缓存中的节点。**内核版本说明**：`empty-fallback` 最低需 **Mihomo ≥ v1.19.27**（`v1.19.28+` 补齐了防误填策略组校验），旧内核会静默忽略；本项目 CI 锁定验证与推荐版本为 **Mihomo ≥ v1.19.34**。
  - 若你在 `Claude` 组固定了美国/日本等支持地区，建议同时将 `国外` / `其他` / `Google` 也选到非香港节点（或同地区），避免登录时的 Turnstile / hCaptcha / Stripe / Google 登录与页面出口地区分裂。
  - Claude Code 终端不走 TUN 时请配 `HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:7893`（不支持 SOCKS）；移动端双栈环境下部分 App 可能通过系统网卡接口读取本机 IPv6 地址（超出代理规则控制范围，路由器版已默认关闭 IPv6）。

## 分流顺序

规则自上而下匹配（命中即停）：

1. **校园网认证、系统联网探测、私网 IP、`Private / Domain`** → `直连`
2. **AI、GitHub / LinuxDo、社交** → 各自专属分组（全网共用的支付/登录/验证码/CDN 不强制归入单个服务组，避免劫持其他海外网站；若为 AI 组单独固定了地区，请配合将 `国外`/`其他` 切至同地区或非封禁地区）
3. **国内子集**（`microsoft@cn`、`apple@cn`、`apple-cn`、`steam@cn`、`amazon@cn`）→ `国内`（位于 AI/社交之后、流媒体/云/游戏之前，系统更新和 Steam 国内 CDN 不走代理流量）
4. **流媒体、云与系统、游戏、Crypto、海外测速与查 IP** → 各自专属分组（国内查 IP 站点如 `ip111.cn` / `myip.ipip.net` / `ip138.com` 留给国内直连，便于对比内外分流结果）
5. **直连白名单与共用功能放行**（`ad.12306.cn`、Intercom、Statsig `featuregates.org` / `prodregistryv2.org`、`Synology / Domain`、`PT / Domain`、`Scholar-CN / Domain` 及需校园网 IP 访问全文的学术出版商如 ScienceDirect/Elsevier/Springer/IEEE）→ `国内` / `国外`（位于去广告规则**之前**，避免误杀）
6. **去广告与兜底漏斗**：
   ```
   RULE-SET,Block / Domain,Block          # geosite/category-ads-all.mrs
   RULE-SET,Proxy / Domain,国外           # geosite/geolocation-!cn.mrs
   RULE-SET,China / Domain,国内           # geosite/cn.mrs
   RULE-SET,China / IP,国内,no-resolve    # geoip/cn.mrs
   MATCH,其他                             # 最终兜底
   ```

## 规则来源与镜像切换

全部规则集均为 [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat) 提供的二进制 `.mrs` 文件，默认经 `gh-proxy.com` 拉取（备用镜像 `ghproxy.freeapp.tech`）。

> **安全提示**：第三方 GitHub 镜像本质上是对规则集下载做反代转发，Mihomo 不对规则集做签名校验。如果网络环境允许直连或使用自建镜像，可通过 `--mirror` 切换到你信任的镜像源。

仓库内一键切换镜像：

```bash
python3 scripts/build_configs.py --mirror backup   # 切换到 ghproxy.freeapp.tech
python3 scripts/build_configs.py --mirror primary  # 切回 gh-proxy.com
```

如仅下载了单个 YAML 文件，可用以下命令（兼容 Linux 与 macOS，跳过注释行不会损坏注释本身）：

```bash
sed -i.bak '/^[[:space:]]*#/!s|https://gh-proxy\.com|https://ghproxy.freeapp.tech|g' clash-mi-detail.yaml
```

## 开发、CI 与发布

修改规则或策略组时，请只编辑 [`templates/base.yaml`](templates/base.yaml)（或 [`scripts/build_configs.py`](scripts/build_configs.py)），再重新生成三份配置：

```bash
pip install 'pyyaml>=6.0,<7'
python3 scripts/build_configs.py              # 重新生成三份配置
python3 scripts/build_configs.py --check      # 检查三份配置是否与模板同步
python3 scripts/validate.py                   # 离线语法、引用完整性与一致性检查
python3 scripts/validate.py --strict my.yaml  # 部署前严格检查(残留占位符即报错)
python3 scripts/check_rules.py                # 在线检查规则集/GEO/测速 URL 可用性
python3 scripts/audit_routes.py --config clash-mi-detail.yaml openclash.yaml openclash-backnode.yaml
bash scripts/mihomo_test.sh --bin ./bin/mihomo
```

### CI（`.github/workflows/ci.yml`）

在涉及配置、模板或脚本的 `push` / `PR`，以及每天 UTC 03:17 自动运行：

- **模板同步与离线校验**：`build_configs.py --check` + `validate.py`（YAML 解析、DNS 递归防护、可移植性、规则与策略组引用完整性、正则合法性、变体安全不变量、三配置一致性）。
- **Mihomo 内核校验与运行时探针**：在临时副本中替换占位符并阻断 GEO 下载后运行 `mihomo -t`（证明三份配置无需任何 GEO 数据库即可启动），并针对三份配置运行 6 项 Mihomo 实时探针。探针采用本地模拟订阅与内联规则集，并关闭 `dns` 与 `tun`，主要验证空组 `empty-fallback: REJECT` 回退、订阅拉取失败（有/无缓存）处理、真实请求拒绝及 `openclash-backnode.yaml` 回国节点隔离行为，**不能据此保证**实际部署环境不存在 DNS 泄露、IPv6 绕行或 OpenClash 启动覆写问题；固定版本 `v1.19.34` 附带 SHA-256 校验（阻塞），`latest` 作为提前预警（非阻塞）。
- **分流预期审计**：跨三份配置共享下载缓存，对照 `scripts/route_expectations.txt` 验证每条核心域名的最终归属。
- **规则 URL 可用性**：自动从 YAML 中提取全部 `rule-provider`、`geox-url` 与 `health-check` URL 并发探测，检测 HTTP 200 HTML 拦截页并支持主备镜像回退。

### 发布（`.github/workflows/release.yml`）

推送 `v*` 标签并经 CI 校验通过后，自动打包 `clash-mi-rules-<版本>.tar.gz`、可直接用 `sha256sum -c` 验证的 `.sha256` 文件以及 `MANIFEST.txt`。

## 许可

[MIT](LICENSE)

---

**免责声明**：本项目仅供个人合法使用，使用者需自行遵守所在地法律法规。
