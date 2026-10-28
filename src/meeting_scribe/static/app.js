import { VoiceField } from './effects.js?v=stage-1';

const $ = id => document.getElementById(id);
const state = { phase: 'idle', ready: false, socket: null, context: null, stream: null,
  node: null, source: null, silent: null, wake: null, started: 0, elapsed: 0,
  timer: null, rows: [], current: null, session: 0, flush: null, stopping: null, preview: '' };
const historyNodes = new Map();
const visuals = new VoiceField($('particle-field'));
const storage = {
  get(key) { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } },
  set(key, value) { try { sessionStorage.setItem(key, value); } catch { /* private mode */ } },
};
try { sessionStorage.removeItem('lecture-token'); } catch { /* clear the old login */ }
$('terms').value = storage.get('lecture-terms');
const clock = seconds => {
  seconds = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(seconds / 3600);
  return `${hours ? `${hours}:` : ''}${String(Math.floor(seconds / 60) % 60).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
};

function notice(message, error = false) {
  $('notice').textContent = message;
  $('notice').classList.toggle('error', error);
}

function phase(value) {
  state.phase = value;
  const busy = ['starting', 'draining', 'cleaning'].includes(value);
  const active = value === 'recording';
  document.body.classList.toggle('listening', active || value === 'draining');
  $('start-stop').disabled = busy || (!active && !state.ready);
  $('start-stop').classList.toggle('active', active);
  $('button-label').textContent = { idle: state.ready ? '开始听讲' : '等待服务…',
    starting: '正在连接…', recording: '结束听讲', draining: '完成翻译中…', cleaning: '正在停止…' }[value];
  $('button-symbol').textContent = active ? '■' : '●';
  $('session-status').textContent = { idle: state.rows.length ? '本场记录已保留' : '等待开始',
    starting: '准备麦克风', recording: '正在聆听', draining: '处理最后一句', cleaning: '正在停止收音' }[value];
  $('record-dot').classList.toggle('active', active);
  $('terms').disabled = busy || active;
  visuals.setActive(active);
  $('clear').disabled = busy || active || !state.rows.length;
  $('export').disabled = !state.rows.length;
  updateStageStatus();
}

async function checkHealth() {
  try {
    const response = await fetch('/health', { cache: 'no-store', signal: AbortSignal.timeout(8000) });
    if (!response.ok) throw new Error();
    const info = await response.json();
    state.ready = info.status === 'ready';
    $('server-state').className = `server-pill ${state.ready ? 'ready' : info.status === 'error' ? 'error' : ''}`;
    $('server-label').textContent = state.ready ? '服务已就绪' : info.status === 'loading' ? '模型准备中' : '服务未就绪';
    if (info.error && state.phase === 'idle') notice(info.error, true);
  } catch {
    state.ready = false;
    $('server-state').className = 'server-pill error';
    $('server-label').textContent = '服务连接失败';
  }
  if (state.phase === 'idle') phase('idle');
}

function updateStageStatus() {
  const pending = state.current && !state.current.translation && !state.current.error;
  $('stage-state').textContent = pending ? '正在翻译' : state.preview ? '正在收句' : state.phase === 'recording'
    ? '实时字幕' : state.rows.length ? '本场字幕' : '准备聆听';
  $('caption-count').textContent = state.rows.length ? `已记录 ${state.rows.length} 句` : '等待第一句话';
  $('history-count').textContent = String(state.rows.length);
  $('export').disabled = !state.rows.length;
}

function revealCurrent(animate = false) {
  const row = state.current;
  $('empty-state').hidden = Boolean(row);
  $('current-caption').hidden = !row;
  if (row) {
    $('caption-time').textContent = clock(row.start);
    document.querySelector('.caption-kicker span:last-child').textContent = row.complete ? '当前字幕' : '当前字幕 · 未完句';
    $('current-en').textContent = row.source;
    $('current-zh').textContent = row.translation || row.error || '正在翻译这一句…';
    $('current-zh').className = `caption-zh${row.error ? ' failed' : row.translation ? '' : ' pending'}`;
    // A single article is replaced in place; neither history nor the page scrolls.
    $('stage-content').scrollTop = 0;
    if (animate && visuals.enabled) {
      $('current-zh').getAnimations().forEach(animation => animation.cancel());
      $('current-zh').animate([{ opacity: .15, transform: 'translateY(5px)' },
        { opacity: 1, transform: 'translateY(0)' }], { duration: 230, easing: 'ease-out' });
    }
  }
  updateStageStatus();
}

function refreshHistoryRow(row) {
  const nodes = historyNodes.get(row);
  if (!nodes) return;
  nodes.chinese.textContent = row.translation || row.error || '正在翻译…';
}

function renderHistory() {
  historyNodes.clear();
  $('history-list').replaceChildren();
  if (!state.rows.length) {
    const empty = document.createElement('p');
    empty.className = 'history-empty';
    empty.textContent = '还没有听讲记录。开始聆听后，每一句都会为你保留。';
    $('history-list').append(empty);
    return;
  }
  // History is a deliberate snapshot, so new speech never drags a reader away.
  for (const row of state.rows.slice(-200).reverse()) {
    const entry = document.createElement('article');
    entry.className = 'history-entry';
    const stamp = document.createElement('span');
    stamp.className = 'history-time';
    stamp.textContent = `场次 ${row.session} · ${clock(row.start)}${row.complete ? '' : ' · 未完句'}`;
    const chinese = document.createElement('p');
    chinese.className = 'history-zh';
    const english = document.createElement('p');
    english.className = 'history-en';
    english.lang = 'en';
    english.textContent = row.source;
    entry.append(stamp, chinese, english);
    $('history-list').append(entry);
    historyNodes.set(row, { chinese });
    refreshHistoryRow(row);
  }
  $('history-list').scrollTop = 0;
}

function renderMessage(message) {
  if (message.type === 'preview') {
    state.preview = message.text || '';
    $('live-preview').textContent = state.preview ? `正在收句 · ${state.preview}` : '';
    $('live-preview').hidden = !state.preview;
    updateStageStatus();
  } else if (message.type === 'transcript') {
    const row = { id: message.id, session: state.session, start: message.start,
      source: message.text, translation: '', error: '', complete: message.complete !== false };
    state.rows.push(row);
    state.current = row;
    revealCurrent();
  } else if (message.type === 'translation') {
    const row = state.rows.findLast(item => item.id === message.id && item.session === state.session);
    if (!row) return;
    row.translation = message.text;
    row.error = message.error;
    if (row === state.current) revealCurrent(true);
    refreshHistoryRow(row);
  }
}

async function releaseAudio() {
  clearInterval(state.timer);
  state.timer = null;
  if (state.started) state.elapsed = (Date.now() - state.started) / 1000;
  state.node?.disconnect();
  state.source?.disconnect();
  state.silent?.disconnect();
  state.stream?.getTracks().forEach(track => track.stop());
  if (state.context && state.context.state !== 'closed') await state.context.close().catch(() => {});
  if (state.wake) await state.wake.release().catch(() => {});
  state.node = state.source = state.silent = state.stream = state.context = state.wake = null;
  for (const bar of $('meter').children) bar.style.height = '5px';
  visuals.setLevel(0);
  document.documentElement.style.setProperty('--voice', '0');
}

async function acquireWake() {
  if ('wakeLock' in navigator && document.visibilityState === 'visible') {
    try { state.wake = await navigator.wakeLock.request('screen'); }
    catch { notice('请保持屏幕亮起；系统暂未允许页面防止自动锁屏。'); }
  }
}

async function start() {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    notice('请用 iPhone Safari 打开 HTTPS 地址，才能使用麦克风。', true);
    return;
  }
  phase('starting');
  notice('请允许麦克风访问，正在连接你的服务器…');
  storage.set('lecture-terms', $('terms').value);
  try {
    // Start/resume the context directly inside the user's tap (required on iOS).
    state.context = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: 'interactive' });
    await state.context.resume();
    state.stream = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: { ideal: 1 }, echoCancellation: false,
      noiseSuppression: true, autoGainControl: true,
    }, video: false });
    if (!state.context.audioWorklet) throw new Error('当前浏览器不支持实时收音，请更新 iOS 后用 Safari 打开。');
    await state.context.audioWorklet.addModule('/static/pcm-worklet.js');
    const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws/captions`);
    state.socket = socket;
    await new Promise((resolve, reject) => {
      let ready = false;
      const timeout = setTimeout(() => reject(new Error('服务器连接超时，请稍后重试。')), 180000);
      socket.onopen = () => socket.send(JSON.stringify({ type: 'start', sample_rate: 16000, terms: $('terms').value.trim() }));
      socket.onmessage = event => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === 'ready') { ready = true; clearTimeout(timeout); resolve(); }
        else if (message.type === 'status') notice(message.message);
        else if (message.type === 'error') {
          clearTimeout(timeout);
          if (!ready) reject(new Error(message.message));
          else void interrupt(message.message);
        } else if (message.type === 'stopped') {
          state.stopping?.(true);
        } else renderMessage(message);
      };
      socket.onerror = () => {
        if (!ready) { clearTimeout(timeout); reject(new Error('连接失败，请检查网络和服务器。')); }
      };
      socket.onclose = () => {
        clearTimeout(timeout);
        if (!ready) reject(new Error('连接已关闭，请检查网络和服务状态。'));
        else if (state.socket === socket && state.phase === 'recording') void interrupt('网络连接已断开，收音已停止。已有字幕已保留，请重新开始。');
        state.stopping?.(false);
      };
    });
    if (document.visibilityState !== 'visible') throw new Error('请回到页面后重新开始听讲。');
    state.session += 1;
    renderMessage({ type: 'preview', text: '' });
    state.node = new AudioWorkletNode(state.context, 'lecture-pcm');
    state.source = state.context.createMediaStreamSource(state.stream);
    state.silent = state.context.createGain();
    state.silent.gain.value = 0;
    state.node.port.onmessage = event => {
      if (event.data.type === 'flushed') { state.flush?.(); return; }
      if (!['recording', 'draining'].includes(state.phase)) return;
      if (socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 16000 * 2 * 3) {
        void interrupt('网络上传跟不上收音，已停止以免字幕持续落后。请检查网络后重新开始。');
        return;
      }
      socket.send(event.data.buffer);
      const level = Math.min(1, event.data.level * 12);
      visuals.setLevel(level);
      document.documentElement.style.setProperty('--voice', level.toFixed(2));
      [...$('meter').children].forEach((bar, i) => { bar.style.height = `${4 + level * [6, 10, 16, 21, 26, 21, 16, 10, 6][i]}px`; });
    };
    state.source.connect(state.node).connect(state.silent).connect(state.context.destination);
    state.started = Date.now();
    state.elapsed = 0;
    $('timer').textContent = '00:00';
    state.timer = setInterval(() => { $('timer').textContent = clock((Date.now() - state.started) / 1000); }, 1000);
    state.stream.getAudioTracks()[0].addEventListener('ended', () => {
      if (state.phase === 'recording') void interrupt('麦克风已中断，已有字幕已保留。请重新开始。');
    });
    state.context.onstatechange = () => {
      if (state.phase === 'recording' && state.context?.state === 'suspended') {
        void interrupt('系统暂停了收音，已有字幕已保留。请保持页面在前台后重新开始。');
      }
    };
    phase('recording');
    notice('英文实时预览，中文整句更新。短暂停顿会继续收句，请保持页面在前台。');
    await acquireWake();
  } catch (error) {
    const messages = { NotAllowedError: '未获得麦克风权限。请在 Safari 网站设置中允许麦克风后重试。',
      NotFoundError: '没有找到可用麦克风。', NotReadableError: '麦克风可能正被其他应用使用，请结束通话后重试。' };
    await interrupt(messages[error.name] || error.message || '无法开始收音，请刷新页面重试。');
  }
}

async function interrupt(message) {
  if (state.phase === 'cleaning') return;
  if (state.phase === 'idle') { notice(message, true); return; }
  phase('cleaning');
  state.socket?.close();
  state.socket = null;
  await releaseAudio();
  renderMessage({ type: 'preview', text: '' });
  for (const row of state.rows) {
    if (!row.translation && !row.error) {
      row.error = '收音中断，本句译文未完成';
      refreshHistoryRow(row);
    }
  }
  revealCurrent();
  phase('idle');
  notice(message, true);
}

async function stop() {
  if (state.phase !== 'recording') return;
  phase('draining');
  notice('已结束收音，正在完成最后的翻译…');
  const socket = state.socket;
  await new Promise(resolve => {
    const timeout = setTimeout(resolve, 800);
    state.flush = () => { clearTimeout(timeout); resolve(); };
    state.node?.port.postMessage('stop');
  });
  state.flush = null;
  await releaseAudio();
  let completed = false;
  if (socket?.readyState === WebSocket.OPEN) {
    await new Promise(resolve => {
      const timeout = setTimeout(resolve, 90000);
      state.stopping = success => { completed = success; clearTimeout(timeout); resolve(); };
      socket.send(JSON.stringify({ type: 'stop' }));
    });
  }
  state.stopping = null;
  if (state.phase !== 'draining') return;
  state.socket?.close();
  state.socket = null;
  phase('idle');
  notice(completed ? '本次听讲已结束，可导出双语记录。刷新或关闭页面会清空记录。' : '已结束；部分译文可能尚未完成，已有内容可以导出。', !completed);
}

$('start-stop').addEventListener('click', () => {
  if (state.phase === 'idle') void start();
  else if (state.phase === 'recording') void stop();
});
$('toggle-english').addEventListener('click', () => {
  const hidden = document.body.classList.toggle('hide-english');
  $('toggle-english').setAttribute('aria-pressed', String(!hidden));
  $('toggle-english').textContent = hidden ? '中文' : '双语';
});
function preference(key) { try { return localStorage.getItem(key); } catch { return null; } }
function savePreference(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode */ } }
let fontSize = 36;
function setFontSize(size) {
  fontSize = Math.max(28, Math.min(52, Number(size) || 36));
  document.documentElement.style.setProperty('--caption-size', `${fontSize}px`);
  $('font-scale').value = String(fontSize);
  $('font-value').textContent = `${fontSize}px`;
  savePreference('lecture-font-size', String(fontSize));
}
setFontSize(preference('lecture-font-size') || 36);
$('font-size').addEventListener('click', () => {
  setFontSize(fontSize < 36 ? 36 : fontSize < 42 ? 42 : fontSize < 48 ? 48 : 36);
});
$('font-scale').addEventListener('input', event => setFontSize(event.target.value));
const effectsPreference = preference('lecture-effects');
visuals.setEnabled(effectsPreference === null ? !visuals.reduced.matches : effectsPreference !== 'off');
$('effects-toggle').checked = visuals.enabled;
$('effects-toggle').addEventListener('change', event => {
  visuals.setEnabled(event.target.checked);
  event.target.checked = visuals.enabled;
  savePreference('lecture-effects', visuals.enabled ? 'on' : 'off');
});
visuals.reduced.addEventListener('change', () => { $('effects-toggle').checked = visuals.enabled; });
$('focus-mode').addEventListener('click', () => {
  const focused = document.body.classList.toggle('focus-mode');
  $('focus-mode').setAttribute('aria-pressed', String(focused));
  $('focus-mode').querySelector('span').textContent = focused ? '退出专注' : '专注模式';
});
$('open-settings').addEventListener('click', () => $('settings-dialog').showModal());
$('open-history').addEventListener('click', () => { renderHistory(); $('history-dialog').showModal(); });
document.querySelectorAll('[data-close]').forEach(button => {
  button.addEventListener('click', () => $(button.dataset.close).close());
});
document.querySelectorAll('dialog').forEach(dialog => {
  dialog.addEventListener('click', event => {
    const box = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < box.left || event.clientX > box.right
      || event.clientY < box.top || event.clientY > box.bottom)) dialog.close();
  });
});
$('clear').addEventListener('click', () => {
  if (state.phase !== 'idle' || !confirm('清空当前字幕记录？请先导出需要保留的内容。')) return;
  state.rows = [];
  state.current = null;
  revealCurrent();
  renderHistory();
  $('timer').textContent = '00:00';
  phase('idle');
});
$('export').addEventListener('click', () => {
  const lines = ['# 讲座双语记录', '', ...state.rows.flatMap(row => [
    `**[场次 ${row.session} · ${clock(row.start)}] EN${row.complete ? '' : '（未完句）'}** ${row.source}`, '',
    `**中文** ${row.translation || row.error || '译文尚未完成'}`, '',
  ])];
  const blob = new Blob(['\ufeff', lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `讲座双语记录-${new Date().toISOString().slice(0, 10)}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden' && state.phase === 'recording') {
    void interrupt('页面已离开前台，收音已停止。已有字幕已保留，回到页面后请重新开始。');
  }
});
window.addEventListener('pagehide', () => {
  state.socket?.close();
  state.stream?.getTracks().forEach(track => track.stop());
});
void checkHealth();
setInterval(checkHealth, 15000);
