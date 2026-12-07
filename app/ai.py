from __future__ import annotations

import json
from typing import Any

from . import domain, model
from .ports import ModelGatewayPort


class AIError(ValueError):
    pass


SYSTEM_PROMPT = (
    "你是 Model Switch 的模型路由决策者。你要在程序已校验过硬约束的候选模型里，"
    "根据用户任务、成本、延迟、上下文窗口与质量分，选择主选、备选和升级模型。"
    "不得编造模型名、价格或路由结论；只能从给定候选里选择。"
    "任何需要联网的调用都必须由用户在预览后逐次确认。"
    "只输出一个 JSON 对象，不要 Markdown 代码围栏。"
)

SCHEMAS = {
    "judge": '{"verdict":"usable|needs_tuning|blocked","risk":"low|medium|high",'
    '"selected":"候选模型名","fallback":"另一个候选模型名","escalation":"候选模型名或空",'
    '"rationale":"为什么这样选","confidence":0.0,'
    '"findings":[{"qid":"模型名","finding":"..."}],"missing":[],"next_action":"..."}',
    "explain": '{"title":"...","body":"...","citations":["模型名"],"uncertainties":["..."]}',
    "generate": '{"title":"...","body":"...","suggestions":[{"qid":"模型名","suggestion":"..."}],"editable":true}',
    "observe": '{"action":"list_excluded|model_detail|cost_compare|finish","args":{},"reason":"..."}',
}


def _context(item: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    result = item["result"]
    return {
        "policy_id": item["id"],
        "topic": result.get("topic"),
        "task_type": result.get("task_type"),
        "budget": result.get("budget"),
        "latency_sla": result.get("latency_sla"),
        "context_tokens": result.get("context_tokens"),
        "quality_floor": result.get("quality_floor"),
        "selected": result.get("selected"),
        "fallback": result.get("fallback"),
        "escalation": result.get("escalation"),
        "status": result.get("status"),
        "candidates": result.get("candidates", []),
        "excluded": result.get("excluded", []),
        "checks": result.get("checks", []),
        "policies": domain.policy_context(records),
    }


def _messages(
    capability: str,
    item: dict[str, Any],
    payload: dict[str, Any],
    records: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    context = _context(item, records)
    if capability == "judge":
        prompt = {
            "task": "在硬约束候选内决定最终路由",
            "context": context,
            "user_input": payload or {},
            "rules": [
                "只能从 candidates 中选择 selected、fallback、escalation",
                "selected 必填；候选多于一个时 fallback 必填；escalation 可为空",
                "规则草稿的 selected/fallback 只是建议，可以改选更合适的候选",
                "不得选择 excluded 中的模型，也不得编造模型",
                "rationale 说明在质量、成本、延迟之间的取舍",
            ],
        }
    elif capability == "observe":
        prompt = {
            "task": "选择下一步路由检查动作",
            "context": context,
            "user_input": payload or {},
            "history": history or [],
            "tools": domain.TOOL_SPECS,
            "rules": [
                "只能选择已登记工具",
                "先看淘汰原因，再比成本；信息足够就 finish",
                "每次只选一个动作，最多 4 步",
            ],
        }
    else:
        prompt = {"task": capability, "context": context, "user_input": payload or {}}
    return [
        {"role": "system", "content": SYSTEM_PROMPT + "\n输出 schema：" + SCHEMAS[capability]},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False, sort_keys=True)},
    ]


def _request(messages: list[dict[str, str]], ctx: dict[str, Any]) -> dict[str, Any]:
    return {
        "endpoint": model.endpoint(ctx["settings"]["base_url"]),
        "model": ctx["settings"]["model_name"],
        "messages": messages,
        "max_tokens": int(ctx["settings"]["max_output_tokens"]),
        "timeout": int(ctx["settings"]["timeout_seconds"]),
    }


def _preview(capability: str, item: dict[str, Any], ctx: dict[str, Any], messages: list[dict[str, str]]) -> str:
    return (
        f"能力：{capability}\n"
        f"对象：{item['result'].get('topic', '')} / {item['id']}\n"
        f"目的地：{model.endpoint(ctx['settings']['base_url'])} · {ctx['settings']['model_name']}\n"
        f"消息：{len(messages)} 条 · 输出上限 {ctx['settings']['max_output_tokens']} tokens\n"
        "确认前不会发起网络请求。确认页会展示本次请求摘要与策略版本。"
    )


def _json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise AIError("模型响应中没有 JSON 对象")
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AIError("模型响应 JSON 无法解析") from exc
    if not isinstance(value, dict):
        raise AIError("模型响应必须是 JSON 对象")
    return value


def parse_output(capability: str, text: str) -> dict[str, Any]:
    value = _json_block(text)
    if capability == "judge":
        verdict = str(value.get("verdict", ""))
        risk = str(value.get("risk", ""))
        if verdict not in {"usable", "needs_tuning", "blocked"}:
            raise AIError("judge.verdict 不在允许值内")
        if risk not in {"low", "medium", "high"}:
            raise AIError("judge.risk 不在允许值内")
        selected = str(value.get("selected", "")).strip()
        if not selected:
            raise AIError("judge.selected 不能为空，模型必须选择主选")
        findings = value.get("findings")
        if not isinstance(findings, list):
            raise AIError("judge.findings 必须是数组")
        clean_findings = []
        for item in findings[:20]:
            if not isinstance(item, dict):
                raise AIError("judge.findings 项必须是对象")
            clean_findings.append({"qid": str(item.get("qid", ""))[:40], "finding": str(item.get("finding", ""))[:500]})
        return {
            "verdict": verdict,
            "risk": risk,
            "selected": selected[:60],
            "fallback": str(value.get("fallback", "")).strip()[:60],
            "escalation": str(value.get("escalation", "")).strip()[:60],
            "rationale": str(value.get("rationale", ""))[:800],
            "confidence": max(0.0, min(1.0, float(value.get("confidence") or 0))),
            "findings": clean_findings,
            "missing": [str(item)[:80] for item in (value.get("missing") or [])][:50],
            "next_action": str(value.get("next_action", ""))[:800],
        }
    if capability == "explain":
        return {
            "title": str(value.get("title", ""))[:200],
            "body": str(value.get("body", ""))[:4000],
            "citations": [str(item)[:40] for item in (value.get("citations") or [])][:20],
            "uncertainties": [str(item)[:500] for item in (value.get("uncertainties") or [])][:10],
        }
    if capability == "generate":
        suggestions = value.get("suggestions")
        if not isinstance(suggestions, list):
            raise AIError("generate.suggestions 必须是数组")
        return {
            "title": str(value.get("title", ""))[:200],
            "body": str(value.get("body", ""))[:8000],
            "suggestions": [
                {"qid": str(item.get("qid", ""))[:40], "suggestion": str(item.get("suggestion", ""))[:500]}
                for item in suggestions[:50]
                if isinstance(item, dict)
                and (str(item.get("qid", "")).strip() or str(item.get("suggestion", "")).strip())
            ],
            "editable": True,
        }
    if capability == "observe":
        action = str(value.get("action", ""))
        if action not in {tool["name"] for tool in domain.TOOL_SPECS}:
            raise AIError(f"observe.action 未登记工具：{action}")
        args = value.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise AIError("observe.args 必须是对象")
        return {"action": action, "args": args, "reason": str(value.get("reason", ""))[:800]}
    raise AIError("未知模型能力")


def preview(
    store: Any,
    item: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if capability not in {cap["key"] for cap in domain.CAPABILITIES}:
        raise ValueError("未知模型能力")
    if not item or item.get("kind") != domain.KIND:
        raise ValueError("策略不存在")
    payload = payload or {}
    records = store.context_records()
    ctx = store.config_context()
    if ctx["settings"]["mode"] == "local":
        if capability == "judge":
            raise ValueError("模型路由判断不可用：请先配置 BYOK OpenAI 兼容端点；本地规则只生成硬约束草稿")
        output = domain.local_output(capability, item)
        run = store.save_run(
            item["id"],
            capability,
            {"user_input": payload, "record": domain.snapshot(item["result"])},
            output,
            provider="local",
            model="local",
        )
        return {"kind": "run", "run": run}
    messages = _messages(capability, item, payload, records)
    request = _request(messages, ctx)
    pending = store.create_pending(
        record_id=item["id"],
        capability=capability,
        payload=payload,
        messages=messages,
        preview=_preview(capability, item, ctx, messages),
        request=request,
        request_digest=domain.digest(domain.snapshot(item["result"])),
        config_digest=ctx["config_digest"],
        send_digest=domain.digest(messages),
        request_snapshot=domain.snapshot(item["result"]),
        config_snapshot=ctx["config_snapshot"],
        record_version=int(item["version"]),
        context_digest=domain.context_digest(records),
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
        raise ValueError("待确认请求不存在")
    if pending["status"] == "completed":
        return store.recover_confirmation(pending_id, item["id"])
    if pending["status"] != "pending":
        raise ValueError("待确认请求已处理，请刷新")
    claimed = store.claim_pending(
        pending_id,
        item["id"],
        request_digest=pending["request_digest"],
        config_digest=pending["config_digest"],
        send_digest=domain.digest(pending["messages"]),
        record_version=pending["record_version"],
    )
    try:
        request = claimed["request_json"]
        if gateway is None:
            result = model.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=request["model"],
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        else:
            result = gateway.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=request["model"],
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        output = parse_output(claimed["capability"], result.content)
        input_data = {
            "payload": claimed["payload"],
            "request": request,
            "step": int(claimed["step"]),
            "tool_history": claimed["tool_history"],
        }
        if claimed["capability"] != "observe":
            record_result = None
            actual_model = result.actual_model
            response_model = result.response_model or ""
            if claimed["capability"] == "judge":
                record_result = domain.apply_model_decision(
                    item["result"],
                    output,
                    decided_by_model=actual_model,
                    decided_by_requested_model=request["model"],
                )
                output["applied_selected"] = record_result["selected"]
                output["applied_fallback"] = record_result["fallback"]
                output["applied_escalation"] = record_result["escalation"]
            run = store.finish_pending(
                claimed,
                output,
                model=actual_model,
                latency_ms=result.latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                input_data=input_data,
                requested_model=request["model"],
                response_model=response_model,
                record_result=record_result,
            )
            return {"kind": "run", "run": run}
        store.assert_claim_current(claimed)
        records = store.context_records()
        tool = output["action"]
        tool_result = domain.run_tool(item, tool, output.get("args") or {})
        history = claimed["tool_history"] + [
            {"tool": tool, "args": output.get("args") or {}, "result": tool_result, "reason": output.get("reason", "")}
        ]
        if tool == "finish":
            final_output = {
                "title": "观察结论",
                "summary": tool_result["summary"],
                "status": tool_result["status"],
                "steps": history,
            }
            run = store.finish_pending(
                claimed,
                final_output,
                model=result.actual_model,
                latency_ms=result.latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                input_data=input_data,
                requested_model=request["model"],
                response_model=result.response_model or "",
            )
            return {"kind": "run", "run": run}
        if len(history) >= 4:
            raise AIError("观察步骤已达 4 步上限，请重新生成")
        ctx = {
            "settings": claimed["settings"],
            "config_snapshot": claimed["config_snapshot"],
            "config_digest": claimed["config_digest"],
        }
        next_messages = _messages("observe", item, claimed["payload"], records, history)
        next_pending = store.finish_pending_and_create_next(
            claimed,
            next_messages=next_messages,
            next_preview=_preview("observe", item, ctx, next_messages),
            next_request=_request(next_messages, ctx),
            next_send_digest=domain.digest(next_messages),
            next_step=int(claimed["step"]) + 1,
            next_tool_history=history,
        )
        return {"kind": "pending", "pending": next_pending, "step": int(claimed["step"]) + 1, "tool": tool}
    except Exception as exc:
        try:
            store.fail_pending(pending_id, str(exc), claimed["claim_token"])
        except Exception:
            pass
        if isinstance(exc, (AIError, ValueError)):
            raise
        raise AIError(str(exc)) from exc
