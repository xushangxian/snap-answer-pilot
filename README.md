# snap-answer-pilot

屏幕截图答题助手：截取屏幕上的题目，OCR 识别题干与选项，交给网页版 AI 或自定义 API 作答，再自动点击答案选项并提交。所有配置都通过本地网页完成，不需要改代码。

> 本项目仅用于学习、自我测试和自动化技术验证。请在遵守所在平台规则的前提下使用，勿用于任何违反考试纪律或平台条款的场景。

## 功能特性

- **可视化配置**：浏览器里框选题目区、答题按钮区、提交区、交卷弹窗区，所见即所得。
- **本地 OCR**：使用 RapidOCR，无需联网、无需第三方 OCR 服务。
- **三种答案来源**：网页豆包、网页 DeepSeek、任意 OpenAI 兼容 API，也可通过 CSS 选择器接入其他网页 AI。
- **反编造提示词**：强制模型先定位题目原文依据再作答，输出固定的「依据 / 答案」两行格式。
- **题型识别**：自动识别单选、多选、判断，多选题会点击全部正确选项。
- **稳定答题**：按题干指纹判断新题，避免翻页竞态；网络波动自动指数退避重试；失败有限次重试后跳过。
- **自动交卷**：最后一题提交后自动检测弹窗并点击交卷，然后停止引擎。

## 工作流程

```mermaid
flowchart TD
    A[框选题目区并启动] --> B[定时截图 + OCR]
    B --> C{题干指纹变化?}
    C -- 否 --> B
    C -- 是 --> D[识别题型 / 提取选项]
    D --> E[构造反编造提示词]
    E --> F{答案来源}
    F -- 网页豆包/DeepSeek --> G[CDP 接管已登录 Chrome]
    F -- 自定义网页 AI --> H[按 URL 关键词 + CSS 选择器抓取]
    F -- API --> I[POST /chat/completions]
    G --> J[解析「依据 / 答案」]
    H --> J
    I --> J
    J --> K[点击底部 A/B/C/D 按钮]
    K --> L{auto_submit?}
    L -- 是 --> M[点击提交 / 下一题]
    M --> N{出现交卷弹窗?}
    N -- 是 --> O[点击交卷并停止]
    N -- 否 --> B
    L -- 否 --> B
```

## 快速开始

环境：Windows + Python 3.11（项目含 `pywin32`、`keyboard` 等 Windows 依赖）。

```bat
git clone https://github.com/xushangxian/snap-answer-pilot.git
cd snap-answer-pilot
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
```

启动配置页：

```bat
start.bat
```

然后浏览器访问 <http://127.0.0.1:5000>。

如需一键启动带调试端口的 Chrome，可在配置页点击「打开答题网页」，或手动运行 `start_chrome_debug.bat`。浏览器需要先登录目标 AI 网站。

> 页面修改后如果没有生效，先重启 `start.bat`，再按 `Ctrl + F5` 强制刷新浏览器缓存。

## 配置说明

### 1. 框选区域（页面顶部截图上拖拽）

| 区域 | 说明 |
| --- | --- |
| 题目区（蓝） | 只框题干和 A/B/C/D 选项文字 |
| 答题按钮区（绿） | 只框底部那一排 A/B/C/D 按钮，程序按等分计算点击位置 |
| 提交区（橙，可选） | 框「提交 / 下一题」按钮，不填则按关键词全屏识别 |
| 交卷弹窗区（紫，可选） | 只框最后弹出的对话框，避免误点页面常驻的「交卷」按钮 |

### 2. 答案来源

- **网页豆包**：免费，通过 CDP 接管已登录的调试版 Chrome，速度较慢。
- **网页 DeepSeek**：同上，按题干特征定位本次回答，避免读到历史答案。
- **自定义网页 AI**：只需打开调试版 Chrome 并登录目标网站，填写：
  - 目标网页地址：给「打开答题网页」按钮用；
  - 网页地址关键词：用于匹配已打开的标签页；
  - 输入框 / 回答容器 / 发送按钮的 CSS 选择器：留空则自动尝试常见结构。抓不到回答时用浏览器 F12 复制选择器填入即可。
- **自定义 API**：任意 OpenAI 兼容接口，填写 `base_url`、`api_key`、模型名。Base URL 可以写成服务根地址，也可以直接写完整的 `/chat/completions`。

### 3. 参数建议

页面提供「填入推荐参数」按钮，推荐值如下：

| 参数 | 推荐值 | 说明 |
| --- | --- | --- |
| `ans_timeout` | 网页 60 秒 / API 20–30 秒 | 回答超时 |
| `answer_retries` | 1 | 整题失败重试次数，仍失败则跳过 |
| `api_net_retries` | 3 | API 网络波动重试（指数退避） |
| `check_stable` | 2–3 | 网页回答稳定检测次数 |
| `stable_wait` | 0.5 | 翻页等待 |
| `submit_wait` | 0.8 | 提交后等待 |

建议先勾选「只识别不点击（调试模式）」跑几题，确认 OCR 和答案来源正常，再关闭调试模式正式运行。

## 目录结构

```text
app.py                  Flask 配置服务与接口
code.py                 AnswerBot 引擎：截图、OCR、提问、解析、点击、交卷
templates/index.html    配置页
static/app.js           配置读写、框选交互、状态轮询
static/style.css        页面样式
config.example.json     脱敏配置样例（真实 config.json 不入库）
requirements.txt        Python 依赖
start.bat               启动配置页
start_chrome_debug.bat  启动调试版 Chrome
```

## 常见问题

- **看不到新选项 / 按钮**：服务没重启或浏览器缓存。重启 `start.bat`，按 `Ctrl + F5` 刷新。
- **网页模式抓不到回答**：确认调试版 Chrome 已登录目标网站，且 CDP 端口与配置中的 `cdp_url` 一致（默认 `9222`）。
- **API 返回 404**：检查 Base URL 写法，本程序兼容根地址与完整 `/chat/completions` 两种。
- **答对却点错**：检查「答题按钮区」是否只框住了那一排按钮，且按钮个数与实际一致。
- **最后一题后空等**：保持 `auto_finish` 开启；若页面常驻「交卷」按钮，请框选紫色交卷弹窗区。

## 安全提示

`config.json` 会被 `.gitignore` 忽略，仓库中只提供空的 `config.example.json`。请勿在公开仓库提交真实 API Key；如果密钥曾经进入 Git 历史，请立即在服务商后台吊销并重新生成。

## 许可证

[MIT](LICENSE) © 2026 xushangxian
