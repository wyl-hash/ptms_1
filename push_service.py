# -*- coding: utf-8 -*-
"""Web Push 支持：VAPID 密钥管理 + 发送通知。

设计要点：
- 密钥优先从环境变量读取（部署时注入），这样服务重启后手机上的订阅不会失效；
- 没有环境变量时自动生成并保存到 data/ 目录，方便本地开发；
- 发送依赖 pywebpush，未安装时不影响应用主流程（应用内弹窗提醒仍然可用）。
"""

import base64
import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

_keys = None


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _generate():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    public_raw = key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return private_pem, _b64url(public_raw)


def get_keys():
    """返回 (private_pem, public_base64url)。"""
    global _keys
    if _keys is not None:
        return _keys

    private = os.environ.get("PTMS_VAPID_PRIVATE_KEY")
    public = os.environ.get("PTMS_VAPID_PUBLIC_KEY")
    if private and public:
        _keys = (private.replace("\\n", "\n"), public.strip())
        return _keys

    os.makedirs(DATA_DIR, exist_ok=True)
    pem_path = os.path.join(DATA_DIR, "vapid_private.pem")
    pub_path = os.path.join(DATA_DIR, "vapid_public.txt")
    if os.path.exists(pem_path) and os.path.exists(pub_path):
        with open(pem_path, "r", encoding="utf-8") as f:
            private = f.read()
        with open(pub_path, "r", encoding="utf-8") as f:
            public = f.read().strip()
        if private and public:
            _keys = (private, public)
            return _keys

    private, public = _generate()
    with open(pem_path, "w", encoding="utf-8") as f:
        f.write(private)
    with open(pub_path, "w", encoding="utf-8") as f:
        f.write(public)
    _keys = (private, public)
    return _keys


def send(subscription, payload, vapid_sub):
    """给一个订阅发送推送。

    参数 subscription: {"endpoint": ..., "p256dh": ..., "auth": ...}
    返回 (是否成功, 失败原因/状态码)
    """
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return False, "pywebpush 未安装"

    private, _ = get_keys()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription["endpoint"],
                "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
            },
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=private,
            vapid_claims={"sub": vapid_sub},
            timeout=15,
        )
        return True, None
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return False, status if status else str(exc)
    except Exception as exc:  # noqa: BLE001 - 推送失败不能拖垮主流程
        return False, str(exc)
