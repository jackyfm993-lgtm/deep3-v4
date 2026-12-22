
import os
import json
import time
import secrets
import threading
import urllib.request
import urllib.error
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

AUTH_CENTER_URL = os.environ.get(
    "AUTH_CENTER_URL",
    "https://jianyi2-secure.onrender.com"
).rstrip("/")

SESSION_SECRET = os.environ.get("DEEP3_SESSION_SECRET", "")
if len(SESSION_SECRET) < 32:
    raise SystemExit("DEEP3_SESSION_SECRET must be at least 32 characters")

sessions = {}
session_lock = threading.Lock()
audit_lock = threading.Lock()
calls = deque()

def verify_license(code, device_id):
    payload = json.dumps({
        "code": code,
        "device_id": device_id
    }).encode()

    req = urllib.request.Request(
        AUTH_CENTER_URL + "/api/license/check",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            result = json.loads(response.read())
            return result.get("ok") is True
    except Exception:
        return False

class Handler(BaseHTTPRequestHandler):

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def html_error(self, status, message):
        body = (
            "<!doctype html><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<h2>" + message + "</h2>"
            "<a href='" + AUTH_CENTER_URL + "'>返回授权中心</a>"
        ).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def get_session(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        item = cookie.get("deep3_session")
        return item.value if item else None

    def authorized(self):
        sid = self.get_session()
        if not sid:
            return False

        with session_lock:
            record = sessions.get(sid)

        if not record or record["expires"] < time.time():
            return False

        # 每60秒重新向授权中心核验一次
        if time.time() - record["checked"] >= 60:
            if not verify_license(record["code"], record["device"]):
                with session_lock:
                    sessions.pop(sid, None)
                return False

            with session_lock:
                if sid in sessions:
                    sessions[sid]["checked"] = time.time()

        return True

    def do_HEAD(self):
        self.send_response(200 if urlsplit(self.path).path == "/health" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path

        if path == "/health":
            return self.reply(200, {"status": "ok"})

        if path == "/logout":
            sid = self.get_session()
            with session_lock:
                sessions.pop(sid, None)
            self.send_response(303)
            self.send_header("Set-Cookie",
                "deep3_session=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax")
            self.send_header("Location", AUTH_CENTER_URL)
            self.end_headers()
            return

        if path != "/":
            return self.reply(404, {"error": "Not found"})

        if not self.authorized():
            return self.html_error(401, "授权无效或已过期，请重新激活。")

        try:
            body = Path(__file__).with_name("index.html").read_bytes()
        except Exception:
            return self.reply(500, {"error": "index.html missing"})

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlsplit(self.path).path

        if path == "/auth":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n < 4096:
                    return self.html_error(400, "无效的授权信息")

                raw = self.rfile.read(n).decode()
                data = parse_qs(raw)
                code = data.get("code", [""])[0].strip().upper()
                device = data.get("device_id", [""])[0].strip()

                if not code or not device or len(device) > 200:
                    return self.html_error(400, "缺少授权码或设备标识")

                if not verify_license(code, device):
                    return self.html_error(403, "授权验证失败，请返回授权中心重新激活。")

                sid = secrets.token_urlsafe(32)

                with session_lock:
                    sessions[sid] = {
                        "code": code,
                        "device": device,
                        "checked": time.time(),
                        "expires": time.time() + 8 * 3600
                    }

                self.send_response(303)
                self.send_header(
                    "Set-Cookie",
                    "deep3_session=" + sid +
                    "; Path=/; Max-Age=28800; HttpOnly; Secure; SameSite=Lax"
                )
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            except Exception:
                return self.html_error(400, "授权请求处理失败")

        if path != "/api/audit":
            return self.reply(404, {"error": "Not found"})

        if not self.authorized():
            return self.reply(401, {"error": "授权无效或已过期"})

        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n < 4096:
                raise ValueError()

            d = json.loads(self.rfile.read(n))
            s = d["summary"]
            model = d["model"]

            if model not in ("deepseek-flash", "deepseek-v4-pro"):
                raise ValueError()

            if set(s) != {"total", "banker", "player", "tie"}:
                raise ValueError()

            if not all(type(v) == int and 0 <= v <= 10000000 for v in s.values()):
                raise ValueError()

        except Exception:
            return self.reply(400, {"error": "无效数据"})

        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            return self.reply(503, {"error": "服务器尚未配置 API Key"})

        with audit_lock:
            now = time.monotonic()
            while calls and now - calls[0] > 86400:
                calls.popleft()

            if len(calls) >= 5:
                return self.reply(429, {
                    "error": "每24小时最多5次云端分析"
                })

            calls.append(now)

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "用中文审计历史汇总数据的一致性、样本量和统计局限。不要预测下一局、提供下注建议或声称存在盈利优势。"
                },
                {
                    "role": "user",
                    "content": json.dumps(s)
                }
            ],
            "max_tokens": 1200,
            "thinking": {"type": "disabled"}
        }

        try:
            req = urllib.request.Request(
                "https://api.deepseek.com/chat/completions",
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json"
                }
            )

            with urllib.request.urlopen(req, timeout=35) as response:
                result = json.load(response)

            self.reply(200, {
                "report": result["choices"][0]["message"]["content"],
                "usage": result.get("usage", {})
            })

        except urllib.error.HTTPError as e:
            self.reply(502, {
                "error": "DeepSeek HTTP " + str(e.code)
            })
        except Exception:
            self.reply(502, {
                "error": "DeepSeek 请求失败，请检查网络或响应格式"
            })


if __name__ == "__main__":
    ThreadingHTTPServer(
        ("0.0.0.0", int(os.environ.get("PORT", "8000"))),
        Handler
    ).serve_forever()
