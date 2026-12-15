"""Bounded DeepSeek chat-completions client for evaluation jobs."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from urllib.parse import urlsplit, urlunsplit

from .run_inputs import RunInputError


def error_message(error):
    """Translate provider billing failures from both HTTP and LangChain clients."""
    current = error
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "status_code", None) == 402 or getattr(current, "code", None) == 402:
            return "DeepSeek 账户余额不足，请充值后重试"
        current = current.__cause__ or current.__context__
    return str(error)


def chat_model():
    """Create a LangChain ChatOpenAI client for the configured DeepSeek endpoint."""
    filename = os.getenv("IVIF_DEEPSEEK_KEY_FILE")
    if not filename:
        raise RunInputError("未配置 IVIF_DEEPSEEK_KEY_FILE")
    key = Path(filename).read_text(encoding="utf-8-sig").strip()
    if not key or any(char.isspace() for char in key):
        raise RunInputError("DeepSeek 密钥文件格式无效")

    endpoint = os.getenv("IVIF_DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions").strip()
    parts = urlsplit(endpoint)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise RunInputError("IVIF_DEEPSEEK_API_URL 必须是有效的 HTTP(S) Chat Completions 地址")
    path = parts.path.rstrip("/")
    if path.endswith("/chat/completions"):
        path = path[:-len("/chat/completions")]
    base_url = urlunsplit((parts.scheme, parts.netloc, path, "", "")).rstrip("/")

    # Do not inherit a machine-local HTTP_PROXY/HTTPS_PROXY. Only the explicit
    # project setting may route source code through a proxy.
    import httpx
    from langchain_openai import ChatOpenAI

    proxy = os.getenv("IVIF_DEEPSEEK_PROXY", "").strip() or None
    http_client = httpx.Client(trust_env=False, proxy=proxy, timeout=75.0)
    return ChatOpenAI(
        model=os.getenv("IVIF_DEEPSEEK_MODEL", "deepseek-flash"),
        api_key=key,
        base_url=base_url,
        temperature=0,
        max_tokens=8192,
        timeout=75.0,
        max_retries=1,
        use_responses_api=False,
        extra_body={"thinking": {"type": "disabled"}},
        http_client=http_client,
    )


def chat(messages, *, tools=None):
    filename = os.getenv("IVIF_DEEPSEEK_KEY_FILE")
    if not filename:
        raise RunInputError("未配置 IVIF_DEEPSEEK_KEY_FILE")
    key = Path(filename).read_text(encoding="utf-8-sig").strip()
    if not key or any(char.isspace() for char in key):
        raise RunInputError("DeepSeek 密钥文件格式无效")
    model = os.getenv("IVIF_DEEPSEEK_MODEL", "deepseek-flash")
    body = {"model": model, "messages": messages, "thinking": {"type": "disabled"},
            "max_tokens": 8192, "temperature": 0}
    if tools:
        body["tools"] = tools
    else:
        body["response_format"] = {"type": "json_object"}
    endpoint = os.getenv("IVIF_DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions")
    request = Request(endpoint,
                      data=json.dumps(body, ensure_ascii=False, allow_nan=False).encode(),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    # Workers often inherit a developer's loopback proxy (for example a tunnel
    # to 127.0.0.1 on a different machine). That proxy is unusable on the
    # server after the SSH session ends. Use a direct connection by default;
    # deployments that require an outbound proxy can set it explicitly.
    proxy = os.getenv("IVIF_DEEPSEEK_PROXY", "").strip()
    proxy_handler = ProxyHandler({"http": proxy, "https": proxy} if proxy else {})
    opener = build_opener(proxy_handler)
    try:
        with opener.open(request, timeout=75) as response:
            result = json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as error:
        if error.code == 402:
            raise RunInputError("DeepSeek 账户余额不足，请充值后重试") from None
        raise RunInputError(f"DeepSeek 返回 HTTP {error.code}") from None
    except URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            detail = "连接超时"
        elif isinstance(reason, ConnectionRefusedError):
            detail = "连接被拒绝"
        elif isinstance(reason, OSError) and getattr(reason, "errno", None) in {101, 110, 111, 113}:
            detail = "网络不可达或连接超时"
        else:
            detail = "网络连接失败"
        proxy_hint = "；如需代理，请设置 IVIF_DEEPSEEK_PROXY" if not proxy else ""
        raise RunInputError(f"DeepSeek {detail}{proxy_hint}") from None
    except (TimeoutError, ValueError):
        raise RunInputError("DeepSeek 响应超时或格式无效") from None
    try:
        choice = result["choices"][0]
        if choice["finish_reason"] not in {"stop", "tool_calls"}:
            raise ValueError
        message = choice["message"]
        return {key: message[key] for key in ("role", "content", "tool_calls") if key in message}, result.get("model", model)
    except (KeyError, IndexError, ValueError, TypeError):
        raise RunInputError("DeepSeek 输出不完整") from None
