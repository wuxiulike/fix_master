from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from typing import Any


MODEL = "deepseek-v4-flash-vision-exp"
ENDPOINT = "https://api.deepseek.com/chat/completions"
MAX_API_RESPONSE_BYTES = 4 * 1024 * 1024


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Any,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def post_json(
    headers: dict[str, str],
    body: dict[str, object],
    opener: Any = None,
) -> dict[str, object]:
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    transport = opener or urllib.request.build_opener(NoRedirectHandler())
    with transport.open(request, timeout=120) as response:
        raw = response.read(MAX_API_RESPONSE_BYTES + 1)
    if len(raw) > MAX_API_RESPONSE_BYTES:
        raise ValueError("视觉 API 响应过大")
    result: Any = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("视觉 API 响应必须是 JSON 对象")
    return result


class VisionClient:
    def __init__(
        self,
        api_key: str,
        transport: Callable[
            [dict[str, str], dict[str, object]], dict[str, object]
        ] = post_json,
    ) -> None:
        self.api_key = api_key
        self.transport = transport

    def analyze(self, prompt: str, data_url: str) -> dict[str, object]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, object] = {
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "你只分析屏幕并输出 JSON，不执行工具。",
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": data_url, "detail": "original"},
                        },
                    ],
                },
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        response = self.transport(headers, body)
        choices = response["choices"]
        content = choices[0]["message"]["content"]  # type: ignore[index]
        result: Any = json.loads(content)  # type: ignore[arg-type]
        if not isinstance(result, dict):
            raise ValueError("视觉模型响应必须是 JSON 对象")
        return result

    def verify(self, expected_change: str, data_url: str) -> dict[str, object]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, object] = {
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你只判断给定预期变化是否已经出现在屏幕上。"
                        "只输出 achieved、confidence、evidence 三个 JSON 字段，"
                        "不得提出动作。"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": f"需要验证的预期变化：{expected_change}",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": data_url, "detail": "original"},
                        },
                    ],
                },
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        response = self.transport(headers, body)
        choices = response["choices"]
        content = choices[0]["message"]["content"]  # type: ignore[index]
        result: Any = json.loads(content)  # type: ignore[arg-type]
        if not isinstance(result, dict) or set(result) != {
            "achieved",
            "confidence",
            "evidence",
        }:
            raise ValueError("视觉复核响应字段无效")
        confidence = result["confidence"]
        if (
            not isinstance(result["achieved"], bool)
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
            or not isinstance(result["evidence"], list)
            or any(not isinstance(item, str) for item in result["evidence"])
        ):
            raise ValueError("视觉复核响应内容无效")
        return result
