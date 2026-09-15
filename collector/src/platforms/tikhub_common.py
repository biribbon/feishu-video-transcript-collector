"""B站、知乎共用的 TikHub 请求与响应校验。"""
import logging
import os
import time

import httpx

logger = logging.getLogger(__name__)


def request(endpoint: str, **params) -> dict:
    key = os.getenv("TIKHUB_API_KEY", "").strip()
    if not key:
        raise RuntimeError("缺少 TIKHUB_API_KEY")
    base = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io").rstrip("/")
    for attempt in range(4):
        try:
            r = httpx.get(base + endpoint, params=params,
                          headers={"Authorization": f"Bearer {key}"}, timeout=60)
            if r.status_code in {408, 429, 500, 502, 503, 504}:
                r.raise_for_status()
            if r.status_code != 200:
                raise RuntimeError(f"TikHub {endpoint} 返回 HTTP {r.status_code}")
            data = r.json()
            for _ in range(3):
                if not isinstance(data, dict):
                    raise RuntimeError("TikHub 响应格式无效")
                if data.get("code") not in (None, 0, 200):
                    raise RuntimeError(f"TikHub 业务错误: {data.get('code')}")
                if "data" not in data:
                    break
                data = data["data"]
            if not isinstance(data, dict) or not data:
                raise RuntimeError("TikHub 未返回详情")
            return data
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == 3:
                raise
            logger.warning("TikHub %s 临时错误，准备重试", endpoint)
            time.sleep((2, 4, 8)[attempt])
    raise RuntimeError("TikHub 重试用尽")
