"""Shared constants for clash-mi-rules build and validation scripts."""
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PRIMARY_MIRROR = "https://gh-proxy.com"
BACKUP_MIRROR = "https://ghproxy.freeapp.tech"
MIRROR_PREFIXES = (
    PRIMARY_MIRROR + "/",
    BACKUP_MIRROR + "/",
)

EXPECTED_CONFIGS = (
    "clash-mi-detail.yaml",
    "openclash.yaml",
    "openclash-backnode.yaml",
)

REFERENCE_CONFIG = "clash-mi-detail.yaml"
ROUTER_CONFIGS = ("openclash.yaml", "openclash-backnode.yaml")

SECRET_PLACEHOLDER = "CHANGE_ME_TO_A_LONG_RANDOM_SECRET"
VLESS_UUID_PLACEHOLDER = "YOUR_VLESS_UUID_PLACEHOLDER"
DEPLOYMENT_PLACEHOLDERS = (
    "机场A订阅地址",
    "机场B订阅地址",
    VLESS_UUID_PLACEHOLDER,
)

USER_AGENT = "clash-mi-rules-ci/1.0 (+https://github.com/chiheiyip/clash-mi-rules)"
