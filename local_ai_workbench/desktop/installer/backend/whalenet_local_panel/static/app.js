// 嵌入鲸网工作台（?embed=1）时隐藏面板顶栏，内容区占满 iframe
const _params = new URLSearchParams(location.search);
if (_params.get('embed') === '1') {
  document.body.classList.add('embedded');
}
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));
let selectedModel = null;
let history = [];

function toast(msg){const t=$('#toast');t.textContent=msg;t.classList.add('show');clearTimeout(t._t);t._t=setTimeout(()=>t.classList.remove('show'),2200)}
async function api(path,options={}){const r=await fetch(path,{headers:{'Content-Type':'application/json'},...options,body:options.body?JSON.stringify(options.body):undefined});const d=await r.json().catch(()=>({}));if(!r.ok||d.error)throw new Error(d.error||('HTTP '+r.status));return d}

const MODE_DESC={
  base:'模式A · Base 基座续写：官方原版 Base GGUF，走 /completion 原生续写，无对话对齐模板。注意：基座模型只会「顺着文字往下写」，不会像助手一样回答问题，可能答非所问或编造 —— 这是基座模型的固有特性，不是故障。适合文档续写、补全、文本整理；需要正常问答请切到模式B。',
  instruct:'模式B · Instruct 对话：加载 Instruct 模型，走 /v1/chat/completions，由 llama.cpp 套用模型官方对话模板，不改动模型自带的对齐逻辑。'
};
function applyTheme(m){document.documentElement.dataset.mode=m;localStorage.setItem('whalenet-panel-theme',m);$('#theme').textContent=m==='dark'?'☀':'☾'}
applyTheme(localStorage.getItem('whalenet-panel-theme')||'dark');
$('#theme').onclick=()=>applyTheme(document.documentElement.dataset.mode==='dark'?'light':'dark');

const NAMES={chat:'对话',model:'模型管理',kb:'知识库',logs:'日志'};
$('#nav').onclick=e=>{const b=e.target.closest('.item');if(!b)return;$$('.item').forEach(x=>x.classList.toggle('active',x===b));$$('.view').forEach(v=>v.classList.toggle('active',v.id==='view-'+b.dataset.view));$('#title').textContent=NAMES[b.dataset.view];if(b.dataset.view==='model')loadModels();if(b.dataset.view==='kb')loadDocs();if(b.dataset.view==='logs')loadLogs()};

async function status(){try{const s=await api('/api/status');$('#dot').className='dot '+(s.infer_ready?'on':'wait');$('#env-text').textContent=s.infer_ready?'推理服务在线':'推理服务未启动';$('#env-model').textContent=s.model?`${s.model.split(/[\\/]/).pop()} · ${s.mode}`:'未加载模型';$('#mode-pill').textContent=s.model?`${s.mode==='base'?'模式A · Base 续写':'模式B · Instruct 对话'}`:'未加载';$('#kb-count').textContent=s.kb_chunks;if($('#chat-mode'))$('#chat-mode').textContent=s.model?(s.mode==='base'?'模式A · Base 基座续写':'模式B · Instruct 对话'):'未加载模型';if($('#mode-note'))$('#mode-note').textContent=s.model?MODE_DESC[s.mode]:'当前未加载模型。到「模型管理」选择模式并加载。';if($('#input'))$('#input').placeholder=s.mode==='base'&&s.model?'输入续写引导（如文档开头/半句话）；Enter 发送，Shift+Enter 换行':'输入问题，Enter 发送，Shift+Enter 换行'}catch(e){$('#env-text').textContent='面板未连接'}}
status();setInterval(status,5000);

const KIND_CLASS={'Base 基座':'kind-base','Instruct 对话':'kind-instruct','视觉模型':'kind-vision','视觉投影':'kind-proj','未识别':'kind-proj'};
async function loadModels(){try{const d=await api('/api/models');const box=$('#model-list');box.innerHTML='';if(!d.models.length){box.innerHTML='<div class="mini">没有找到 GGUF 模型。把模型放到 models/ 目录。</div>';return}d.models.forEach(m=>{const el=document.createElement('div');el.className='row-item'+(selectedModel===m.path?' on':'');
  const name=document.createElement('span');name.className='row-name';name.textContent=m.name+' · '+m.size_gb+' GB';
  const kind=document.createElement('span');kind.className='kind '+(KIND_CLASS[m.kind]||'kind-proj');kind.textContent=m.kind||'未识别';
  el.appendChild(name);el.appendChild(kind);
  el.onclick=()=>{selectedModel=m.path;
    // 选中模型时自动切到匹配的模式，避免配错
    if(m.kind==='Base 基座')$('#mode').value='base';
    else if(m.kind==='Instruct 对话')$('#mode').value='instruct';
    $('#mode').dispatchEvent(new Event('change'));
    loadModels()};
  box.appendChild(el)})}catch(e){toast(e.message)}}

['ctx','temp','topp','rep','ngl'].forEach(id=>$( '#'+id).oninput=e=>$('#'+id+'-val').textContent=e.target.value);
$('#engine').onchange=e=>{const note=$('#engine-note');if(note)note.textContent=e.target.value==='vulkan'?'Vulkan 版用核显/独显加速。卸载层数 20~40 起步，显存共享内存，别设太高（0=纯 CPU）。':'CPU 版兼容所有机器，不调用显卡。卸载层数设置对 CPU 版无效。'};
function clearConversation(msg){
  history=[];
  const box=$('#msgs'); if(box)box.innerHTML='<div class="empty">'+(msg||'会话已清空。所有推理都在本机完成。')+'</div>';
}
$('#chat-clear').onclick=()=>{clearConversation();toast('会话已清空')};
$('#mode').onchange=e=>{
  $('#mode-desc').textContent=MODE_DESC[e.target.value];
  // 两种模式的消息格式不兼容，切换时清空会话，避免历史污染导致模型乱续写
  if (history.length) { clearConversation('已切换模式，会话已清空。'); toast('已切换运行模式，会话已清空'); }
};
$('#refresh-models').onclick=loadModels;
$('#load').onclick=async()=>{if(!selectedModel){toast('请先选择模型');return}const btn=$('#load');btn.disabled=true;btn.textContent='加载中…';try{await api('/api/model/load',{method:'POST',body:{path:selectedModel,mode:$('#mode').value,mmproj:$('#mmproj').value.trim(),params:{ctx:Number($('#ctx').value),temp:Number($('#temp').value),top_p:Number($('#topp').value),repeat_penalty:Number($('#rep').value),max_tokens:Number($('#maxtok').value),threads:Number($('#threads').value),engine:$('#engine').value,gpu_layers:Number($('#ngl').value)}}});toast('模型已加载');await status()}catch(e){toast(e.message)}finally{btn.disabled=false;btn.textContent='加载模型'}};
$('#unload').onclick=async()=>{try{await api('/api/model/unload',{method:'POST',body:{}});toast('已卸载');await status()}catch(e){toast(e.message)}};

async function loadDocs(){try{const d=await api('/api/documents');const box=$('#doc-list');box.innerHTML='';d.documents.forEach(n=>{const el=document.createElement('div');el.className='row-item';el.textContent=n;box.appendChild(el)});if(!d.documents.length)box.innerHTML='<div class="mini">还没有文档。</div>'}catch(e){toast(e.message)}}
$('#upload').onclick=async()=>{const f=$('#file').files[0];if(!f){toast('请选择文件');return}const b64=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result.split(',')[1]);fr.readAsDataURL(f)});try{const d=await api('/api/document/add',{method:'POST',body:{name:f.name,content_b64:b64}});toast(`已索引 ${d.chunks} 个片段`);loadDocs();status()}catch(e){toast(e.message)}};
$('#rebuild').onclick=async()=>{try{const d=await api('/api/kb/rebuild',{method:'POST',body:{}});toast(`索引完成：${d.chunks} 片段`);status()}catch(e){toast(e.message)}};

function addMsg(role,text){const el=document.createElement('div');el.className='msg '+role;el.textContent=text;$('#msgs').appendChild(el);$('#msgs').scrollTop=$('#msgs').scrollHeight}
async function send(){const q=$('#input').value.trim();if(!q)return;$('#input').value='';addMsg('user',q);const btn=$('#send');btn.disabled=true;try{const d=await api('/api/chat',{method:'POST',body:{question:q,use_rag:$('#use-rag').checked,messages:history.concat([{role:'user',content:q}])}});addMsg('ai',d.answer);history.push({role:'user',content:q},{role:'assistant',content:d.answer});const box=$('#chunks');box.innerHTML='';d.chunks.forEach(c=>{const el=document.createElement('div');el.className='chunk';el.innerHTML=`<b>${c.source}</b><div>${c.text}</div>`;box.appendChild(el)});$('#rag-count').textContent=d.chunks.length}catch(e){addMsg('ai','错误：'+e.message)}finally{btn.disabled=false}}
$('#send').onclick=send;$('#input').onkeydown=e=>{
  if(e.key!=='Enter'||e.shiftKey||e.isComposing)return; // Shift+Enter 换行；输入法组合态不拦截
  e.preventDefault();
  if(!$('#send').disabled)send();
};

async function loadLogs(){try{const d=await api('/api/logs');$('#logs').textContent=d.lines.join('\n')||'（空）'}catch(e){toast(e.message)}}
$('#refresh-logs').onclick=loadLogs;
loadModels();loadDocs();
// 支持 ?view=model 等直达指定页；同时同步导航高亮
(function initView(){
  const v = _params.get('view');
  if (!v || !['chat','model','kb','logs'].includes(v)) return;
  const btn = Array.from(document.querySelectorAll('.item')).find(x => x.dataset.view === v);
  if (btn) btn.click();
})();
