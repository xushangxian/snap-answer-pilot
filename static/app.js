'use strict';

const canvas = document.getElementById('shotCanvas');
const ctx = canvas.getContext('2d');
const shotLoading = document.getElementById('shotLoading');

const REGION_COLORS = {
  region:         {stroke: '#378ADD', fill: 'rgba(55,138,221,0.16)', label: '#0C447C', text: '题目区'},
  answer_region:  {stroke: '#1D9E75', fill: 'rgba(29,158,117,0.16)', label: '#085041', text: '答题按钮区'},
  submit_region:  {stroke: '#EF9F27', fill: 'rgba(239,159,39,0.16)', label: '#854F0B', text: '提交区'},
  finish_region:  {stroke: '#9B72CF', fill: 'rgba(155,114,207,0.16)', label: '#6B3FA0', text: '交卷弹窗区'},
};
const REGION_TEXT_IDS = {
  region: 'regionText',
  answer_region: 'answerRegionText',
  submit_region: 'submitRegionText',
  finish_region: 'finishRegionText',
};

let screenInfo = null;
let regions = {region: null, answer_region: null, submit_region: null, finish_region: null};
let activeRegion = 'region';
let shotImage = null;
let drawing = false;
let startX = 0, startY = 0;

function fmtRegion(r) {
  if (!r) return '未框选';
  return `${r.left},${r.top} ${r.width}x${r.height}`;
}

function toDisplay(r) {
  if (!r || !screenInfo) return null;
  return {
    x: (r.left - screenInfo.left) * screenInfo.scale,
    y: (r.top - screenInfo.top) * screenInfo.scale,
    w: r.width * screenInfo.scale,
    h: r.height * screenInfo.scale,
  };
}

function drawOverlay(tempRect) {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (shotImage) ctx.drawImage(shotImage, 0, 0);
  Object.keys(REGION_COLORS).forEach(key => {
    const box = key === activeRegion && tempRect ? tempRect : toDisplay(regions[key]);
    if (!box) return;
    const c = REGION_COLORS[key];
    ctx.fillStyle = c.fill;
    ctx.fillRect(box.x, box.y, box.w, box.h);
    ctx.strokeStyle = c.stroke;
    ctx.lineWidth = key === activeRegion ? 2.5 : 1.2;
    ctx.strokeRect(box.x, box.y, box.w, box.h);
    ctx.fillStyle = c.stroke;
    ctx.font = '12px sans-serif';
    ctx.fillText(c.label, box.x + 4, Math.max(12, box.y - 4));
  });
}

async function loadScreenshot() {
  shotLoading.classList.remove('hidden');
  try {
    const data = await (await fetch('/api/screenshot')).json();
    screenInfo = data;
    const img = new Image();
    img.onload = () => {
      shotImage = img;
      canvas.width = img.width;
      canvas.height = img.height;
      drawOverlay(null);
      shotLoading.classList.add('hidden');
    };
    img.src = data.image;
  } catch (e) {
    shotLoading.textContent = '截图失败: ' + e;
  }
}

function canvasPos(e) {
  const r = canvas.getBoundingClientRect();
  return {
    x: (e.clientX - r.left) * canvas.width / r.width,
    y: (e.clientY - r.top) * canvas.height / r.height,
  };
}

canvas.addEventListener('mousedown', e => {
  if (!screenInfo || !shotImage) return;
  const p = canvasPos(e);
  startX = p.x; startY = p.y;
  drawing = true;
});
canvas.addEventListener('mousemove', e => {
  if (!drawing) return;
  const p = canvasPos(e);
  drawOverlay({
    x: Math.min(startX, p.x), y: Math.min(startY, p.y),
    w: Math.abs(p.x - startX), h: Math.abs(p.y - startY),
  });
});
canvas.addEventListener('mouseup', e => {
  if (!drawing) return;
  drawing = false;
  const p = canvasPos(e);
  const w = Math.abs(p.x - startX), h = Math.abs(p.y - startY);
  if (w < 12 || h < 12 || !screenInfo) { drawOverlay(null); return; }
  regions[activeRegion] = {
    left: Math.round(screenInfo.left + Math.min(startX, p.x) / screenInfo.scale),
    top: Math.round(screenInfo.top + Math.min(startY, p.y) / screenInfo.scale),
    width: Math.round(w / screenInfo.scale),
    height: Math.round(h / screenInfo.scale),
  };
  updateRegionTexts();
  drawOverlay(null);
});

function updateRegionTexts() {
  Object.keys(REGION_TEXT_IDS).forEach(key => {
    document.getElementById(REGION_TEXT_IDS[key]).textContent = fmtRegion(regions[key]);
  });
}

document.querySelectorAll('.tab').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    activeRegion = tab.dataset.region;
    drawOverlay(null);
  });
});
document.getElementById('refreshShot').addEventListener('click', loadScreenshot);
document.getElementById('answerSource').addEventListener('change', toggleApiBox);
document.getElementById('clearRegion').addEventListener('click', () => {
  regions[activeRegion] = null;
  updateRegionTexts();
  drawOverlay(null);
});
document.getElementById('clearAll').addEventListener('click', () => {
  regions = {region: null, answer_region: null, submit_region: null, finish_region: null};
  updateRegionTexts();
  drawOverlay(null);
});

function splitList(s) {
  return (s || '').split(/[,，]/).map(x => x.trim()).filter(Boolean);
}

function toggleApiBox() {
  const f = document.getElementById('configForm');
  const source = f.elements['answer_source'].value;
  document.getElementById('apiBox').style.display = source === 'api' ? 'block' : 'none';
  document.getElementById('customWebBox').style.display = source === 'custom_web' ? 'block' : 'none';
}

function applyRecommended() {
  const f = document.getElementById('configForm');
  const recommended = {
    ans_timeout: 60,
    answer_retries: 1,
    api_net_retries: 3,
    check_stable: 2,
    stable_wait: 0.5,
    submit_wait: 0.8,
    min_ask_interval: 12,
    ask_jitter: 2,
    finish_after_submit: 2.0,
    finish_check_interval: 1.0,
  };
  Object.keys(recommended).forEach(key => {
    if (f.elements[key]) f.elements[key].value = recommended[key];
  });
  f.elements['auto_submit'].checked = true;
  f.elements['auto_finish'].checked = true;
}

document.getElementById('btnRecommended').addEventListener('click', () => {
  applyRecommended();
  alert('已填入推荐参数（不会自动保存），确认后点「保存配置」。');
});

document.getElementById('btnResetPrompt').addEventListener('click', () => {
  const f = document.getElementById('configForm');
  f.elements['custom_prompt'].value = '';
  alert('已清空自定义提示词，将使用内置提示词（含联网检索原文要求）。记得点「保存配置」。');
});

function fillForm(cfg) {
  const f = document.getElementById('configForm');
  f.elements['question_type_override'].value = cfg.question_type_override || 'auto';
  f.elements['answer_button_count'].value = String(cfg.answer_button_count || 4);
  f.elements['answer_source'].value = cfg.answer_source || 'web';
  f.elements['cdp_url'].value = cfg.cdp_url || '';
  f.elements['custom_prompt'].value = cfg.custom_prompt || '';
  f.elements['web_ai_url'].value = cfg.web_ai_url || '';
  f.elements['web_url_keyword'].value = cfg.web_url_keyword || '';
  f.elements['web_input_selector'].value = cfg.web_input_selector || '';
  f.elements['web_answer_selector'].value = cfg.web_answer_selector || '';
  f.elements['web_send_selector'].value = cfg.web_send_selector || '';
  f.elements['api_base_url'].value = cfg.api_base_url || '';
  f.elements['api_key'].value = cfg.api_key || '';
  f.elements['api_model'].value = cfg.api_model || '';
  f.elements['api_disable_thinking'].checked = !!cfg.api_disable_thinking;
  f.elements['ans_timeout'].value = cfg.ans_timeout ?? 30;
  f.elements['answer_retries'].value = cfg.answer_retries ?? 1;
  f.elements['api_net_retries'].value = cfg.api_net_retries ?? 3;
  f.elements['check_stable'].value = cfg.check_stable ?? 3;
  f.elements['stable_wait'].value = cfg.stable_wait ?? 0.4;
  f.elements['submit_wait'].value = cfg.submit_wait ?? 1.2;
  f.elements['min_ask_interval'].value = cfg.min_ask_interval ?? 12;
  f.elements['ask_jitter'].value = cfg.ask_jitter ?? 2;
  f.elements['submit_keywords_text'].value = (cfg.submit_keywords || []).join(',');
  f.elements['auto_finish'].checked = cfg.auto_finish !== false;
  f.elements['finish_keywords_text'].value = (cfg.finish_keywords || []).join(',');
  f.elements['finish_after_submit'].value = cfg.finish_after_submit ?? 2.0;
  f.elements['finish_check_interval'].value = cfg.finish_check_interval ?? 1.0;
  f.elements['dry_run'].checked = !!cfg.dry_run;
  f.elements['auto_submit'].checked = cfg.auto_submit !== false;
  toggleApiBox();
  regions = {
    region: cfg.region || null,
    answer_region: cfg.answer_region || null,
    submit_region: cfg.submit_region || null,
    finish_region: cfg.finish_region || null,
  };
  updateRegionTexts();
}

document.getElementById('configForm').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target;
  if (!regions.region) {
    alert('请先在截图上框选题目区（蓝色）');
    return;
  }
  const data = {
    question_type_override: f.elements['question_type_override'].value,
    answer_button_count: Number(f.elements['answer_button_count'].value),
    answer_source: f.elements['answer_source'].value,
    cdp_url: f.elements['cdp_url'].value.trim(),
    custom_prompt: f.elements['custom_prompt'].value.trim(),
    web_ai_url: f.elements['web_ai_url'].value.trim(),
    web_url_keyword: f.elements['web_url_keyword'].value.trim(),
    web_input_selector: f.elements['web_input_selector'].value.trim(),
    web_answer_selector: f.elements['web_answer_selector'].value.trim(),
    web_send_selector: f.elements['web_send_selector'].value.trim(),
    api_base_url: f.elements['api_base_url'].value.trim(),
    api_key: f.elements['api_key'].value.trim(),
    api_model: f.elements['api_model'].value.trim(),
    api_disable_thinking: f.elements['api_disable_thinking'].checked,
    ans_timeout: Number(f.elements['ans_timeout'].value),
    answer_retries: Number(f.elements['answer_retries'].value),
    api_net_retries: Number(f.elements['api_net_retries'].value),
    check_stable: Number(f.elements['check_stable'].value),
    stable_wait: Number(f.elements['stable_wait'].value),
    submit_wait: Number(f.elements['submit_wait'].value),
    min_ask_interval: Number(f.elements['min_ask_interval'].value),
    ask_jitter: Number(f.elements['ask_jitter'].value),
    submit_keywords: splitList(f.elements['submit_keywords_text'].value),
    auto_finish: f.elements['auto_finish'].checked,
    finish_keywords: splitList(f.elements['finish_keywords_text'].value),
    finish_after_submit: Number(f.elements['finish_after_submit'].value),
    finish_check_interval: Number(f.elements['finish_check_interval'].value),
    dry_run: f.elements['dry_run'].checked,
    auto_submit: f.elements['auto_submit'].checked,
    region: regions.region,
    answer_region: regions.answer_region,
    submit_region: regions.submit_region,
    finish_region: regions.finish_region,
  };
  const btn = f.querySelector('button[type=submit]');
  btn.textContent = '保存中…';
  btn.disabled = true;
  try {
    await fetch('/api/config', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(data),
    });
    btn.textContent = '已保存';
    setTimeout(() => { btn.textContent = '保存配置'; btn.disabled = false; }, 1200);
  } catch (err) {
    alert('保存失败: ' + err);
    btn.textContent = '保存配置';
    btn.disabled = false;
  }
});

async function control(action) {
  const res = await fetch('/api/' + action, {method: 'POST'});
  return res.json();
}
document.getElementById('btnStart').addEventListener('click', () => control('start'));
document.getElementById('btnPause').addEventListener('click', () => control('pause'));
document.getElementById('btnStop').addEventListener('click', () => control('stop'));
document.getElementById('btnOpenBrowsers').addEventListener('click', async e => {
  const btn = e.currentTarget;
  const f = document.getElementById('configForm');
  btn.disabled = true;
  btn.textContent = '打开中…';
  try {
    const res = await fetch('/api/open_browsers', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        answer_source: f.elements['answer_source'].value,
        web_ai_url: f.elements['web_ai_url'].value.trim(),
        web_url_keyword: f.elements['web_url_keyword'].value.trim(),
      }),
    });
    const d = await res.json();
    if (d.ok) {
      alert('已启动调试版 Chrome，并打开当前来源网页：\n' + d.urls.join('\n'));
    } else {
      alert('打开失败：' + (d.error || '未知错误'));
    }
  } catch (err) {
    alert('打开失败：' + err);
  } finally {
    btn.textContent = '打开当前网页 AI';
    btn.disabled = false;
  }
});

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

const badge = document.getElementById('statusBadge');
const logBox = document.getElementById('logBox');

async function pollStatus() {
  try {
    const d = await (await fetch('/api/status')).json();
    const s = d.status;
    if (s.finished) {
      badge.textContent = '已交卷';
      badge.className = 'badge paused';
    } else if (s.running) {
      badge.textContent = s.paused ? '已暂停' : '运行中';
      badge.className = 'badge ' + (s.paused ? 'paused' : 'running');
    } else {
      badge.textContent = '未启动';
      badge.className = 'badge';
    }
    document.getElementById('statQuestions').textContent = s.questions;
    document.getElementById('statAnswered').textContent = s.answered;
    document.getElementById('statFailed').textContent = s.failed;
    logBox.innerHTML = d.logs.map(l => '<div>' + escapeHtml(l) + '</div>').join('');
    logBox.scrollTop = logBox.scrollHeight;
  } catch (e) { /* ignore */ }
}

(async function init() {
  try {
    fillForm(await (await fetch('/api/config')).json());
  } catch (e) { /* ignore */ }
  await loadScreenshot();
  await pollStatus();
  setInterval(pollStatus, 1000);
})();
