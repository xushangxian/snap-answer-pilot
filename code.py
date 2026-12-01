# -*- coding: utf-8 -*-
"""
答题引擎：固定区域截图 -> OCR -> 豆包/DeepSeek 网页版/自定义 API -> 解析答案 -> 点击选项 -> 提交
支持两个独立区域：题目识别区（题干+选项文字）、答题按钮区（底部 A/B/C/D 按钮）。
题型从顶部标签 OCR 识别，也可手动指定。
作为模块供 app.py（Web 配置页）调用。
"""
import ctypes, hashlib, json, os, random, re, threading, time, urllib.error, urllib.request

ctypes.windll.shcore.SetProcessDpiAwareness(2)   # 消除 Windows 缩放导致的坐标错位

import mss
import numpy as np
from PIL import Image
import pyautogui
import pyperclip
from rapidocr_onnxruntime import RapidOCR
from playwright.sync_api import sync_playwright

pyautogui.FAILSAFE = True        # 鼠标移到左上角可紧急中断
pyautogui.PAUSE = 0.04

BASE_DIR  = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CONFIG = {
    "region": None,                       # 题目识别区 {"left":x,"top":y,"width":w,"height":h}
    "answer_region": None,                # 答题按钮区（底部 A/B/C/D 那一排）
    "submit_region": None,                # 提交按钮区（可选，框选"下一题"按钮）
    "finish_region": None,                # 交卷弹窗区（可选，框选弹窗；留空则全屏检测）
    "answer_button_count": 4,             # 答题按钮个数（单选/多选通常 4，判断通常 2）
    "question_type_override": "auto",     # auto / 单选题 / 多选题 / 判断题
    "cdp_url": "http://127.0.0.1:9222",
    "answer_source": "web",               # web=网页豆包 / deepseek=网页DeepSeek / custom_web=自定义网页AI / api=自定义接口
    "web_ai_url": "",                     # custom_web：一键打开的目标网页地址
    "web_url_keyword": "",                # custom_web 必填：调试版 Chrome 中目标网页地址关键词
    "web_input_selector": "",             # 输入框 CSS 选择器，留空用常见兜底
    "web_answer_selector": "",            # 回答容器 CSS 选择器，留空用常见兜底
    "web_send_selector": "",              # 发送按钮 CSS 选择器，留空则回车发送
    "api_base_url": "https://ark.cn-beijing.volces.com/api/v3",  # 任意 OpenAI 兼容 base_url
    "api_key": "",
    "api_model": "",                      # 模型名 / 接入点 ID，按服务商要求填
    "api_disable_thinking": False,        # 仅部分服务商支持 thinking 字段，默认不加
    "ans_timeout": 60,                    # 网页模式建议 60 秒；API 模式 20-30 秒通常够
    "answer_retries": 1,                  # 引擎层：整题失败后重试次数，仍失败则跳过该题
    "api_net_retries": 3,                 # HTTP 层：单次请求遇网络波动的内部重试次数（指数退避）
    "stable_wait": 0.50,                  # 翻页等待，建议 0.4-0.8 秒
    "submit_wait": 0.80,                  # 提交后等待，建议 0.5-1.2 秒
    "check_stable": 2,                    # 网页模式稳定检测，建议 2-3 次
    "min_ask_interval": 12,               # 两次提问最小间隔（秒）；0=关闭；网页版建议 ≥12
    "ask_jitter": 2,                      # 叠加 0~ask_jitter 秒随机抖动，避免固定节奏
    "dry_run": False,
    "auto_submit": True,
    "custom_prompt": "",                  # 自定义提示词，留空用内置（已含联网检索原文要求）
    "submit_keywords": ["提交", "下一题", "确定", "交卷", "继续", "确认"],
    "auto_finish": True,                  # 提交后检测「是否交卷」弹窗并点击交卷
    "finish_keywords": ["确认交卷", "提交试卷", "交卷", "确定", "确认"],
    "finish_after_submit": 2.0,           # 提交后隔几秒开始检测，避免误点页内按钮
    "finish_check_interval": 1.0,         # 检测节流间隔（秒），全屏 OCR 不宜太频繁
    "question_types": ["单选", "多选", "判断"],
}

OCR = RapidOCR()
LAST_ANSWER_RAW = ""   # 最近一次豆包原始回答，供日志展示

# 选项行：A. xxx / (A)xxx / A、xxx / A: xxx / A．xxx
OPT_RE = re.compile(r"^\s*[（(]?\s*([A-Da-d])\s*[）).、．:：\-—]\s*(.*)$")
# 无字母的判断题选项行
JUDGE_ONLY = re.compile(r"^(正确|错误|对|错|√|×)$")
# 题号行：29/80
QNUM_RE = re.compile(r"^\d+\s*/\s*\d+$")


DEFAULT_PROMPT = (
    "你是一位严谨的答题助手，具备联网搜索能力。请严格执行以下三条铁律：\n"
    "1. 必须联网检索原文：不要只分析题目字面。请先用联网搜索检索题干涉及的政策文件、"
    "法规、报告、教材或权威资料，找到与本题答案直接对应的公开原文；优先引用官方或权威来源。"
    "若确实检索不到，再退而在题目自身原文中定位，并明确说明未找到外部依据。\n"
    "2. 不要弄虚作假：禁止凭印象、常识或猜测作答，禁止编造不存在的原文或来源；"
    "每项结论都必须有可核对的原文支撑，找不到就如实说明。\n"
    "3. 找到答案所对应的原文：逐字引用检索到的原句或关键词，标注来源名称/链接；"
    "逐项对照每个选项与原文的吻合度，再据此确定答案。\n"
    "{rule}\n"
    "严格按以下两行输出，不要任何其他内容：\n"
    "依据: <逐字引用支持该答案的原文原句或关键词，并注明来源名称或链接>\n"
    "答案: <你的答案>\n\n"
    "题目：\n{question}"
)


def _type_rule(types=None, qtype=None):
    if qtype == "单选题":
        return "这是单选题，只输出一个字母（如 A）。"
    if qtype == "多选题":
        return "这是多选题，输出所有正确选项的字母（如 ABD，按字母升序）。"
    if qtype == "判断题":
        return "这是判断题，只输出「对」或「错」。"
    type_hint = "、".join(types) if types else "单选、多选、判断"
    return f"题型可能是：{type_hint}。单选题输出一个字母；多选题输出字母组合（升序）；判断题输出「对」或「错」。"


def build_prompt(cfg=None, qtype=None):
    """生成完整提示词。cfg.custom_prompt 非空时整体替换内置提示词。

    占位符：{question}=题目，{rule}=题型规则。用户模板里没有 {question} 时会自动
    在末尾补上题目。网页模式依赖「答案: <你的答案>」标记来区分提问与回答节点，
    若用户模板缺少该标记，会自动补齐输出契约，避免抓取错位。
    """
    cfg = cfg or {}
    types = cfg.get("question_types")
    rule = _type_rule(types, qtype)
    custom = (cfg.get("custom_prompt") or "").strip()
    question = cfg.get("question", "")

    if custom:
        template = custom
        if "{rule}" in template:
            template = template.replace("{rule}", rule)
        else:
            template = template + "\n\n" + rule
        if "{question}" not in template:
            template = template + "\n\n题目：\n{question}"
        result = template.replace("{question}", question)
        # 网页模式靠这个标记区分「提问节点」与「回答节点」，必须保留
        if "<你的答案>" not in result:
            result += (
                "\n\n严格按以下两行输出，不要任何其他内容：\n"
                "依据: <逐字引用支持该答案的原文，并注明来源>\n"
                "答案: <你的答案>\n"
            )
        return result

    return DEFAULT_PROMPT.replace("{rule}", rule).replace("{question}", question)


# ---------- 截图 ----------
def grab(region):
    with mss.mss() as sct:
        raw = sct.grab(region)
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def changed(a, b, thresh=3.0):
    """缩略图灰度差。放大到 64x48 并降低阈值，避免小字变化被漏检。"""
    ga = np.asarray(a.convert("L").resize((64, 48)), dtype=np.int16)
    gb = np.asarray(b.convert("L").resize((64, 48)), dtype=np.int16)
    return np.abs(ga - gb).mean() > thresh


# ---------- OCR ----------
def ocr_lines(img, origin):
    result, _ = OCR(np.asarray(img))
    lines = []
    for box, text, _score in (result or []):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        lines.append({
            "text": text.strip(),
            "cx": origin[0] + sum(xs) / 4,
            "cy": origin[1] + sum(ys) / 4,
            "y0": min(ys), "x0": min(xs),
        })
    lines.sort(key=lambda l: (round(l["y0"] / 14), l["x0"]))
    return lines


# ---------- 题型识别 ----------
def detect_question_type(lines):
    """从顶部标签（单选题/多选题/判断题）识别题型，取第一个匹配。"""
    for l in lines:
        t = l["text"].strip()
        if len(t) > 12:
            continue
        if "单选题" in t or "单项选择" in t:
            return "单选题"
        if "多选题" in t or "多项选择" in t:
            return "多选题"
        if "判断题" in t or "是非题" in t or "正确错误" in t:
            return "判断题"
    return None


def is_type_label(t):
    t = t.strip()
    if len(t) > 12:
        return False
    return any(k in t for k in ("单选题", "多选题", "判断题", "单项选择", "多项选择", "是非题"))


# 题干起始：题号行，如 "29.在人与人的交往过程中…"
STEM_START_RE = re.compile(r"^\d+\s*[.．、]")


# ---------- 题目拆分 ----------
def split_question(lines, submit_keywords=None):
    """返回 (题干字符串, {选项字母: 选项正文})，剔除题型标签、题号、底部按钮与提交按钮。"""
    submit_keywords = submit_keywords or DEFAULT_CONFIG["submit_keywords"]
    stem, options = [], {}
    started, last_key = False, None
    for l in lines:
        t = l["text"].strip()
        if not t:
            continue
        if is_type_label(t) or QNUM_RE.match(t):
            continue
        # 底部答题按钮单独成行的字母（A/B/C/D），以及提交按钮文字——都不是题目内容
        if re.fullmatch(r"[A-Da-d]", t):
            continue
        if started and any(kw in t for kw in submit_keywords) and len(t) <= 8:
            continue
        m = OPT_RE.match(t)
        if m:
            started = True
            key = m.group(1).upper()
            options[key] = m.group(2).strip() or t
            last_key = key
            continue
        # 无字母的判断题选项（单独成行的 正确/错误/对/错）
        if JUDGE_ONLY.match(t):
            started = True
            key = "对" if t in ("对", "正确", "√") else "错"
            options[key] = t
            last_key = key
            continue
        if started and last_key:
            options[last_key] += t      # 选项续行
        else:
            stem.append(t)

    # 题干只保留从题号开始的部分（剔除状态栏、顶部标题等噪声）
    full = "".join(stem)
    for i, l in enumerate(stem):
        if STEM_START_RE.match(l.strip()):
            full = "".join(stem[i:])
            break
    return full, options


def is_wrong_option(text):
    return bool(re.search(r"错误|错|×|不正确|False|false", text))


def is_correct_option(text):
    return bool(re.search(r"正确|对|√|True|true", text)) and not is_wrong_option(text)


# ---------- 豆包 ----------
def ask_doubao(question, cfg=None, qtype=None):
    """走网页豆包：CDP 接管已登录 Chrome，慢但不需要 API Key。"""
    global LAST_ANSWER_RAW
    cfg = cfg or DEFAULT_CONFIG
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cfg["cdp_url"])
        pages = [pg for ctx in browser.contexts for pg in ctx.pages
                 if "doubao.com" in pg.url]
        if not pages:
            raise RuntimeError("没找到豆包页面，请先在调试版 Chrome 中打开并登录 doubao.com")
        page = pages[0]

        box = page.locator('div[contenteditable="true"]').last
        if box.count() == 0:
            box = page.locator("textarea").last
        if box.count() == 0:
            raise RuntimeError("没找到豆包输入框，页面结构可能变了")

        # 豆包 DOM：inner-item 容器里提问与回答交替，但有两大坑：
        #  1) 异步给历史回答追加「免费/今天 HH:MM/推荐问题」→ 文本内容对比会误判（滞后一题）
        #  2) 虚拟滚动会把老节点移出 DOM → 节点数量/索引也会变（提问数反而减少）
        # 唯一稳定的是「本次提问自身的文字」。所以从 question 提取题干特征，
        # 在 DOM 里找包含该特征的提问节点，再取它紧跟的回答节点。
        answer_sel = '[class*="inner-item"]'

        def question_feature(q):
            """从题干提取 10-18 字的稳定特征，用于在大段提示词中定位本次提问。"""
            first = (q.split("\n") or [""])[0]
            first = re.sub(r"^\s*\d+\s*[\.、．\)）]\s*", "", first)   # 去题号
            first = re.sub(r"\s+", "", first)
            # 取一段连续中文/字母数字，避开标点导致的不稳定
            m = re.search(r"[\u4e00-\u9fffA-Za-z0-9]{10,18}", first)
            return m.group(0) if m else first[:12]

        def is_answer(t):
            return (0 < len(t) <= 2000 and "<你的答案>" not in t
                    and bool(re.search(r"^\s*答案\s*[:：]", t, re.M)))

        feature = question_feature(question)

        def find_my_answer():
            """按本题题干特征定位提问节点，取其后的回答；历史回答一律不读。"""
            nodes = page.locator(answer_sel)
            texts = [(nodes.nth(i).inner_text() or "").strip() for i in range(nodes.count())]
            q_idx = -1
            for i, t in enumerate(texts):
                if feature and feature in t and "<你的答案>" in t:   # 本题提问（含提示词模板）
                    q_idx = i
                    break
            if q_idx < 0:
                # 兜底：题干特征可能在"展开全部"里被折叠，退而求其次找特征本身
                for i, t in enumerate(texts):
                    if feature and feature in t:
                        q_idx = i
                        break
            if q_idx < 0:
                return ""                     # 本题提问还没进 DOM，继续等
            for j in range(q_idx + 1, len(texts)):
                t = texts[j]
                if is_answer(t):
                    return t
                # 遇到另一个"含提示词模板的提问"说明本题还没回答
                if "<你的答案>" in t and j > q_idx:
                    break
            return ""

        text = build_prompt({**cfg, "question": question}, qtype)
        box.click()
        try:
            box.fill(text)
        except Exception:
            pyperclip.copy(text)          # 某些版本不接受 fill，退回剪贴板粘贴
            page.keyboard.press("Control+V")
        page.keyboard.press("Enter")
        deadline = time.time() + float(cfg["ans_timeout"])
        stable, last, answer = 0, "", ""
        while time.time() < deadline:
            time.sleep(0.8)
            answer = find_my_answer()
            if answer and answer == last:
                stable += 1
                if stable >= int(cfg["check_stable"]):
                    break
            else:
                stable = 0
                last = answer
        LAST_ANSWER_RAW = answer
        if not answer:
            raise RuntimeError("超时未抓到本次回答（本题将按失败处理）")
        return parse_answer(answer)


def ask_deepseek(question, cfg=None, qtype=None):
    """走网页版 DeepSeek：CDP 接管已登录 Chrome，按题干特征定位本次回答。"""
    global LAST_ANSWER_RAW
    cfg = cfg or DEFAULT_CONFIG
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cfg["cdp_url"])
        pages = [pg for ctx in browser.contexts for pg in ctx.pages
                 if "deepseek.com" in pg.url]
        if not pages:
            raise RuntimeError("没找到 DeepSeek 页面，请先在调试版 Chrome 中打开并登录 chat.deepseek.com")
        page = pages[0]

        box = None
        for sel in ('textarea', '[contenteditable="true"]', '[role="textbox"]'):
            loc = page.locator(sel).last
            if loc.count():
                box = loc
                break
        if box is None:
            raise RuntimeError("没找到 DeepSeek 输入框，请确认页面已登录且加载完成")

        def question_feature(q):
            first = (q.split("\n") or [""])[0]
            first = re.sub(r"^\s*\d+\s*[\.、．\)）]\s*", "", first)
            first = re.sub(r"\s+", "", first)
            m = re.search(r"[\u4e00-\u9fffA-Za-z0-9]{10,18}", first)
            return m.group(0) if m else first[:12]

        def is_answer(t):
            t = (t or "").strip()
            return (0 < len(t) <= 4000 and "<你的答案>" not in t
                    and bool(re.search(r"^\s*答案\s*[:：]", t, re.M)))

        # DeepSeek 网页 DOM 会改版，故用多类选择器兜底，只保留「答案:」独立行且不含提示词模板的文本。
        answer_sel = ('[class*="ds-markdown"], [class*="markdown"], '
                      '[class*="assistant"], [class*="message"]')

        def collect_answer_texts():
            texts = []
            nodes = page.locator(answer_sel)
            for i in range(min(nodes.count(), 200)):
                try:
                    t = (nodes.nth(i).inner_text() or "").strip()
                except Exception:
                    continue
                if is_answer(t):
                    texts.append(t)
            return texts

        def find_by_feature(feature):
            """从本次提问节点附近的回答容器取答案，避免读历史回答。"""
            if not feature:
                return ""
            js = """
            (feature) => {
              // 找最短的、同时含题干特征和提示词模板的元素，通常就是本次提问容器。
              const all = Array.from(document.querySelectorAll('body *'));
              let q = null, bestLen = Infinity;
              for (const el of all) {
                const s = el.textContent || '';
                if (s.includes(feature) && s.includes('<你的答案>')) {
                  const len = (el.innerText || '').length;
                  if (len > 0 && len < bestLen) { q = el; bestLen = len; }
                }
              }
              if (!q) return '';
              let node = q;
              for (let level = 0; level < 10 && node; level++) {
                let cur = node.nextElementSibling;
                while (cur) {
                  const t = (cur.innerText || '').trim();
                  if (t && t.length <= 4000 && /^\\s*答案\\s*[:：]/m.test(t)
                          && !t.includes('<你的答案>')) return t;
                  cur = cur.nextElementSibling;
                }
                node = node.parentElement;
              }
              return '';
            }
            """
            try:
                return (page.evaluate(js, feature) or "").strip()
            except Exception:
                return ""

        feature = question_feature(question)
        old_answer_texts = set(collect_answer_texts())   # 必须在发送前记录
        text = build_prompt({**cfg, "question": question}, qtype)

        try:
            box.click()
            box.fill(text)
        except Exception:
            pyperclip.copy(text)
            box.click()
            page.keyboard.press("Control+V")

        sent = False
        for sel in ('button[aria-label*="发送"]', 'button[title*="发送"]',
                    '[class*="send"] button', 'button[type="submit"]'):
            try:
                loc = page.locator(sel).last
                if loc.count() and loc.is_enabled():
                    loc.click()
                    sent = True
                    break
            except Exception:
                continue
        if not sent:
            page.keyboard.press("Enter")

        def find_my_answer():
            t = find_by_feature(feature)
            if t:
                return t
            new = [t for t in collect_answer_texts() if t not in old_answer_texts]
            return new[-1] if new else ""     # 最后一条 = 最新回答

        deadline = time.time() + float(cfg["ans_timeout"])
        stable, last, answer = 0, "", ""
        while time.time() < deadline:
            time.sleep(0.8)
            answer = find_my_answer()
            if answer and answer == last:
                stable += 1
                if stable >= int(cfg["check_stable"]):
                    break
            else:
                stable = 0
                last = answer
        LAST_ANSWER_RAW = answer
        if not answer:
            raise RuntimeError("超时未抓到 DeepSeek 本次回答（本题将按失败处理）")
        return parse_answer(answer)


def ask_custom_web(question, cfg=None, qtype=None):
    """通用网页 AI：用户只打开调试版 Chrome 并配置 URL 关键词/CSS 选择器即可接入。"""
    global LAST_ANSWER_RAW
    cfg = cfg or DEFAULT_CONFIG
    keyword = (cfg.get("web_url_keyword") or "").strip().lower()
    if not keyword:
        raise RuntimeError("自定义网页 AI 需先填写网页地址关键词（web_url_keyword）")

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cfg["cdp_url"])
        pages = [pg for ctx in browser.contexts for pg in ctx.pages
                 if keyword in (pg.url or "").lower()]
        if not pages:
            raise RuntimeError(f"没找到包含「{keyword}」的页面，请先在调试版 Chrome 中打开并登录")
        page = pages[0]

        input_sel = (cfg.get("web_input_selector") or "").strip()
        if input_sel:
            box = page.locator(input_sel).last
            if not box.count():
                raise RuntimeError(f"没找到输入框，请检查 web_input_selector: {input_sel}")
        else:
            box = None
            for sel in ('textarea', '[contenteditable="true"]', '[role="textbox"]'):
                loc = page.locator(sel).last
                if loc.count():
                    box = loc
                    break
            if box is None:
                raise RuntimeError("没找到输入框，请填写 web_input_selector（CSS 选择器）")

        answer_sel = (cfg.get("web_answer_selector") or "").strip() or (
            '[class*="markdown"], [class*="assistant"], [class*="message"], '
            '[class*="answer"], [role="article"]'
        )

        def question_feature(q):
            first = (q.split("\n") or [""])[0]
            first = re.sub(r"^\s*\d+\s*[\.、．\)）]\s*", "", first)
            first = re.sub(r"\s+", "", first)
            m = re.search(r"[\u4e00-\u9fffA-Za-z0-9]{10,18}", first)
            return m.group(0) if m else first[:12]

        def is_answer(t):
            t = (t or "").strip()
            return (0 < len(t) <= 4000 and "<你的答案>" not in t
                    and bool(re.search(r"^\s*答案\s*[:：]", t, re.M)))

        def collect_answer_texts():
            texts = []
            nodes = page.locator(answer_sel)
            for i in range(min(nodes.count(), 200)):
                try:
                    t = (nodes.nth(i).inner_text() or "").strip()
                except Exception:
                    continue
                if is_answer(t):
                    texts.append(t)
            return texts

        def find_by_feature(feature):
            if not feature:
                return ""
            js = """
            (feature) => {
              const all = Array.from(document.querySelectorAll('body *'));
              let q = null, bestLen = Infinity;
              for (const el of all) {
                const s = el.textContent || '';
                if (s.includes(feature) && s.includes('<你的答案>')) {
                  const len = (el.innerText || '').length;
                  if (len > 0 && len < bestLen) { q = el; bestLen = len; }
                }
              }
              if (!q) return '';
              let node = q;
              for (let level = 0; level < 10 && node; level++) {
                let cur = node.nextElementSibling;
                while (cur) {
                  const t = (cur.innerText || '').trim();
                  if (t && t.length <= 4000 && /^\\s*答案\\s*[:：]/m.test(t)
                          && !t.includes('<你的答案>')) return t;
                  cur = cur.nextElementSibling;
                }
                node = node.parentElement;
              }
              return '';
            }
            """
            try:
                return (page.evaluate(js, feature) or "").strip()
            except Exception:
                return ""

        feature = question_feature(question)
        old_answer_texts = set(collect_answer_texts())   # 发送前记录，避免读历史
        text = build_prompt({**cfg, "question": question}, qtype)

        try:
            box.click()
            box.fill(text)
        except Exception:
            pyperclip.copy(text)
            box.click()
            page.keyboard.press("Control+V")

        send_sel = (cfg.get("web_send_selector") or "").strip()
        sent = False
        if send_sel:
            loc = page.locator(send_sel).last
            if not loc.count():
                raise RuntimeError(f"没找到发送按钮，请检查 web_send_selector: {send_sel}")
            loc.click()
            sent = True
        else:
            for sel in ('button[aria-label*="发送"]', 'button[title*="发送"]',
                        '[class*="send"] button', 'button[type="submit"]'):
                try:
                    loc = page.locator(sel).last
                    if loc.count() and loc.is_enabled():
                        loc.click()
                        sent = True
                        break
                except Exception:
                    continue
        if not sent:
            page.keyboard.press("Enter")

        def find_my_answer():
            t = find_by_feature(feature)
            if t:
                return t
            new = [t for t in collect_answer_texts() if t not in old_answer_texts]
            return new[-1] if new else ""

        deadline = time.time() + float(cfg["ans_timeout"])
        stable, last, answer = 0, "", ""
        while time.time() < deadline:
            time.sleep(0.8)
            answer = find_my_answer()
            if answer and answer == last:
                stable += 1
                if stable >= int(cfg["check_stable"]):
                    break
            else:
                stable, last = 0, answer
        LAST_ANSWER_RAW = answer
        if not answer:
            raise RuntimeError("超时未抓到本次网页 AI 回答（本题将按失败处理）")
        return parse_answer(answer)


def ask_api(question, cfg=None, qtype=None):
    """走自定义 OpenAI 兼容接口（base_url + api_key + model 均由用户配置），速度远快于网页。"""
    global LAST_ANSWER_RAW
    cfg = cfg or DEFAULT_CONFIG
    key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("api_model") or "").strip()
    if not model:
        raise RuntimeError("API 模式需先填写模型名（api_model）")
    base = (cfg.get("api_base_url") or DEFAULT_CONFIG["api_base_url"]).rstrip("/")
    # 兼容两种填法：只填到 /v1，或把 /chat/completions 整个写全
    endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    prompt = build_prompt({**cfg, "question": question}, qtype)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.01,
    }
    if cfg.get("api_disable_thinking", False):
        # 可选高级项：仅部分服务商支持 thinking 字段，默认不加
        payload["thinking"] = {"type": "disabled"}
    headers = {"Content-Type": "application/json"}
    if key:                       # 本地无鉴权服务（如 Ollama）可留空 Key
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    # 网络波动（超时/连接重置/5xx/429）做指数退避重试；4xx 参数或鉴权错误重试无意义，直接失败。
    net_retries = max(0, int(cfg.get("api_net_retries", 3)))
    body = None
    last_err = ""
    for attempt in range(net_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=float(cfg["ans_timeout"])) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            break                                   # 成功，跳出重试循环
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:200]
            if e.code in (400, 401, 403, 404, 422):  # 参数/鉴权/路径错误，不重试
                raise RuntimeError(f"API HTTP {e.code}: {detail}")
            last_err = f"API HTTP {e.code}: {detail}"  # 429/5xx 可重试
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last_err = f"网络错误: {e}"
        except Exception as e:
            last_err = f"API 请求失败: {e}"
        if attempt < net_retries:
            wait = 0.8 * (2 ** attempt)             # 0.8s, 1.6s, 3.2s ... 指数退避
            time.sleep(wait)
    if body is None:
        raise RuntimeError(last_err + f"（已重试 {net_retries} 次）")
    try:
        content = body["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("API 返回格式异常: " + str(body)[:200])
    LAST_ANSWER_RAW = content
    return parse_answer(content)


def _answer_from_segment(seg):
    """从答案片段提取所有 A-D 字母（去重升序）；无字母时再判判断题关键词。
    兼容「A、B、C、D」「A B C」「A和B」「ABCD」等写法，避免多选只取首字母。"""
    s = re.sub(r"\s+", "", seg or "")
    letters = "".join(sorted(set(re.findall(r"[A-Da-d]", s))))
    if letters:
        return letters
    if re.search(r"错误|错|×", s) and not re.search(r"正确|对|√", s):
        return "错"
    if re.search(r"正确|对|√", s) and not re.search(r"错误|错|×", s):
        return "对"
    return ""


def parse_answer(text, options=None):
    """从豆包回答提取答案；优先取最后的「答案:」行（依据行在前、答案行在后）。"""
    if not text:
        return ""
    text = str(text)

    # 1) 按行从后往前找「答案:」行
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in reversed(lines):
        m = re.search(r"(?:答案|ANS)(?:是|为|选)?\s*[:：]\s*(.*)$", ln, re.I)
        if m:
            raw = _answer_from_segment(m.group(1))
            if raw:
                return normalize_answer(raw, options)
        m = re.search(r"(?:答案|ANS)(?:是|为|选)?\s*([A-Da-d]{1,4}|对|错|正确|错误|√|×)\s*$", ln, re.I)
        if m:
            return normalize_answer(m.group(1), options)

    # 2) 无换行时：取最后一个答案标记之后的片段
    flat = re.sub(r"\s+", "", text)
    marks = list(re.finditer(r"答案(?:是|为|选)?[:：]?", flat, re.I))
    if marks:
        raw = _answer_from_segment(flat[marks[-1].end(): marks[-1].end() + 24])
        if raw:
            return normalize_answer(raw, options)

    # 3) 短文本兜底：判断题关键词或全部字母
    if len(flat) <= 24:
        if re.search(r"错误|错|×", flat) and not re.search(r"正确|对|√", flat):
            return "错"
        if re.search(r"正确|对|√", flat) and not re.search(r"错误|错|×", flat):
            return "对"
        letters = "".join(sorted(set(re.findall(r"[A-Da-d]", flat))))
        if letters:
            return normalize_answer(letters, options)

    # 4) 长文本兜底：末尾连续字母
    m = re.search(r"([A-Da-d]{1,4})[^A-Da-d\u4e00-\u9fff]*$", flat, re.I)
    if m:
        return normalize_answer(m.group(1), options)
    return ""


def normalize_answer(raw, options=None):
    raw = raw.upper()
    if raw in ("对", "正确", "√"):
        return "对"
    if raw in ("错", "错误", "×"):
        return "错"
    if re.fullmatch(r"[A-D]{1,4}", raw):
        # 判断题若用字母作答，按选项正文映射为对/错
        if options:
            v = options.get(raw, "")
            if is_wrong_option(v):
                return "错"
            if is_correct_option(v):
                return "对"
        return "".join(sorted(set(raw)))   # 多选去重 + 升序
    return ""


# ---------- 点击 ----------
def click(line):
    pyautogui.click(line["cx"], line["cy"])
    time.sleep(0.22)


def button_positions(region, count=4):
    """在答题按钮区域内按等分计算每个按钮的中心点。
    截图验证：区域宽430、四等分时 B 中心 x≈216，与 OCR 识别的 B 中心 215 吻合。
    """
    left, top = region["left"], region["top"]
    w, h = region["width"], region["height"]
    cy = top + h / 2
    result = {}
    for i in range(int(count)):
        key = chr(ord("A") + i)
        result[key] = {
            "cx": left + w * (i + 0.5) / int(count),
            "cy": cy,
            "text": key,
        }
    return result


def click_answer(answer, lines, options, cfg=None, log=None):
    """返回是否至少点中一个选项。
    优先用 answer_region 等分定位（底部按钮）；没配则回退到点选项文字行。
    """
    cfg = cfg or DEFAULT_CONFIG
    if not answer:
        return False
    wanted = list(answer) if re.fullmatch(r"[A-D]{1,4}", answer) else [answer]
    region = cfg.get("answer_region")

    if region:
        count = int(cfg.get("answer_button_count", 4))
        buttons = button_positions(region, count)
        hit = 0
        for w in wanted:
            key = None
            if re.fullmatch(r"[A-Da-d]", w):
                key = w.upper()
            elif w in ("对", "正确", "√"):
                key = "A"          # 判断题：第一个按钮 = 正确
            elif w in ("错", "错误", "×"):
                key = "B"          # 判断题：第二个按钮 = 错误
            if key and key in buttons:
                pos = buttons[key]
                click(pos)
                hit += 1
                if log:
                    log(f"[点击] {key} ({pos['cx']:.0f},{pos['cy']:.0f})")
        return hit > 0

    # 回退：点选项文字行（旧行为）
    hit = 0
    for w in wanted:
        for l in lines:
            t = l["text"].strip()
            m = OPT_RE.match(t)
            if m:
                key = m.group(1).upper()
                if w.upper() == key:
                    click(l)
                    hit += 1
                    if log:
                        log(f"[点击] {key} ({l['cx']:.0f},{l['cy']:.0f})")
                    break
                if w in ("对", "错"):
                    ov = options.get(key, "")
                    if (w == "对" and is_correct_option(ov)) or \
                       (w == "错" and is_wrong_option(ov)):
                        click(l)
                        hit += 1
                        if log:
                            log(f"[点击] {key} ({l['cx']:.0f},{l['cy']:.0f})")
                        break
            elif JUDGE_ONLY.match(t):
                if (w == "对" and t in ("对", "正确", "√")) or \
                   (w == "错" and t in ("错", "错误", "×")):
                    click(l)
                    hit += 1
                    if log:
                        log(f"[点击] {w} ({l['cx']:.0f},{l['cy']:.0f})")
                    break
    return hit > 0


def click_submit(lines, keywords=None, submit_region=None):
    keywords = keywords or DEFAULT_CONFIG["submit_keywords"]
    search_lines = lines
    if submit_region:
        try:
            img = grab(submit_region)
            search_lines = ocr_lines(img, (submit_region["left"], submit_region["top"]))
        except Exception:
            search_lines = lines
    for kw in keywords:
        for l in search_lines:
            t = l["text"].strip()
            if OPT_RE.match(t) or JUDGE_ONLY.match(t):
                continue                  # 跳过选项行，避免误点
            if kw in t and len(t) <= 10:
                click(l)
                return True
    return False


# ---------- 交卷弹窗 ----------
# 「是否交卷 / 确定要交卷吗？」是标题，不能点；只点短按钮文字。
FINISH_TITLE_RE = re.compile(r"是否|要不要|确认要|确定要|[吗么][？?]?$|提示|警告")


def find_finish_button(lines, keywords=None):
    """在弹窗 OCR 结果里找交卷按钮：先精确匹配，再退而求其次包含匹配。"""
    keywords = [str(k).strip() for k in (keywords or DEFAULT_CONFIG["finish_keywords"]) if str(k).strip()]
    if not keywords:
        return None
    candidates = []
    for l in lines or []:
        t = re.sub(r"\s+", "", (l.get("text") or "").strip())
        if not t or len(t) > 12 or FINISH_TITLE_RE.search(t):
            continue
        candidates.append((l, t))
    for kw in keywords:
        for l, t in candidates:
            if t == kw:
                return l
    for kw in keywords:
        matches = [(l, t) for l, t in candidates if kw in t]
        if matches:
            matches.sort(key=lambda item: len(item[1]))
            return matches[0][0]
    return None


def full_screen_region():
    with mss.mss() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
    return {"left": mon["left"], "top": mon["top"],
            "width": mon["width"], "height": mon["height"]}


def click_finish(keywords=None, finish_region=None, lines=None, log=None):
    """点击「交卷」按钮。finish_region 为空时检测整屏；lines 可复用作弊测试。"""
    if lines is None:
        region = finish_region or full_screen_region()
        img = grab(region)
        lines = ocr_lines(img, (region["left"], region["top"]))
    btn = find_finish_button(lines, keywords)
    if not btn:
        return False
    click(btn)
    if log:
        log(f"[交卷] 已点击「{btn['text'].strip()}」({btn['cx']:.0f},{btn['cy']:.0f})")
    return True


# ---------- 引擎 ----------
class AnswerBot:
    """后台线程运行的答题引擎，通过 log_callback 输出日志。"""

    def __init__(self, config=None, log_callback=None):
        self.config = dict(DEFAULT_CONFIG)
        if config:
            self.config.update(config)
        self.log = log_callback or (lambda msg: print(msg))
        self._running = False
        self._paused = True
        self._stop = threading.Event()
        self._thread = None
        self._last_img = None
        self._last_ocr_time = 0.0
        self._awaiting_new = False       # 提交后等待新题，不靠图像差异判断
        self._await_since = 0.0          # 进入等待新题的时间，用于延迟检测交卷弹窗
        self._last_finish_check = 0.0    # 交卷检测节流
        self._last_ask_time = 0.0        # 上次真正发出提问的时刻（0=本场未问过，仅网页来源记录）
        self._ask_delay = 0.0            # 本次提问为下一次抽好的「间隔+抖动」秒数
        self._finished = False           # 已点击交卷，主线程自动停止
        self._answered_signature = ""    # 刚答过题目的指纹
        self._failed_sig = ""            # 当前失败题的指纹（用于限次重试）
        self._failed_count = 0
        self.stats = {"questions": 0, "answered": 0, "failed": 0}

    @staticmethod
    def _signature(stem, options):
        """题干+选项文本指纹，用于判断是否同一题；不依赖像素变化。"""
        if not stem:
            return ""
        parts = [stem] + [f"{k}={v}" for k, v in sorted(options.items())]
        return hashlib.md5("|".join(parts).encode("utf-8")).hexdigest()

    def update_config(self, config):
        self.config.update(config)

    def start(self):
        if self._thread and self._thread.is_alive():
            self._paused = False
            self.log("[引擎] 已继续")
            return
        if self._finished:
            # 上一场已交卷：允许重新启动一场新答题
            self._finished = False
            self._await_since = 0.0
            self._last_finish_check = 0.0
            self._awaiting_new = False
            self._answered_signature = ""
            self._last_ask_time = 0.0
            self._ask_delay = 0.0
        if not self.config.get("region"):
            self.log("[引擎] 未配置题目识别区，请先在页面框选")
            return
        if not self.config.get("answer_region"):
            self.log("[引擎] 警告：未配置答题按钮区，将回退到点击选项文字（可能点不中）")
        self._stop.clear()
        self._paused = False
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.log("[引擎] 已启动")

    def pause(self):
        if self._running:
            self._paused = True
            self.log("[引擎] 已暂停")

    def stop(self):
        self._stop.set()
        self._paused = True
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self.log("[引擎] 已停止")

    def status(self):
        return {
            "running": self._running,
            "paused": self._paused,
            "finished": self._finished,
            **self.stats,
        }

    def _enter_wait(self, sig):
        """提交/跳过后进入等待新题模式，同时记录交卷弹窗检测起点。"""
        self._answered_signature = sig
        self._awaiting_new = True
        self._await_since = time.time()
        self._last_img = None

    def _check_finish(self, cfg):
        """等待新题时检测「是否交卷」弹窗，命中则点击交卷。"""
        if not cfg.get("auto_finish", True) or cfg.get("dry_run") or self._finished:
            return False
        now = time.time()
        if now - self._await_since < float(cfg.get("finish_after_submit", 2.0)):
            return False
        interval = max(0.4, float(cfg.get("finish_check_interval", 1.0)))
        if now - self._last_finish_check < interval:
            return False
        self._last_finish_check = now
        try:
            region = cfg.get("finish_region")
            if region:
                img = grab(region)
                lines = ocr_lines(img, (region["left"], region["top"]))
            else:
                region = full_screen_region()
                img = grab(region)
                lines = ocr_lines(img, (region["left"], region["top"]))
        except Exception as e:
            self.log(f"[交卷] 检测失败: {e}")
            return False
        return click_finish(cfg.get("finish_keywords"), lines=lines, log=self.log)

    def _mark_asked(self, cfg):
        """在调用网页 ask_* 前记录发出提问时刻，并抽好下一次的抖动。"""
        self._last_ask_time = time.time()
        jitter = max(0.0, float(cfg.get("ask_jitter", 2)))
        interval = max(0.0, float(cfg.get("min_ask_interval", 12)))
        self._ask_delay = interval + (random.uniform(0.0, jitter) if jitter > 0 else 0.0)

    def _wait_ask_slot(self, cfg):
        """等到「上次提问 + 间隔 + 抖动」。停止/暂停时返回 False，本次不提问。"""
        if max(0.0, float(cfg.get("min_ask_interval", 12))) <= 0 or self._last_ask_time <= 0:
            return True
        deadline = self._last_ask_time + self._ask_delay
        warned = False
        while True:
            if self._stop.is_set() or self._paused:
                return False
            left = deadline - time.time()
            if left <= 0:
                return True
            if not warned:
                self.log(f"[节流] 距上次提问不足 {self._ask_delay:.1f}s，等待 {left:.1f}s…")
                warned = True
            time.sleep(min(0.5, left))   # 0.5s 分段，停止/暂停最迟 0.5s 响应

    def _loop(self):
        region = self.config["region"]
        origin = (region["left"], region["top"])
        self._last_img = None
        while not self._stop.is_set() and not self._finished:
            if self._paused:
                time.sleep(0.15)
                continue
            try:
                self._tick(region, origin)
            except pyautogui.FailSafeException:
                self._paused = True
                self.log("[引擎] 触发安全中断（鼠标移到左上角），已暂停")
            except Exception as e:
                self.stats["failed"] += 1
                self.log(f"[引擎] 异常: {e}")
                time.sleep(0.5)
        self._running = False

    def _tick(self, region, origin):
        cfg = self.config
        now = time.time()
        waiting = self._awaiting_new

        img = grab(region)

        # 正常模式：画面没变就跳过；但超过 5 秒强制 OCR 一次，防止变化检测漏判后永久卡死
        force = now - self._last_ocr_time > 5.0
        if not waiting and not force and self._last_img is not None \
                and not changed(img, self._last_img):
            time.sleep(0.25)
            return

        time.sleep(float(cfg["stable_wait"]))
        img = grab(region)
        self._last_ocr_time = time.time()
        lines = ocr_lines(img, origin)

        # 最后一题提交后不会再出现新题，改为检测交卷弹窗。
        # 放在指纹判断之前：即使弹窗遮住题目区、或题目区仍显示刚答过的题，也能点到交卷。
        if waiting and self._check_finish(cfg):
            self._finished = True
            self._paused = True
            self._running = False
            self._stop.set()
            self.log("[交卷] 已点击交卷，引擎自动停止")
            return

        override = cfg.get("question_type_override", "auto")
        qtype = override if override and override != "auto" else detect_question_type(lines)
        stem, options = split_question(lines, cfg.get("submit_keywords"))
        sig = self._signature(stem, options)

        # 等待新题模式：用题干指纹判断，而不是图像差异
        if waiting:
            if sig == self._answered_signature:
                # 还是刚答过的那题（可能只是选项高亮变了），继续等
                self._last_img = img
                time.sleep(0.3)
                return
            if not sig:
                # 翻页动画中暂时识别不到，继续等
                time.sleep(0.3)
                return
            self._awaiting_new = False
            self.log("[引擎] 检测到新题")

        self._last_img = img

        if len(stem) < 5 or not options:
            self.log("[识别] 未识别到完整题目，跳过")
            time.sleep(0.3)
            return

        self.stats["questions"] += 1
        parts = []
        for k, v in options.items():
            parts.append(v if k in ("对", "错") else f"{k}. {v}")
        q = stem + "\n" + "\n".join(parts)

        self.log(f"[题型] {qtype or '未识别（按通用提示提问）'}")
        self.log(f"[识别] {stem[:60]}")
        self.log(f"[选项] {options}")

        if cfg.get("answer_region"):
            buttons = button_positions(cfg["answer_region"], cfg.get("answer_button_count", 4))
            self.log("[按钮] " + " ".join(f"{k}=({v['cx']:.0f},{v['cy']:.0f})" for k, v in buttons.items()))

        answer_source = cfg.get("answer_source", "web")
        use_api = answer_source == "api"
        source = {"api": "API", "web": "网页豆包", "deepseek": "网页DeepSeek",
                  "custom_web": "网页AI(自定义)"}.get(answer_source, answer_source)
        # 仅网页来源节流；API 模式不限速，也不记录提问时刻
        if answer_source != "api":
            if not self._wait_ask_slot(cfg):
                return
            self._mark_asked(cfg)
        try:
            if use_api:
                ans = ask_api(q, cfg, qtype)
            elif answer_source == "deepseek":
                ans = ask_deepseek(q, cfg, qtype)
            elif answer_source == "custom_web":
                ans = ask_custom_web(q, cfg, qtype)
            else:
                ans = ask_doubao(q, cfg, qtype)
        except Exception as e:
            self.stats["failed"] += 1
            self.log(f"[{source}] 请求失败: {e}")
            # 限次重试：同一题最多重试 answer_retries 次，仍失败则跳过、等待下一题，
            # 避免 API 波动时无限卡在同一题（旧逻辑每次失败都强制重试同一题）
            if self._failed_sig == sig:
                self._failed_count += 1
            else:
                self._failed_sig, self._failed_count = sig, 1
            max_retry = max(0, int(cfg.get("answer_retries", 1)))
            if self._failed_count <= max_retry:
                wait = min(1.5 * (2 ** (self._failed_count - 1)), 8)   # 1.5s, 3s, 6s ... 递增退避
                self.log(f"[重试] {wait:.0f}s 后第 {self._failed_count}/{max_retry} 次重试本题")
                self._last_img = None
                time.sleep(wait)
                return
            self.log("[跳过] 本题连续失败，等待下一题（本题未作答）")
            self._enter_wait(sig)
            time.sleep(0.5)
            return

        self._failed_sig, self._failed_count = "", 0   # 成功则重置重试计数

        raw = (LAST_ANSWER_RAW or "").replace("\n", " | ")
        self.log(f"[{source}] 原文: {raw[:200]}")
        self.log(f"[{source}] 答案: {ans or '(解析失败)'}")
        if cfg["dry_run"]:
            self.log("[模式] DRY_RUN，不点击")
            time.sleep(float(cfg["submit_wait"]))
            self._last_img = grab(region)
            return

        if not click_answer(ans, lines, options, cfg, self.log):
            self.stats["failed"] += 1
            self.log("[操作] 未点中任何选项，请看上方按钮坐标")
            if self._failed_sig == sig:
                self._failed_count += 1
            else:
                self._failed_sig, self._failed_count = sig, 1
            self._last_img = None
            if self._failed_count <= max(0, int(cfg.get("answer_retries", 1))):
                self.log(f"[重试] 第 {self._failed_count} 次重试本题")
                return
            self.log("[跳过] 本题连续失败，等待下一题（本题未作答）")
            self._enter_wait(sig)
            return

        if cfg["auto_submit"] and click_submit(
                lines, cfg["submit_keywords"], cfg.get("submit_region")):
            self.log("[操作] 已提交/下一题")
        self.stats["answered"] += 1

        # 关键：提交后进入等待新题模式，不再把当前画面设为基准。
        # 旧逻辑在 submit_wait 后截图作基准，若下一题已加载就会被 changed() 误判为"没变"而永久跳过。
        self._enter_wait(sig)


if __name__ == "__main__":
    print("请运行 start.bat 打开 Web 配置页面，或直接运行 app.py")
