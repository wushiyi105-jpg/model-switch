"""Explicitly confirmed execution of the selected routing target.

The selected model is the route decision under test. A failure is recorded as a
failure; it never silently switches to the fallback model. The user must preview
the fallback as a new request and confirm it separately.
"""
from __future__ import annotations

import time
from typing import Any

from . import domain, model
from .ports import ModelGatewayPort

ROUTE_SYSTEM = "你是 Model Switch 路由执行的目标模型。请直接处理用户输入，不要假装调用其他模型。"
MAX_INPUT = 20_000


class RouteError(ValueError):
    pass


def _target(item: dict[str, Any], requested: str) -> tuple[str, bool]:
    result = item["result"]
    selected = str(result.get("selected") or "")
    fallback = str(result.get("fallback") or "")
    if result.get("status") != "approved":
        raise RouteError("先采用这条路由，才能执行路由请求")
    if not selected:
        raise RouteError("没有可用候选，不能执行路由请求")
    target = requested.strip() or selected
    allowed = {name for name in (selected, fallback) if name}
    if target not in allowed:
        raise RouteError("只能执行主选或备选模型")
    return target, target != selected


def preview(store: Any, item: dict[str, Any], form: dict[str, Any] | None = None) -> dict[str, Any]:
    form = form or {}
    target, used_fallback = _target(item, str(form.get("model_name", "")))
    input_text = str(form.get("input_text", "")).strip()
    if not input_text:
        raise RouteError("路由请求输入不能为空")
    if len(input_text) > MAX_INPUT:
        raise RouteError(f"路由请求输入不能超过 {MAX_INPUT} 字")
    ctx = store.config_context()
    if ctx["settings"]["mode"] != "byok":
        raise RouteError("路由执行需要先配置 BYOK OpenAI 兼容端点；本地规则不会冒充模型调用")
    messages = [
        {"role": "system", "content": ROUTE_SYSTEM},
        {"role": "user", "content": input_text},
    ]
    endpoint = model.endpoint(ctx["settings"]["base_url"])
    request = {
        "endpoint": endpoint,
        "model": target,
        "messages": messages,
        "max_tokens": int(ctx["settings"]["max_output_tokens"]),
        "timeout": int(ctx["settings"]["timeout_seconds"]),
    }
    result = item["result"]
    preview_text = (
        f"路由执行：{result.get('topic', '')}\n"
        f"策略：{item['id']} · 版本 {item.get('version', 0)}\n"
        f"目的地：{endpoint} · {target}\n"
        f"角色：{'备选（用户明确选择）' if used_fallback else '主选'}\n"
        f"输入：{len(input_text)} 字 · 输出上限 {request['max_tokens']} tokens\n"
        "确认前不会发送。失败只记录为失败，不会自动切换模型。"
    )
    pending = store.create_pending(
        record_id=item["id"],
        capability="route",
        payload={"input_text": input_text, "requested_model": target, "used_fallback": used_fallback},
        messages=messages,
        preview=preview_text,
        request=request,
        request_digest=domain.digest(domain.snapshot(result)),
        config_digest=ctx["config_digest"],
        send_digest=domain.digest(messages),
        request_snapshot=domain.snapshot(result),
        config_snapshot=ctx["config_snapshot"],
        record_version=int(item["version"]),
        context_digest=domain.context_digest(store.context_records()),
    )
    return {"kind": "pending", "pending": pending}


def confirm(
    store: Any,
    pending_id: str,
    item: dict[str, Any],
    gateway: ModelGatewayPort | None = None,
) -> dict[str, Any]:
    pending = store.get_pending(pending_id, item["id"])
    if not pending:
        raise RouteError("待确认路由请求不存在")
    if pending["status"] == "completed":
        return store.recover_confirmation(pending_id, item["id"])
    if pending["status"] != "pending":
        raise RouteError("待确认路由请求已处理，请刷新")
    claimed = store.claim_pending(
        pending_id,
        item["id"],
        request_digest=pending["request_digest"],
        config_digest=pending["config_digest"],
        send_digest=domain.digest(pending["messages"]),
        record_version=pending["record_version"],
    )
    request = claimed["request_json"]
    target = str(request["model"])
    used_fallback = bool(claimed["payload"].get("used_fallback"))
    started = time.monotonic()
    try:
        if gateway is None:
            result = model.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=target,
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        else:
            result = gateway.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=target,
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        output = {
            "status": "succeeded",
            "content": result.content[:20_000],
            "requested_model": target,
            "response_model": result.response_model or "",
            "actual_model": result.actual_model,
            "actual_model_source": "response" if result.response_model else "unavailable",
            "used_fallback": used_fallback,
            "endpoint": request["endpoint"],
        }
        run = store.finish_pending(
            claimed,
            output,
            model=result.actual_model,
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            input_data={"payload": claimed["payload"], "request": request},
            status="succeeded",
            requested_model=target,
            response_model=result.response_model or "",
            used_fallback=used_fallback,
        )
        return {"kind": "run", "run": run}
    except Exception as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            run = store.finish_route_failure(
                claimed,
                error=str(exc),
                latency_ms=latency_ms,
                requested_model=target,
                used_fallback=used_fallback,
            )
        except Exception:
            raise
        return {"kind": "run", "run": run}
