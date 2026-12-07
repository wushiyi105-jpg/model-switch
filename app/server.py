from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import ai, domain, routing, ui
from .store import Store

STORE: Store | None = None
ID = r"([a-f0-9]{12})"


def _json(data: object, code: int = 200) -> tuple[int, str, str]:
    return code, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)


def _html(body: str, code: int = 200) -> tuple[int, str, str]:
    return code, "text/html; charset=utf-8", body


class Handler(BaseHTTPRequestHandler):
    server_version = "ModelSwitch/0.2.3"

    def _send(self, code: int, content_type: str, body: str, headers: dict[str, str] | None = None) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _read_form(self) -> dict[str, str]:
        length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        raw = self.rfile.read(length).decode("utf-8")
        return {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}

    def _store(self) -> Store:
        if STORE is None:
            raise RuntimeError("store not initialized")
        return STORE

    def _record(self, rid: str) -> dict | None:
        item = self._store().get(rid)
        if not item or item.get("kind") != domain.KIND:
            return None
        return item

    def _pending_record(self, pending_id: str) -> tuple[dict, dict] | None:
        pending = self._store().get_pending(pending_id)
        if not pending:
            return None
        record = self._record(pending["record_id"])
        if not record:
            return None
        return pending, record

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        store = self._store()
        if path == "/":
            return self._send(*_html(ui.landing()))
        if path == "/app":
            return self._send(
                *_html(
                    ui.workbench(
                        store.list(domain.KIND),
                        store.dashboard(),
                        store.run_counts(),
                        query.get("msg", [""])[-1],
                        query.get("err", [""])[-1],
                    )
                )
            )
        if path == "/app/policies":
            status = query.get("status", [""])[-1]
            q = query.get("q", [""])[-1].strip().lower()
            items = store.list(domain.KIND, limit=500)
            if status:
                items = [item for item in items if item["result"].get("status") == status]
            if q:
                items = [
                    item
                    for item in items
                    if q in str(item["result"].get("topic", "")).lower()
                    or q in str(item["result"].get("task_type", "")).lower()
                    or q in str(item["result"].get("summary", "")).lower()
                ]
            return self._send(
                *_html(
                    ui.policies_page(
                        items, status, q, query.get("msg", [""])[-1], query.get("err", [""])[-1]
                    )
                )
            )
        if path == "/app/policies/new":
            return self._send(*_html(ui.new_page()))
        match = re.fullmatch(r"/app/policies/" + ID, path)
        if match:
            item = self._record(match.group(1))
            if not item:
                return self._send(*_html(ui.layout("未找到", ui.empty("策略不存在", "返回列表重新选择一条策略。")), 404))
            runs = store.list_runs(item["id"])
            pending = (store.list_pending(item["id"]) or [None])[0]
            return self._send(
                *_html(
                    ui.detail_page(
                        item, runs, pending, query.get("msg", [""])[-1], query.get("err", [""])[-1]
                    )
                )
            )
        match = re.fullmatch(r"/app/policies/" + ID + r"/export", path)
        if match:
            item = self._record(match.group(1))
            if not item:
                return self._send(*_json({"error": "not found"}, 404))
            data = {
                "product": domain.TITLE,
                "version": domain.VERSION,
                "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "record": item,
                "context": domain.policy_context(store.context_records()),
                "runs": store.list_runs(item["id"]),
                "route_runs": [run for run in store.list_runs(item["id"]) if run.get("capability") == "route"],
                "model_provenance": {
                    "actual_model_source": "response_body",
                    "unknown_when_absent": True,
                    "requested_never_substituted": True,
                },
                "boundary": {
                    "identity_authenticated": False,
                    "multi_tenant": False,
                    "real_model_sent": False,
                    "supplier_price_live": False,
                    "screen_reader_tested": False,
                    "key_material_included": False,
                    "route_execution_requires_confirmation": True,
                    "route_failure_auto_fallback": False,
                    "model_route_decision_requires_byok": True,
                    "rule_draft_cannot_be_approved": True,
                },
            }
            return self._send(*_json(data))
        if path == "/app/ai":
            return self._send(*_html(ui.ai_page(store.list_runs(), store.run_counts())))
        match = re.fullmatch(r"/app/ai/runs/" + ID, path)
        if match:
            run = store.get_run(match.group(1))
            if not run:
                return self._send(*_html(ui.layout("未找到", ui.empty("AI 记录不存在", "返回 AI 记录列表。")), 404))
            return self._send(*_html(ui.run_detail(run)))
        match = re.fullmatch(r"/app/ai/pending/" + ID, path)
        if match:
            pair = self._pending_record(match.group(1))
            if not pair:
                return self._send(*_html(ui.layout("未找到", ui.empty("待确认请求不存在", "可能已过期或被处理。")), 404))
            pending, record = pair
            if pending["status"] == "completed":
                try:
                    recovered = store.recover_confirmation(pending["id"], record["id"])
                except ValueError as exc:
                    return self._send(*_html(ui.pending_page(pending, record, str(exc)), 409))
                if recovered["kind"] == "run":
                    return self._send(303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/runs/{recovered['run']['id']}"})
                return self._send(
                    303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/pending/{recovered['pending']['id']}"}
                )
            return self._send(*_html(ui.pending_page(pending, record)))
        if path == "/app/settings/ai":
            saved = "设置已保存。" if query.get("saved", [""])[-1] else ""
            return self._send(*_html(ui.settings_page(store.get_settings(), saved, query.get("err", [""])[-1])))
        if path == "/help":
            return self._send(*_html(ui.help_page()))
        if path == "/api/health":
            return self._send(*_json({"status": "ok", "product": domain.TITLE, "version": domain.VERSION}))
        if path == "/api/policies":
            return self._send(*_json(store.list(domain.KIND)))
        return self._send(*_html(ui.layout("未找到", ui.empty("页面不存在", "检查网址或返回工作台。")), 404))

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        form = self._read_form()
        store = self._store()
        try:
            if path == "/app/policies/create":
                result = domain.create(form, existing=store.list(domain.KIND))
                item = store.save(domain.KIND, form, result)
                return self._send(303, "text/plain; charset=utf-8", "", {"Location": f"/app/policies/{item['id']}"})
            match = re.fullmatch(r"/app/policies/" + ID + r"/act", path)
            if match:
                item = self._record(match.group(1))
                if not item:
                    raise ValueError("策略不存在")
                result = domain.act(item, form.get("action", ""), form)
                item = store.update_result(item["id"], result, expected_version=int(item["version"]))
                label = {"reroute": "已重新路由", "approve": "已采用", "archive": "已归档"}.get(form.get("action", ""), "已更新")
                return self._send(
                    303,
                    "text/plain; charset=utf-8",
                    "",
                    {"Location": f"/app/policies/{item['id']}?msg={quote(label)}"},
                )
            match = re.fullmatch(r"/app/policies/" + ID + r"/route/preview", path)
            if match:
                item = self._record(match.group(1))
                if not item:
                    raise ValueError("策略不存在")
                outcome = routing.preview(store, item, form)
                return self._send(
                    303,
                    "text/plain; charset=utf-8",
                    "",
                    {"Location": f"/app/ai/pending/{outcome['pending']['id']}"},
                )
            match = re.fullmatch(r"/app/policies/" + ID + r"/ai/(judge|explain|generate|observe)", path)
            if match:
                item = self._record(match.group(1))
                if not item:
                    raise ValueError("策略不存在")
                outcome = ai.preview(store, item, match.group(2), form)
                if outcome["kind"] == "run":
                    return self._send(303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/runs/{outcome['run']['id']}"})
                return self._send(
                    303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/pending/{outcome['pending']['id']}"}
                )
            match = re.fullmatch(r"/app/ai/pending/" + ID + r"/confirm", path)
            if match:
                record_id = form.get("record_id", "")
                item = self._record(record_id)
                if not item:
                    raise ValueError("策略不存在")
                pending = store.get_pending(match.group(1), record_id)
                if pending and pending.get("capability") == "route":
                    outcome = routing.confirm(store, match.group(1), item)
                else:
                    outcome = ai.confirm(store, match.group(1), item)
                if outcome["kind"] == "run":
                    return self._send(303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/runs/{outcome['run']['id']}"})
                return self._send(
                    303, "text/plain; charset=utf-8", "", {"Location": f"/app/ai/pending/{outcome['pending']['id']}"}
                )
            match = re.fullmatch(r"/app/ai/pending/" + ID + r"/cancel", path)
            if match:
                record_id = form.get("record_id", "")
                store.cancel_pending(match.group(1), record_id)
                return self._send(
                    303,
                    "text/plain; charset=utf-8",
                    "",
                    {"Location": f"/app/policies/{record_id}?msg={quote('已取消待确认请求')}"},
                )
            if path == "/app/settings/ai":
                store.save_settings(form, api_key=form.get("api_key", ""), clear_key=bool(form.get("clear_key")))
                return self._send(303, "text/plain; charset=utf-8", "", {"Location": "/app/settings/ai?saved=1"})
        except ValueError as exc:
            if path == "/app/policies/create":
                return self._send(*_html(ui.new_page(form, str(exc)), 400))
            if path == "/app/settings/ai":
                return self._send(*_html(ui.settings_page(store.get_settings(), error=str(exc)), 400))
            match = re.fullmatch(r"/app/policies/" + ID + r"/act", path)
            if match:
                item = self._record(match.group(1))
                if item:
                    return self._send(*_html(ui.detail_page(item, store.list_runs(item["id"]), None, error=str(exc)), 400))
            match = re.fullmatch(r"/app/policies/" + ID + r"/route/preview", path)
            if match:
                item = self._record(match.group(1))
                if item:
                    return self._send(*_html(ui.detail_page(item, store.list_runs(item["id"]), None, error=str(exc)), 400))
            if path.startswith("/app/ai/pending/"):
                pair = self._pending_record(path.split("/")[4])
                if pair:
                    return self._send(*_html(ui.pending_page(pair[0], pair[1], str(exc)), 409))
            return self._send(*_html(ui.layout("操作失败", ui.empty("操作未完成", str(exc))), 400))
        except Exception as exc:
            return self._send(*_html(ui.layout("操作失败", ui.empty("操作未完成", str(exc))), 500))
        return self._send(*_html(ui.layout("未找到", ui.empty("页面不存在", "检查网址或返回工作台。")), 404))

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main(argv: list[str] | None = None) -> None:
    global STORE
    parser = argparse.ArgumentParser(description=domain.TITLE)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    STORE = Store(args.db)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"{domain.TITLE} {domain.VERSION} running at http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()

