# -*- coding: utf-8 -*-
"""煤炉公开接口的匿名只读访问（不登录、不开浏览器、不经 MITM）。

只用于**未登录访客在网页上也能看到**的数据（拍卖出价历史、用户主页、商品页）。
``api.mercari.jp`` 对这类请求只要求带一个 DPoP 证明：用任意一把自己生成的 P-256 密钥
对「方法 + URL + 时刻」签名即可，与账号无关——网页未登录时也是现场生成密钥。
需要登录态的数据仍走浏览器 + MITM，不要往这里加。
"""
from __future__ import annotations

import base64
import json
import time
import uuid
from typing import Any, Dict, Optional

import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

_BASE = "https://api.mercari.jp"
_TIMEOUT = (8, 15)
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class MercariPublicApiError(Exception):
    """``status`` = HTTP 状态码（0 = 网络不通）；``code`` = 煤炉的错误代号（可能为空）。"""

    def __init__(self, message: str, status: int = 0, code: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


_key = ec.generate_private_key(ec.SECP256R1())
_pub = _key.public_key().public_numbers()
_JWK = {
    "crv": "P-256",
    "kty": "EC",
    "x": _b64(_pub.x.to_bytes(32, "big")),
    "y": _b64(_pub.y.to_bytes(32, "big")),
}
_DEVICE_UUID = str(uuid.uuid4())


def _dpop(url: str) -> str:
    header = {"typ": "dpop+jwt", "alg": "ES256", "jwk": _JWK}
    claims = {
        "iat": int(time.time()),
        "jti": str(uuid.uuid4()),
        "htu": url,
        "htm": "GET",
        "uuid": _DEVICE_UUID,
    }
    signing = ".".join(_b64(json.dumps(p, separators=(",", ":")).encode()) for p in (header, claims))
    r, s = decode_dss_signature(_key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
    return f"{signing}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def _error_of(resp: requests.Response) -> MercariPublicApiError:
    message = code = ""
    try:
        err = (resp.json().get("errors") or [{}])[0]
        message, code = str(err.get("message") or ""), str(err.get("code") or "")
    except (ValueError, AttributeError, IndexError, TypeError):
        pass
    return MercariPublicApiError(message or f"HTTP {resp.status_code}", resp.status_code, code)


def public_get(path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """GET 一个公开接口，返回 JSON 对象；非 200 / 网络不通抛 :class:`MercariPublicApiError`。"""
    url = _BASE + path
    try:
        resp = requests.get(
            url,
            params=params,
            headers={
                "DPoP": _dpop(url),
                "X-Platform": "web",
                "Accept": "application/json",
                "User-Agent": _UA,
            },
            timeout=_TIMEOUT,
        )
    except requests.RequestException as e:
        raise MercariPublicApiError(f"无法连接煤炉：{type(e).__name__}") from e
    if resp.status_code != 200:
        raise _error_of(resp)
    try:
        body = resp.json()
    except ValueError as e:
        raise MercariPublicApiError("煤炉返回的不是 JSON", resp.status_code) from e
    if not isinstance(body, dict):
        raise MercariPublicApiError("煤炉返回的格式异常", resp.status_code)
    return body
