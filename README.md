# snap-answer-pilot

屏幕截图答题助手：截取屏幕上的题目，OCR 识别题干与选项，交给网页版 AI 或自定义 API 作答，再自动点击答案选项并提交。所有配置都通过本地网页完成，不需要改代码。

> 本项目仅用于学习、自我测试和自动化技术验证。请在遵守所在平台规则的前提下使用，勿用于任何违反考试纪律或平台条款的场景。

## 功能特性

- **可视化配置**：浏览器里框选题目区、答题按钮区、提交区、交卷弹窗区，所见即所得。
- **本地 OCR**：使用 RapidOCR，无需联网、无需第三方 OCR 服务。
- **三种答案来源**：网页豆包、网页 DeepSeek、任意 OpenAI 兼容 API，也可通过 CSS 选择器接入其他网页 AI。
- **联网检索提示词**：内置提示词要求模型先联网检索政策/教材/权威原文，逐字引用并注明来源，再作答；可在网页里自定义提示词。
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

嫌上面步骤多？直接用 [`quickstart.bat`](#一键启动脚本)，它会自动建虚拟环境、装依赖、打开配置页和调试版 Chrome，只需在网页里点「启动」。

## 一键启动配置模板

不想打开网页逐项填参数？把下面模板保存为项目根目录的 `config.json`，改好 `answer_source` 和对应几项，再运行 `quickstart.bat` 即可。`region` 四个区域因为跟屏幕分辨率有关，仍需首次在网页里框选一次（框完会写回 `config.json`，下次就不用再框）。

### 模板 A：网页豆包 / DeepSeek（无需 API Key）

```json
{
  "region": null,
  "answer_region": null,
  "submit_region": null,
  "finish_region": null,
  "answer_button_count": 4,
  "question_type_override": "auto",
  "cdp_url": "http://127.0.0.1:9222",
  "custom_prompt": "",
  "answer_source": "web",
  "ans_timeout": 60,
  "answer_retries": 1,
  "stable_wait": 0.5,
  "submit_wait": 0.8,
  "check_stable": 2,
  "min_ask_interval": 12,
  "ask_jitter": 2,
  "dry_run": false,
  "auto_submit": true,
  "submit_keywords": ["提交", "下一题", "确定", "交卷", "继续", "确认"],
  "auto_finish": true,
  "finish_keywords": ["确认交卷", "提交试卷", "交卷", "确定", "确认"],
  "finish_after_submit": 2.0,
  "finish_check_interval": 1.0,
  "question_types": ["单选", "多选", "判断"]
}
```

- 用 DeepSeek 网页：把 `"answer_source"` 改成 `"deepseek"`。
- 没写出的字段会自动用内置默认值，不必担心缺项。

### 模板 B：自定义 API（最快，需 API Key）

在模板 A 基础上改成下面这样，并补上三项 API 信息：

```json
{
  "answer_source": "api",
  "api_base_url": "https://api.siliconflow.cn/v1",
  "api_key": "你的 API Key",
  "api_model": "服务商提供的模型名",
  "ans_timeout": 25,
  "api_net_retries": 3
}
```

`api_base_url` 写服务根地址或完整的 `/chat/completions` 都可以。首次建议把 `"dry_run": true` 跑几题核对，再改回 `false`。

### 模板 C：自定义网页 AI

在模板 A 基础上改：

```json
{
  "answer_source": "custom_web",
  "web_ai_url": "https://chat.qwen.ai",
  "web_url_keyword": "chat.qwen.ai",
  "web_input_selector": "",
  "web_answer_selector": "",
  "web_send_selector": ""
}
```

三个选择器留空会自动尝试常见结构，抓不到回答时再用浏览器 F12 填精确的 CSS 选择器。

### 一键启动脚本

`quickstart.bat` 会自动完成：创建虚拟环境 → 安装依赖 → 打开配置页和调试版 Chrome。跑起来后：

1. 在调试版 Chrome 里登录你的 AI 网站（豆包 / DeepSeek / 自定义站点）；
2. 配置页里框选一次区域（蓝=题目区、绿=底部按钮区，橙/紫可选）；
3. 点「保存配置」→「启动」。

> 模板里的 `"region": null` 等四项会在框选后由页面自动写回 `config.json`，无需手动算坐标。真实 `config.json` 已被 `.gitignore` 忽略，不会上传到仓库。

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
| `min_ask_interval` | 12 | 两次提问最小间隔（秒），0=关闭；网页版遇到人机验证/业务繁忙时不要设 0，可加大到 15–20 |
| `ask_jitter` | 2 | 叠加 0–2 秒随机抖动，实际间隔 12–14 秒，避免固定节奏 |

网页来源按平均 13 秒/题估算，80 题约 17 分钟，可稳定控制在 20 分钟内。**该间隔只对网页豆包 / DeepSeek / 自定义网页 AI 生效；API 模式不受限制**，追求速度时无需调整。

建议先勾选「只识别不点击（调试模式）」跑几题，确认 OCR 和答案来源正常，再关闭调试模式正式运行。

### 4. 自定义提示词

配置页的「答题提示词」留空即用内置版：要求 AI **先联网检索**题干涉及的政策文件、教材或权威资料，找到与答案对应的公开原文，逐字引用并注明来源，再判断答案，不凭印象猜测。

需要自己的提示词时，直接填进文本框：

- 占位符：`{question}` = 本题题目，`{rule}` = 题型规则；不写 `{question}` 时会自动在末尾补上题目。
- 自定义模板会**自动追加**题型规则；且必须保留 `答案: <你的答案>` 这一行（程序会自动补齐），否则网页版无法区分提问与回答，会抓错答案。
- 网页豆包 / DeepSeek 需本身支持联网；API 模式能否联网取决于所选模型是否带搜索能力。

改完点「保存配置」，重启引擎即可生效。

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
quickstart.bat          一键启动：建环境 + 装依赖 + 开浏览器 + 开配置页
```

## 常见问题

- **看不到新选项 / 按钮**：服务没重启或浏览器缓存。重启 `start.bat`，按 `Ctrl + F5` 刷新。
- **网页模式抓不到回答**：确认调试版 Chrome 已登录目标网站，且 CDP 端口与配置中的 `cdp_url` 一致（默认 `9222`）。
- **API 返回 404**：检查 Base URL 写法，本程序兼容根地址与完整 `/chat/completions` 两种。
- **答对却点错**：检查「答题按钮区」是否只框住了那一排按钮，且按钮个数与实际一致。
- **最后一题后空等**：保持 `auto_finish` 开启；若页面常驻「交卷」按钮，请框选紫色交卷弹窗区。
- **网页 AI 弹人机验证 / 提示业务繁忙**：把 `min_ask_interval` 保持为 12 秒或加大到 15–20 秒，`ask_jitter` 保持 2，不要设为 0。间隔从上一次发出提问起算，回答耗时已包含在内。

## 安全提示

`config.json` 会被 `.gitignore` 忽略，仓库中只提供空的 `config.example.json`。请勿在公开仓库提交真实 API Key；如果密钥曾经进入 Git 历史，请立即在服务商后台吊销并重新生成。

## 许可证

[MIT](LICENSE) © 2026 xushangxian
