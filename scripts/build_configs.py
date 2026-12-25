#!/usr/bin/env python3
"""Generate clash-mi-detail.yaml, openclash.yaml, and openclash-backnode.yaml
from templates/base.yaml so the three configs share one source of truth.

Usage:
    python3 scripts/build_configs.py                   # regenerate all configs
    python3 scripts/build_configs.py --check           # verify no drift
    python3 scripts/build_configs.py --mirror backup   # switch to backup mirror
"""
import argparse
import os
import sys

from common import BACKUP_MIRROR, PRIMARY_MIRROR, REPO

TEMPLATE_PATH = os.path.join(REPO, "templates", "base.yaml")

# Single definition of region filters: case-insensitive, with ASCII letter
# boundaries so short country codes (US/DE/UK/KR/SG/JP/TW/HK) never match
# unrelated substrings (e.g. PLUS, NODE, CLAUDE, AUSTRALIA, RUSSIA, SWEDEN,
# UKRAINE, NETWORK) and avoiding ambiguous single chars (坡/英/🇨🇳).
REGIONS = [
    ("香港", "hk", r"(?i)广港|香港|🇭🇰|(?<![a-z])(hk|hkg|hong ?kong)(?![a-z])"),
    ("台湾", "tw", r"(?i)广台|台湾|台灣|🇹🇼|(?<![a-z])(tw|twn|tai ?wan)(?![a-z])"),
    ("日本", "jp", r"(?i)广日|川日|泉日|沪日|深日|日本|东京|東京|大阪|埼玉|🇯🇵|(?<![a-z])(jp|jpn|japan|tokyo|osaka)(?![a-z])"),
    ("新加坡", "sg", r"(?i)广新|新加坡|狮城|獅城|🇸🇬|(?<![a-z])(sg|sgp|singapore)(?![a-z])"),
    ("韩国", "kr", r"(?i)广韩|韩国|韓國|首尔|首爾|春川|🇰🇷|(?<![a-z])(kr|kor|korea|seoul)(?![a-z])"),
    ("美国", "us", r"(?i)广美|美国|美國|纽约|紐約|波特兰|达拉斯|俄勒|凤凰城|费利蒙|洛杉|圣何塞|圣克拉|西雅|芝加|🇺🇸|(?<![a-z])(us|usa|united ?states)(?![a-z])"),
    ("英国", "uk", r"(?i)英国|英國|伦敦|倫敦|🇬🇧|(?<![a-z])(uk|gbr|united ?kingdom|britain|london)(?![a-z])"),
    ("德国", "de", r"(?i)广德|德国|德國|德意志|法兰克福|法蘭克福|柏林|慕尼黑|🇩🇪|(?<![a-z])(de|deu|germany|frankfurt|berlin|munich|düsseldorf)(?![a-z])"),
]

GENERAL_PORTS_AND_SECURITY = """\
# 默认仅监听本机，避免在校园网/公共 Wi-Fi 被同网段蹭网或窃取 API 控制权。
# 如需局域网共享代理，再改 allow-lan: true 并配置 authentication 与 lan-allowed-ips。
mixed-port: 7893
allow-lan: false
mode: rule
log-level: info
external-controller: 127.0.0.1:9090
# 请替换为高强度随机密码
secret: "CHANGE_ME_TO_A_LONG_RANDOM_SECRET"
"""

OPENCLASH_PORTS_AND_SECURITY = """\
port: 7890
socks-port: 7891
mixed-port: 7893
redir-port: 7892
tproxy-port: 7895

allow-lan: true
# 仅放行本机与常见私网网段访问代理端口，防止 WAN 误暴露被公网扫描滥用
lan-allowed-ips:
  - 127.0.0.0/8
  - 10.0.0.0/8
  - 172.16.0.0/12
  - 192.168.0.0/16
  - 100.64.0.0/10
log-level: info
# 路由器侧看不到局域网终端进程，关闭进程匹配节省 CPU (YAML 1.1 须加引号)
find-process-mode: "off"
# 部署后如仅在局域网管理，建议改为路由器 LAN IP (如 192.168.1.1:9090) 避免监听在校园网 WAN 口
external-controller: 0.0.0.0:9090
# 必须替换为高强度随机密码，切勿将 9090 暴露到公网
secret: "CHANGE_ME_TO_A_LONG_RANDOM_SECRET"
# OpenClash 必设: UCI router_self_proxy=0，避免路由器本机校园网自动登录脚本与系统流量被透明代理。
"""

BACKNODE_LISTENERS = """
# ========================
# 校园网出口节点 Listener (VLESS + WebSocket + Cloudflare Tunnel)
# ========================
# 仅监听本机 127.0.0.1:10443，由前端 Cloudflare Tunnel (tunnel.example.com:443) 终止 TLS 并转发。
# 警告: Mihomo 会将任意非 UUID 字符串通过 UUIDv5 映射为有效用户 ID 而不会报错；
# 部署前务必把 YOUR_VLESS_UUID_PLACEHOLDER 替换为高强度随机 UUIDv4！
# 入站流量经 sub-rules.backnode-egress 拒绝访问路由器回环/LAN 后走直连出校园网 WAN。
listeners:
  - name: vless-ws-in
    type: vless
    listen: 127.0.0.1
    port: 10443
    rule: backnode-egress
    users:
      - uuid: "YOUR_VLESS_UUID_PLACEHOLDER"
    ws-path: "/"
    allow-insecure: true
"""

BACKNODE_SUB_RULES = """\
# ========================
# 出口节点专用子规则 (防止通过隧道访问路由器本机与 LAN 内网)
# ========================
sub-rules:
  backnode-egress:
    - DOMAIN,localhost,拒绝
    - RULE-SET,Private / Domain,拒绝
    - IP-CIDR,0.0.0.0/8,拒绝
    - IP-CIDR,127.0.0.0/8,拒绝
    - IP-CIDR,169.254.0.0/16,拒绝
    - IP-CIDR,192.168.0.0/16,拒绝
    - IP-CIDR6,::/128,拒绝
    - IP-CIDR6,::1/128,拒绝
    - IP-CIDR6,::ffff:0:0/96,拒绝
    - IP-CIDR6,fc00::/7,拒绝
    - IP-CIDR6,fe80::/10,拒绝
    # 风险提示: 若路由器自身 LAN 不在 192.168.0.0/16，或路由器校园网 WAN 口 IP 位于 10.x / 172.16.x，
    # 请把路由器自身 LAN 网段与 WAN IP (/32) 加入拒绝规则，防止隧道访问路由器本机 9090/7874/LuCI/SSH:
    # - IP-CIDR,<路由器LAN网段>/24,拒绝
    # - IP-CIDR,<路由器WAN_IP>/32,拒绝
    # 默认保留 10.0.0.0/8、172.16.0.0/12、100.64.0.0/10 放行，以支持访问校园网内部私网服务；
    # 推荐进阶写法: 先精确放行校内业务子网 (如 - IP-CIDR,10.x.0.0/16,直连)，再取消下面三行注释拒绝其余私网:
    # - IP-CIDR,10.0.0.0/8,拒绝
    # - IP-CIDR,172.16.0.0/12,拒绝
    # - IP-CIDR,100.64.0.0/10,拒绝
    - MATCH,直连

"""

PRIVATE_IPV6_RULES = """\
  - IP-CIDR6,::1/128,直连,no-resolve
  - IP-CIDR6,fc00::/7,直连,no-resolve
  - IP-CIDR6,fe80::/10,直连,no-resolve
"""

CLAUDE_IPV6_RULES = "  - IP-CIDR6,2607:6bc0::/32,Claude,no-resolve\n"


def _yaml_double_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_region_anchors() -> str:
    lines = []
    for _, key, pattern in REGIONS:
        lines.append(f"  filter-{key}: &filter-{key} {_yaml_double_quote(pattern)}")
    # Mihomo exclude-filter separates multiple regexes with backtick (`)
    exclude_expr = "`".join([r"^(直连|拒绝)$"] + [pattern for _, _, pattern in REGIONS])
    lines.append(f"  exclude-regions: &exclude-regions {_yaml_double_quote(exclude_expr)}")
    return "\n".join(lines)


def build_region_groups() -> str:
    blocks = []
    for label, key, _ in REGIONS:
        blocks.append(
            f"  # {label}组\n"
            f"  - name: {label}-故转\n"
            f"    <<: *fallback\n"
            f"    proxies: [{label}-手动, {label}-自动]\n"
            f"  - name: {label}-手动\n"
            f"    type: select\n"
            f"    include-all: true\n"
            f"    empty-fallback: REJECT\n"
            f"    filter: *filter-{key}\n"
            f"  - name: {label}-自动\n"
            f"    <<: *url-test\n"
            f"    filter: *filter-{key}\n"
        )
    blocks.append(
        "  # 其他组(排除以上地区及内置直连/拒绝)\n"
        "  - name: 其他-故转\n"
        "    <<: *fallback\n"
        "    proxies: [其他-手动, 其他-自动]\n"
        "  - name: 其他-手动\n"
        "    type: select\n"
        "    include-all: true\n"
        "    empty-fallback: REJECT\n"
        "    exclude-filter: *exclude-regions\n"
        "  - name: 其他-自动\n"
        "    <<: *url-test\n"
        "    exclude-filter: *exclude-regions\n"
    )
    return "\n".join(blocks)


VARIANTS = {
    "clash-mi-detail.yaml": {
        "__MODE_TOP__": "",
        "__TITLE__": "Clash-Mi 通用细化分流配置 (手机 / 桌面客户端)",
        "__EXTRA_TODO__": "",
        "__PORTS_AND_SECURITY__": GENERAL_PORTS_AND_SECURITY,
        "__LISTENERS__": "",
        "__DNS_LISTEN__": "127.0.0.1:7874",
        "__IPV6__": "true",
        "__TUN_COMMENT__": (
            "# Clash Mi 等客户端按自身界面管理 TUN；单独运行 mihomo 内核时 "
            "auto-route: false 不会接管系统路由。"
        ),
        "__PRIVATE_IPV6_RULES__": PRIVATE_IPV6_RULES,
        "__CLAUDE_IPV6_RULES__": CLAUDE_IPV6_RULES,
        "__SUB_RULES__": "",
    },
    "openclash.yaml": {
        "__MODE_TOP__": (
            "mode: rule\n"
            "# 保持 mode 位于文件开头，兼容仅检查前 1000 字节的 OpenClash 上传校验。\n\n"
        ),
        "__TITLE__": "OpenClash 路由器日常细化分流配置 (无出口节点)",
        "__EXTRA_TODO__": "\n#   3. OpenClash 中设置 router_self_proxy=0 并关闭“DNS 覆写 / 追加 WAN DNS”。",
        "__PORTS_AND_SECURITY__": OPENCLASH_PORTS_AND_SECURITY,
        "__LISTENERS__": "",
        "__DNS_LISTEN__": "0.0.0.0:7874",
        "__IPV6__": "false",
        "__TUN_COMMENT__": "# OpenClash 按自身“运行模式”(兼容 / TUN / 混合)管理 TUN，请在 OpenClash 界面切换。",
        "__PRIVATE_IPV6_RULES__": "",
        "__CLAUDE_IPV6_RULES__": "",
        "__SUB_RULES__": "",
    },
    "openclash-backnode.yaml": {
        "__MODE_TOP__": (
            "mode: rule\n"
            "# 保持 mode 位于文件开头，兼容仅检查前 1000 字节的 OpenClash 上传校验。\n\n"
        ),
        "__TITLE__": "OpenClash 路由器校园网出口节点配置 (含 VLESS/WS Listener)",
        "__EXTRA_TODO__": (
            "\n#   3. 将 listeners 中的 YOUR_VLESS_UUID_PLACEHOLDER 替换为真实随机 UUIDv4。"
            "\n#   4. OpenClash 中设置 router_self_proxy=0 并关闭“DNS 覆写 / 追加 WAN DNS”。"
        ),
        "__PORTS_AND_SECURITY__": OPENCLASH_PORTS_AND_SECURITY,
        "__LISTENERS__": BACKNODE_LISTENERS,
        "__DNS_LISTEN__": "0.0.0.0:7874",
        "__IPV6__": "false",
        "__TUN_COMMENT__": "# OpenClash 按自身“运行模式”(兼容 / TUN / 混合)管理 TUN，请在 OpenClash 界面切换。",
        "__PRIVATE_IPV6_RULES__": "",
        "__CLAUDE_IPV6_RULES__": "",
        "__SUB_RULES__": BACKNODE_SUB_RULES,
    },
}


def render(filename: str, mirror: str) -> str:
    with open(TEMPLATE_PATH, "r", encoding="utf-8") as fh:
        content = fh.read()
    tokens = dict(VARIANTS[filename])
    tokens["__FILENAME__"] = filename
    tokens["__MIRROR__"] = mirror.rstrip("/")
    tokens["__REGION_FILTER_ANCHORS__"] = build_region_anchors()
    tokens["__REGION_GROUPS__"] = build_region_groups()
    for key, value in tokens.items():
        content = content.replace(key, value)
    if "__" in content:
        for line in content.splitlines():
            for word in line.split():
                if word.startswith("__") and word.endswith("__"):
                    raise RuntimeError(f"Unreplaced template token {word} in {filename}")
    return content


def resolve_mirror(spec: str) -> str:
    if spec == "primary":
        return PRIMARY_MIRROR
    if spec == "backup":
        return BACKUP_MIRROR
    if spec.startswith(("https://", "http://")):
        return spec.rstrip("/")
    raise SystemExit(f"Unsupported mirror: {spec!r} (use 'primary', 'backup', or an https:// URL)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="Fail if committed configs differ from generated output")
    ap.add_argument("--mirror", default="primary", help="Mirror preset ('primary'|'backup') or URL prefix")
    args = ap.parse_args()

    mirror = resolve_mirror(args.mirror)
    drifted = []
    for filename in VARIANTS:
        expected = render(filename, mirror)
        target = os.path.join(REPO, filename)
        if args.check:
            current = open(target, "r", encoding="utf-8").read() if os.path.exists(target) else None
            if current != expected:
                drifted.append(filename)
                print(f"[drift ] {filename} is out of sync with templates/base.yaml")
            else:
                print(f"[ok    ] {filename}")
        else:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(expected)
            print(f"[wrote ] {filename} ({len(expected.splitlines())} lines)")

    if drifted:
        print("\nRun `python3 scripts/build_configs.py` to regenerate.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
