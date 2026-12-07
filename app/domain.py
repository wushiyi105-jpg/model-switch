from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any

VERSION = "0.2.3"
TITLE = "Model Switch"
TAGLINE = "按能力、成本、延迟与上下文窗口选模型，并把为什么选它留成可回查的路由证据。"
KIND = "route_policy"

CAPABILITIES = [
    {"key": "judge", "label": "模型定路由", "hint": "把硬约束候选交给模型判断，模型选定主选/备选/升级后才生效。"},
    {"key": "explain", "label": "解释", "hint": "把主选、备选、升级模型与淘汰原因讲清楚。"},
    {"key": "generate", "label": "生成", "hint": "生成可编辑的路由策略备忘与逐模型建议。"},
    {"key": "observe", "label": "观察", "hint": "按已登记工具逐步核对候选与成本，再收口。"},
]

FIELDS = [
    {"name": "topic", "label": "路由主题", "type": "text", "required": True, "placeholder": "商品图质检"},
    {"name": "task_type", "label": "任务类型", "type": "text", "required": True, "placeholder": "vision"},
    {"name": "budget", "label": "单次成本上限（USD）", "type": "number", "required": True, "placeholder": "0.02"},
    {"name": "latency_sla", "label": "延迟上限（ms）", "type": "number", "required": True, "placeholder": "3000"},
    {"name": "context_tokens", "label": "最小上下文窗口（tokens）", "type": "number", "required": True, "placeholder": "8192"},
    {"name": "quality_floor", "label": "质量下限（0-100）", "type": "number", "required": True, "placeholder": "70"},
    {
        "name": "models",
        "label": "候选模型（每行：名称 | 能力,能力 | 成本USD | 延迟ms | 上下文tokens | 质量分）",
        "type": "textarea",
        "required": True,
        "placeholder": "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\nsmart-vision | vision | 0.010 | 1500 | 32768 | 88",
    },
]

ACTIONS = [
    {"value": "reroute", "label": "按当前参数重新路由"},
    {"value": "approve", "label": "采用这条路由"},
    {"value": "archive", "label": "归档策略"},
]

STATUS_LABELS = {
    "draft": "待模型判断",
    "routed": "已路由",
    "blocked": "无可用候选",
    "approved": "已采用",
    "archived": "已归档",
}

TOOL_SPECS = [
    {"name": "list_excluded", "description": "列出被淘汰模型及原因", "args": {}},
    {"name": "model_detail", "description": "读取一个候选或淘汰模型的完整参数", "args": {"name": "模型名"}},
    {"name": "cost_compare", "description": "按成本排序候选并给出价差", "args": {}},
    {"name": "finish", "description": "结束观察并给出路由结论", "args": {}},
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "topic",
        "task_type",
        "budget",
        "latency_sla",
        "context_tokens",
        "quality_floor",
        "models",
        "candidates",
        "excluded",
        "selected",
        "fallback",
        "escalation",
        "status",
        "decision_source",
        "model_decision",
    )
    return {key: result.get(key) for key in keys}


def context_digest(items: list[dict[str, Any]]) -> str:
    return digest(
        [
            {"id": item.get("id", ""), "version": int(item.get("version") or 0), "policy": snapshot(item["result"])}
            for item in sorted(items, key=lambda value: value.get("id", ""))
        ]
    )


def policy_context(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(items),
        "policies": [
            {
                "id": item.get("id", ""),
                "version": int(item.get("version") or 0),
                "topic": item["result"].get("topic", ""),
                "task_type": item["result"].get("task_type", ""),
                "selected": item["result"].get("selected", ""),
                "status": item["result"].get("status", ""),
            }
            for item in items[:50]
        ],
        "truncated": len(items) > 50,
    }


def _number(value: Any, label: str, low: float, high: float, *, integer: bool = False) -> float | int:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label}必须是有限数字，不能是 NaN 或无穷大")
    if parsed < low or parsed > high:
        raise ValueError(f"{label}必须在 {low:g} 到 {high:g} 之间")
    return int(parsed) if integer else parsed


def _models(raw: Any) -> list[dict[str, Any]]:
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, line in enumerate(str(raw).splitlines(), start=1):
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) not in {4, 6}:
            raise ValueError(f"第 {line_no} 行模型格式必须是 6 段（兼容旧 4 段）")
        name = parts[0]
        if not name or len(name) > 60:
            raise ValueError(f"第 {line_no} 行模型名不能为空且不超过 60 字")
        if name in seen:
            raise ValueError(f"模型名重复：{name}")
        seen.add(name)
        caps = [cap.strip() for cap in parts[1].split(",") if cap.strip()]
        if not caps:
            raise ValueError(f"第 {line_no} 行至少声明一个能力")
        cost = _number(parts[2], f"第 {line_no} 行成本", 0, 1000)
        latency = _number(parts[3], f"第 {line_no} 行延迟", 1, 600000, integer=True)
        context = _number(parts[4], f"第 {line_no} 行上下文", 512, 2_000_000, integer=True) if len(parts) == 6 else 8192
        quality = _number(parts[5], f"第 {line_no} 行质量", 0, 100, integer=True) if len(parts) == 6 else 70
        if len(models) >= 50:
            raise ValueError("最多 50 个候选模型")
        models.append(
            {
                "name": name,
                "capabilities": caps[:12],
                "cost": round(float(cost), 6),
                "latency": int(latency),
                "context": int(context),
                "quality": int(quality),
            }
        )
    if not models:
        raise ValueError("至少需要一个模型")
    return models


def _reason(model: dict[str, Any], task_type: str, budget: float, sla: int, context: int, floor: int) -> list[str]:
    reasons = []
    if task_type not in model["capabilities"] and "general" not in model["capabilities"]:
        reasons.append(f"缺少 {task_type} 能力")
    if model["cost"] > budget:
        reasons.append(f"成本 ${model['cost']:.6f} 超过上限 ${budget:.6f}")
    if model["latency"] > sla:
        reasons.append(f"延迟 {model['latency']}ms 超过 {sla}ms")
    if model["context"] < context:
        reasons.append(f"上下文 {model['context']} 小于 {context}")
    if model["quality"] < floor:
        reasons.append(f"质量 {model['quality']} 低于 {floor}")
    return reasons


def checks(result: dict[str, Any]) -> list[dict[str, Any]]:
    selected = next((model for model in result.get("models", []) if model["name"] == result.get("selected")), None)
    candidates = result.get("candidates", [])
    excluded = result.get("excluded", [])
    budget = float(result.get("budget") or 0)
    sla = int(result.get("latency_sla") or 0)
    need_context = int(result.get("context_tokens") or 0)
    floor = int(result.get("quality_floor") or 0)
    model_check = {
        "id": "model_decision",
        "label": "模型参与路由决策",
        "ok": result.get("decision_source") == "model",
        "detail": (
            f"由 {(result.get('model_decision') or {}).get('decided_by_model', '模型')} 在硬约束候选内选择"
            if result.get("decision_source") == "model"
            else "规则只生成硬约束草稿，需配置 BYOK 模型判断后才生效"
        ),
    }
    if not selected:
        return [
            {"id": "candidate", "label": "存在满足约束的候选", "ok": False, "detail": "所有模型至少违反一项硬约束"},
            {"id": "fallback", "label": "存在备选模型", "ok": False, "detail": "无候选可用于兜底"},
            model_check,
        ]
    headroom = max(0.0, (budget - float(selected["cost"])) / budget) if budget else 0.0
    gap = 0.0
    if len(candidates) > 1:
        gap = float(candidates[1]["cost"]) - float(selected["cost"])
    return [
        {
            "id": "capability",
            "label": "能力与硬约束",
            "ok": selected["cost"] <= budget and selected["latency"] <= sla and selected["context"] >= need_context,
            "detail": f"{selected['name']} 满足 {result.get('task_type')} / 成本 / 延迟 / 上下文",
        },
        {
            "id": "quality",
            "label": "质量下限",
            "ok": int(selected["quality"]) >= floor,
            "detail": f"质量 {selected['quality']}，下限 {floor}",
        },
        {
            "id": "budget",
            "label": "预算余量",
            "ok": headroom >= 0.15,
            "detail": f"剩余 {headroom:.1%}，建议至少保留 15%",
        },
        {
            "id": "fallback",
            "label": "备选与升级路径",
            "ok": bool(result.get("fallback") or result.get("escalation")),
            "detail": f"备选 {result.get('fallback') or '无'}，升级 {result.get('escalation') or '无'}",
        },
        {
            "id": "gap",
            "label": "与次低价价差",
            "ok": len(candidates) <= 1 or gap >= 0,
            "detail": f"次低价高出 ${gap:.6f}" if len(candidates) > 1 else "只有一条满足约束的候选",
        },
        {
            "id": "excluded",
            "label": "淘汰原因可回查",
            "ok": True,
            "detail": f"{len(excluded)} 个模型被淘汰，原因已记录",
        },
        model_check,
    ]


def create(p: dict[str, Any], existing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    del existing
    topic = str(p.get("topic", "")).strip()
    if not topic or len(topic) > 120:
        raise ValueError("路由主题不能为空且不超过 120 字")
    task_type = str(p.get("task_type", "")).strip()
    if not task_type or len(task_type) > 40 or any(ch.isspace() for ch in task_type):
        raise ValueError("任务类型不能为空、含空格或超过 40 字")
    budget = float(_number(p.get("budget"), "成本上限", 0.000001, 1000))
    sla = int(_number(p.get("latency_sla"), "延迟上限", 50, 600000, integer=True))
    context = int(_number(p.get("context_tokens"), "上下文窗口", 512, 2_000_000, integer=True))
    floor = int(_number(p.get("quality_floor"), "质量下限", 0, 100, integer=True))
    models = _models(p.get("models", ""))
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for model in models:
        reasons = _reason(model, task_type, budget, sla, context, floor)
        if reasons:
            excluded.append({**model, "reasons": reasons})
        else:
            candidates.append(model)
    candidates.sort(key=lambda model: (model["cost"], model["latency"], -model["quality"], model["name"]))
    selected = candidates[0]["name"] if candidates else ""
    fallback = ""
    escalation = ""
    if len(candidates) > 1:
        fallback = sorted(candidates[1:], key=lambda model: (model["latency"], model["cost"]))[0]["name"]
        escalation = sorted(candidates[1:], key=lambda model: (-model["quality"], model["cost"]))[0]["name"]
    status = "draft" if selected else "blocked"
    result = {
        "topic": topic,
        "task_type": task_type,
        "budget": budget,
        "latency_sla": sla,
        "context_tokens": context,
        "quality_floor": floor,
        "models": models,
        "candidates": candidates,
        "excluded": excluded,
        "selected": selected,
        "fallback": fallback,
        "escalation": escalation,
        "status": status,
        "decision_source": "rules_draft" if selected else "none",
        "model_decision": None,
        "summary": (
            f"{topic}: 规则草稿建议 {selected}（${candidates[0]['cost']:.6f} / {candidates[0]['latency']}ms），待模型判断"
            if selected
            else f"{topic}: 没有满足硬约束的模型"
        ),
        "decision_reason": (
            "已完成能力、预算、延迟、上下文与质量下限过滤；规则建议不是最终路由，需模型在候选内判断后才生效。"
            if selected
            else "全部候选至少违反一项硬约束，未产生路由。"
        ),
        "request_id": uuid.uuid4().hex[:12],
        "decided_at": now_iso(),
    }
    result["checks"] = checks(result)
    result["route_log"] = {
        "request_id": result["request_id"],
        "decided_at": result["decided_at"],
        "task_type": task_type,
        "selected": selected,
        "candidate_count": len(candidates),
        "excluded_count": len(excluded),
        "decision_source": result["decision_source"],
        "rule_proposal": selected,
    }
    return result


def apply_model_decision(
    result: dict[str, Any],
    decision: dict[str, Any],
    *,
    decided_by_model: str,
    decided_by_requested_model: str = "",
) -> dict[str, Any]:
    """Apply a validated model choice to a hard-constraint draft.

    The model may choose any eligible candidate, not only the cheapest one.
    Program checks still enforce capability, budget, latency, context and quality.
    """
    if result.get("status") not in {"draft", "routed"}:
        raise ValueError("当前策略状态不能接受模型路由判断")
    candidates = {model["name"]: model for model in result.get("candidates", [])}
    if not candidates:
        raise ValueError("没有满足硬约束的候选，模型不能产生路由")
    selected = str(decision.get("selected", "")).strip()
    if selected not in candidates:
        raise ValueError("模型选择的主选不在硬约束候选内")
    fallback = str(decision.get("fallback", "")).strip()
    escalation = str(decision.get("escalation", "")).strip()
    if fallback and fallback not in candidates:
        raise ValueError("模型选择的备选不在硬约束候选内")
    if escalation and escalation not in candidates:
        raise ValueError("模型选择的升级模型不在硬约束候选内")
    if fallback == selected:
        raise ValueError("备选不能与主选相同")
    if len(candidates) > 1 and not fallback:
        raise ValueError("存在多个候选时，模型必须选择备选")
    for name in (selected, fallback, escalation):
        model = candidates.get(name)
        if not model:
            continue
        reasons = _reason(
            model,
            str(result.get("task_type", "")),
            float(result.get("budget") or 0),
            int(result.get("latency_sla") or 0),
            int(result.get("context_tokens") or 0),
            int(result.get("quality_floor") or 0),
        )
        if reasons:
            raise ValueError(f"模型选择 {name} 违反硬约束：{'；'.join(reasons)}")
    rationale = str(decision.get("rationale", "")).strip()[:800]
    updated = dict(result)
    updated["selected"] = selected
    updated["fallback"] = fallback
    updated["escalation"] = escalation
    updated["status"] = "routed"
    updated["decision_source"] = "model"
    updated["model_decision"] = {
        "selected": selected,
        "fallback": fallback,
        "escalation": escalation,
        "rationale": rationale,
        "verdict": str(decision.get("verdict", "")),
        "risk": str(decision.get("risk", "")),
        "confidence": float(decision.get("confidence") or 0),
        "decided_by_model": decided_by_model,
        "decided_by_requested_model": decided_by_requested_model or decided_by_model,
        "decided_at": now_iso(),
    }
    updated["summary"] = f"{updated['topic']}: 模型选择 {selected}"
    updated["decision_reason"] = rationale or "模型在硬约束候选内完成主选、备选与升级判断。"
    updated["checks"] = checks(updated)
    route_log = dict(updated.get("route_log") or {})
    route_log.update(
        {
            "selected": selected,
            "decision_source": "model",
            "decided_by_model": decided_by_model,
            "model_decision": updated["model_decision"],
        }
    )
    updated["route_log"] = route_log
    return updated


def act(record: dict[str, Any], action: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
    form = form or {}
    result = dict(record["result"])
    if action == "reroute":
        rerouted = create(record["payload"])
        rerouted["history"] = (result.get("history") or [])[-9:] + [
            {"at": result.get("decided_at", ""), "selected": result.get("selected", ""), "status": result.get("status", "")}
        ]
        return rerouted
    if action == "approve":
        if result.get("status") == "blocked" or not result.get("selected"):
            raise ValueError("没有可用候选，不能采用")
        if result.get("decision_source") != "model":
            raise ValueError("先让模型完成路由判断，不能采用规则草稿")
        result["status"] = "approved"
        result["approved_by"] = str(form.get("note", "")).strip()[:120] or "本机操作人"
        result["approved_at"] = now_iso()
        result["summary"] = f"{result['topic']}: 已采用 {result['selected']}"
        result["checks"] = checks(result)
        return result
    if action == "archive":
        result["status"] = "archived"
        result["archived_at"] = now_iso()
        result["summary"] = f"{result['topic']}: 已归档"
        return result
    raise ValueError("未知操作")


def _selected(result: dict[str, Any]) -> dict[str, Any] | None:
    return next((model for model in result.get("models", []) if model["name"] == result.get("selected")), None)


def local_output(capability: str, item: dict[str, Any]) -> dict[str, Any]:
    result = item["result"]
    selected = _selected(result)
    excluded = result.get("excluded", [])
    candidates = result.get("candidates", [])
    if capability == "judge":
        raise ValueError("模型路由判断不可用：请先配置 BYOK OpenAI 兼容端点；本地规则只生成硬约束草稿")
    if capability == "explain":
        if not selected:
            body = "没有模型同时满足全部硬约束。"
        else:
            body = (
                f"{result['topic']} 选择 {selected['name']}：成本 ${selected['cost']:.6f}、延迟 {selected['latency']}ms、"
                f"上下文 {selected['context']} tokens、质量 {selected['quality']}。"
                f"备选为 {result.get('fallback') or '无'}，升级模型为 {result.get('escalation') or '无'}。"
                f"淘汰 {len(excluded)} 个模型，原因逐条保留在策略详情中。"
            )
        return {
            "title": f"{result['topic']} 的路由解释",
            "body": body,
            "citations": [name for name in (result.get("selected"), result.get("fallback"), result.get("escalation")) if name],
            "uncertainties": ["成本与延迟来自手工输入，不是供应商实时报价。", "未在真实流量上验证质量分。"],
            "provider": "local",
        }
    if capability == "generate":
        lines = [
            f"# {result['topic']} 路由策略",
            "",
            f"- 任务类型：{result['task_type']}",
            f"- 单次成本上限：${result['budget']:.6f}",
            f"- 延迟上限：{result['latency_sla']}ms",
            f"- 主选：{result.get('selected') or '无'}",
            f"- 备选：{result.get('fallback') or '无'}",
            f"- 升级：{result.get('escalation') or '无'}",
            "",
            "上线前请用真实流量复核成本、延迟与质量分，并保留备选模型。",
        ]
        return {
            "title": f"{result['topic']} 路由策略备忘",
            "body": "\n".join(lines),
            "suggestions": [
                {"qid": model["name"], "suggestion": f"核实 ${model['cost']:.6f} 与 {model['latency']}ms 是否为当前报价。"}
                for model in candidates[:8]
            ],
            "editable": True,
            "provider": "local",
        }
    if capability == "observe":
        steps = []
        if excluded:
            steps.append({"tool": "list_excluded", "args": {}, "result": run_tool(item, "list_excluded", {})})
        steps.append({"tool": "cost_compare", "args": {}, "result": run_tool(item, "cost_compare", {})})
        steps.append({"tool": "finish", "args": {}, "result": run_tool(item, "finish", {})})
        return {
            "title": "观察结论",
            "summary": steps[-1]["result"]["summary"],
            "status": result.get("status", "routed"),
            "steps": steps,
            "provider": "local",
        }
    raise ValueError("未知模型能力")


def run_tool(item: dict[str, Any], name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    result = item["result"]
    args = args or {}
    if name == "list_excluded":
        return {
            "summary": f"{len(result.get('excluded', []))} 个模型被淘汰",
            "excluded": [
                {"name": model["name"], "reasons": model.get("reasons", [])} for model in result.get("excluded", [])
            ],
        }
    if name == "model_detail":
        target = str(args.get("name", "")).strip()
        for model in result.get("models", []):
            if model["name"] == target:
                return {"model": model}
        raise ValueError(f"模型不存在：{target}")
    if name == "cost_compare":
        rows = [
            {"name": model["name"], "cost": model["cost"], "latency": model["latency"]}
            for model in result.get("candidates", [])
        ]
        rows.sort(key=lambda row: (row["cost"], row["latency"]))
        gaps = [
            {"name": rows[index]["name"], "gap_to_cheapest": round(rows[index]["cost"] - rows[0]["cost"], 6)}
            for index in range(1, len(rows))
        ]
        return {"summary": f"{len(rows)} 个候选按成本排序", "candidates": rows, "gaps": gaps}
    if name == "finish":
        return {
            "summary": result.get("summary", ""),
            "status": result.get("status", ""),
            "selected": result.get("selected", ""),
        }
    raise ValueError(f"未登记工具：{name}")


def demo() -> dict[str, Any]:
    created = create(
        {
            "topic": "商品图质检",
            "task_type": "vision",
            "budget": "0.02",
            "latency_sla": "3000",
            "context_tokens": "8192",
            "quality_floor": "70",
            "models": (
                "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
                "smart-vision | vision | 0.010 | 1500 | 32768 | 88\n"
                "premium-vision | vision | 0.030 | 900 | 65536 | 95"
            ),
        }
    )
    return {
        "created": created,
        "draft_notice": "规则只生成硬约束草稿；配置 BYOK 后由模型选择主选、备选与升级，才可进入采用。",
        "explain": local_output("explain", {"id": "demo", "result": created}),
    }

