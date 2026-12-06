/* 鲸网 · 本地 AI 工作台前端（无框架，纯原生） */
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const state = {
  view: 'chat',
  theme: localStorage.getItem('whale-theme') || 'pro',
  mode: localStorage.getItem('whale-mode') || 'dark',
  messages: [],
  visionMessages: [],
  lastImage: null,
  genResults: [],
  settings: { temperature: 0.2, max_tokens: 512, gen_backend: 'sdcpp', unified_model: true, vision_model: 'qwen3vl',
              reasoning_model: localStorage.getItem('whale-reasoning') || '' },
  chatImage: null,
  busy: false,
};

const VIEW_NAMES = { chat: '对话', vision: '识图', image: '生图', history: '历史记录', qqbot: 'QQ 机器人', logs: '日志', settings: '设置', panel: '部署面板' };
// 手机同 WiFi 访问时，面板也要指向同一台电脑（不能写死 127.0.0.1，那会指向手机自己）
const PANEL_URL = `${location.protocol}//${location.hostname}:9100`;
let panelLoaded = false;

async function checkPanel() {
  try {
    const s = await api('/api/panel/health');
    return !!s.ready;
  } catch (_) {
    return false;
  }
}

async function loadPanel(force = false) {
  const statusEl = $('#panel-status');
  const fallback = $('#panel-fallback');
  const frame = $('#panel-frame');
  const ok = await checkPanel();
  if (!ok) {
    statusEl.textContent = '离线';
    statusEl.className = 'pill pill-bad';
    fallback.classList.remove('hidden');
    frame.style.visibility = 'hidden';
    return;
  }
  statusEl.textContent = '在线';
  statusEl.className = 'pill';
  fallback.classList.add('hidden');
  frame.style.visibility = 'visible';
  if (force || !panelLoaded) {
    frame.src = PANEL_URL + '/?embed=1';
    panelLoaded = true;
  }
}

function toast(text) {
  const el = $('#toast');
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('show'), 2600);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.error) throw new Error(data.error || `请求失败 ${res.status}`);
  return data;
}

/* ---------------- shell ---------------- */
function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  document.documentElement.dataset.mode = state.mode;
  localStorage.setItem('whale-theme', state.theme);
  localStorage.setItem('whale-mode', state.mode);
  $$('.theme-choice').forEach(b => b.classList.toggle('active', b.dataset.theme === state.theme));
  $('#theme-toggle').querySelector('use').setAttribute('href', state.mode === 'dark' ? '#i-sun' : '#i-moon');
}

function setView(view) {
  state.view = view;
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  $$('.view').forEach(v => v.classList.toggle('active', v.id === `view-${view}`));
  $('#crumb-current').textContent = VIEW_NAMES[view];
  if (view === 'history') loadHistory();
  if (view === 'panel') loadPanel();
  if (view === 'logs') loadLogList();
  if (view === 'qqbot') loadQQBot();
}

$('#nav').addEventListener('click', e => {
  const btn = e.target.closest('.nav-item');
  if (!btn) return;
  if (btn.dataset.view === 'vision') {
    // 识图入口并入同一个对话窗口
    setView('chat');
    $('#chat-file').click();
    return;
  }
  setView(btn.dataset.view);
});
$('#panel-reload').addEventListener('click', () => loadPanel(true));
$('#panel-retry').addEventListener('click', () => loadPanel(true));
// 面板内容在 iframe 内自然展开（见面板 embed 样式），iframe 固定足够高度，
// 由外层 .main-area 统一滚动。Electron 会吞掉 iframe 内部滚轮，故不用内部滚动。
$('#theme-toggle').addEventListener('click', () => {
  state.mode = state.mode === 'dark' ? 'light' : 'dark';
  applyTheme();
});
$$('.theme-choice').forEach(b => b.addEventListener('click', () => {
  state.theme = b.dataset.theme;
  applyTheme();
  toast(`已切换到${b.textContent}（${state.mode === 'dark' ? '深色' : '浅色'}）`);
}));
$('#drawer-toggle').addEventListener('click', () => $('#drawer').classList.add('open'));
$('#drawer-close').addEventListener('click', () => $('#drawer').classList.remove('open'));

/* ---------------- status ---------------- */
async function refreshStatus() {
  try {
    const s = await api('/api/status');
    $('#env-text').textContent = s.text_ready ? '在线' : '离线';
    $('#env-vision').textContent = s.vision_ready ? '在线' : '离线';
    $('#env-qwen').textContent = s.vision_large_ready ? '在线' : (s.vision_large_files ? '未启动' : '未下载');
    $('#dot-qwen').className = 'dot ' + (s.vision_large_ready ? 'on' : '');
    $('#env-cpu').textContent = s.sdcpp_ready ? '就绪' : '缺失';
    $('#env-comfy').textContent = s.comfy_ready ? '在线' : '离线';
    $('#dot-cpu').className = 'dot ' + (s.sdcpp_ready ? 'on' : '');
    $('#dot-text').className = 'dot ' + (s.text_ready ? 'on' : '');
    $('#dot-vision').className = 'dot ' + (s.vision_ready ? 'on' : '');
    $('#dot-comfy').className = 'dot ' + (s.comfy_ready ? 'on' : '');
    $('#drawer-text').textContent = s.text_model.replace('.gguf', '');
    const modelSel = $('#set-text-model');
    if (modelSel && Array.isArray(s.text_models)) {
      const names = s.text_models;
      const html = names.map(n => {
        const label = n.replace(/\.gguf$/i, '').replace(/Qwen3-1\.7B-Q8_0/, 'Qwen3-1.7B（快）')
          .replace(/Qwen3-4B-Q4_K_M/, 'Qwen3-4B（强）');
        return `<option value="${n}">${label}</option>`;
      }).join('');
      if (modelSel.innerHTML !== html) modelSel.innerHTML = html;
      if (names.includes(s.text_model)) modelSel.value = s.text_model;
    }
    // 人设：同步设置页 + 输入栏快捷下拉
    const personas = s.personas || {};
    const persona = s.persona || { id: 'whale', desc: '' };
    const setPs = $('#set-persona');
    if (setPs) {
      const html = Object.entries(personas).map(([k, n]) => `<option value="${k}">${n}</option>`).join('');
      if (setPs.innerHTML !== html) setPs.innerHTML = html;
      setPs.value = persona.id;
      const cf = $('#custom-persona-field');
      if (cf) cf.style.display = persona.id === 'custom' ? '' : 'none';
      const cd = $('#set-persona-desc');
      if (cd && document.activeElement !== cd) cd.value = persona.desc || '';
    }
    const chatPs = $('#chat-persona');
    if (chatPs) {
      const html = Object.entries(personas).map(([k, n]) => `<option value="${k}">${n}</option>`).join('');
      if (chatPs.innerHTML !== html) chatPs.innerHTML = html;
      chatPs.value = persona.id;
    }
    // QQ 机器人页：人设 + 模型，与设置页共用同一状态
    const qqPs = $('#qq-persona');
    if (qqPs) {
      const html = Object.entries(personas).map(([k, n]) => `<option value="${k}">${n}</option>`).join('');
      if (qqPs.innerHTML !== html) qqPs.innerHTML = html;
      qqPs.value = persona.id;
      const cf = $('#qq-custom-field');
      if (cf) cf.style.display = persona.id === 'custom' ? '' : 'none';
      const cd = $('#qq-persona-desc');
      if (cd && document.activeElement !== cd) cd.value = persona.desc || '';
    }
    const qqModel = $('#qq-text-model');
    if (qqModel && Array.isArray(s.text_models)) {
      // DeepSeek 走独立推理后端，不放进普通文本模型下拉
      const usable = s.text_models.filter(n => !/deepseek/i.test(n));
      const html = usable.map(n => {
        const label = n.replace(/\.gguf$/i, '').replace(/Qwen3-1\.7B-Q8_0/, 'Qwen3-1.7B（快）')
          .replace(/Qwen3-4B-Q4_K_M/, 'Qwen3-4B（强）');
        return `<option value="${n}">${label}</option>`;
      }).join('');
      if (qqModel.innerHTML !== html) qqModel.innerHTML = html;
      if (usable.includes(s.text_model)) qqModel.value = s.text_model;
    }
    const qqVl = $('#qq-vl-tier');
    if (qqVl) {
      const avail = s.vision_large_available || [];
      [...qqVl.options].forEach(o => { o.disabled = !avail.includes(o.value); if (!avail.includes(o.value)) o.textContent = `${o.value.toUpperCase()}（未装）`; else o.textContent = o.value.toUpperCase(); });
      if (avail.includes(s.vision_large_model)) qqVl.value = s.vision_large_model;
    }
    // 输入栏模型下拉：跟随设置页状态同步
    const pick = $('#chat-model');
    if (pick) {
      let cur;
      if (state.settings.reasoning_model === 'deepseek') {
        cur = 'deepseek';
      } else if (!state.settings.unified_model) {
        cur = s.text_model && s.text_model.includes('4B') ? 'text-4b' : 'text-1.7b';
      } else if (state.settings.vision_model === 'minicpm') {
        cur = 'minicpm';
      } else {
        cur = 'qwen3vl-' + (s.vision_large_model || '4b');
      }
      if ([...pick.options].some(o => o.value === cur)) pick.value = cur;
    }
    const vlSel = $('#set-vl-tier');
    if (vlSel) {
      const avail = s.vision_large_available || [];
      [...vlSel.options].forEach(o => { o.disabled = !avail.includes(o.value); o.textContent = o.textContent.replace('（已装）','').replace('（未装）',''); if (!avail.includes(o.value)) o.textContent += '（未装）'; });
      if (avail.includes(s.vision_large_model)) vlSel.value = s.vision_large_model;
    }
    if ($('#set-lan')) {
      $('#set-lan').checked = !!s.lan_mode;
      const box = $('#lan-info');
      if (box) {
        box.style.display = s.lan_mode ? '' : 'none';
        if (s.lan_mode && s.lan_ip) $('#lan-url').textContent = `http://${s.lan_ip}:8765`;
      }
    }
    if (s.engine) {
      const engineSel = $('#set-engine');
      if (engineSel && [...engineSel.options].some(o => o.value === s.engine.prefer)) engineSel.value = s.engine.prefer;
      const ngl = $('#set-ngl');
      if (ngl) { ngl.value = s.engine.gpu_layers; $('#ngl-val').textContent = s.engine.gpu_layers; }
    }
    const all = s.text_ready && s.vision_ready;
    $('#run-status').innerHTML = `<span class="dot ${all ? 'on' : 'wait'}"></span>${all ? '就绪' : '部分模型未启动'}`;
  } catch (err) {
    $('#run-status').innerHTML = `<span class="dot"></span>服务未连接`;
  }
}

/* ---------------- chat ---------------- */
function makeMsg(role, text, elapsed, modelName, reasoning) {
  const div = document.createElement('div');
  div.className = 'msg ' + role;
  const who = document.createElement('div');
  who.className = 'who';
  who.textContent = role === 'user' ? '你' : '模型';
  if ((role === 'model' || role === 'assistant') && modelName) {
    const tag = document.createElement('span');
    tag.className = 'model-tag';
    tag.textContent = modelName;
    who.appendChild(tag);
  }
  if ((role === 'model' || role === 'assistant') && typeof elapsed === 'number') {
    const t = document.createElement('span');
    t.className = 'elapsed';
    t.textContent = elapsed < 1 ? `${Math.round(elapsed * 1000)} 毫秒` : `${elapsed.toFixed(1)} 秒`;
    who.appendChild(t);
  }
  const body = document.createElement('div');
  let displayText = text;
  let imageUrl = null;
  if (Array.isArray(text)) {
    displayText = text.filter(p => p && p.type === 'text').map(p => p.text).join('\n');
    const imgPart = text.find(p => p && (p.type === 'image_url' || p.type === 'image'));
    if (imgPart) imageUrl = (imgPart.image_url && imgPart.image_url.url) || imgPart.image || null;
  }
  if (imageUrl) {
    const img = document.createElement('img');
    img.src = imageUrl;
    img.className = 'msg-img';
    img.alt = '已发送图片';
    body.appendChild(img);
  }
  // 推理模型的思考链：小字、可折叠，默认展开
  if (reasoning && (role === 'model' || role === 'assistant')) {
    const details = document.createElement('details');
    details.className = 'reasoning';
    details.open = true;
    const summary = document.createElement('summary');
    summary.textContent = '思考过程';
    const pre = document.createElement('div');
    pre.className = 'reasoning-body';
    pre.textContent = reasoning;
    details.append(summary, pre);
    body.appendChild(details);
  }
  const textNode = document.createElement('div');
  textNode.textContent = displayText;
  body.appendChild(textNode);
  const actions = document.createElement('div');
  actions.className = 'msg-actions';
  const copy = document.createElement('button');
  copy.className = 'icon-mini'; copy.title = '复制';
  copy.innerHTML = '<svg><use href="#i-copy"/></svg>';
  copy.onclick = () => { navigator.clipboard.writeText(displayText); toast('已复制'); };
  actions.appendChild(copy);
  if (role === 'model' || role === 'assistant') {
    const again = document.createElement('button');
    again.className = 'icon-mini'; again.title = '重新生成';
    again.innerHTML = '<svg><use href="#i-refresh"/></svg>';
    again.onclick = () => regenerateChat();
    actions.appendChild(again);
  }
  div.append(who, body, actions);
  return div;
}

function setChatImage(file) {
  if (!file || !file.type.startsWith('image/')) { toast('请选择图片文件'); return; }
  const reader = new FileReader();
  reader.onload = () => {
    state.chatImage = reader.result;
    $('#chat-attach-img').src = reader.result;
    $('#chat-attach-name').textContent = file.name;
    $('#chat-attach-preview').classList.remove('hidden');
    $('#chat-input').focus();
  };
  reader.readAsDataURL(file);
}

function clearChatImage() {
  state.chatImage = null;
  $('#chat-attach-preview').classList.add('hidden');
  $('#chat-attach-img').removeAttribute('src');
  $('#chat-attach-name').textContent = '';
  $('#chat-file').value = '';
}

$('#chat-attach').addEventListener('click', () => $('#chat-file').click());
$('#chat-file').addEventListener('change', e => setChatImage(e.target.files[0]));
$('#chat-attach-remove').addEventListener('click', clearChatImage);
const chatCard = document.querySelector('.chat-main');
['dragenter', 'dragover'].forEach(ev => chatCard.addEventListener(ev, e => { e.preventDefault(); chatCard.style.borderColor = 'var(--accent)'; }));
['dragleave', 'drop'].forEach(ev => chatCard.addEventListener(ev, e => { e.preventDefault(); chatCard.style.borderColor = ''; }));
chatCard.addEventListener('drop', e => setChatImage(e.dataTransfer.files[0]));

let thinkingEl = null;

function showThinking(label = '思考中') {
  const box = $('#chat-messages');
  const el = document.createElement('div');
  el.className = 'msg model thinking';
  el.innerHTML = `<div class="who">模型</div><div>${label}<span class="thinking-dots"><i></i><i></i><i></i></span></div>`;
  box.appendChild(el);
  box.scrollTop = box.scrollHeight;
  thinkingEl = el;
}

function clearThinking() {
  if (thinkingEl && thinkingEl.parentNode) thinkingEl.parentNode.removeChild(thinkingEl);
  thinkingEl = null;
}

function visionBackend() {
  return state.settings.vision_model === 'qwen3vl' ? 'vision_large' : 'vision';
}

function renderChat() {
  const box = $('#chat-messages');
  box.innerHTML = '';
  if (!state.messages.length) {
    box.innerHTML = `<div class="empty-state" id="chat-empty"><div class="empty-icon">🐳</div><h3>开始一场本地对话</h3><p>输入问题，或点下面的快捷指令。数据不会离开这台电脑。</p></div>`;
    return;
  }
  state.messages.forEach(m => box.appendChild(makeMsg(m.role, m.content, m.elapsed, m.model, m.reasoning)));
  box.scrollTop = box.scrollHeight;
}

// 过滤历史里的「身份问答对」：切模型后，旧模型说"我是XX模型"会被新模型照抄。
// 保留其余全部对话上下文，只摘掉会误导新模型的身份自述。
const IDENTITY_Q = /你是谁|你叫什么|什么模型|哪个模型|哪个版本|用的什么|模型版本|你是.*模型/i;
function sanitizeForModel(msgs) {
  const out = [];
  let skipNextAssistant = false;
  for (let i = 0; i < msgs.length; i++) {
    const m = msgs[i];
    const role = m.role;
    // 最后一条是用户当前提问，无论内容是什么都必须保留
    if (i === msgs.length - 1) { out.push(m); break; }
    if (role === 'assistant' && skipNextAssistant) { skipNextAssistant = false; continue; }
    let text = '';
    if (typeof m.content === 'string') text = m.content;
    else if (Array.isArray(m.content)) text = m.content.filter(p => p && p.type === 'text').map(p => p.text).join(' ');
    if (role === 'user' && IDENTITY_Q.test(text)) {
      skipNextAssistant = true;
      continue;
    }
    out.push(m);
  }
  return out;
}

// 创建一个"活着"的模型消息节点，思考链和正文可逐块写入（流式用）
function makeLiveMsg(modelName) {
  const box = $('#chat-messages');
  const div = document.createElement('div');
  div.className = 'msg model';
  const who = document.createElement('div');
  who.className = 'who';
  who.textContent = '模型';
  const tag = document.createElement('span');
  tag.className = 'model-tag';
  tag.textContent = modelName || 'DeepSeek-R1-7B';
  who.appendChild(tag);
  const body = document.createElement('div');
  const details = document.createElement('details');
  details.className = 'reasoning';
  details.open = true;
  const summary = document.createElement('summary');
  summary.textContent = '思考中…';
  const rbody = document.createElement('div');
  rbody.className = 'reasoning-body';
  details.append(summary, rbody);
  const textNode = document.createElement('div');
  textNode.className = 'live-answer';
  body.append(details, textNode);
  div.append(who, body);
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  let r = '', c = '';
  return {
    push(type, text) {
      if (type === 'reasoning') {
        r += text; rbody.textContent = r;
        rbody.scrollTop = rbody.scrollHeight;
        box.scrollTop = box.scrollHeight;
      } else if (type === 'content') {
        c += text; textNode.textContent = c;
        box.scrollTop = box.scrollHeight;
      }
    },
    finish() { summary.textContent = '思考过程'; },
    get content() { return c; },
    get reasoning() { return r; },
    node: div,
  };
}

// 流式对话：逐块读取 SSE，实时回显思考链与正文
async function streamChat(payload, modelLabel) {
  const res = await fetch('/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, stream: true }),
  });
  if (!res.ok) throw new Error('流式请求失败 ' + res.status);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '', live = null, done = null;
  while (true) {
    const { done: ended, value } = await reader.read();
    if (ended) break;
    buf += decoder.decode(value, { stream: true });
    let pos;
    while ((pos = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, pos); buf = buf.slice(pos + 2);
      const line = chunk.split('\n').find(l => l.startsWith('data:'));
      if (!line) continue;
      let ev;
      try { ev = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
      if (ev.type === 'error') throw new Error(ev.error || '生成失败');
      // 首个思考/正文 token 到达时才撤掉「思考中」并开始回显：
      // 之前模型加载/等待期间保留提示，用户不会对着空界面干等
      if (ev.type === 'reasoning' || ev.type === 'content') {
        if (!live) { clearThinking(); live = makeLiveMsg(modelLabel); }
        live.push(ev.type, ev.text || '');
      }
      if (ev.type === 'done') done = ev;
    }
  }
  if (!live) { clearThinking(); live = makeLiveMsg(modelLabel); }
  live.finish();
  return { content: live.content, reasoning: live.reasoning, model_name: done?.model_name || modelLabel };
}

async function sendChat() {
  const input = $('#chat-input');
  const text = input.value.trim();
  if (!text || state.busy) return;
  // 推理模型优先；否则以当前设置为准，历史图片不再强制走视觉
  const isDeepSeek = state.settings.reasoning_model === 'deepseek';
  const useVision = !isDeepSeek && (state.settings.unified_model || !!state.chatImage);
  const chatBackend = isDeepSeek ? 'deepseek' : (useVision ? visionBackend() : 'text');
  let content = text;
  if (state.chatImage) {
    content = [
      { type: 'image_url', image_url: { url: state.chatImage } },
      { type: 'text', text },
    ];
  }
  input.value = '';
  state.messages.push({ role: 'user', content });
  clearChatImage();
  renderChat();
  showThinking('思考中');
  state.busy = true;
  const _t0 = performance.now();
  $('#chat-send').disabled = true;
  $('#run-status').innerHTML = '<span class="dot wait"></span>生成中…';
  try {
    const payload = {
      backend: chatBackend,
      // 摘掉历史的身份问答对（防照抄），再按需把图片压成文字
      messages: (() => {
        const cleaned = sanitizeForModel(state.messages);
        if (useVision) return cleaned;
        return cleaned.map(m => {
          if (!Array.isArray(m.content)) return m;
          const txt = m.content.filter(p => p && p.type === 'text').map(p => p.text).join('\n');
          return { role: m.role, content: txt || '(图片)' };
        });
      })(),
      temperature: state.settings.temperature,
      max_tokens: state.settings.max_tokens,
    };
    let data;
    if (isDeepSeek) {
      // 保留 sendChat 开头的「思考中」提示，等首个 token 到达后由 streamChat 撤掉
      $('#run-status').innerHTML = '<span class="dot wait"></span>思考中…';
      data = await streamChat(payload, 'DeepSeek-R1-7B');
    } else {
      data = await api('/api/chat', { method: 'POST', body: payload });
    }
    clearThinking();
    state.messages.push({ role: 'assistant', content: data.content, elapsed: (performance.now() - _t0) / 1000, model: data.model_name, reasoning: data.reasoning });
    renderChat();
    saveHistory('chat', text, { messages: state.messages.slice() });
  } catch (err) {
    clearThinking();
    renderChat();
    toast('对话失败：' + err.message);
  } finally {
    clearThinking();
    state.busy = false;
    $('#chat-send').disabled = false;
    refreshStatus();
  }
}

async function regenerateChat() {
  if (state.busy) return;
  const last = state.messages[state.messages.length - 1];
  if (last && last.role === 'assistant') state.messages.pop();
  const prev = state.messages[state.messages.length - 1];
  if (!prev) return;
  renderChat();
  showThinking('重新思考中');
  state.busy = true;
  const _t0 = performance.now();
  $('#run-status').innerHTML = '<span class="dot wait"></span>重新生成…';
  try {
    const isDS = state.settings.reasoning_model === 'deepseek';
    const useVision = !isDS && state.settings.unified_model;
    const backend = isDS ? 'deepseek' : (useVision ? visionBackend() : 'text');
    const cleanedMsgs = sanitizeForModel(state.messages);
    const payloadMsgs = useVision ? cleanedMsgs : cleanedMsgs.map(m => {
      if (!Array.isArray(m.content)) return m;
      const txt = m.content.filter(p => p && p.type === 'text').map(p => p.text).join('\n');
      return { role: m.role, content: txt || '(图片)' };
    });
    const body = { backend, messages: payloadMsgs, ...state.settings };
    let data;
    if (isDS) {
      // 保留「重新思考中」提示，首个 token 到达后由 streamChat 撤掉
      data = await streamChat(body, 'DeepSeek-R1-7B');
    } else {
      data = await api('/api/chat', { method: 'POST', body });
    }
    clearThinking();
    state.messages.push({ role: 'assistant', content: data.content, elapsed: (performance.now() - _t0) / 1000, model: data.model_name, reasoning: data.reasoning });
    renderChat();
  } catch (err) { clearThinking(); renderChat(); toast(err.message); }
  finally { clearThinking(); state.busy = false; refreshStatus(); }
}

$('#chat-send').addEventListener('click', sendChat);
$('#chat-input').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
});
$('#chat-clear').addEventListener('click', () => { state.messages = []; renderChat(); toast('会话已清空'); });
$('#quick-prompts').addEventListener('click', e => {
  const chip = e.target.closest('.chip');
  if (!chip) return;
  $('#chat-input').value = chip.dataset.q;
  $('#chat-input').focus();
});

/* ---------------- vision ---------------- */
function setVisionImage(file) {
  if (!file || !file.type.startsWith('image/')) { toast('请选择图片文件'); return; }
  const reader = new FileReader();
  reader.onload = () => {
    state.lastImage = reader.result;
    $('#vision-preview').src = reader.result;
    $('#vision-preview').classList.remove('hidden');
    $('.drop-inner').classList.add('hidden');
    $('#vision-result').innerHTML = '<div class="muted">图片已就绪，输入问题开始识别。</div>';
  };
  reader.readAsDataURL(file);
}

$('#vision-pick').addEventListener('click', () => {
  const inp = document.createElement('input');
  inp.type = 'file'; inp.accept = 'image/*';
  inp.onchange = () => setVisionImage(inp.files[0]);
  inp.click();
});
const drop = $('#vision-drop');
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('dragover'); }));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('dragover'); }));
drop.addEventListener('drop', e => setVisionImage(e.dataTransfer.files[0]));

async function askVision() {
  const text = $('#vision-input').value.trim() || '请详细描述这张图片。';
  if (!state.lastImage || state.busy) { toast('请先上传图片'); return; }
  state.busy = true;
  $('#vision-result').innerHTML = '<div class="muted">识别中…</div>';
  $('#run-status').innerHTML = '<span class="dot wait"></span>识图中…';
  try {
    const messages = state.visionMessages.length ? state.visionMessages : [{ role: 'user', content: [
      { type: 'image_url', image_url: { url: state.lastImage } },
      { type: 'text', text }
    ] }];
    if (state.visionMessages.length) messages.push({ role: 'user', content: text });
    const data = await api('/api/chat', { method: 'POST', body: { backend: visionBackend(), messages, ...state.settings } });
    state.visionMessages = messages.concat([{ role: 'assistant', content: data.content }]);
    $('#vision-result').textContent = data.content;
    $('#vision-input').value = '';
    saveHistory('vision', text, { result: data.content, image: state.lastImage });
  } catch (err) {
    $('#vision-result').innerHTML = `<span style="color:var(--danger)">识别失败：${err.message}</span> <button class="link-btn" id="vision-retry">重试</button>`;
    const r = $('#vision-retry'); if (r) r.onclick = askVision;
  } finally { state.busy = false; refreshStatus(); }
}
$('#vision-ask').addEventListener('click', askVision);
$('#vision-input').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) askVision(); });

/* ---------------- generate ---------------- */
function genParams() {
  const [w, h] = $('#gen-size').value.split('x').map(Number);
  return {
    prompt: $('#gen-prompt').value.trim(),
    negative: $('#gen-negative').value.trim(),
    steps: Number($('#gen-steps').value),
    width: w, height: h, seed: -1, backend: state.settings.gen_backend,
  };
}

async function generate() {
  const params = genParams();
  if (!params.prompt) { toast('请输入提示词'); return; }
  if (state.busy) return;
  state.busy = true;
  $('#gen-run').disabled = true;
  $('#gen-progress').classList.remove('hidden');
  $('#gen-error').classList.add('hidden');
  $('#run-status').innerHTML = '<span class="dot wait"></span>生图中…';
  try {
    const data = await api('/api/generate', { method: 'POST', body: params });
    state.genResults.unshift(data.url);
    renderGen();
    saveHistory('image', params.prompt, { url: data.url, params });
    toast('图片已生成');
  } catch (err) {
    $('#gen-error-text').textContent = err.message;
    $('#gen-error').classList.remove('hidden');
  } finally {
    state.busy = false;
    $('#gen-run').disabled = false;
    $('#gen-progress').classList.add('hidden');
    refreshStatus();
  }
}

function renderGen() {
  const grid = $('#gen-grid');
  grid.innerHTML = '';
  $('#gen-count').textContent = `${state.genResults.length} 张`;
  if (!state.genResults.length) { grid.innerHTML = '<div class="muted">还没有生成记录。</div>'; }
  state.genResults.forEach((url, idx) => {
    const item = document.createElement('div');
    item.className = 'gen-item';
    const img = document.createElement('img'); img.src = url; img.alt = '生成结果';
    const bar = document.createElement('div'); bar.className = 'bar-actions';
    const dl = document.createElement('button'); dl.className = 'icon-mini'; dl.title = '下载';
    dl.innerHTML = '<svg><use href="#i-download"/></svg>';
    dl.onclick = () => { const a = document.createElement('a'); a.href = url; a.download = url.split('/').pop(); a.click(); };
    const star = document.createElement('button'); star.className = 'icon-mini'; star.title = '收藏';
    star.innerHTML = '<svg><use href="#i-star"/></svg>';
    star.onclick = () => toast('已收藏到历史记录');
    const again = document.createElement('button'); again.className = 'icon-mini'; again.title = '重新生成';
    again.innerHTML = '<svg><use href="#i-refresh"/></svg>';
    again.onclick = generate;
    bar.append(dl, star, again);
    item.append(img, bar);
    grid.appendChild(item);
  });
  const recent = $('#drawer-recent');
  recent.innerHTML = '';
  state.genResults.slice(0, 3).forEach(url => {
    const img = document.createElement('img'); img.src = url; recent.appendChild(img);
  });
  if (!state.genResults.length) recent.innerHTML = '<div class="muted">暂无记录</div>';
}
$('#gen-run').addEventListener('click', generate);
$('#gen-retry').addEventListener('click', generate);

/* ---------------- history ---------------- */
async function saveHistory(type, title, payload) {
  try {
    await api('/api/history', { method: 'POST', body: { type, title: title.slice(0, 80), ...payload } });
  } catch (e) { /* 历史失败不影响主流程 */ }
}

async function loadHistory(query = '') {
  const data = await api('/api/history');
  const box = $('#history-list');
  box.innerHTML = '';
  const items = data.items.filter(i => (i.title || '').toLowerCase().includes(query.toLowerCase()));
  if (!items.length) { box.innerHTML = '<div class="muted">没有匹配的记录。</div>'; return; }
  items.forEach(item => {
    const row = document.createElement('div'); row.className = 'hist-row';
    const meta = document.createElement('div'); meta.className = 'meta';
    const b = document.createElement('b'); b.textContent = item.title;
    const s = document.createElement('span');
    s.textContent = `${item.type === 'chat' ? '对话' : item.type === 'vision' ? '识图' : '生图'} · ${new Date(item.created * 1000).toLocaleString()}`;
    meta.append(b, s);
    const actions = document.createElement('div'); actions.className = 'actions';
    const cont = document.createElement('button'); cont.className = 'icon-mini'; cont.title = '继续';
    cont.innerHTML = '<svg><use href="#i-chat"/></svg>';
    cont.onclick = () => {
      if (item.type === 'chat' && item.messages) { state.messages = item.messages; renderChat(); setView('chat'); toast('已载入会话'); }
      else if (item.type === 'vision' && item.image) { state.lastImage = item.image; $('#vision-preview').src = item.image; $('#vision-preview').classList.remove('hidden'); $('.drop-inner').classList.add('hidden'); $('#vision-result').textContent = item.result || ''; state.visionMessages = []; setView('vision'); }
      else if (item.url) { setView('image'); }
    };
    const star = document.createElement('button'); star.className = 'icon-mini' + (item.favorite ? ' starred' : ''); star.title = '收藏';
    star.innerHTML = '<svg><use href="#i-star"/></svg>';
    star.onclick = async () => { await api('/api/favorite', { method: 'POST', body: { id: item.id, favorite: !item.favorite } }); loadHistory(query); };
    const del = document.createElement('button'); del.className = 'icon-mini'; del.title = '删除';
    del.innerHTML = '<svg><use href="#i-trash"/></svg>';
    del.onclick = async () => { await api('/api/history/' + item.id, { method: 'DELETE' }); loadHistory(query); toast('已删除'); };
    actions.append(cont, star, del);
    row.append(meta, actions);
    box.appendChild(row);
  });
}
$('#history-search').addEventListener('input', e => loadHistory(e.target.value));

/* ---------------- settings ---------------- */
$('#chat-model').addEventListener('change', async e => {
  const v = e.target.value;
  const sel = e.target;
  try {
    if (v === 'text-1.7b' || v === 'text-4b') {
      const file = v === 'text-4b' ? 'Qwen3-4B-Q4_K_M.gguf' : 'Qwen3-1.7B-Q8_0.gguf';
      state.settings.unified_model = false;
      $('#set-unified').checked = false;
      $('#mode-pill').textContent = '文本模型';
      await api('/api/settings', { method: 'POST', body: { text_model: file } });
      await api('/api/reload', { method: 'POST', body: { backend: 'text' } });
      toast(`已切换到 ${v === 'text-4b' ? 'Qwen3-4B' : 'Qwen3-1.7B'}，下次对话自动加载`);
    } else if (v === 'minicpm') {
      state.settings.unified_model = true;
      state.settings.vision_model = 'minicpm';
      $('#set-unified').checked = true;
      $('#set-vision-model').value = 'minicpm';
      $('#mode-pill').textContent = '统一模型';
      await api('/api/settings', { method: 'POST', body: {} });
      toast('已切换到 MiniCPM-V，下次对话自动加载');
    } else if (v === 'qwen3vl-4b' || v === 'qwen3vl-8b') {
      const tier = v.slice(-2);  // 'qwen3vl-4b' → '4b'
      state.settings.unified_model = true;
      state.settings.vision_model = 'qwen3vl';
      $('#set-unified').checked = true;
      $('#set-vision-model').value = 'qwen3vl';
      $('#mode-pill').textContent = '统一模型';
      await api('/api/settings', { method: 'POST', body: { vision_large_model: tier } });
      await api('/api/reload', { method: 'POST', body: { backend: 'vision_large' } });
      toast(`已切换到 Qwen3-VL-${tier.toUpperCase()}，下次对话自动加载`);
    } else if (v === 'deepseek') {
      state.settings.reasoning_model = 'deepseek';
      localStorage.setItem('whale-reasoning', 'deepseek');
      $('#mode-pill').textContent = '推理模型';
      toast('已切换到 DeepSeek-R1-7B（开启思考链）');
    }
    // 切走 DeepSeek 时清除标记
    if (v !== 'deepseek' && state.settings.reasoning_model) {
      state.settings.reasoning_model = '';
      localStorage.removeItem('whale-reasoning');
    }
    // 保留当前会话：切换模型后继续在同一话题下对话。
    // 身份问答对会在发送时由 sanitizeForModel() 摘掉，避免新模型照抄旧身份。
    toast('模型已切换，当前对话已保留');
    refreshStatus();
  } catch (err) {
    toast('切换失败：' + err.message);
    refreshStatus();
  }
});
$('#set-vl-tier').addEventListener('change', e => applyModelChange({ vision_large_model: e.target.value }, `Qwen3-VL 档位 ${e.target.value.toUpperCase()}`, 'vision_large'));
$('#set-vision-model').addEventListener('change', e => {
  state.settings.vision_model = e.target.value;
  toast(e.target.value === 'qwen3vl' ? '识图模型已切到 Qwen3-VL-4B' : '识图模型已切到 MiniCPM-V 4.6');
});
$('#set-unified').addEventListener('change', e => {
  state.settings.unified_model = e.target.checked;
  $('#mode-pill').textContent = e.target.checked ? '统一模型' : '文本模型';
  toast(e.target.checked ? '对话与识图已合并为同一模型会话' : '已切换为纯文本对话模型');
});
$('#set-gen-backend').addEventListener('change', e => {
  state.settings.gen_backend = e.target.value;
  toast(e.target.value === 'sdcpp' ? '已切换到 CPU 轻量生图' : '已切换到 ComfyUI');
});
$('#set-temp').addEventListener('input', e => {
  state.settings.temperature = Number(e.target.value);
  $('#temp-val').textContent = Number(e.target.value).toFixed(1);
});
$('#set-maxtok').addEventListener('input', e => {
  state.settings.max_tokens = Number(e.target.value);
  $('#maxtok-val').textContent = e.target.value;
});
async function applyModelChange(body, label, backend = 'all') {
  try {
    await api('/api/settings', { method: 'POST', body });
    await api('/api/reload', { method: 'POST', body: { backend } });
    toast(`${label}已保存，下次对话自动用新配置加载`);
    refreshStatus();
  } catch (err) { toast(err.message); }
}
$('#set-text-model').addEventListener('change', e => applyModelChange({ text_model: e.target.value }, '文本模型', 'text'));
$('#set-engine').addEventListener('change', e => {
  const label = { auto: '自动择优', gpu: 'Vulkan 显卡加速', cpu: '纯 CPU', npu: '请求 NPU' }[e.target.value];
  applyModelChange({ prefer: e.target.value }, `推理引擎「${label}」`);
});
$('#set-ngl').addEventListener('input', e => { $('#ngl-val').textContent = e.target.value; });
$('#set-ngl').addEventListener('change', e => applyModelChange({ gpu_layers: Number(e.target.value) }, `GPU 卸载层数 ${e.target.value}`));

/* ---------------- 对话人设 ---------------- */
async function savePersona(id, desc) {
  try {
    await api('/api/settings', { method: 'POST', body: { persona: { id, desc } } });
    const sel = $('#set-persona') || $('#qq-persona');
    const opt = sel && [...sel.options].find(o => o.value === id);
    toast(`人设已切换为「${opt ? opt.textContent : id}」`);
    refreshStatus();
  } catch (err) { toast('人设保存失败：' + err.message); refreshStatus(); }
}
$('#set-persona').addEventListener('change', e => {
  const cf = $('#custom-persona-field');
  if (cf) cf.style.display = e.target.value === 'custom' ? '' : 'none';
  if (e.target.value !== 'custom') savePersona(e.target.value, '');
});
// QQ 机器人页的人设/模型控件
$('#qq-persona') && $('#qq-persona').addEventListener('change', e => {
  const cf = $('#qq-custom-field');
  if (cf) cf.style.display = e.target.value === 'custom' ? '' : 'none';
  if (e.target.value !== 'custom') savePersona(e.target.value, '');
});
$('#qq-save-persona') && $('#qq-save-persona').addEventListener('click', () => {
  savePersona($('#qq-persona').value, $('#qq-persona-desc').value.trim());
});
$('#qq-text-model') && $('#qq-text-model').addEventListener('change', e =>
  applyModelChange({ text_model: e.target.value }, '文本模型', 'text'));
$('#qq-vl-tier') && $('#qq-vl-tier').addEventListener('change', e =>
  applyModelChange({ vision_large_model: e.target.value }, 'Qwen3-VL 档位', 'vision_large'));
$('#qq-backend') && $('#qq-backend').addEventListener('change', async e => {
  try {
    await api('/api/qqbot', { method: 'POST', body: { backend: e.target.value } });
    toast(`QQ 推理后端已切到「${e.target.selectedOptions[0].text}」，下次对话生效`);
  } catch (err) { toast(err.message); }
});
$('#save-persona').addEventListener('click', () => {
  const id = $('#set-persona').value;
  const desc = $('#set-persona-desc').value.trim();
  if (id === 'custom' && !desc) { toast('请先写一段人设描述'); return; }
  savePersona(id, desc);
});
$('#save-lan') && $('#save-lan').addEventListener('click', async () => {
  try {
    const on = $('#set-lan').checked;
    await api('/api/network', { method: 'POST', body: { lan_mode: on } });
    toast(on ? '已开启局域网模式，请重启工作台后生效' : '已关闭局域网模式，请重启工作台后生效');
    refreshStatus();
  } catch (err) { toast('保存失败：' + err.message); }
});
$('#chat-persona').addEventListener('change', e => {
  if (e.target.value === 'custom') {
    // 自定义需要编辑内容，跳到设置页
    setView('settings');
    toast('在设置页里写好人设描述再保存');
    return;
  }
  savePersona(e.target.value, '');
});

/* ---------------- QQ 机器人 ---------------- */
async function loadQQBot() {
  try {
    const d = await api('/api/qqbot');
    if ($('#qq-appid')) $('#qq-appid').value = d.appid || '';
    if ($('#qq-enabled')) $('#qq-enabled').checked = !!d.enabled;
    if ($('#qq-backend')) $('#qq-backend').value = d.backend || 'text';
    if ($('#qq-status')) {
      $('#qq-status').textContent = `状态：${d.running ? '运行中 ✅' : '未运行'}`
        + (d.secret_set ? ' · 密钥已配置' : ' · 未配置密钥');
    }
    if ($('#qq-log')) {
      const box = $('#qq-log');
      const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
      const prev = box.textContent;
      box.textContent = d.log_tail || '暂无日志';
      // 日志变化时自动滚到底；用户手动往上翻看历史时不打扰
      if (prev !== box.textContent && atBottom) box.scrollTop = box.scrollHeight;
    }
  } catch (err) { /* 静默 */ }
}
// 只刷新日志和状态，不碰输入框（定时调用，避免覆盖用户正在填的凭证）
async function refreshQQBotLive() {
  if (state.view !== 'qqbot' || !$('#qq-log')) return;
  try {
    const d = await api('/api/qqbot');
    const box = $('#qq-log');
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
    const prev = box.textContent;
    box.textContent = d.log_tail || '暂无日志';
    if (prev !== box.textContent && atBottom) box.scrollTop = box.scrollHeight;
    if ($('#qq-status')) {
      $('#qq-status').textContent = `状态：${d.running ? '运行中 ✅' : '未运行'}`
        + (d.secret_set ? ' · 密钥已配置' : ' · 未配置密钥');
    }
  } catch (err) { /* 静默 */ }
}
setInterval(refreshQQBotLive, 3000);

$('#qq-save') && $('#qq-save').addEventListener('click', async () => {
  try {
    const d = await api('/api/qqbot', { method: 'POST', body: {
      appid: $('#qq-appid').value.trim(),
      secret: $('#qq-secret').value.trim(),
      enabled: $('#qq-enabled').checked,
    }});
    $('#qq-secret').value = '';
    toast(d.message || '已保存');
    loadQQBot();
  } catch (err) { toast('保存失败：' + err.message); }
});
$('#qq-start') && $('#qq-start').addEventListener('click', async () => {
  try {
    const d = await api('/api/qqbot', { method: 'POST', body: { action: 'start' } });
    toast(d.message);
    loadQQBot();
  } catch (err) { toast('启动失败：' + err.message); }
});
$('#qq-stop') && $('#qq-stop').addEventListener('click', async () => {
  try {
    const d = await api('/api/qqbot', { method: 'POST', body: { action: 'stop' } });
    toast(d.message);
    loadQQBot();
  } catch (err) { toast('停止失败：' + err.message); }
});

/* ---------------- 诊断日志 ---------------- */
async function loadLogList() {
  try {
    const d = await api('/api/logs');
    const sel = $('#log-file');
    if (!sel) return;
    sel.innerHTML = d.files.map(f => `<option value="${f.id}">${f.label}${f.size ? ` · ${(f.size/1024).toFixed(0)} KB` : ' · 空'}</option>`).join('');
  } catch (err) { toast('日志列表加载失败：' + err.message); }
}
async function refreshLog() {
  const sel = $('#log-file');
  const viewer = $('#log-viewer');
  if (!sel || !viewer) return;
  try {
    const d = await api('/api/logs?name=' + encodeURIComponent(sel.value));
    viewer.textContent = d.content || '(空)';
    viewer.scrollTop = viewer.scrollHeight;
  } catch (err) { viewer.textContent = '读取失败：' + err.message; }
}
$('#log-file') && $('#log-file').addEventListener('change', refreshLog);
$('#log-refresh') && $('#log-refresh').addEventListener('click', refreshLog);
$('#log-copy') && $('#log-copy').addEventListener('click', () => {
  const txt = $('#log-viewer').textContent;
  navigator.clipboard.writeText(txt).then(() => toast('日志已复制')).catch(() => toast('复制失败'));
});
$('#log-clear') && $('#log-clear').addEventListener('click', async () => {
  const sel = $('#log-file');
  if (!sel) return;
  if (!confirm(`确定清空「${sel.selectedOptions[0].textContent.split(' · ')[0]}」的日志吗？此操作不可撤销。`)) return;
  try {
    await api('/api/logs/clear', { method: 'POST', body: { name: sel.value } });
    toast('日志已清空');
    await loadLogList();
    await refreshLog();
  } catch (err) { toast('清空失败：' + err.message); }
});

/* ---------------- init ---------------- */
applyTheme();
$('#mode-pill').textContent = state.settings.unified_model ? '统一模型' : '文本模型';
refreshStatus();
setInterval(refreshStatus, 6000);
renderChat();
renderGen();
// 支持深链：/#panel 直接打开部署面板，便于截图与快速进入
(function initViewFromHash(){
  const v = (location.hash || '').replace('#','');
  if (v && VIEW_NAMES[v]) setView(v);
})();
loadHistory().catch(() => {});
