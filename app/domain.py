TITLE = "Model Switch"
TAGLINE = "按任务能力、成本和延迟选模型，并记录每次路由为什么选它。"
KIND = "route_policy"
FIELDS = [
    {"name": "task_type", "label": "任务类型", "type": "text", "required": True, "placeholder": "vision"},
    {"name": "budget", "label": "单次成本上限", "type": "number", "required": True, "placeholder": "0.02"},
    {"name": "latency_sla", "label": "延迟上限 ms", "type": "number", "required": True, "placeholder": "3000"},
    {"name": "models", "label": "模型（每行：名称 | 能力,能力 | 成本 | 延迟ms）", "type": "textarea", "required": True, "placeholder": "fast | general,vision | 0.001 | 800"},
]
ACTIONS = [{"value": "route", "label": "执行一次路由"}]


def _models(raw):
    models = []
    for line in str(raw).splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 4:
            raise ValueError("模型格式必须是 名称 | 能力 | 成本 | 延迟")
        models.append({"name": parts[0], "capabilities": [c.strip() for c in parts[1].split(",")], "cost": float(parts[2]), "latency": int(parts[3])})
    if not models:
        raise ValueError("至少需要一个模型")
    return models


def create(p, existing=None):
    task = str(p.get("task_type", "")).strip()
    budget = float(p.get("budget") or 0)
    sla = int(p.get("latency_sla") or 0)
    models = _models(p.get("models", ""))
    candidates = [m for m in models if (task in m["capabilities"] or "general" in m["capabilities"]) and m["cost"] <= budget and m["latency"] <= sla]
    if not candidates:
        raise ValueError("没有满足能力/成本/延迟约束的模型")
    selected = sorted(candidates, key=lambda m: (m["cost"], m["latency"]))[0]
    return {
        "task_type": task,
        "budget": budget,
        "latency_sla": sla,
        "models": models,
        "candidates": candidates,
        "selected": selected["name"],
        "status": "routed",
        "summary": f"{task}: 选择 {selected['name']} (${selected['cost']}/{selected['latency']}ms)",
    }


def act(record, action, form):
    if action != "route":
        raise ValueError("未知操作")
    result = dict(record["result"])
    result["request_log"] = {"task_type": result["task_type"], "selected": result["selected"], "reason": "满足能力约束下成本最低"}
    result["status"] = "logged"
    result["summary"] = f"{result['task_type']}: 已记录路由到 {result['selected']}"
    return result


def demo():
    created = create({"task_type": "vision", "budget": "0.02", "latency_sla": "3000", "models": "fast | general,vision | 0.001 | 800\nsmart | vision | 0.01 | 1500\nslow | vision | 0.03 | 900"})
    return {"created": created, "action": act({"result": created}, "route", {})}
