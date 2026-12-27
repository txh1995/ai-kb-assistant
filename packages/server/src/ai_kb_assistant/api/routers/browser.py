"""浏览器操控路由：根据任务与页面快照生成可执行的分步动作计划。"""

import json
import re
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Depends, status
from sqlmodel import Session as DBSession

from ...config import Settings, get_settings
from ...core.llm import chat_endpoint
from ...core.settings import load_settings
from ...db.session import get_session
from ...schemas import BrowserElement, BrowserPlanRead, BrowserPlanRequest, BrowserStep
from ..deps import verify_api_token
from ..errors import api_error

router = APIRouter(prefix="/browser", tags=["browser"], dependencies=[Depends(verify_api_token)])

PLAN_TIMEOUT = 60
MAX_PROMPT_TEXT = 2500
MAX_PROMPT_ELEMENTS = 60
MAX_STEPS = 10
ALLOWED_ACTIONS = {
    "click",
    "input",
    "select",
    "hover",
    "press",
    "scroll",
    "navigate",
    "back",
    "wait",
    "extract",
}


def _filter_unknown_steps(data: dict[str, Any]) -> int:
    """过滤模型输出的未知动作，避免单个不支持动作导致整份计划解析失败。"""
    raw_steps = data.get("steps")
    if raw_steps is None:
        data["steps"] = []
        return 0
    if not isinstance(raw_steps, list):
        data["steps"] = []
        return 1
    kept: list[dict[str, Any]] = []
    dropped = 0
    for item in raw_steps:
        if not isinstance(item, dict):
            dropped += 1
            continue
        action = str(item.get("action") or "").strip().lower()
        if action not in ALLOWED_ACTIONS:
            dropped += 1
            continue
        item["action"] = action
        kept.append(item)
    data["steps"] = kept
    return dropped

_SENSITIVE_KEYWORDS = (
    "支付",
    "付款",
    "转账",
    "购买",
    "下单",
    "提交",
    "删除",
    "清空",
    "发送",
    "确认",
    "登录",
    "注册",
    "注销",
    "保存",
    "修改密码",
    "取消订单",
    "同意",
    "授权",
)


def _complete(url: str, headers: dict[str, str], payload: dict[str, Any]) -> str:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=PLAN_TIMEOUT) as response:
        body = json.loads(response.read().decode("utf-8"))
    if "content" in body and isinstance(body.get("content"), list):
        return "".join(
            str(block.get("text", ""))
            for block in body["content"]
            if isinstance(block, dict) and block.get("type") == "text"
        ).strip()
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        return str(message.get("content", "")).strip()
    message = body.get("message", {})
    return str(message.get("content", "")).strip()


def _extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型未返回 JSON")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型返回结构不正确")
    return data


def _mark_sensitive(step: BrowserStep, element_text: str) -> None:
    if step.sensitive:
        return
    combined = " ".join(filter(None, [step.reason, step.text, step.value, step.url, element_text]))
    if any(keyword in combined for keyword in _SENSITIVE_KEYWORDS):
        step.sensitive = True


def _supports_json_mode(base_url: str) -> bool:
    lowered = base_url.lower()
    return any(
        host in lowered
        for host in (
            "api.openai.com",
            "api.deepseek.com",
            "dashscope.aliyuncs.com",
            "api.moonshot.cn",
            "open.bigmodel.cn",
            "ark.cn-beijing.volces.com",
            "api.x.ai",
            "api.mistral.ai",
            "openrouter.ai",
            "api.minimax.cn",
            "api.minimax.io",
            "api.hunyuan.cloud.tencent.com",
        )
    )


def _element_line(item: BrowserElement) -> str:
    label = item.text or item.type or ""
    flags: list[str] = []
    if item.checked is True:
        flags.append("已勾选")
    elif item.checked is False:
        flags.append("未勾选")
    if item.selected:
        flags.append(f"当前值={item.selected}")
    if item.expanded:
        flags.append("已展开")
    if item.disabled:
        flags.append("已禁用")
    state = f" [{'/'.join(flags)}]" if flags else ""
    href = f" href={item.href}" if item.href else ""
    return f"[{item.index}] <{item.tag}> {label}{state}{href}"


def _build_prompt(payload: BrowserPlanRequest) -> tuple[str, str]:
    page = payload.page
    elements = page.elements[:MAX_PROMPT_ELEMENTS]
    lines = [_element_line(item) for item in elements]
    system = (
        "你是浏览器操作规划助手。根据用户任务和当前页面快照，把任务拆解成按顺序执行的浏览器动作。\n"
        "只输出一个 JSON 对象，不要输出 markdown 或解释文字，格式：\n"
        '{"summary":"一句话说明计划","steps":[{"action":"click|input|select|hover|press|scroll|navigate|back|wait|extract",'
        '"target":"快照元素编号或CSS选择器","text":"输入框定位文字/下拉框定位/按键目标/滚动方向/等待毫秒/提取说明",'
        '"value":"input 要填入的内容、select 选项文字、press 按键名","url":"完整地址","reason":"这一步做什么","sensitive":false}]}\n'
        "规则：\n"
        "1. 优先使用页面快照中的元素编号作为 target，click 和 input 必须给出 target；input 的输入内容放在 value 字段，select 的选项放在 value，press 的按键放在 value（如 Enter、Tab、Escape）。\n"
        "2. 只能使用列出的动作；不要编造页面上不存在的元素。\n"
        "3. 涉及支付、付款、提交、删除、发送、确认、登录注册、授权等敏感操作，sensitive 必须为 true。\n"
        f"4. 步骤不超过 {MAX_STEPS} 步，尽量精简；无法完成时 steps 返回空数组，并在 summary 里说明原因。\n"
        "5. 用户要求总结或读取页面信息时，使用 extract 动作。\n"
        "6. 元素后的 [已勾选]/[未勾选]/[当前值=…]/[已展开]/[已禁用] 是当前状态；操作前先核对状态，已勾选的复选框不要重复点击，已禁用元素不要点击。"
    )
    user = (
        f"用户任务：{payload.task}\n\n"
        f"当前页面：{page.title}\nURL：{page.url}\n"
        f"页面文本摘要：{page.text[:MAX_PROMPT_TEXT]}\n\n"
        "可交互元素：\n" + ("\n".join(lines) or "（无）")
    )
    return system, user


@router.post("/plan", response_model=BrowserPlanRead)
def plan_browser_task(
    payload: BrowserPlanRequest,
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> BrowserPlanRead:
    """根据自然语言任务和页面快照生成浏览器操作步骤，敏感步骤打上确认标记。"""
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers
    chosen = next((p for p in providers if p.model == payload.model), None) if payload.model else None
    if chosen is None and payload.provider:
        chosen = next((p for p in providers if p.type == payload.provider), None)
    if chosen is None and providers:
        chosen = providers[0]
    if chosen is None:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "BROWSER_PLAN_UNAVAILABLE",
            "未配置可用的模型接入，请先在设置页完成模型配置",
        )
    # 以实际匹配到的厂商模型为准，避免把旧模型名发到不兼容的厂商
    model = chosen.model or settings.model.model
    base_url = chosen.baseUrl.rstrip("/")
    api_key = chosen.apiKey or (config.official_api_key if chosen.type == "official" else "ollama")
    if not base_url or (chosen.type == "official" and not api_key):
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "BROWSER_PLAN_UNAVAILABLE",
            "未配置可用的模型接入，请先在设置页完成模型配置",
        )
    system, user = _build_prompt(payload)
    url, headers, anthropic = chat_endpoint(base_url, api_key)
    upstream: dict[str, Any] = (
        {
            "model": model,
            "max_tokens": 4096,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if anthropic
        else {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
    )
    if not anthropic and _supports_json_mode(base_url):
        upstream["response_format"] = {"type": "json_object"}
    try:
        try:
            content = _complete(url, headers, upstream)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 422) and "response_format" in upstream:
                upstream.pop("response_format", None)
                content = _complete(url, headers, upstream)
            else:
                raise
        data = _extract_json(content)
        dropped = _filter_unknown_steps(data)
        plan = BrowserPlanRead.model_validate(data)
        if dropped and plan.summary:
            plan.summary = f"{plan.summary}（已跳过 {dropped} 个不支持的操作）"
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        reason = raw[:200]
        try:
            body = json.loads(raw)
            error = body.get("error") if isinstance(body, dict) else None
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                reason = error["message"][:160]
            elif isinstance(body, dict) and isinstance(body.get("message"), str):
                reason = body["message"][:160]
        except ValueError:
            pass
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "BROWSER_PLAN_UNAVAILABLE",
            f"模型调用失败（HTTP {exc.code}）：{reason or '请检查模型接入配置'}",
            raw[:400],
        ) from exc
    except urllib.error.URLError as exc:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "BROWSER_PLAN_UNAVAILABLE",
            f"模型调用失败，请检查模型服务是否可用：{exc.reason}",
        ) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "BROWSER_PLAN_UNAVAILABLE",
            "模型返回的操作步骤无法解析，请重试或调整任务描述",
        ) from exc

    elements_by_index = {str(item.index): item.text for item in payload.page.elements}
    plan.steps = plan.steps[:MAX_STEPS]
    for step in plan.steps:
        _mark_sensitive(step, elements_by_index.get(step.target or "", ""))
    if not plan.summary and not plan.steps:
        plan.summary = (
            "模型返回的操作均不受支持，请换一种描述后重试"
            if dropped
            else "模型未能规划出可执行的浏览器操作，请补充更具体的任务描述"
        )
    return plan
