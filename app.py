# -*- coding: utf-8 -*-
"""本地 Web 配置页面：框选识别区域、设置参数、控制答题引擎、查看实时日志。"""
import base64, io, json, os, re, shutil, subprocess, time
from collections import deque

import mss
from PIL import Image
from flask import Flask, jsonify, render_template, request

import code as engine

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")

app = Flask(__name__)
logs = deque(maxlen=300)


def load_config():
    cfg = dict(engine.DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print(f"读取配置失败: {e}")
    return cfg


config = load_config()


def find_chrome():
    """按常见安装位置找 Chrome；也可用 CHROME 环境变量指定。"""
    env_path = os.environ.get("CHROME", "").strip()
    if env_path and os.path.exists(env_path):
        return env_path
    candidates = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return shutil.which("chrome") or shutil.which("google-chrome")


def cdp_port(cfg):
    m = re.search(r":(\d+)(?:/|$)", str(cfg.get("cdp_url", "")))
    return int(m.group(1)) if m else 9222


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    logs.append(line)
    print(line, flush=True)


bot = engine.AnswerBot(config, log_callback=log)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config")
def get_config():
    return jsonify(config)


@app.route("/api/config", methods=["POST"])
def set_config():
    global config
    data = request.get_json(silent=True) or {}
    config.update(data)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    bot.update_config(config)
    log("[配置] 已保存")
    return jsonify({"ok": True, "config": config})


@app.route("/api/open_browsers", methods=["POST"])
def open_browsers():
    """按当前选择的答案来源，启动带 CDP 的调试版 Chrome 并打开对应网页。"""
    data = request.get_json(silent=True) or {}
    source = str(data.get("answer_source") or config.get("answer_source") or "web").strip()
    web_ai_url = str(data.get("web_ai_url") or config.get("web_ai_url") or "").strip()
    keyword = str(data.get("web_url_keyword") or config.get("web_url_keyword") or "").strip()

    if source == "deepseek":
        urls, label = ["https://chat.deepseek.com"], "DeepSeek"
    elif source == "custom_web":
        if web_ai_url:
            urls = [web_ai_url]
        elif keyword and "://" in keyword:
            urls = [keyword]
        elif keyword and "." in keyword:
            urls = ["https://" + keyword]
        else:
            return jsonify({"ok": False, "error": "自定义网页 AI 需填写目标网页地址（web_ai_url），或填一个域名形式的地址关键词"}), 400
        label = "自定义网页 AI"
    else:
        urls, label = ["https://www.doubao.com"], "豆包"

    chrome = find_chrome()
    if not chrome:
        return jsonify({"ok": False, "error": "未找到 Chrome，请安装 Chrome 或设置 CHROME 环境变量"}), 400
    profile = os.path.join(BASE_DIR, "chrome-profile")
    try:
        os.makedirs(profile, exist_ok=True)
    except Exception as e:
        return jsonify({"ok": False, "error": f"创建浏览器配置目录失败: {e}"}), 500
    port = cdp_port(config)
    args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check"] + urls
    try:
        subprocess.Popen(args, close_fds=True)
    except Exception as e:
        return jsonify({"ok": False, "error": f"启动 Chrome 失败: {e}"}), 500
    log(f"[浏览器] 已启动 Chrome（CDP {port}），打开{label}")
    return jsonify({"ok": True, "chrome": chrome, "port": port, "source": source, "urls": urls})


@app.route("/api/screenshot")
def screenshot():
    """返回主屏截图（缩放后）供页面框选，附带屏幕原点与缩放比例。"""
    with mss.mss() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    max_w = 1360
    scale = 1.0
    if img.width > max_w:
        scale = max_w / img.width
        img = img.resize((max_w, int(img.height * scale)))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=78)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return jsonify({
        "image": "data:image/jpeg;base64," + b64,
        "left": mon["left"], "top": mon["top"],
        "screen_width": mon["width"], "screen_height": mon["height"],
        "scale": scale,
    })


@app.route("/api/status")
def status():
    return jsonify({"status": bot.status(), "logs": list(logs)})


@app.route("/api/start", methods=["POST"])
def start():
    bot.start()
    return jsonify({"ok": True})


@app.route("/api/pause", methods=["POST"])
def pause():
    bot.pause()
    return jsonify({"ok": True})


@app.route("/api/stop", methods=["POST"])
def stop():
    bot.stop()
    return jsonify({"ok": True})


if __name__ == "__main__":
    log("[系统] Web 配置页面已启动，浏览器访问 http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
