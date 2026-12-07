"""Capture deterministic UI evidence with a synthetic OpenAI-compatible server.

No real model, key, customer data or supplier endpoint is used. The only HTTP
model calls go to a loopback fake endpoint created by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import ai, domain, routing, server
from app.store import Store

SECRET = "sk-evidence-secret"


def policy_payload(topic="商品图质检", budget="0.02"):
    return {
        "topic": topic,
        "task_type": "vision",
        "budget": budget,
        "latency_sla": "3000",
        "context_tokens": "8192",
        "quality_floor": "70",
        "models": (
            "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
            "smart-vision | vision | 0.010 | 1500 | 32768 | 88\n"
            "premium-vision | vision | 0.030 | 900 | 65536 | 95\n"
            "tiny-text | text | 0.0005 | 300 | 4096 | 60"
        ),
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG: {path}")
    return struct.unpack(">II", data[16:24])


class FakeModel:
    def __init__(self):
        self.calls = 0
        self.targets: list[str] = []
        self.key_seen = False
        self.fail_models = {"failing-fast"}
        self.response_model = "synthetic-served-v1"

    def response(self, messages: list[dict], model: str) -> dict | str:
        system = messages[0].get("content", "")
        if "路由执行的目标模型" in system:
            return f"合成路由结果：{model} 已处理用户输入。"
        user = json.loads(messages[1].get("content", "{}"))
        if '"action":"list_excluded' in system:
            history = user.get("history") or []
            if not history:
                action = "list_excluded"
                args = {}
            elif history[-1]["tool"] == "list_excluded":
                excluded = history[-1]["result"].get("excluded") or []
                reasons = " ".join(str(reason) for model in excluded[:1] for reason in (model.get("reasons") or []))
                if "超过上限" in reasons:
                    action = "model_detail"
                    args = {"name": excluded[0]["name"]}
                elif excluded:
                    action = "cost_compare"
                    args = {}
                else:
                    action = "finish"
                    args = {}
            else:
                action = "finish"
                args = {}
            return {"action": action, "args": args, "reason": f"读取上一步工具结果后选择 {action}"}
        if '"verdict"' in system:
            return {
                "verdict": "usable",
                "risk": "low",
                "selected": "smart-vision",
                "fallback": "fast-vision",
                "escalation": "smart-vision",
                "rationale": "质量优先：smart-vision 的质量分 88，预算和延迟仍在硬约束内，作为主选更稳。",
                "confidence": 0.91,
                "findings": [{"qid": "smart-vision", "finding": "满足硬约束且质量高于 fast-vision。"}],
                "missing": [],
                "next_action": "采用并保留 fast-vision 为备选。",
            }
        if '"citations"' in system:
            return {
                "title": "为什么选 fast-vision",
                "body": "fast-vision 满足 vision、预算、延迟、上下文和质量下限，且成本最低。",
                "citations": ["fast-vision", "smart-vision"],
                "uncertainties": ["成本与延迟为人工输入。"],
            }
        return {
            "title": "路由策略备忘",
            "body": "# 商品图质检\n\n- 主选 fast-vision\n- 备选 smart-vision\n- 上线前复核报价",
            "suggestions": [{"qid": "fast-vision", "suggestion": "复核 800ms 是否为当前实测值。"}],
            "editable": True,
        }


class Handler(BaseHTTPRequestHandler):
    fake: FakeModel

    def do_POST(self):
        type(self).fake.calls += 1
        type(self).fake.targets.append(self.path)
        if self.headers.get("Authorization") == f"Bearer {SECRET}":
            type(self).fake.key_seen = True
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        model = str(payload.get("model", ""))
        if model in type(self).fake.fail_models:
            body = json.dumps({"error": {"message": f"合成失败：{model}"}}).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        content_value = type(self).fake.response(payload["messages"], model)
        content = content_value if isinstance(content_value, str) else json.dumps(content_value, ensure_ascii=False)
        body = json.dumps(
            {
                "model": type(self).fake.response_model,
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 80},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def wait_http(url: str) -> None:
    for _ in range(80):
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"server did not start: {url}")


def post_no_redirect(url: str, form: dict) -> tuple[int, str]:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    data = urllib.parse.urlencode(form).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"
    )
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="ui-evidence")
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    temporary = tempfile.TemporaryDirectory()
    db = Path(temporary.name) / "app.db"
    store = Store(db)

    # Seed local and blocked policies without any network call.
    store.save_settings(
        {
            "mode": "local",
            "base_url": "https://api.openai.com/v1",
            "model_name": "gpt-4o-mini",
            "timeout_seconds": "20",
            "max_output_tokens": "900",
            "daily_limit": "50",
        }
    )
    policy_a = store.save(domain.KIND, policy_payload(), domain.create(policy_payload()))
    policy_b_payload = policy_payload("客服对话摘要")
    policy_b_result = domain.apply_model_decision(
        domain.create(policy_b_payload),
        {
            "verdict": "usable",
            "risk": "low",
            "selected": "fast-vision",
            "fallback": "smart-vision",
            "escalation": "smart-vision",
            "rationale": "合成种子：成本优先，保留质量更高的备选。",
            "confidence": 0.8,
        },
        decided_by_model="synthetic-seed",
    )
    store.save(
        domain.KIND,
        policy_b_payload,
        domain.act({"result": policy_b_result, "payload": policy_b_payload}, "approve", {"note": "罗总"}),
    )
    route_payload = policy_payload("主选失败与备选演练")
    route_payload["models"] = (
        "failing-fast | vision | 0.001 | 800 | 8192 | 72\n"
        "recover-smart | vision | 0.010 | 1500 | 32768 | 88"
    )
    route_result = domain.apply_model_decision(
        domain.create(route_payload),
        {
            "verdict": "usable",
            "risk": "medium",
            "selected": "failing-fast",
            "fallback": "recover-smart",
            "escalation": "recover-smart",
            "rationale": "合成演练：主选先走低价端点，失败后由用户明确选择备选。",
            "confidence": 0.75,
        },
        decided_by_model="synthetic-seed",
    )
    route_policy = store.save(
        domain.KIND,
        route_payload,
        domain.act({"result": route_result, "payload": route_payload}, "approve", {"note": "罗总"}),
    )
    blocked_payload = policy_payload("低成本文档抽取", "0.0001")
    blocked = store.save(domain.KIND, blocked_payload, domain.create(blocked_payload))
    extra_payload = policy_payload("论文图表理解")
    store.save(domain.KIND, extra_payload, domain.create(extra_payload))
    observe_alt_payload = policy_payload("商品图质检")
    observe_alt_payload["models"] = (
        "low-quality | vision | 0.002 | 700 | 8192 | 45\n"
        "premium-vision | vision | 0.030 | 900 | 65536 | 95\n"
        "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
        "smart-vision | vision | 0.010 | 1500 | 32768 | 88"
    )
    observe_alt_result = domain.apply_model_decision(
        domain.create(observe_alt_payload),
        {
            "verdict": "usable",
            "risk": "low",
            "selected": "fast-vision",
            "fallback": "smart-vision",
            "escalation": "smart-vision",
            "rationale": "合成种子：同一业务目标下更换候选，用于工具结果驱动分支。",
            "confidence": 0.8,
        },
        decided_by_model="synthetic-seed",
    )
    observe_alt = store.save(
        domain.KIND,
        observe_alt_payload,
        domain.act({"result": observe_alt_result, "payload": observe_alt_payload}, "approve", {"note": "罗总"}),
    )
    local_runs = {
        capability: ai.preview(store, policy_a, capability)["run"] for capability in ("explain", "generate", "observe")
    }

    fake = FakeModel()
    Handler.fake = fake
    model_httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    model_port = model_httpd.server_address[1]
    model_thread = threading.Thread(target=model_httpd.serve_forever, daemon=True)
    model_thread.start()

    store.save_settings(
        {
            "mode": "byok",
            "base_url": f"http://127.0.0.1:{model_port}/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "10",
            "max_output_tokens": "900",
            "daily_limit": "50",
        },
        api_key=SECRET,
    )

    server.STORE = store
    app_httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    app_port = app_httpd.server_address[1]
    app_thread = threading.Thread(target=app_httpd.serve_forever, daemon=True)
    app_thread.start()
    base = f"http://127.0.0.1:{app_port}"
    wait_http(base + "/api/health")

    html_snapshots = []
    overflow = []
    files = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()

        def shot(name: str, path: str, width: int, height: int) -> None:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(base + path, wait_until="networkidle")
            page.screenshot(path=str(out / name), full_page=True)
            html_snapshots.append(page.content())
            overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
            page.close()
            target = out / name
            dimension = png_size(target)
            files.append(
                {"name": name, "path": path, "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
            )

        shot("01-landing-1280.png", "/", 1280, 900)
        shot("02-workbench-1280.png", "/app", 1280, 900)
        shot("03-policies-1280.png", "/app/policies", 1280, 900)
        shot("04-new-policy-1280.png", "/app/policies/new", 1280, 900)
        shot("05-policy-detail-1280.png", f"/app/policies/{policy_a['id']}", 1280, 1000)
        shot("06-policy-detail-768.png", f"/app/policies/{policy_a['id']}", 768, 1000)
        shot("07-policy-detail-390.png", f"/app/policies/{policy_a['id']}", 390, 844)
        shot("08-blocked-policy-1280.png", f"/app/policies/{blocked['id']}", 1280, 1000)
        shot("09-settings-1280.png", "/app/settings/ai", 1280, 900)
        shot("10-help-1280.png", "/help", 1280, 900)
        shot("12-local-explain-run-1280.png", f"/app/ai/runs/{local_runs['explain']['id']}", 1280, 900)
        shot("13-local-observe-run-1280.png", f"/app/ai/runs/{local_runs['observe']['id']}", 1280, 900)

        pending = ai.preview(store, policy_a, "judge", {"note": "请按质量优先选择"})["pending"]
        shot("14-pending-preview-1280.png", f"/app/ai/pending/{pending['id']}", 1280, 900)
        shot("15-pending-preview-390.png", f"/app/ai/pending/{pending['id']}", 390, 844)

        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + f"/app/ai/pending/{pending['id']}", wait_until="networkidle")
        with page.expect_navigation(wait_until="networkidle"):
            page.get_by_role("button", name="确认并发送").click()
        if "/app/ai/runs/" not in page.url:
            raise RuntimeError(f"judge confirmation did not finish: {page.url}")
        page.screenshot(path=str(out / "16-synthetic-judge-run-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        target = out / "16-synthetic-judge-run-1280.png"
        dimension = png_size(target)
        files.append(
            {"name": target.name, "path": "/app/ai/runs/*", "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
        )
        page.close()

        judge_run = next(
            run
            for run in store.list_runs(policy_a["id"])
            if run.get("capability") == "judge" and run.get("requested_model") == "synthetic-model"
        )
        policy_after = store.get(policy_a["id"])
        if policy_after["result"]["selected"] != "smart-vision" or policy_after["result"]["decision_source"] != "model":
            raise RuntimeError("model judge did not write a new route decision")
        shot("16b-model-route-applied-1280.png", f"/app/policies/{policy_a['id']}", 1280, 1100)

        explain_pending = ai.preview(store, policy_after, "explain")["pending"]
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + f"/app/ai/pending/{explain_pending['id']}", wait_until="networkidle")
        with page.expect_navigation(wait_until="networkidle"):
            page.get_by_role("button", name="确认并发送").click()
        if "/app/ai/runs/" not in page.url:
            raise RuntimeError(f"explain confirmation did not finish: {page.url}")
        page.screenshot(path=str(out / "17-synthetic-explain-run-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        target = out / "17-synthetic-explain-run-1280.png"
        dimension = png_size(target)
        files.append(
            {"name": target.name, "path": "/app/ai/runs/*", "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
        )
        page.close()

        generate_pending = ai.preview(store, policy_after, "generate")["pending"]
        generate_outcome = ai.confirm(store, generate_pending["id"], policy_a)
        if generate_outcome["kind"] != "run":
            raise RuntimeError("generate confirmation did not finish")

        def run_observe(item: dict, label: str):
            observe_pending = ai.preview(store, item, "observe", {})["pending"]
            tools = []
            evidence = {}
            first_result = {}
            outcome = ai.confirm(store, observe_pending["id"], item)
            while outcome["kind"] == "pending":
                tools.append(outcome["tool"])
                history = outcome["pending"].get("tool_history", [])
                if history and not first_result:
                    first_result = history[-1]
                if history:
                    evidence[history[-1]["tool"]] = sorted(history[-1]["result"].keys())
                outcome = ai.confirm(store, outcome["pending"]["id"], item)
            observe_run = outcome["run"]
            tools.extend(step["tool"] for step in observe_run["output"].get("steps", []) if step["tool"] not in tools)
            return observe_run, tools, evidence, {
                "label": label,
                "tool": first_result.get("tool", ""),
                "result_digest": domain.digest(first_result.get("result", {})),
                "first_excluded": (first_result.get("result", {}).get("excluded") or [{}])[0],
                "next_action": tools[1] if len(tools) > 1 else "",
            }

        observe_run, tools, observe_evidence, observe_a = run_observe(policy_after, "预算淘汰")
        cost_run, cost_tools, cost_evidence, observe_b = run_observe(observe_alt, "质量淘汰")
        if observe_a["tool"] != observe_b["tool"] or observe_a["next_action"] == observe_b["next_action"]:
            raise RuntimeError("工具结果驱动分支证据不成立")
        if observe_a["next_action"] != "model_detail" or observe_b["next_action"] != "cost_compare":
            raise RuntimeError(f"观察分支与合成工具结果不一致：{observe_a} / {observe_b}")
        shot("18-observe-final-run-1280.png", f"/app/ai/runs/{observe_run['id']}", 1280, 900)
        shot("18b-observe-alt-run-1280.png", f"/app/ai/runs/{cost_run['id']}", 1280, 900)
        shot("11-ai-audit-1280.png", "/app/ai", 1280, 900)

        shot("19-workbench-390.png", "/app", 390, 844)
        shot("20-policies-390.png", "/app/policies", 390, 844)
        shot("21-new-policy-390.png", "/app/policies/new", 390, 844)

        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + "/app/policies/new", wait_until="networkidle")
        page.get_by_label("路由主题").focus()
        page.keyboard.type("键盘创建的路由")
        page.get_by_label("任务类型").fill("vision")
        page.get_by_label("单次成本上限（USD）").fill("0.02")
        page.get_by_label("延迟上限（ms）").fill("3000")
        page.get_by_label("最小上下文窗口（tokens）").fill("8192")
        page.get_by_label("质量下限（0-100）").fill("70")
        page.get_by_label("候选模型（每行：名称 | 能力,能力 | 成本USD | 延迟ms | 上下文tokens | 质量分）").fill(
            "kbd-fast | general,vision | 0.002 | 900 | 8192 | 75\nkbd-smart | vision | 0.012 | 1400 | 32768 | 90"
        )
        page.screenshot(path=str(out / "22-keyboard-new-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        target = out / "22-keyboard-new-1280.png"
        dimension = png_size(target)
        files.append(
            {"name": target.name, "path": "/app/policies/new", "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
        )
        page.get_by_role("button", name="保存硬约束草稿").focus()
        with page.expect_navigation(wait_until="networkidle"):
            page.keyboard.press("Enter")
        page.screenshot(path=str(out / "23-keyboard-created-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        target = out / "23-keyboard-created-1280.png"
        dimension = png_size(target)
        files.append(
            {"name": target.name, "path": "/app/policies/*", "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
        )
        keyboard_url = page.url
        page.close()

        export_url = base + f"/app/policies/{policy_a['id']}/export"
        with urllib.request.urlopen(export_url, timeout=10) as response:
            export_bytes = response.read()
        export_path = out / "exports" / "policy-export.json"
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_bytes(export_bytes)
        export_data = json.loads(export_bytes)
        files.append(
            {
                "name": "policy-export.json",
                "path": f"/app/policies/{policy_a['id']}/export",
                "bytes": export_path.stat().st_size,
                "sha256": sha256(export_path),
            }
        )

        before = fake.calls
        drift_pending = ai.preview(store, policy_after, "judge")["pending"]
        store.save_settings(
            {
                "mode": "byok",
                "base_url": f"http://127.0.0.1:{model_port}/v1",
                "model_name": "drift-model",
                "timeout_seconds": "10",
                "max_output_tokens": "900",
                "daily_limit": "50",
            }
        )
        drift_status, drift_html = post_no_redirect(
            base + f"/app/ai/pending/{drift_pending['id']}/confirm", {"record_id": policy_a["id"]}
        )
        after = fake.calls
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(drift_html)
        page.screenshot(path=str(out / "24-drift-blocked-1280.png"), full_page=True)
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        html_snapshots.append(page.content())
        target = out / "24-drift-blocked-1280.png"
        dimension = png_size(target)
        files.append(
            {"name": target.name, "path": f"/app/ai/pending/{drift_pending['id']}/confirm", "bytes": target.stat().st_size, "sha256": sha256(target), "width": dimension[0], "height": dimension[1]}
        )
        page.close()

        route_item = store.get(route_policy["id"])
        shot("25-route-approved-1280.png", f"/app/policies/{route_item['id']}", 1280, 1100)
        main_pending = routing.preview(store, route_item, {"input_text": "请把这段客服对话整理成三条行动项"})["pending"]
        main_fail = routing.confirm(store, main_pending["id"], route_item)["run"]
        shot("26-route-main-failure-1280.png", f"/app/ai/runs/{main_fail['id']}", 1280, 900)
        fallback_pending = routing.preview(
            store,
            route_item,
            {"input_text": "请把这段客服对话整理成三条行动项", "model_name": "recover-smart"},
        )["pending"]
        shot("27-route-fallback-pending-1280.png", f"/app/ai/pending/{fallback_pending['id']}", 1280, 900)
        fallback_run = routing.confirm(store, fallback_pending["id"], route_item)["run"]
        shot("28-route-fallback-success-1280.png", f"/app/ai/runs/{fallback_run['id']}", 1280, 900)

        route_export_url = base + f"/app/policies/{route_item['id']}/export"
        with urllib.request.urlopen(route_export_url, timeout=10) as response:
            route_export_bytes = response.read()
        route_export_path = out / "exports" / "route-policy-export.json"
        route_export_path.parent.mkdir(parents=True, exist_ok=True)
        route_export_path.write_bytes(route_export_bytes)
        route_export_data = json.loads(route_export_bytes)
        files.append(
            {
                "name": "route-policy-export.json",
                "path": f"/app/policies/{route_item['id']}/export",
                "bytes": route_export_path.stat().st_size,
                "sha256": sha256(route_export_path),
            }
        )
        browser.close()

    app_httpd.shutdown()
    app_httpd.server_close()
    app_thread.join(timeout=2)
    model_httpd.shutdown()
    model_httpd.server_close()
    model_thread.join(timeout=2)

    key_leak = any(SECRET in html for html in html_snapshots)
    key_leak = key_leak or SECRET in export_path.read_text(encoding="utf-8")
    manifest = {
        "version": domain.VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "horizontal_overflow": any(overflow),
        "real_model_sent": False,
        "synthetic_model_calls": fake.calls,
        "synthetic_http_targets": [{"path": path} for path in fake.targets],
        "key_leak": key_leak,
        "synthetic_key_seen": fake.key_seen,
        "drift_blocked": {
            "http_status": drift_status,
            "model_calls_before": before,
            "model_calls_after": after,
            "pending_status": store.get_pending(drift_pending["id"])["status"],
            "result": "blocked_before_send" if drift_status == 409 and after == before else "unexpected",
            "confirm_hidden": "确认并发送" not in drift_html,
        },
        "observe_branches": {
            "budget_excluded": {
                "tools": tools,
                "step_count": len(observe_run["output"].get("steps", [])),
                "tool_result_keys": observe_evidence,
                "first_tool": observe_a["tool"],
                "first_result_digest": observe_a["result_digest"],
                "first_excluded": observe_a["first_excluded"],
                "next_action": observe_a["next_action"],
            },
            "quality_excluded": {
                "tools": cost_tools,
                "step_count": len(cost_run["output"].get("steps", [])),
                "tool_result_keys": cost_evidence,
                "first_tool": observe_b["tool"],
                "first_result_digest": observe_b["result_digest"],
                "first_excluded": observe_b["first_excluded"],
                "next_action": observe_b["next_action"],
            },
            "same_tool": observe_a["tool"] == observe_b["tool"],
            "different_results": observe_a["result_digest"] != observe_b["result_digest"],
            "different_next_actions": observe_a["next_action"] != observe_b["next_action"],
        },
        "route_execution": {
            "main_status": main_fail["status"],
            "main_requested_model": main_fail["requested_model"],
            "main_actual_model": main_fail["model"],
            "main_response_model": main_fail["response_model"],
            "main_actual_model_source": main_fail["output"]["actual_model_source"],
            "main_used_fallback": main_fail["used_fallback"],
            "fallback_status": fallback_run["status"],
            "fallback_requested_model": fallback_run["requested_model"],
            "fallback_actual_model": fallback_run["model"],
            "fallback_response_model": fallback_run["response_model"],
            "fallback_actual_model_source": fallback_run["output"]["actual_model_source"],
            "fallback_used_fallback": fallback_run["used_fallback"],
            "auto_fallback": False,
            "route_runs": len([run for run in store.list_runs(route_item["id"]) if run.get("capability") == "route"]),
            "export_route_runs": len(route_export_data.get("route_runs", [])),
            "export_auto_fallback": route_export_data["boundary"]["route_failure_auto_fallback"],
            "export_provenance": route_export_data.get("model_provenance", {}),
        },
        "model_route_decision": {
            "rule_draft_selected": policy_a["result"]["selected"],
            "model_selected": policy_after["result"]["selected"],
            "model_fallback": policy_after["result"]["fallback"],
            "model_escalation": policy_after["result"]["escalation"],
            "decision_source": policy_after["result"]["decision_source"],
            "decided_by_model": policy_after["result"]["model_decision"]["decided_by_model"],
            "decided_by_requested_model": policy_after["result"]["model_decision"].get("decided_by_requested_model", ""),
            "judge_run_id": judge_run["id"],
            "judge_run_status": judge_run["status"],
            "applied_selected": judge_run["output"]["applied_selected"],
            "policy_status": policy_after["result"]["status"],
        },
        "local_runs": store.run_counts()["local"],
        "byok_runs": store.run_counts()["byok"],
        "policies": {"draft_decided": policy_after["id"], "blocked": blocked["id"]},
        "keyboard_url": keyboard_url,
        "export_record_id": export_data["record"]["id"],
        "export_selected": export_data["record"]["result"]["selected"],
        "export_key_material_included": export_data["boundary"]["key_material_included"],
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.cleanup()
    print(json.dumps({key: manifest[key] for key in ("version", "synthetic_model_calls", "drift_blocked", "observe_branches", "route_execution", "local_runs", "byok_runs")}, ensure_ascii=False))


if __name__ == "__main__":
    main()

