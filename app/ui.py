from __future__ import annotations

import html
import json
from typing import Any

from . import domain

NAV = [
    ("/app", "工作台"),
    ("/app/policies", "路由策略"),
    ("/app/policies/new", "新建"),
    ("/app/ai", "AI 记录"),
    ("/app/settings/ai", "模型设置"),
    ("/help", "帮助"),
]

STATUS_CLASS = {
    "draft": "warn",
    "routed": "ok",
    "approved": "ok",
    "blocked": "warn",
    "archived": "muted",
    "pending": "warn",
    "running": "warn",
    "completed": "ok",
    "failed": "warn",
    "cancelled": "muted",
    "stale": "warn",
}

CAP_LABELS = {"judge": "模型定路由", "explain": "解释", "generate": "生成", "observe": "观察", "route": "路由执行"}


def e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _json(value: Any) -> str:
    return e(json.dumps(value, ensure_ascii=False, indent=2))


def _badge(value: str) -> str:
    label = domain.STATUS_LABELS.get(value, value)
    cls = STATUS_CLASS.get(value, "")
    return f'<span class="badge {cls}">{e(label or value)}</span>'


def _nav(active: str = "") -> str:
    links = "".join(
        f'<a class="nav-link{" active" if active == href else ""}" href="{href}">{e(label)}</a>'
        for href, label in NAV
    )
    return f'<nav class="nav" aria-label="主导航">{links}</nav>'


def layout(title: str, body: str, active: str = "", message: str = "", error: str = "") -> str:
    notice = f'<div class="notice" role="status">{e(message)}</div>' if message else ""
    alert = f'<div class="alert" role="alert">{e(error)}</div>' if error else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · {e(domain.TITLE)}</title>
<style>
:root {{
  --paper: #f3efe4; --paper-2: #fffdf7; --ink: #24302a; --muted: #667168;
  --line: #d8d0bd; --leaf: #245c45; --leaf-2: #dce9df; --amber: #b1741e;
  --clay: #9c4f36; --shadow: 0 18px 46px rgba(39, 50, 42, .1);
}}
* {{ box-sizing: border-box; }}
html {{ background: var(--paper); }}
body {{
  margin: 0; color: var(--ink); background:
    radial-gradient(980px 520px at 88% -8%, #e2ebdf 0, transparent 62%),
    linear-gradient(180deg, #f8f4e9, #efe9dc 74%);
  font: 15px/1.65 "Iowan Old Style", "Palatino Linotype", "Songti SC", serif;
}}
a {{ color: var(--leaf); text-decoration-thickness: 1px; text-underline-offset: 3px; }}
.shell {{ max-width: 1180px; margin: 0 auto; padding: 0 24px 54px; }}
.header {{ display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 20px 0 16px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }}
.brand {{ display: flex; gap: 11px; align-items: center; color: var(--ink); text-decoration: none; }}
.mark {{ width: 38px; height: 38px; border-radius: 12px 4px 12px 4px; display: grid; place-items: center;
  background: var(--leaf); color: #f8f2e4; font: 600 18px/1 ui-monospace, monospace;
  box-shadow: inset 0 0 0 4px #3f8062; }}
.brand strong {{ font-size: 19px; letter-spacing: .01em; display: block; }}
.brand small {{ color: var(--muted); font: 10px/1.2 ui-monospace, monospace; letter-spacing: .17em; }}
.nav {{ display: flex; gap: 4px; flex-wrap: wrap; }}
.nav-link {{ color: var(--muted); padding: 7px 9px; border-radius: 999px; text-decoration: none;
  font: 13px/1.4 ui-sans-serif, system-ui, sans-serif; }}
.nav-link:hover, .nav-link.active {{ color: var(--leaf); background: var(--leaf-2); }}
.notice, .alert {{ margin: 16px 0; padding: 10px 14px; border-radius: 12px;
  font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; overflow-wrap: anywhere; }}
.notice {{ background: #e2efe4; border: 1px solid #b8d7bf; }}
.alert {{ background: #f8e2d8; border: 1px solid #dfb09c; color: #6f2d1c; }}
.hero {{ padding: 54px 0 26px; display: grid; grid-template-columns: 1.3fr .7fr; gap: 24px; align-items: end; }}
.eyebrow {{ font: 10px/1.4 ui-monospace, monospace; letter-spacing: .18em; color: var(--clay); text-transform: uppercase; }}
h1 {{ font-size: clamp(40px, 6vw, 72px); line-height: .98; margin: 10px 0 18px; font-weight: 500; letter-spacing: -.035em; }}
h2 {{ font-size: clamp(23px, 3vw, 32px); line-height: 1.14; margin: 28px 0 10px; font-weight: 500; }}
h3 {{ font-size: 17px; margin: 0 0 7px; font-weight: 650; }}
.lede {{ font-size: 18px; color: #425047; max-width: 700px; margin: 0 0 20px; }}
.actions {{ display: flex; gap: 9px; flex-wrap: wrap; }}
.btn {{ display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  background: var(--leaf); color: #fef9ef; border: 1px solid var(--leaf); padding: 9px 14px;
  border-radius: 9px; font: 13px/1.2 ui-sans-serif, system-ui, sans-serif; text-decoration: none; cursor: pointer; }}
.btn:hover {{ background: #1c4c38; }}
.btn.secondary {{ background: transparent; color: var(--leaf); }}
.btn.danger {{ background: transparent; color: var(--clay); border-color: #d2a08c; }}
.btn.small {{ padding: 5px 9px; font-size: 12px; }}
.panel {{ background: rgba(255, 253, 247, .82); border: 1px solid var(--line); border-radius: 17px;
  padding: 21px; box-shadow: var(--shadow); min-width: 0; overflow-wrap: anywhere; }}
.hero-card {{ background: #21332a; color: #e9efe2; border-color: #21332a; }}
.hero-card .muted {{ color: #b9c8ba; }}
.muted {{ color: var(--muted); }}
.mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }}
.grid {{ display: grid; gap: 14px; }}
.grid > * {{ min-width: 0; }}
.grid.two {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.grid.three {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
.stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 24px 0 8px; }}
.stat {{ background: var(--paper-2); border: 1px solid var(--line); border-radius: 13px; padding: 15px; }}
.stat .n {{ font-size: 32px; line-height: 1; display: block; margin-bottom: 6px; }}
.stat .l {{ font: 12px/1.3 ui-sans-serif, system-ui, sans-serif; color: var(--muted); }}
.section-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
  margin: 32px 0 9px; border-bottom: 1px solid var(--line); padding-bottom: 7px; }}
.section-head h2, .section-head h3 {{ margin: 0; }}
.toolbar {{ display: flex; gap: 9px; flex-wrap: wrap; align-items: end; margin: 14px 0; }}
.toolbar label {{ margin: 0; }}
.toolbar input, .toolbar select {{ max-width: 260px; }}
.card {{ background: var(--paper-2); border: 1px solid var(--line); border-radius: 15px; padding: 17px; }}
.card + .card {{ margin-top: 11px; }}
.badge {{ display: inline-flex; align-items: center; border-radius: 999px; padding: 3px 9px;
  font: 11px/1.4 ui-sans-serif, system-ui, sans-serif; background: #ece8dc; color: #59645b; }}
.badge.ok {{ background: var(--leaf-2); color: #28543e; }}
.badge.warn {{ background: #f4e2bd; color: #735014; }}
.badge.muted {{ background: #e8e3d6; color: #6d736b; }}
.fact {{ font-size: 18px; margin: 7px 0; }}
.meta {{ color: var(--muted); font-size: 13px; }}
.checks {{ list-style: none; padding: 0; margin: 9px 0 0; }}
.checks li {{ padding: 6px 0; border-bottom: 1px dashed var(--line); font-size: 13px; }}
.checks li:last-child {{ border-bottom: 0; }}
.check-ok::before {{ content: "✓"; color: var(--leaf); margin-right: 6px; }}
.check-no::before {{ content: "!"; color: var(--clay); margin-right: 6px; font-weight: 700; }}
label {{ display: block; font: 12px/1.5 ui-sans-serif, system-ui, sans-serif; color: #455147; margin-bottom: 13px; }}
input, select, textarea {{ width: 100%; margin-top: 5px; padding: 9px 10px; border: 1px solid #cfc7b4;
  border-radius: 8px; background: #fffdf8; color: var(--ink); font: inherit; }}
input:focus, select:focus, textarea:focus, .btn:focus-visible, a:focus-visible, summary:focus-visible {{
  outline: 3px solid #93c3a6; outline-offset: 2px; }}
textarea {{ min-height: 112px; resize: vertical; }}
.form-card {{ max-width: 760px; }}
.form-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 13px; }}
details {{ border: 1px solid var(--line); border-radius: 11px; padding: 11px 13px; background: #fffdf7; margin: 9px 0; }}
summary {{ cursor: pointer; font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; }}
pre {{ overflow: auto; background: #25322b; color: #e9efe3; border-radius: 11px; padding: 13px;
  font: 12px/1.55 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; max-width: 100%; }}
.table-wrap {{ overflow-x: auto; max-width: 100%; border: 1px solid var(--line); border-radius: 12px; }}
table {{ width: 100%; border-collapse: collapse; font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; min-width: 620px; }}
th, td {{ text-align: left; padding: 9px 11px; border-bottom: 1px solid var(--line); vertical-align: top; }}
th {{ background: #f0ebdf; font-weight: 650; }}
tr:last-child td {{ border-bottom: 0; }}
.timeline {{ list-style: none; padding: 0; margin: 0; }}
.timeline li {{ border-left: 2px solid #b8cbb9; margin-left: 5px; padding: 0 0 15px 17px; position: relative; }}
.timeline li::before {{ content: ""; width: 8px; height: 8px; background: var(--leaf); border-radius: 50%; position: absolute; left: -5px; top: 7px; }}
.footer {{ border-top: 1px solid var(--line); margin-top: 40px; padding-top: 15px; color: var(--muted);
  font: 12px/1.6 ui-sans-serif, system-ui, sans-serif; }}
.empty {{ padding: 42px 22px; text-align: center; border: 1px dashed #c8bfab; border-radius: 17px; background: rgba(255,253,247,.55); }}
.skip {{ position: absolute; left: -9999px; }}
.skip:focus {{ left: 12px; top: 12px; background: #fff; padding: 8px 10px; z-index: 9; }}
@media (max-width: 900px) {{
  .hero {{ grid-template-columns: 1fr; }} .grid.two, .grid.three {{ grid-template-columns: 1fr; }}
}}
@media (max-width: 640px) {{
  .shell {{ padding: 0 15px 34px; }} .header {{ padding-top: 13px; }}
  .stats {{ grid-template-columns: 1fr 1fr; }} .form-row {{ grid-template-columns: 1fr; }}
  h1 {{ font-size: 42px; }} .hero {{ padding-top: 28px; }} .hide-sm {{ display: none; }}
  .panel, .card {{ padding: 15px; }}
}}
</style>
</head>
<body>
<a class="skip" href="#main">跳到主要内容</a>
<div class="shell">
<header class="header">
  <a class="brand" href="/app"><span class="mark" aria-hidden="true">↔</span><span><strong>Model Switch</strong><small>ROUTE WITH REASONS</small></span></a>
  {_nav(active)}
</header>
{notice}{alert}
<main id="main">{body}</main>
<footer class="footer">
  Model Switch {e(domain.VERSION)} · 本地优先 · 能力/成本/延迟/上下文窗口四维路由 ·
  <a href="/api/health">健康检查</a>
</footer>
</div>
</body></html>"""


def _status_badge(item: dict[str, Any]) -> str:
    return _badge(item["result"].get("status", "routed"))


def _policy_card(item: dict[str, Any]) -> str:
    result = item["result"]
    selected = result.get("selected") or "无可用候选"
    if result.get("status") == "draft" and result.get("selected"):
        selected = f"规则草稿建议 {selected}（待模型判断）"
    cost = ""
    main = next((model for model in result.get("candidates", []) if model["name"] == result.get("selected")), None)
    if main:
        cost = f"${main['cost']:.6f} · {main['latency']}ms"
    return f"""<article class="card">
  <div class="actions" style="justify-content:space-between;align-items:center">
    <h3><a href="/app/policies/{e(item['id'])}">{e(result.get('topic', item['id']))}</a></h3>{_status_badge(item)}
  </div>
  <p class="fact">{e(selected)}</p>
  <p class="meta">{e(result.get('task_type', ''))} · {e(cost)} · {len(result.get('candidates', []))} 个候选 / {len(result.get('excluded', []))} 个淘汰</p>
  <p class="muted">{e(result.get('summary', ''))}</p>
</article>"""


def landing() -> str:
    body = f"""
<section class="hero">
  <div>
    <div class="eyebrow">模型路由 · 可解释降本</div>
    <h1>不是模型越贵，<br>路由就越对。</h1>
    <p class="lede">{e(domain.TAGLINE)} 先把能力、预算、延迟和上下文窗口写成硬约束，再让每一项淘汰原因留下证据。</p>
    <div class="actions">
      <a class="btn" href="/app">进入工作台</a>
      <a class="btn secondary" href="/app/policies/new">新建一条路由</a>
      <a class="btn secondary" href="/help">看使用边界</a>
    </div>
  </div>
  <div class="panel hero-card">
    <div class="eyebrow">一条路由的生命周期</div>
    <p class="mono">draft → routed → approved / blocked → archived</p>
    <p>主选不是唯一答案。保留备选、升级模型与淘汰原因，才能在价格或延迟变化时快速切换。</p>
    <p class="muted mono">BYOK 可选 · 每次外发逐次确认 · Key 服务端加密</p>
  </div>
</section>
<section class="grid three">
  <div class="card"><h3>硬约束先过滤</h3><p class="muted">能力、成本、延迟、上下文窗口、质量下限逐项校验，不把“便宜”误当成“可用”。</p></div>
  <div class="card"><h3>理由可回查</h3><p class="muted">每个被淘汰模型都保留原因；主选、备选、升级模型与请求 ID 一起进入导出。</p></div>
  <div class="card"><h3>模型真正定路由</h3><p class="muted">规则只过滤硬约束并生成草稿；配置 BYOK 后由模型在候选内选择主选、备选与升级，结果写回策略。</p></div>
</section>
"""
    return layout("先约束，再路由", body, "/app")


def workbench(
    items: list[dict[str, Any]],
    stats: dict[str, int],
    run_counts: dict[str, int],
    message: str = "",
    error: str = "",
) -> str:
    cards = "".join(_policy_card(item) for item in items[:5]) or '<div class="empty">还没有路由策略。先建一条，看看哪个模型真正满足约束。</div>'
    body = f"""
<section class="hero" style="padding-top:36px">
  <div><div class="eyebrow">工作台</div><h1 style="font-size:clamp(34px,4.8vw,54px)">今天该把请求<br>路由给谁？</h1>
  <p class="lede">从候选模型里按硬约束过滤，生成待判断的规则草稿；配置 BYOK 后由模型选择主选、备选与升级，写回后才可采用。</p></div>
  <div class="panel"><div class="eyebrow">AI 运行</div><p class="fact">本地 {run_counts.get('local', 0)} 次 · BYOK {run_counts.get('byok', 0)} 次</p>
  <p class="meta">共 {run_counts.get('total', 0)} 条运行记录</p><a class="btn secondary small" href="/app/ai">查看运行记录</a></div>
</section>
<section class="stats">
  <div class="stat"><span class="n">{stats.get('total', 0)}</span><span class="l">策略总数</span></div>
  <div class="stat"><span class="n">{stats.get('draft', 0)}</span><span class="l">待模型判断</span></div>
  <div class="stat"><span class="n">{stats.get('routed', 0)}</span><span class="l">已路由</span></div>
  <div class="stat"><span class="n">{stats.get('approved', 0)}</span><span class="l">已采用</span></div>
  <div class="stat"><span class="n">{stats.get('blocked', 0)}</span><span class="l">无可用候选</span></div>
</section>
<div class="section-head"><h2>最近策略</h2><a href="/app/policies">查看全部 →</a></div>
<section class="grid two">{cards}</section>
"""
    return layout("工作台", body, "/app", message, error)


def policies_page(
    items: list[dict[str, Any]],
    status: str = "",
    q: str = "",
    message: str = "",
    error: str = "",
) -> str:
    options = '<option value="">全部状态</option>' + "".join(
        f'<option value="{key}"{" selected" if status == key else ""}>{e(label)}</option>'
        for key, label in domain.STATUS_LABELS.items()
    )
    cards = "".join(_policy_card(item) for item in items) or '<div class="empty">没有匹配的策略。调整筛选或新建一条。</div>'
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">Route policies</div><h1 style="font-size:42px;margin:4px 0 0">路由策略</h1></div>
<a class="btn" href="/app/policies/new">新建策略</a></div>
<form class="toolbar" method="get" action="/app/policies">
  <label>搜索主题 / 类型<input name="q" value="{e(q)}" placeholder="商品图质检"></label>
  <label>状态<select name="status">{options}</select></label>
  <button class="btn secondary" type="submit">筛选</button>
  <a class="btn secondary" href="/app/policies">清除</a>
</form>
<section class="grid two">{cards}</section>
"""
    return layout("路由策略", body, "/app/policies", message, error)


def render_field(field: dict[str, Any], value: Any = "") -> str:
    name = e(field["name"])
    label = e(field["label"])
    required = " required" if field.get("required") else ""
    placeholder = e(field.get("placeholder", ""))
    current = e(value)
    if field.get("type") == "textarea":
        control = f'<textarea name="{name}" rows="7" placeholder="{placeholder}"{required}>{current}</textarea>'
    elif field.get("type") == "select":
        opts = "".join(
            f'<option value="{e(option)}"{" selected" if str(value) == str(option) else ""}>{e(option)}</option>'
            for option in field.get("options", [])
        )
        control = f'<select name="{name}"{required}>{opts}</select>'
    else:
        control = f'<input name="{name}" type="{e(field.get("type", "text"))}" value="{current}" placeholder="{placeholder}"{required}>'
    return f'<label>{label}{control}</label>'


def new_page(form: dict[str, Any] | None = None, error: str = "") -> str:
    form = form or {}
    defaults = {
        "topic": "商品图质检",
        "task_type": "vision",
        "budget": "0.02",
        "latency_sla": "3000",
        "context_tokens": "8192",
        "quality_floor": "70",
        "models": "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\nsmart-vision | vision | 0.010 | 1500 | 32768 | 88",
    }
    values = {**defaults, **form}
    fields = "".join(render_field(field, values.get(field["name"], "")) for field in domain.FIELDS[:4])
    extras = "".join(render_field(field, values.get(field["name"], "")) for field in domain.FIELDS[4:])
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">New route</div><h1 style="font-size:40px;margin:4px 0 0">新建路由策略</h1></div>
<a class="btn secondary" href="/app/policies">返回列表</a></div>
<form class="panel form-card" method="post" action="/app/policies/create">
  <div class="form-row">{fields}</div>{extras}
  <div class="actions"><button class="btn" type="submit">保存硬约束草稿</button><a class="btn secondary" href="/app/policies">取消</a></div>
</form>
<p class="meta">模型行必须为 6 段；兼容旧 4 段（上下文默认 8192、质量默认 70）。成本与延迟是人工输入，不是供应商实时报价。保存后需配置 BYOK 模型，由模型判断主选/备选/升级后才可采用。</p>
"""
    return layout("新建路由策略", body, "/app/policies/new", error=error)


def _model_rows(item: dict[str, Any]) -> str:
    result = item["result"]
    if result.get("status") == "draft":
        roles = {result.get("selected"): "草稿建议"}
    else:
        roles = {result.get("selected"): "主选", result.get("fallback"): "备选", result.get("escalation"): "升级"}
    rows = []
    for model in result.get("candidates", []):
        role = roles.get(model["name"], "")
        rows.append(
            f"<tr><td><strong>{e(model['name'])}</strong><br><span class='badge ok'>{e(role or '候选')}</span></td>"
            f"<td>{e(', '.join(model.get('capabilities', [])))}</td><td>${model['cost']:.6f}</td>"
            f"<td>{model['latency']}ms</td><td class='hide-sm'>{model['context']}</td>"
            f"<td class='hide-sm'>{model['quality']}</td><td>满足</td></tr>"
        )
    for model in result.get("excluded", []):
        rows.append(
            f"<tr><td>{e(model['name'])}</td><td>{e(', '.join(model.get('capabilities', [])))}</td>"
            f"<td>${model['cost']:.6f}</td><td>{model['latency']}ms</td>"
            f"<td class='hide-sm'>{model['context']}</td><td class='hide-sm'>{model['quality']}</td>"
            f"<td>{e('；'.join(model.get('reasons', [])))}</td></tr>"
        )
    if not rows:
        return '<tr><td colspan="7">没有模型。</td></tr>'
    return "".join(rows)


def _run_rows(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return '<div class="empty">还没有 AI 运行记录。</div>'
    items = []
    for run in runs[:10]:
        output = run.get("output", {})
        title = output.get("title") or output.get("summary") or output.get("verdict") or run["capability"]
        items.append(
            f'<li><div class="actions" style="justify-content:space-between;align-items:center">'
            f'<a href="/app/ai/runs/{e(run["id"])}">{e(CAP_LABELS.get(run["capability"], run["capability"]))} · {e(title)}</a>'
            f'<span class="badge">{e(run.get("provider", ""))}</span></div>'
            f'<div class="meta">{e(run.get("created_at", ""))} · {run.get("latency_ms", 0)}ms · '
            f'{run.get("input_tokens", 0)}→{run.get("output_tokens", 0)} tokens</div></li>'
        )
    return f'<ul class="timeline">{"".join(items)}</ul>'


def _route_rows(runs: list[dict[str, Any]]) -> str:
    routes = [run for run in runs if run.get("capability") == "route"]
    if not routes:
        return '<div class="empty">还没有实际路由请求。采用策略后可预览并确认一次。</div>'
    rows = []
    for run in routes[:10]:
        status = str(run.get("status") or run.get("output", {}).get("status") or "succeeded")
        rows.append(
            f'<tr><td><a href="/app/ai/runs/{e(run["id"])}">{e(status)}</a></td>'
            f'<td>{e(run.get("model", ""))}</td><td>{e(run.get("requested_model", ""))}</td>'
            f'<td>{"是" if run.get("used_fallback") else "否"}</td><td>{run.get("latency_ms", 0)}ms</td>'
            f'<td class="hide-sm">{e(run.get("created_at", ""))}</td></tr>'
        )
    return (
        '<div class="table-wrap"><table><thead><tr><th>状态</th><th>实际模型</th><th>请求模型</th>'
        '<th>用户选备选</th><th>耗时</th><th class="hide-sm">时间</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def detail_page(
    item: dict[str, Any],
    runs: list[dict[str, Any]],
    pending: dict[str, Any] | None,
    message: str = "",
    error: str = "",
) -> str:
    result = item["result"]
    checks = "".join(
        f'<li class="{"check-ok" if check["ok"] else "check-no"}"><strong>{e(check["label"])}</strong> · {e(check["detail"])}</li>'
        for check in result.get("checks", [])
    )
    action_forms = "".join(
        f'<form method="post" action="/app/policies/{e(item["id"])}/act" style="display:inline">'
        f'<input type="hidden" name="action" value="{e(action["value"])}">'
        f'<input type="hidden" name="note" value="本机操作人">'
        f'<button class="btn secondary small" type="submit">{e(action["label"])}</button></form>'
        for action in domain.ACTIONS
        if action["value"] != "approve" or result.get("status") == "routed"
    )
    ai_forms = "".join(
        f'<form method="post" action="/app/policies/{e(item["id"])}/ai/{cap["key"]}" class="card" style="margin-top:10px">'
        f'<h3>{e(cap["label"])}</h3><p class="muted">{e(cap["hint"])}</p>'
        f'<label>补充说明（可选）<input name="note" placeholder="例如：只比较 8k 以上上下文的模型"></label>'
        f'<button class="btn small" type="submit">生成预览</button></form>'
        for cap in domain.CAPABILITIES
    )
    pending_panel = ""
    if pending:
        pending_panel = (
            f'<div class="card" style="border-color:#d7b36d"><h3>有待确认请求</h3>'
            f'<p class="muted">{e(CAP_LABELS.get(pending.get("capability", ""), pending.get("capability", "")))} · '
            f'{e(pending.get("created_at", ""))}</p>'
            f'<a class="btn small" href="/app/ai/pending/{e(pending["id"])}">查看并逐次确认</a></div>'
        )
    if result.get("status") == "approved" and result.get("selected"):
        targets = [result.get("selected")] + ([result.get("fallback")] if result.get("fallback") else [])
        target_options = "".join(
            f'<option value="{e(name)}">{e("主选" if name == result.get("selected") else "备选")} · {e(name)}</option>'
            for name in targets
        )
        route_panel = f"""
<div class="section-head"><h2>执行路由请求</h2><span class="meta">先预览目的地，再逐次确认</span></div>
<form class="panel form-card" method="post" action="/app/policies/{e(item['id'])}/route/preview">
  <label>发送给<select name="model_name">{target_options}</select></label>
  <label>业务输入<textarea name="input_text" rows="5" required placeholder="把要交给主选模型处理的任务原样贴在这里"></textarea></label>
  <p class="meta">执行使用模型设置中的 BYOK 端点与 Key，模型名取本策略的主选或备选。失败只记录为失败，不会自动换模型。</p>
  <div class="actions"><button class="btn" type="submit">预览路由请求</button></div>
</form>"""
    elif result.get("status") == "draft" and result.get("selected"):
        route_panel = '<div class="card"><h3>执行路由请求</h3><p class="muted">先由模型完成路由判断并采用，再执行实际请求。规则草稿不能直接外发。</p></div>'
    elif result.get("selected"):
        route_panel = '<div class="card"><h3>执行路由请求</h3><p class="muted">先点上方“采用这条路由”，再执行实际请求。</p></div>'
    else:
        route_panel = '<div class="card"><h3>执行路由请求</h3><p class="muted">没有可用候选，不能执行。</p></div>'
    history = "".join(
        f'<li>{e(row.get("at", ""))} · {e(row.get("selected", ""))} · {e(row.get("status", ""))}</li>'
        for row in result.get("history", [])
    ) or "<li>暂无重新路由历史。</li>"
    model_decision = result.get("model_decision") or {}
    if model_decision:
        decision_panel = f"""<div class="panel" style="margin-bottom:16px"><div class="eyebrow">Model decision</div>
  <p class="fact">{e(model_decision.get('selected', ''))}</p>
  <p class="meta">备选 {e(model_decision.get('fallback') or '无')} · 升级 {e(model_decision.get('escalation') or '无')} · 判断模型 {e(model_decision.get('decided_by_model', ''))}</p>
  <p>{e(model_decision.get('rationale') or '模型未写理由')}</p>
  <p class="muted">置信度 {float(model_decision.get('confidence') or 0):.2f} · 风险 {e(model_decision.get('risk', ''))} · {e(model_decision.get('decided_at', ''))}</p></div>"""
    elif result.get("status") == "draft":
        decision_panel = '<div class="card" style="border-color:#d7b36d"><h3>模型尚未判断</h3><p class="muted">当前只是规则草稿。配置 BYOK 后点“模型定路由”，模型会在硬约束候选内选择主选、备选与升级；确认返回后才写回策略。</p></div>'
    elif result.get("status") == "blocked":
        decision_panel = '<div class="card"><h3>没有可交给模型的路由</h3><p class="muted">全部候选至少违反一项硬约束。放宽预算、延迟、上下文或质量下限后重新生成草稿。</p></div>'
    else:
        decision_panel = ""
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">{e(result.get('task_type', ''))}</div>
<h1 style="font-size:40px;margin:4px 0 0">{e(result.get('topic', item['id']))}</h1></div>{_status_badge(item)}</div>
<div class="actions" style="margin-bottom:14px">{action_forms}<a class="btn secondary small" href="/app/policies/{e(item['id'])}/export">导出 JSON</a>
<a class="btn secondary small" href="/app/policies">返回列表</a></div>
{decision_panel}
<section class="grid two">
  <div class="panel"><div class="eyebrow">Current route</div><p class="fact">{e((('草稿建议 ' + result.get('selected')) if result.get('status') == 'draft' and result.get('selected') else result.get('selected')) or '无可用候选')}</p>
  <p class="meta">备选 {e(result.get('fallback') or '无')} · 升级 {e(result.get('escalation') or '无')}</p>
  <p>{e(result.get('decision_reason', ''))}</p>
  <p class="mono">request_id {e(result.get('request_id', ''))} · {e(result.get('decided_at', ''))}</p></div>
  <div class="panel"><div class="eyebrow">Constraints</div>
  <p class="meta">成本 ≤ ${float(result.get('budget') or 0):.6f} · 延迟 ≤ {result.get('latency_sla')}ms · 上下文 ≥ {result.get('context_tokens')} · 质量 ≥ {result.get('quality_floor')}</p>
  <ul class="checks">{checks}</ul></div>
</section>
<div class="section-head"><h2>候选模型</h2><span class="meta">{len(result.get('candidates', []))} 个满足 / {len(result.get('excluded', []))} 个淘汰</span></div>
<div class="table-wrap"><table><thead><tr><th>模型</th><th>能力</th><th>成本</th><th>延迟</th><th class="hide-sm">上下文</th><th class="hide-sm">质量</th><th>结论 / 淘汰原因</th></tr></thead>
<tbody>{_model_rows(item)}</tbody></table></div>
<div class="section-head"><h2>四项模型能力</h2><span class="meta">本地规则或 BYOK 逐次确认</span></div>
<section class="grid two">{ai_forms}</section>
{pending_panel}
{route_panel}
<div class="section-head"><h2>实际路由执行记录</h2><span class="meta">失败不会自动切换模型</span></div>{_route_rows(runs)}
<div class="section-head"><h2>AI 运行</h2><a href="/app/ai">全部记录 →</a></div>{_run_rows(runs)}
<div class="section-head"><h3>重新路由历史</h3></div><ul class="timeline">{history}</ul>
<details><summary>查看原始策略快照</summary><pre>{_json(domain.snapshot(result))}</pre></details>
"""
    return layout(result.get("topic", "策略详情"), body, "/app/policies", message, error)


def ai_page(runs: list[dict[str, Any]], counts: dict[str, int]) -> str:
    rows = "".join(
        f'<tr><td><a href="/app/ai/runs/{e(run["id"])}">{e(CAP_LABELS.get(run["capability"], run["capability"]))}</a></td>'
        f"<td>{e(run.get('record_id', ''))}</td><td>{e(run.get('provider', ''))}</td>"
        f"<td>{e(run.get('model', ''))}</td><td>{e(run.get('status', 'succeeded'))}</td>"
        f"<td>{run.get('latency_ms', 0)}ms</td>"
        f"<td class='hide-sm'>{e(run.get('created_at', ''))}</td></tr>"
        for run in runs
    ) or '<tr><td colspan="7">还没有 AI 运行记录。</td></tr>'
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">AI audit</div><h1 style="font-size:40px;margin:4px 0 0">AI 运行记录</h1></div>
<a class="btn secondary" href="/app">返回工作台</a></div>
<p class="lede">本地 {counts.get('local', 0)} 次 · BYOK {counts.get('byok', 0)} 次 · 共 {counts.get('total', 0)} 次。BYOK 调用与路由执行必须从待确认页发起。</p>
<div class="table-wrap"><table><thead><tr><th>能力</th><th>策略 ID</th><th>来源</th><th>模型</th><th>状态</th><th>耗时</th><th class="hide-sm">时间</th></tr></thead><tbody>{rows}</tbody></table></div>
"""
    return layout("AI 运行记录", body, "/app/ai")


def run_detail(run: dict[str, Any]) -> str:
    output = run.get("output", {})
    output_title = output.get("title") or output.get("summary") or output.get("verdict") or run.get("capability")
    if run.get("capability") == "route":
        output_title = "路由执行失败" if str(run.get("status") or output.get("status")) == "failed" else "路由执行结果"
    route_panel = ""
    judge_panel = ""
    if run.get("capability") == "judge" and output.get("applied_selected"):
        judge_panel = f"""<div class="panel" style="margin-bottom:16px"><h3>模型已修订路由</h3>
  <p class="fact">{e(output.get('applied_selected', ''))}</p>
  <p class="meta">备选 {e(output.get('applied_fallback') or '无')} · 升级 {e(output.get('applied_escalation') or '无')} · 判断模型 {e(run.get('model', ''))}</p>
  <p>{e(output.get('rationale', ''))}</p>
  <a class="btn small" href="/app/policies/{e(run.get('record_id', ''))}">查看已写回的策略</a></div>"""
    if run.get("capability") == "route":
        status = str(run.get("status") or output.get("status") or "succeeded")
        if status == "succeeded":
            source = "响应体" if run.get("response_model") else "未提供，标为未知"
            route_panel = f"""<div class="panel"><h3>路由执行结果</h3>
  <p class="meta">实际模型 {e(run.get('model', ''))} · 请求模型 {e(run.get('requested_model', ''))} ·
  服务端响应模型 {e(run.get('response_model') or '未提供')} · 来源 {e(source)} ·
  {'用户明确选择备选' if run.get('used_fallback') else '主选'} · {run.get('latency_ms', 0)}ms</p>
  <pre>{e(output.get('content', ''))}</pre></div>"""
        else:
            route_panel = f"""<div class="panel" style="border-color:#9c4f36"><h3>路由执行失败</h3>
  <p class="meta">实际模型 未知（未取得响应） · 请求模型 {e(run.get('requested_model', ''))} · {run.get('latency_ms', 0)}ms</p>
  <p class="alert" role="alert">{e(run.get('error') or output.get('error', ''))}</p>
  <p class="muted">本次没有自动切换到备选模型，也没有自动重试。请回到策略页，明确选择备选后重新预览并确认。</p></div>"""
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">{e(run.get('provider', ''))} · {e(run.get('capability', ''))}</div>
<h1 style="font-size:38px;margin:4px 0 0">{e(output_title)}</h1></div>
<a class="btn secondary" href="/app/ai">返回记录</a></div>
<section class="grid two">
  <div class="panel"><h3>运行信息</h3><p class="meta">策略 {e(run.get('record_id', ''))} · 模型 {e(run.get('model', ''))}</p>
  <p class="meta">{run.get('latency_ms', 0)}ms · {run.get('input_tokens', 0)}→{run.get('output_tokens', 0)} tokens · {e(run.get('created_at', ''))}</p></div>
  <div class="panel"><h3>输出</h3><pre>{_json(output)}</pre></div>
</section>
{judge_panel}
{route_panel}
<div class="section-head"><h3>输入与请求快照</h3></div><pre>{_json(run.get('input', {}))}</pre>
"""
    return layout("AI 运行详情", body, "/app/ai")


def pending_page(pending: dict[str, Any], record: dict[str, Any], error: str = "") -> str:
    result = record["result"]
    is_route = pending.get("capability") == "route"
    pending_label = "路由执行请求" if is_route else "模型请求"
    route_note = (
        "<p class=\"muted\">模型名取自主选/备选。失败只记录为失败，不会自动切换或重试。</p>"
        if is_route
        else ""
    )
    if pending.get("status", "pending") == "pending":
        actions = f"""<form method="post" action="/app/ai/pending/{e(pending['id'])}/confirm">
    <input type="hidden" name="record_id" value="{e(record['id'])}">
    <p class="muted">点击确认即表示允许这次请求发往预览中的端点。不会自动重试，也不会把 Key 写入页面。</p>
    <button class="btn" type="submit">确认并发送</button>
  </form>
  <form method="post" action="/app/ai/pending/{e(pending['id'])}/cancel" style="margin-top:10px">
    <input type="hidden" name="record_id" value="{e(record['id'])}">
    <button class="btn secondary" type="submit">取消请求</button>
  </form>"""
    else:
        actions = f"""<p class="muted">这次确认已失效，不能继续发送。请回到策略页重新生成请求。</p>
  <a class="btn secondary" href="/app/policies/{e(record['id'])}">返回策略</a>"""
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">Confirmation required</div>
<h1 style="font-size:40px;margin:4px 0 0">确认后再外发</h1></div>{_badge(pending.get('status', 'pending'))}</div>
<p class="lede">这是一次发给 {e(pending.get('model', ''))} 的{pending_label}。确认前不会发起网络请求；配置、策略或发送内容发生变化时，原确认会作废。</p>
{route_note}
<section class="grid two">
  <div class="panel"><h3>请求预览</h3><pre>{e(pending.get('preview', ''))}</pre>
  <p class="meta">端点 {e(pending.get('request_json', {}).get('endpoint', ''))}</p>
  <p class="meta">消息 {len(pending.get('messages', []))} 条 · 步骤 {pending.get('step', 0)}</p>
  <p class="meta">请求摘要 <span class="mono">{e(pending.get('request_digest', ''))}</span></p>
  <p class="meta">配置摘要 <span class="mono">{e(pending.get('config_digest', ''))}</span></p>
  <p class="meta">策略版本 {pending.get('record_version', 0)} · {e(result.get('topic', ''))}</p></div>
  <div class="panel"><h3>确认操作</h3>
  {actions}</div>
</section>
<details><summary>查看完整请求消息</summary><pre>{_json(pending.get('messages', []))}</pre></details>
<details><summary>查看已执行工具历史</summary><pre>{_json(pending.get('tool_history', []))}</pre></details>
"""
    return layout("确认模型请求", body, "", error=error)


def settings_page(settings: dict[str, Any], message: str = "", error: str = "") -> str:
    key_status = (
        f'已保存，指纹 {e(settings.get("api_key_fingerprint", ""))}'
        if settings.get("api_key_saved")
        else "未保存"
    )
    selected_local = " selected" if settings.get("mode") == "local" else ""
    selected_byok = " selected" if settings.get("mode") == "byok" else ""
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">BYOK</div><h1 style="font-size:40px;margin:4px 0 0">模型设置</h1></div>
<a class="btn secondary" href="/app">返回工作台</a></div>
<form class="panel form-card" method="post" action="/app/settings/ai">
  <label>模式<select name="mode"><option value="local"{selected_local}>本地规则（不发网络请求）</option><option value="byok"{selected_byok}>BYOK（OpenAI 兼容端点）</option></select></label>
  <label>基础地址<input name="base_url" value="{e(settings.get('base_url', ''))}" placeholder="https://api.openai.com/v1"></label>
  <label>模型名（路由判断与四项能力的默认模型）<input name="model_name" value="{e(settings.get('model_name', ''))}" placeholder="gpt-4o-mini"></label>
  <div class="form-row">
    <label>超时秒数<input name="timeout_seconds" type="number" min="1" max="60" value="{e(settings.get('timeout_seconds', 20))}"></label>
    <label>输出 tokens<input name="max_output_tokens" type="number" min="64" max="4000" value="{e(settings.get('max_output_tokens', 900))}"></label>
  </div>
  <label>每日 BYOK 请求上限<input name="daily_limit" type="number" min="1" max="200" value="{e(settings.get('daily_limit', 20))}"></label>
  <label>API Key（留空保持不变）<input name="api_key" type="password" autocomplete="off" placeholder="sk-..."></label>
  <p class="meta">Key 状态：{key_status}。Key 只在服务端加密保存，浏览器不会读回明文。</p>
  <label><span><input name="clear_key" type="checkbox" value="1" style="width:auto;margin-right:6px">清除已保存 Key</span></label>
  <button class="btn" type="submit">保存设置</button>
</form>
<div class="card"><h3>边界</h3><p class="muted">本地模式只能生成硬约束草稿与解释/生成/观察辅助结果，不能完成路由判断；配置 BYOK 后，模型才在候选内选择主选/备选/升级，结果写回策略后才可采用。没有多租户认证、细粒度权限或真实供应商 SLA 验证。</p></div>
"""
    return layout("模型设置", body, "/app/settings/ai", message, error)


def help_page() -> str:
    body = """
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">Boundaries</div><h1 style="font-size:42px;margin:4px 0 0">怎么用，哪里不能信</h1></div>
<a class="btn secondary" href="/app">进入工作台</a></div>
<section class="grid two">
<div class="card"><h3>路由规则</h3><p class="muted">先按任务能力、单次成本、延迟、上下文窗口和质量下限过滤，只生成规则草稿；配置 BYOK 后由模型在候选内选择主选、备选与升级，程序校验模型名与硬约束后才写回。</p></div>
<div class="card"><h3>证据边界</h3><p class="muted">成本、延迟、上下文和质量分来自人工输入，不是供应商实时报价；真实流量下需要重新测量。导出的请求 ID 和淘汰原因只证明当时用了什么参数，不证明供应商未来价格。</p></div>
<div class="card"><h3>BYOK 外发</h3><p class="muted">切换到 BYOK 后，四项能力与实际路由执行都先创建待确认请求，展示端点、模型、输入与输出上限；确认后才发起一次请求。配置或策略变化会让原确认作废。</p></div>
<div class="card"><h3>路由执行</h3><p class="muted">采用策略后可把业务输入交给主选或备选。失败会留下运行记录，但不会自动换模型、不会自动重试；需要明确选择备选后重新预览确认。</p></div>
<div class="card"><h3>不声称</h3><p class="muted">当前是单机单用户工作台，不做多租户认证、权限隔离、真实账单对账、供应商 SLA 保证或屏幕阅读器全量验收。</p></div>
</section>
"""
    return layout("帮助与边界", body, "/help")


def empty(title: str, text: str, actions: str = "") -> str:
    return f'<div class="empty"><h2>{e(title)}</h2><p class="muted">{e(text)}</p>{actions}</div>'
