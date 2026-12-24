'use strict';
/* Clipmill web UI — vanilla JS, no build step. */
{
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const S = { fonts: {}, templates: [], accounts: {}, settings: {}, timers: [], cleanup: [] };
const PLAT = {
  youtube: { name: 'YouTube Shorts', icon: '<svg viewBox="0 0 24 24"><rect x="2" y="5" width="20" height="14" rx="4" fill="#ff3d3d"/><path d="M10 9l5 3-5 3z" fill="#fff"/></svg>' },
  tiktok: { name: 'TikTok', icon: '<svg viewBox="0 0 24 24"><rect width="24" height="24" rx="6" fill="#111"/><path d="M14 5v9.5a2.5 2.5 0 1 1-2.5-2.5" stroke="#25f4ee" stroke-width="2" fill="none"/><path d="M14 5c.5 2 2 3.3 4 3.5" stroke="#fe2c55" stroke-width="2" fill="none"/></svg>' },
  instagram: { name: 'Instagram Reels', icon: '<svg viewBox="0 0 24 24"><defs><linearGradient id="ig" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#feda75"/><stop offset=".5" stop-color="#d62976"/><stop offset="1" stop-color="#4f5bd5"/></linearGradient></defs><rect x="2" y="2" width="20" height="20" rx="6" fill="url(#ig)"/><circle cx="12" cy="12" r="4.2" stroke="#fff" stroke-width="2" fill="none"/><circle cx="17.3" cy="6.7" r="1.2" fill="#fff"/></svg>' },
};

/* ------------------------------------------------------------ utils */
async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}) } };
  if (o.body && !(o.body instanceof FormData) && typeof o.body !== 'string') {
    o.body = JSON.stringify(o.body); o.headers['Content-Type'] = 'application/json';
  }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) throw new Error(data && data.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : `HTTP ${r.status}`);
  return data;
}
function toast(msg, bad = false) {
  const t = document.createElement('div');
  t.className = 'toast' + (bad ? ' bad' : '');
  t.textContent = msg;
  $('#toasts').append(t);
  setTimeout(() => t.remove(), bad ? 7000 : 3500);
}
const fail = e => toast(e.message || String(e), true);
const fmtT = s => { s = Math.max(0, s || 0); const m = Math.floor(s / 60); return `${m}:${(s % 60).toFixed(1).padStart(4, '0')}`; };
const fmtDur = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return h ? `${h}h ${m}m` : m ? `${m}m ${String(x).padStart(2, '0')}s` : `${x}s`; };
const ago = ts => { const d = Date.now() / 1000 - ts; return d < 60 ? 'just now' : d < 3600 ? `${Math.floor(d / 60)} min ago` : d < 86400 ? `${Math.floor(d / 3600)} h ago` : new Date(ts * 1000).toLocaleDateString(); };
const when = ts => ts ? new Date(ts * 1000).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
const every = (fn, ms) => { const id = setInterval(fn, ms); S.timers.push(id); return id; };
const setPath = (obj, path, v) => { const ks = path.split('.'); let o = obj; ks.slice(0, -1).forEach(k => { o = o[k] = o[k] || {}; }); o[ks.at(-1)] = v; };
const getPath = (obj, path) => path.split('.').reduce((o, k) => (o == null ? o : o[k]), obj);
const clone = o => JSON.parse(JSON.stringify(o));
const STATUS = {
  queued: ['Queued', ''], processing: ['Processing', 'live'], done: ['Done', 'ok'], error: ['Failed', 'bad'],
  rendering: ['Rendering', 'live'], ready: ['Ready', 'ok'], edited: ['Edited · re-render', 'warn'],
  review: ['Needs your OK', 'warn'], scheduled: ['Scheduled', 'info'], uploading: ['Uploading', 'live'],
  published: ['Posted', 'ok'], sent_to_inbox: ['In TikTok inbox', 'ok'], cancelled: ['Cancelled', ''],
};
const pill = st => { const [l, c] = STATUS[st] || [st, '']; return `<span class="pill ${c}">${esc(l)}</span>`; };
function modal(title, body, foot) {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="mh"><h2 style="flex:1">${esc(title)}</h2><button class="btn ghost sm" data-x aria-label="Close">✕</button></div><div class="mb">${body}</div>${foot ? `<div class="mf">${foot}</div>` : ''}</div>`;
  const close = () => bg.remove();
  bg.addEventListener('click', e => { if (e.target === bg || e.target.closest('[data-x]')) close(); });
  document.body.append(bg);
  return { el: bg, close };
}

/* ------------------------------------------------------------ fonts */
function installFonts(list) {
  const css = list.map(f => `@font-face{font-family:"${f.name}";src:url(/fonts/${f.file});font-display:block}`).join('\n');
  const st = document.createElement('style'); st.textContent = css; document.head.append(st);
  list.forEach(f => { S.fonts[f.name] = f; document.fonts.load(`40px "${f.name}"`).catch(() => {}); });
}

/* ------------------------------------------------------------ caption model (mirrors engine/captions.py) */
const POS_Y = { top: 0.22, middle: 0.56, bottom: 0.72 };
const HOOK_Y = { top: 0.155, middle: 0.40, bottom: 0.80 };
function dispWord(t, cap) {
  let s = t;
  if (cap.strip_punct) s = s.replace(/[.,;:]+$/, '').replace(/^[,;:]+/, '');
  if (cap.uppercase) s = s.toUpperCase();
  return s || t;
}
function chunkWords(words, cap, start, end) {
  const vis = words.filter(w => !w.hide && w.e > start && w.s < end && w.w.trim());
  const maxw = cap.animation === 'single' ? 1 : Math.max(1, cap.words_per_line | 0) * Math.max(1, cap.max_lines | 0);
  const chunks = []; let cur = [];
  for (const w of vis) {
    if (cur.length) {
      const prev = cur[cur.length - 1];
      if (cur.length >= maxw || w.s - prev.e > 0.6 || /[.?!]$/.test(prev.w) || (/,$/.test(prev.w) && cur.length >= 2) || w.e - cur[0].s > 3.2) {
        chunks.push(cur); cur = [];
      }
    }
    cur.push(w);
  }
  if (cur.length) chunks.push(cur);
  return chunks;
}
function chunkTimes(chunks, start, end) {
  return chunks.map((ch, k) => {
    const cs = Math.max(ch[0].s, start);
    let ce = ch[ch.length - 1].e + 0.25;
    if (k + 1 < chunks.length) { const nxt = chunks[k + 1][0].s; ce = nxt - ch[ch.length - 1].e < 0.5 ? nxt : Math.min(ce, nxt); }
    ce = Math.min(ce, end);
    return [cs, Math.max(ce, cs + 0.05)];
  });
}
function splitLines(chunk, cap) {
  const n = chunk.length, wpl = Math.max(1, cap.words_per_line | 0);
  const nl = Math.max(1, Math.min(cap.max_lines | 0, Math.ceil(n / wpl)));
  const per = Math.ceil(n / nl), out = [];
  for (let i = 0; i < n; i += per) out.push(chunk.slice(i, i + per));
  return out;
}
const measureCtx = document.createElement('canvas').getContext('2d');
function textW(text, font, px) { measureCtx.font = `${px}px "${font}"`; return measureCtx.measureText(text).width; }
function greedy(words, font, px, maxW) {
  const lines = []; let cur = '';
  for (const w of words) { const t = (cur + ' ' + w).trim(); if (cur && textW(t, font, px) > maxW) { lines.push(cur); cur = w; } else cur = t; }
  if (cur) lines.push(cur);
  return lines;
}
function wrapBalanced(text, font, px, maxW) {
  const words = text.split(/\s+/).filter(Boolean);
  const lines = greedy(words, font, px, maxW);
  if (lines.length < 2) return lines;
  let lo = textW(text, font, px) / lines.length, hi = maxW, best = lines;
  for (let i = 0; i < 12; i++) { const mid = (lo + hi) / 2; const t = greedy(words, font, px, mid); if (t.length <= lines.length) { best = t; hi = mid; } else lo = mid; }
  return best;
}

/* Overlay draws captions, hook, watermark, logo and progress bar over a 9:16 stage. */
class Overlay {
  constructor(root) {
    this.root = root;
    root.innerHTML = '<div class="cap"></div><div class="hook"></div><div class="mark"></div><img class="logo" alt="" hidden style="position:absolute"><div class="pbar"></div>';
    [this.capEl, this.hookEl, this.markEl, this.logoEl, this.barEl] = root.children;
    this.key = ''; this.rev = 0;
  }
  set(words, style, start, end, hook) {
    Object.assign(this, { words, style, start, end, hook });
    this.chunks = chunkWords(words, style.caption, start, end);
    this.times = chunkTimes(this.chunks, start, end);
    this.rev++; this.key = ''; this.lastChunk = -2;
  }
  render(t, H) {
    if (!this.style) return;
    const sc = H / 1920, st = this.style, cap = st.caption;
    let k = -1, active = -1;
    for (let i = 0; i < this.times.length; i++) if (t >= this.times[i][0] && t < this.times[i][1]) { k = i; break; }
    if (k >= 0) {
      const ch = this.chunks[k];
      for (let i = 0; i < ch.length; i++) {
        const ws = i === 0 ? this.times[k][0] : Math.max(ch[i].s, this.times[k][0]);
        const we = i + 1 < ch.length ? ch[i + 1].s : this.times[k][1];
        if (t >= ws && t < we) { active = i; break; }
      }
    }
    const key = `${k}|${active}|${H}|${this.rev}`;
    if (key !== this.key) { this.key = key; this.drawCap(k, active, sc); }
    this.drawRest(t, H, sc);
  }
  drawCap(k, active, sc) {
    const cap = this.style.caption, el = this.capEl;
    if (!cap.enabled || k < 0) { el.innerHTML = ''; this.lastChunk = -1; return; }
    const chunk = this.chunks[k], anim = cap.animation;
    const fm = S.fonts[cap.font] || { css_scale: 0.64 };
    el.style.fontFamily = `"${cap.font}"`;
    el.style.fontSize = `${cap.size * fm.css_scale * sc}px`;
    el.style.lineHeight = `${cap.size * sc}px`;
    el.style.top = `${(POS_Y[cap.position] ?? 0.56) * 100 + (+cap.y_offset || 0)}%`;
    const stroke = `-webkit-text-stroke:${cap.outline_width * 2 * sc}px ${cap.outline};`;
    const shadow = cap.shadow > 0 ? `text-shadow:${cap.shadow * sc}px ${cap.shadow * sc}px 0 rgba(0,0,0,.5);` : '';
    const act = +cap.active_scale || 1, pad = Math.max(4, cap.size * 0.07) * sc;
    const lines = anim === 'single' ? [chunk] : splitLines(chunk, cap);
    el.innerHTML = lines.map(line => '<span class="ln">' + line.map(w => {
      const i = chunk.indexOf(w);
      let color = w.emph ? cap.emphasis : cap.color, extra = '';
      if (anim === 'karaoke') { if (i <= active) color = w.emph ? cap.emphasis : cap.highlight; }
      else if ((anim === 'word' || anim === 'pop') && i === active) {
        color = cap.highlight;
        if (cap.box) extra += `background:${cap.box_color};box-shadow:0 0 0 ${pad}px ${cap.box_color};`;
        if (act !== 1) extra += `font-size:${act}em;`;
      }
      return `<span class="w" style="color:${color};${stroke}${shadow}${extra}">${esc(dispWord(w.w, cap))}</span>`;
    }).join(' ') + '</span>').join('');
    const safe = 940 * sc, wpx = el.scrollWidth;
    el.style.setProperty('--fit', wpx > safe ? (safe / wpx).toFixed(4) : 1);
    el.style.transform = 'translate(-50%,-50%) scale(var(--fit))';
    if (k !== this.lastChunk && (anim === 'pop' || anim === 'single')) {
      el.classList.remove('pop'); void el.offsetWidth; el.classList.add('pop');
    }
    this.lastChunk = k;
  }
  drawRest(t, H, sc) {
    const { hook: hk, brand: br } = this.style, rel = t - this.start, dur = Math.max(0.1, this.end - this.start);
    const showHook = hk.enabled && (this.hook || '').trim() && rel >= 0 && rel < Math.min(hk.duration, dur);
    const hkey = showHook ? `${this.rev}|${H}` : '';
    if (hkey !== this.hookKey) {
      this.hookKey = hkey;
      if (!showHook) this.hookEl.innerHTML = '';
      else {
        const fm = S.fonts[hk.font] || { css_scale: 0.64 }, px = hk.size * fm.css_scale;
        const text = hk.uppercase ? this.hook.toUpperCase() : this.hook;
        const lines = wrapBalanced(text, hk.font, px, 800);
        const pad = Math.max(10, hk.size * 0.3) * sc;
        Object.assign(this.hookEl.style, { fontFamily: `"${hk.font}"`, fontSize: `${px * sc}px`, lineHeight: `${hk.size * sc}px`, top: `${(HOOK_Y[hk.position] ?? 0.155) * 100}%` });
        this.hookEl.innerHTML = lines.map(l => `<span style="display:inline-block;background:${hk.bg};color:${hk.color};padding:${pad}px;margin:-${pad}px 0">${esc(l)}</span>`).join('<br>');
      }
    }
    const mark = (br.watermark || '').trim();
    const mkey = `${mark}|${br.watermark_position}|${br.watermark_opacity}|${H}`;
    if (mkey !== this.markKey) {
      this.markKey = mkey;
      const m = this.markEl, fm = S.fonts['Inter ExtraBold'] || { css_scale: 0.7 };
      m.textContent = mark;
      const pos = { top: [50, 110 / 19.2, '-50%', '0'], bottom: [50, 1560 / 19.2, '-50%', '-100%'], 'top-left': [60 / 10.8, 110 / 19.2, '0', '0'], 'top-right': [1020 / 10.8, 110 / 19.2, '-100%', '0'] }[br.watermark_position] || [50, 1560 / 19.2, '-50%', '-100%'];
      Object.assign(m.style, { left: pos[0] + '%', top: pos[1] + '%', transform: `translate(${pos[2]},${pos[3]})`, fontFamily: '"Inter ExtraBold"', fontSize: `${40 * fm.css_scale * sc}px`, color: '#fff', opacity: br.watermark_opacity, WebkitTextStroke: `${4 * sc}px rgba(0,0,0,.8)`, paintOrder: 'stroke fill' });
    }
    const lk = `${br.logo}|${br.logo_position}|${br.logo_size}|${H}`;
    if (lk !== this.logoKey) {
      this.logoKey = lk;
      const img = this.logoEl;
      img.hidden = !br.logo;
      if (br.logo) {
        img.src = `/uploads/${br.logo}`;
        const w = br.logo_size * sc, p = br.logo_position || 'top-right';
        Object.assign(img.style, { width: `${w}px`, left: p.endsWith('left') ? `${48 * sc}px` : 'auto', right: p.endsWith('right') ? `${48 * sc}px` : 'auto', top: p.startsWith('top') ? `${150 * sc}px` : 'auto', bottom: p.startsWith('bottom') ? `${460 * sc}px` : 'auto' });
      }
    }
    const b = this.barEl;
    b.style.display = br.progress_bar ? 'block' : 'none';
    b.style.height = `${br.progress_height * sc}px`;
    b.style.background = br.progress_color;
    b.style.width = `${clamp(rel / dur, 0, 1) * 100}%`;
  }
}

/* x position of the crop centre at time t (mirrors engine/reframe.x_at) */
function xAt(path, t, cuts) {
  if (!path || !path.length) return 0.5;
  if (t <= path[0][0]) return path[0][1];
  for (let i = 0; i < path.length - 1; i++) {
    const [t0, x0] = path[i], [t1, x1] = path[i + 1];
    if (t >= t0 && t <= t1) {
      const c = (cuts || []).find(c => t0 < c && c <= t1);
      if (c !== undefined) return t < c ? x0 : x1;
      return t1 > t0 ? x0 + (x1 - x0) * (t - t0) / (t1 - t0) : x0;
    }
  }
  return path[path.length - 1][1];
}

/* Draws a video frame into the stage canvas, cropped to 9:16 or fitted over a blurred copy. */
function drawFrame(ctx, src, framing, t, small) {
  const c = ctx.canvas, W = c.width, H = c.height;
  const vw = src.videoWidth || src.width, vh = src.videoHeight || src.height;
  if (!vw || !vh) return;
  if (framing.mode === 'fit') {
    const s = small.getContext('2d'); const sw = small.width, sh = small.height;
    const r = Math.max(sw / vw, sh / vh); s.drawImage(src, (sw - vw * r) / 2, (sh - vh * r) / 2, vw * r, vh * r);
    ctx.imageSmoothingQuality = 'high'; ctx.drawImage(small, 0, 0, W, H);
    ctx.fillStyle = 'rgba(0,0,0,.18)'; ctx.fillRect(0, 0, W, H);
    const fh = W * vh / vw; ctx.drawImage(src, 0, (H - fh) / 2, W, fh);
    return;
  }
  if (vw / vh > 9 / 16) {
    const cw = vh * 9 / 16, cx = framing.track === false ? framing.x : xAt(framing.path, t, framing.cuts);
    const sx = clamp(cx * vw - cw / 2, 0, vw - cw);
    ctx.drawImage(src, sx, 0, cw, vh, 0, 0, W, H);
  } else {
    const ch = vw * 16 / 9; ctx.drawImage(src, 0, (vh - ch) / 2, vw, ch, 0, 0, W, H);
  }
}

/* ------------------------------------------------------------ router */
const routes = [
  [/^#\/p\/(\w+)/, viewProject], [/^#\/c\/(\w+)/, viewEditor], [/^#\/queue/, viewQueue],
  [/^#\/templates/, viewTemplates], [/^#\/autopilot/, viewAutopilot], [/^#\/accounts/, viewAccounts],
  [/^#\/settings/, viewSettings], [/^(#\/?)?$/, viewProjects],
];
async function route() {
  S.timers.forEach(clearInterval); S.timers = [];
  S.cleanup.forEach(f => { try { f(); } catch { /* ignore */ } }); S.cleanup = [];
  $$('.modal-bg').forEach(m => m.remove());
  const h = location.hash || '#/';
  const name = (h.match(/^#\/(\w+)/) || [])[1] || 'projects';
  const map = { p: 'projects', c: 'projects' };
  $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.r === (map[name] || name)));
  for (const [re, fn] of routes) {
    const m = h.match(re);
    if (m) {
      try { await fn(...m.slice(1)); } catch (e) { $('#main').innerHTML = `<div class="page"><div class="empty">${esc(e.message)}</div></div>`; }
      return;
    }
  }
  viewProjects();
}
function page(html) { const m = $('#main'); m.innerHTML = `<div class="page">${html}</div>`; m.scrollTop = 0; return m.firstElementChild; }
async function refreshQueueDot() {
  try {
    const posts = await api('/api/posts');
    const n = posts.filter(p => p.status === 'review').length;
    const d = $('#qdot'); d.hidden = !n; d.textContent = n;
  } catch { /* ignore */ }
}

/* ------------------------------------------------------------ projects */
async function viewProjects() {
  const el = page(`
    <div class="head"><div class="grow"><h1>Projects</h1><div class="sub">Drop in a long video. Clipmill finds the best moments and cuts them into captioned vertical clips.</div></div>
      <button class="btn pri" id="newp">New project</button></div>
    <div class="drop" id="drop" tabindex="0" role="button" aria-label="Add a video">
      <div class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 16V4m0 0l-4 4m4-4l4 4M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg></div>
      <div><b>Drop a video here</b> or click to choose a file, paste a link or a path.<div class="sub small">Podcasts, streams, talking-head videos, interviews. MP4, MOV, MKV, WEBM.</div></div>
      <span class="pill">Up to a few hours long</span></div>
    <div id="grid"></div>`);
  const drop = $('#drop', el);
  $('#newp', el).onclick = () => newProject();
  drop.onclick = () => newProject();
  drop.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); newProject(); } };
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); const f = e.dataTransfer.files[0]; if (f) newProject(f); };
  const load = async () => {
    const ps = await api('/api/projects');
    const grid = $('#grid', el);
    if (!grid) return;
    if (!ps.length) { grid.innerHTML = '<div class="empty">No projects yet. Your first one takes a few minutes: transcribing is the slow part.</div>'; return; }
    grid.innerHTML = `<div class="pgrid">${ps.map(p => `
      <a class="pcard" href="#/p/${p.id}">
        <div class="th" style="${p.thumb_url ? `background-image:url('${p.thumb_url}')` : ''}">${pill(p.status)}</div>
        <div class="bd"><div class="nm" title="${esc(p.name)}">${esc(p.name)}</div>
          ${['queued', 'processing'].includes(p.status) ? `<div class="bar"><i style="width:${Math.round(p.progress * 100)}%"></i></div><div class="sub small">${esc(p.stage || 'Queued')}</div>` :
            p.status === 'error' ? `<div class="sub small" style="color:var(--bad)">${esc((p.error || '').slice(0, 90))}</div>` :
            `<div class="sub small">${p.ready_count} clips · ${fmtDur(p.duration)} source · ${ago(p.created_at)}</div>`}
        </div></a>`).join('')}</div>`;
    return ps.some(p => ['queued', 'processing'].includes(p.status));
  };
  await load();
  every(() => load().catch(() => {}), 2500);
}

function tplOptions(sel) {
  return S.templates.map(t => `<option value="${t.id}" ${t.id === sel ? 'selected' : ''}>${esc(t.name)}</option>`).join('');
}
function platformChecks(selected = []) {
  return Object.entries(PLAT).map(([k, p]) => {
    const ok = S.accounts[k]?.connected;
    return `<label class="check" style="${ok ? '' : 'opacity:.5'}"><input type="checkbox" name="plat" value="${k}" ${ok ? '' : 'disabled'} ${selected.includes(k) && ok ? 'checked' : ''}><span class="plat">${p.icon}${p.name}</span>${ok ? '' : '<a class="small muted" href="#/accounts">connect</a>'}</label>`;
  }).join('');
}

function newProject(file) {
  const s = S.settings;
  const m = modal('New project', `
    <div class="seg" id="src"><button class="on" data-v="file">Upload a file</button><button data-v="url">Paste a link</button><button data-v="path">File on this computer</button></div>
    <div data-pane="file"><label class="f">Video file<input type="file" id="file" accept="video/*,.mkv"></label></div>
    <div data-pane="url" hidden><label class="f">Link (YouTube, Twitch VOD, Vimeo…)<input type="url" id="url" placeholder="https://…"></label><div class="note small">Only use videos you own or have permission to clip.</div></div>
    <div data-pane="path" hidden><label class="f">Full path<input type="text" id="path" placeholder="/Users/you/Videos/podcast.mp4"></label><div class="sub small">Fastest for huge files: Clipmill copies it directly.</div></div>
    <label class="f">Project name (optional)<input type="text" id="name"></label>
    <div class="grid3">
      <label class="f">Template<select id="tpl">${tplOptions(s.default_template)}</select></label>
      <label class="f">Clips to make<input type="number" id="n" min="1" max="30" value="${s.clips_per_video}"></label>
      <label class="f">Length (seconds)<div class="row" style="flex-wrap:nowrap"><input type="number" id="mn" min="5" max="170" value="${s.min_len}"><span class="muted">to</span><input type="number" id="mx" min="10" max="180" value="${s.max_len}"></div></label>
    </div>
    <div class="sec" style="display:grid;gap:8px"><b>Auto-post when ready</b>${platformChecks()}
      <label class="check"><input type="checkbox" id="review" checked> Let me approve each clip before it posts</label></div>
    <div id="up" hidden><div class="bar"><i style="width:0"></i></div><div class="sub small" id="upt">Uploading…</div></div>`,
    `<button class="btn" data-x>Cancel</button><button class="btn pri" id="go">Make clips</button>`);
  const el = m.el;
  let mode = 'file';
  $$('#src button', el).forEach(b => b.onclick = () => {
    mode = b.dataset.v; $$('#src button', el).forEach(x => x.classList.toggle('on', x === b));
    $$('[data-pane]', el).forEach(p => p.hidden = p.dataset.pane !== mode);
  });
  if (file) { const dt = new DataTransfer(); dt.items.add(file); $('#file', el).files = dt.files; }
  $('#go', el).onclick = () => {
    const fd = new FormData();
    const f = $('#file', el).files[0];
    if (mode === 'file') { if (!f) return toast('Choose a video file first.', true); fd.append('file', f); }
    if (mode === 'url') { const u = $('#url', el).value.trim(); if (!u) return toast('Paste a link first.', true); fd.append('url', u); }
    if (mode === 'path') { const p = $('#path', el).value.trim(); if (!p) return toast('Enter a file path first.', true); fd.append('path', p); }
    fd.append('name', $('#name', el).value);
    fd.append('template_id', $('#tpl', el).value);
    fd.append('clips', $('#n', el).value);
    fd.append('min_len', $('#mn', el).value);
    fd.append('max_len', $('#mx', el).value);
    fd.append('platforms', $$('input[name=plat]:checked', el).map(x => x.value).join(','));
    fd.append('review', $('#review', el).checked);
    const go = $('#go', el); go.disabled = true;
    const up = $('#up', el); up.hidden = false;
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/projects');
    xhr.upload.onprogress = e => { if (e.lengthComputable) { $('i', up).style.width = `${e.loaded / e.total * 100}%`; $('#upt', el).textContent = `Uploading… ${Math.round(e.loaded / e.total * 100)}%`; } };
    xhr.onload = () => {
      let d = {}; try { d = JSON.parse(xhr.responseText); } catch { /* */ }
      if (xhr.status >= 300) { go.disabled = false; up.hidden = true; return toast(d.detail || 'Upload failed', true); }
      m.close(); toast('Project created. Clipmill is on it.'); location.hash = `#/p/${d.id}`;
    };
    xhr.onerror = () => { go.disabled = false; toast('Upload failed', true); };
    xhr.send(fd);
  };
}

/* ------------------------------------------------------------ project */
async function viewProject(pid) {
  const el = page('<div id="ph"></div><div id="pb"></div>');
  const load = async () => {
    const p = await api(`/api/projects/${pid}`);
    const busy = ['queued', 'processing'].includes(p.status);
    $('#ph', el).innerHTML = `<div class="head"><a class="btn ghost sm" href="#/">← Projects</a></div>
      <div class="head"><div class="grow"><h1>${esc(p.name)}</h1>
        <div class="sub">${p.duration ? fmtDur(p.duration) + ' · ' : ''}${p.width ? `${p.width}×${p.height} · ` : ''}${p.language ? p.language.toUpperCase() + ' · ' : ''}${p.options?.method === 'modelmux' ? esc(`Moments picked by ${p.options.picker?.model || 'a model'} via modelmux` + (p.options.picker?.cost_usd != null ? ` · $${(+p.options.picker.cost_usd).toFixed(4)}` : '')) : p.options?.method === 'claude' ? 'Moments picked by Claude' : p.options?.method === 'heuristic' ? 'Moments picked by the offline scorer' : ''}</div></div>
        ${pill(p.status)}
        ${p.status === 'error' ? '<button class="btn sm" id="retry">Try again</button>' : ''}
        <button class="btn sm bad" id="del">Delete</button></div>`;
    $('#del', el).onclick = async () => {
      if (!$('#del', el).dataset.sure) { $('#del', el).dataset.sure = 1; $('#del', el).textContent = 'Click again to delete'; return; }
      await api(`/api/projects/${pid}`, { method: 'DELETE' }); toast('Project deleted'); location.hash = '#/';
    };
    const rt = $('#retry', el); if (rt) rt.onclick = async () => { await api(`/api/projects/${pid}/retry`, { method: 'POST' }); load(); };
    let body = '';
    if (busy) body += `<div class="card"><div class="row"><b class="grow">${esc(p.stage || 'Queued')}</b><span class="muted">${Math.round(p.progress * 100)}%</span></div><div class="bar" style="margin-top:10px"><i style="width:${p.progress * 100}%"></i></div><div class="sub small" style="margin-top:8px">First run downloads the speech model. Transcription runs on this computer and takes roughly a quarter to half of the video's length on a laptop CPU.</div></div>`;
    if (p.status === 'error') body += `<div class="card" style="border-color:var(--bad)"><b>Something went wrong</b><div class="sub" style="margin-top:6px;white-space:pre-wrap">${esc(p.error)}</div></div>`;
    if (p.clips.length) {
      body += `<div class="head" style="margin-top:22px"><h2 class="grow">${p.clips.length} clips</h2><span class="sub small">Best first</span></div><div class="cgrid">${p.clips.map(clipCard).join('')}</div>`;
    } else if (!busy && p.status !== 'error') body += '<div class="empty">No clips.</div>';
    $('#pb', el).innerHTML = body;
    $$('.ccard', el).forEach(card => {
      const c = p.clips.find(x => x.id === card.dataset.id);
      const v = $('.vid', card);
      v.onclick = () => { location.hash = `#/c/${c.id}`; };
      if (c.video_url) {
        v.onmouseenter = () => { if (!$('video', v)) { const vid = document.createElement('video'); vid.src = c.video_url; vid.muted = true; vid.loop = true; vid.playsInline = true; v.append(vid); vid.play().catch(() => {}); } };
        v.onmouseleave = () => { const vid = $('video', v); if (vid) vid.remove(); };
      }
      const pb = $('[data-post]', card); if (pb) pb.onclick = () => publishDialog(c);
    });
    return busy || p.clips.some(c => ['queued', 'rendering'].includes(c.status));
  };
  await load();
  every(() => load().catch(() => {}), 2500);
}
function clipCard(c) {
  const busy = ['queued', 'rendering'].includes(c.status);
  return `<div class="ccard" data-id="${c.id}">
    <div class="vid" style="${c.thumb_url ? `background-image:url('${c.thumb_url}')` : ''}" title="Open in editor">
      <span class="st">${pill(c.status)}</span><span class="score" title="${esc(c.reason)}"><b>${c.score}</b>/100</span>
      ${busy ? `<div class="prog-ring">${c.status === 'queued' ? 'Waiting…' : `Rendering ${Math.round((c.progress || 0) * 100)}%`}</div>` : ''}
      <div class="over">${esc(c.hook)}</div></div>
    <div class="bd"><div class="tt">${esc(c.title)}</div><div class="sub small">${fmtDur(c.duration)} · ${esc(c.framing_mode || '')}</div>
      <div class="acts"><a class="btn sm" href="#/c/${c.id}">Edit</a>
        ${c.video_url ? `<button class="btn sm pri" data-post ${c.status === 'ready' ? '' : 'disabled'}>Post</button><a class="btn sm icon" href="/api/clips/${c.id}/download" title="Download MP4" aria-label="Download MP4"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 4v11m0 0l-4-4m4 4l4-4M5 20h14"/></svg></a>` : ''}</div></div></div>`;
}

/* ------------------------------------------------------------ publish dialog */
function publishDialog(c, after) {
  const connected = Object.keys(PLAT).filter(k => S.accounts[k]?.connected);
  const tags = (c.hashtags || []).map(t => '#' + t).join(' ');
  const desc = `${c.caption || c.title || ''}${tags ? '\n\n' + tags : ''}`;
  const m = modal('Post this clip', connected.length ? `
    <div style="display:grid;gap:8px">${platformChecks(connected)}</div>
    <label class="f">Title (YouTube)<input type="text" id="pt" maxlength="100" value="${esc(c.title)}"></label>
    <label class="f">Caption<textarea id="pd" rows="4">${esc(desc)}</textarea></label>
    ${S.accounts.tiktok?.connected ? `<div class="note small">TikTok mode: <b>${S.accounts.tiktok.mode === 'direct' ? 'post directly' : 'send to your TikTok drafts'}</b>. Change it on the Accounts page.</div>` : ''}
    <div class="seg" id="when"><button class="on" data-v="now">Post now</button><button data-v="slot">Next open slot</button><button data-v="pick">Pick a time</button></div>
    <input type="datetime-local" id="at" hidden>` : '<div class="empty">Connect YouTube, TikTok or Instagram on the <a href="#/accounts">Accounts</a> page first.</div>',
    connected.length ? '<button class="btn" data-x>Cancel</button><button class="btn pri" id="go">Post</button>' : '');
  if (!connected.length) return;
  const el = m.el; let w = 'now';
  $$('#when button', el).forEach(b => b.onclick = () => { w = b.dataset.v; $$('#when button', el).forEach(x => x.classList.toggle('on', x === b)); $('#at', el).hidden = w !== 'pick'; $('#go', el).textContent = w === 'now' ? 'Post' : 'Schedule'; });
  $('#go', el).onclick = async () => {
    const plats = $$('input[name=plat]:checked', el).map(x => x.value);
    if (!plats.length) return toast('Pick at least one platform.', true);
    let whenV = w;
    if (w === 'pick') { const v = $('#at', el).value; if (!v) return toast('Pick a date and time.', true); whenV = new Date(v).getTime() / 1000; }
    const ov = {}; plats.forEach(p => { ov[p] = { title: $('#pt', el).value, description: $('#pd', el).value }; });
    try {
      await api(`/api/clips/${c.id}/publish`, { method: 'POST', body: { platforms: plats, when: whenV, overrides: ov } });
      m.close(); toast(w === 'now' ? 'Posting… follow it in the Posting queue.' : 'Scheduled. See the Posting queue.'); refreshQueueDot(); if (after) after();
    } catch (e) { fail(e); }
  };
}

/* ------------------------------------------------------------ style inspector (shared by editor + templates) */
const FONT_OPTS = () => Object.keys(S.fonts).map(f => `<option value="${esc(f)}" style="font-family:'${esc(f)}'">${esc(f)}</option>`).join('');
const ANIMS = [['pop', 'Pop + highlight'], ['word', 'Word highlight'], ['karaoke', 'Karaoke sweep'], ['single', 'One word at a time'], ['none', 'Static']];
function rng(k, label, min, max, step = 1) { return `<label class="f">${label}<div class="rng"><input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}"><output data-o="${k}"></output></div></label>`; }
function seg(k, opts) { return `<div class="seg" data-seg="${k}">${opts.map(([v, l]) => `<button type="button" data-v="${v}">${l}</button>`).join('')}</div>`; }
function color(k, label) { return `<label><input type="color" data-k="${k}">${label}</label>`; }
function chk(k, label) { return `<label class="check"><input type="checkbox" data-k="${k}">${label}</label>`; }
const INSPECTOR = {
  captions: () => `
    <div class="sec">${chk('caption.enabled', 'Show captions')}
      <label class="f">Font<select data-k="caption.font">${FONT_OPTS()}</select></label>
      ${rng('caption.size', 'Size', 40, 180)}
      <label class="f">Animation<select data-k="caption.animation">${ANIMS.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></label>
      <div class="row">${chk('caption.uppercase', 'UPPERCASE')}${chk('caption.strip_punct', 'Drop commas & periods')}</div></div>
    <div class="sec"><b>Colours</b><div class="colors">${color('caption.color', 'Text')}${color('caption.highlight', 'Active word')}${color('caption.emphasis', 'Key words')}${color('caption.outline', 'Outline')}</div>
      ${rng('caption.outline_width', 'Outline', 0, 14)}${rng('caption.shadow', 'Shadow', 0, 10)}
      <div class="row">${chk('caption.box', 'Box behind active word')}<label class="row small muted"><input type="color" data-k="caption.box_color">Box</label></div></div>
    <div class="sec"><b>Layout</b>${seg('caption.position', [['top', 'Top'], ['middle', 'Middle'], ['bottom', 'Bottom']])}
      ${rng('caption.y_offset', 'Nudge up / down (%)', -20, 20)}
      <div class="grid2">${rng('caption.words_per_line', 'Words per line', 1, 6)}${rng('caption.max_lines', 'Lines', 1, 3)}</div>
      ${rng('caption.active_scale', 'Active word size', 1, 1.4, 0.02)}</div>`,
  hook: () => `
    <div class="sec">${chk('hook.enabled', 'Show hook text at the start')}
      <label class="f">Font<select data-k="hook.font">${FONT_OPTS()}</select></label>
      ${rng('hook.size', 'Size', 36, 140)}${rng('hook.duration', 'Seconds on screen', 1, 8, 0.5)}
      <div class="colors">${color('hook.color', 'Text')}${color('hook.bg', 'Box')}</div>
      ${chk('hook.uppercase', 'UPPERCASE')}${seg('hook.position', [['top', 'Top'], ['middle', 'Middle'], ['bottom', 'Bottom']])}</div>`,
  brand: () => `
    <div class="sec"><b>Watermark</b><label class="f">Text (your @handle)<input type="text" data-k="brand.watermark" placeholder="@yourhandle"></label>
      ${seg('brand.watermark_position', [['top', 'Top'], ['bottom', 'Bottom'], ['top-left', 'Top left'], ['top-right', 'Top right']])}
      ${rng('brand.watermark_opacity', 'Opacity', 0.1, 1, 0.05)}</div>
    <div class="sec"><b>Logo</b><div class="row"><input type="file" accept="image/*" data-logo style="max-width:200px"><button class="btn sm" type="button" data-logo-clear>Remove</button></div>
      ${seg('brand.logo_position', [['top-left', 'Top left'], ['top-right', 'Top right'], ['bottom-left', 'Bottom left'], ['bottom-right', 'Bottom right']])}
      ${rng('brand.logo_size', 'Logo size', 60, 400)}</div>
    <div class="sec">${chk('brand.progress_bar', 'Progress bar')}<div class="colors">${color('brand.progress_color', 'Bar colour')}</div>${rng('brand.progress_height', 'Bar height', 4, 30)}</div>`,
};
function bindStyle(root, getStyle, onChange) {
  const sync = () => {
    const st = getStyle();
    $$('[data-k]', root).forEach(i => {
      const v = getPath(st, i.dataset.k);
      if (i.type === 'checkbox') i.checked = !!v; else if (v !== undefined && document.activeElement !== i) i.value = v;
      const o = $(`[data-o="${i.dataset.k}"]`, root); if (o) o.textContent = v;
    });
    $$('[data-seg]', root).forEach(sg => $$('button', sg).forEach(b => b.classList.toggle('on', getPath(st, sg.dataset.seg) === b.dataset.v)));
  };
  root.addEventListener('input', e => {
    const i = e.target.closest('[data-k]'); if (!i) return;
    let v = i.type === 'checkbox' ? i.checked : i.value;
    if (i.type === 'range' || i.type === 'number') v = parseFloat(v);
    const st = getStyle(); setPath(st, i.dataset.k, v);
    const o = $(`[data-o="${i.dataset.k}"]`, root); if (o) o.textContent = v;
    onChange(st);
  });
  root.addEventListener('click', async e => {
    const b = e.target.closest('[data-seg] button');
    if (b) { const st = getStyle(); setPath(st, b.parentElement.dataset.seg, b.dataset.v); sync(); onChange(st); }
    if (e.target.closest('[data-logo-clear]')) { const st = getStyle(); st.brand.logo = ''; onChange(st); }
  });
  root.addEventListener('change', async e => {
    if (!e.target.matches('[data-logo]') || !e.target.files[0]) return;
    const fd = new FormData(); fd.append('file', e.target.files[0]);
    try { const r = await api('/api/uploads', { method: 'POST', body: fd }); const st = getStyle(); st.brand.logo = r.file; onChange(st); } catch (er) { fail(er); }
  });
  sync();
  return sync;
}

/* ------------------------------------------------------------ editor */
async function viewEditor(cid) {
  const c = await api(`/api/clips/${cid}`);
  const E = { c, words: c.words, style: c.style, framing: c.framing, start: c.start, end: c.end, hook: c.hook || '', pending: {}, sel: -1, playing: false };
  const main = $('#main');
  main.innerHTML = `<div class="ed">
    <div class="ed-top"><a class="btn ghost sm" href="#/p/${c.project_id}">←</a>
      <input class="title" id="ttl" type="text" value="${esc(c.title)}" aria-label="Clip title">
      <span id="stp"></span><span class="sub small" id="sv"></span><span style="flex:1"></span>
      <button class="btn sm" id="rnd">Render</button><a class="btn sm" id="dl">Download</a><button class="btn sm pri" id="post">Post</button></div>
    <div class="ed-left"><div class="hd"><b style="flex:1">Transcript</b><span class="sub small">click: jump · double-click: edit</span></div>
      <div class="wtools" id="wt"><button class="btn sm" data-a="edit">Edit word</button><button class="btn sm" data-a="hide">Hide</button><button class="btn sm" data-a="emph">Key word</button><button class="btn sm" data-a="start">Start here</button><button class="btn sm" data-a="end">End here</button></div>
      <div class="tx" id="tx"></div></div>
    <div class="ed-mid">
      <div class="stage" id="stage"><canvas id="cv"></canvas><div class="ov" id="ov"></div><video id="fin" hidden playsinline></video><div class="hint" id="hint">Drag to reframe</div></div>
      <div class="ctrl"><button class="btn sm" id="play" aria-label="Play">▶ Play</button><span class="t" id="tm"></span></div>
      <div class="ctrl">${seg('mode', [['track', 'Track speaker'], ['manual', 'Fill (drag)'], ['fit', 'Fit']]).replace('data-seg="mode"', 'id="fr"')}
        <div class="seg" id="pv"><button class="on" data-v="live">Live</button><button data-v="final">Rendered</button></div></div>
      <video id="src" playsinline preload="auto" style="position:absolute;width:2px;height:2px;opacity:0;pointer-events:none;left:0;top:0"></video></div>
    <div class="ed-right"><div class="tabs" id="tabs"><button class="on" data-t="captions">Captions</button><button data-t="hook">Hook</button><button data-t="brand">Brand</button><button data-t="post">Post</button></div><div class="insp" id="insp"></div></div>
    <div class="ed-bot"><div class="row"><b>Timeline</b><span class="sub small" id="tlinfo"></span><span style="flex:1"></span><button class="btn sm" id="tpl">Save style as template</button>
      <select id="tplsel" style="width:auto;height:30px">${`<option value="">Apply template…</option>` + tplOptions('')}</select></div><div class="tl" id="tl"></div></div></div>`;
  const stage = $('#stage'), cv = $('#cv'), ctx = cv.getContext('2d'), src = $('#src'), fin = $('#fin');
  const small = Object.assign(document.createElement('canvas'), { width: 12, height: 21 });
  const ov = new Overlay($('#ov'));
  const refreshOverlay = () => ov.set(E.words, E.style, E.start, E.end, E.hook);
  refreshOverlay();
  const pStart = c.preview_start, pEnd = c.preview_end;
  if (c.preview_url) src.src = c.preview_url; else toast('No preview video for this clip yet.', true);
  let srcT = E.start;
  const seek = t => { srcT = clamp(t, pStart, pEnd); src.currentTime = Math.max(0, srcT - pStart); };
  src.addEventListener('loadedmetadata', () => seek(E.start), { once: true });

  /* status + saving */
  const setStatus = st => { $('#stp').innerHTML = pill(st); E.c.status = st; $('#post').disabled = st !== 'ready'; const dl = $('#dl'); dl.href = `/api/clips/${cid}/download`; dl.toggleAttribute('hidden', !E.c.video_url); };
  setStatus(c.status);
  const svEl = $('#sv');
  async function save() {
    const body = E.pending; E.pending = {};
    if (!Object.keys(body).length) return;
    svEl.textContent = 'Saving…';
    try {
      const r = await api(`/api/clips/${cid}`, { method: 'PATCH', body });
      E.c.video_url = r.video_url; setStatus(r.status); svEl.textContent = 'Saved';
      if ('start' in body || 'end' in body) { E.start = r.start; E.end = r.end; refreshOverlay(); drawTl(); }
    } catch (e) { fail(e); svEl.textContent = 'Not saved'; }
  }
  let saveT = 0;
  const dirty = fields => { Object.assign(E.pending, fields); svEl.textContent = 'Unsaved'; clearTimeout(saveT); saveT = setTimeout(save, 600); };
  S.cleanup.push(() => { clearTimeout(saveT); save(); });

  /* transcript */
  const tx = $('#tx');
  function drawTx() {
    let html = '<p>', prevE = null;
    E.words.forEach((w, i) => {
      if (prevE !== null && w.s - prevE > 1.2) html += '</p><p>';
      html += `<span class="w" data-i="${i}">${esc(w.w)}</span> `;
      prevE = w.e;
      if (/[.?!]$/.test(w.w) && i % 4 === 0) { /* keep paragraphs readable */ }
    });
    tx.innerHTML = html + '</p>';
    markTx();
  }
  function markTx() {
    $$('.w', tx).forEach(sp => {
      const i = +sp.dataset.i, w = E.words[i];
      sp.classList.toggle('out', w.e <= E.start || w.s >= E.end);
      sp.classList.toggle('hide', !!w.hide);
      sp.classList.toggle('emph', !!w.emph);
      sp.classList.toggle('sel', i === E.sel);
    });
  }
  let nowIdx = -1;
  function markNow(t) {
    let idx = -1;
    for (let i = 0; i < E.words.length; i++) { if (E.words[i].s <= t && t < E.words[i].e + 0.05) { idx = i; break; } }
    if (idx === nowIdx) return;
    const prev = $(`.w[data-i="${nowIdx}"]`, tx); if (prev) prev.classList.remove('now');
    nowIdx = idx;
    const cur = $(`.w[data-i="${idx}"]`, tx);
    if (cur) { cur.classList.add('now'); if (E.playing) cur.scrollIntoView({ block: 'nearest' }); }
  }
  drawTx();
  const wordsChanged = () => { markTx(); refreshOverlay(); dirty({ words: E.words }); };
  function editWord(i) {
    const sp = $(`.w[data-i="${i}"]`, tx); if (!sp) return;
    const inp = Object.assign(document.createElement('input'), { className: 'wedit', value: E.words[i].w });
    inp.style.width = `${Math.max(4, E.words[i].w.length + 2)}ch`;
    sp.replaceWith(inp); inp.focus(); inp.select();
    const done = ok => { if (ok) { const v = inp.value.trim(); if (v) E.words[i].w = v.replace(/\s+/g, ' '); else E.words[i].hide = true; } drawTx(); if (ok) wordsChanged(); };
    inp.onkeydown = e => { if (e.key === 'Enter') done(true); if (e.key === 'Escape') done(false); };
    inp.onblur = () => done(true);
  }
  tx.addEventListener('click', e => { const sp = e.target.closest('.w'); if (!sp) return; E.sel = +sp.dataset.i; markTx(); seek(E.words[E.sel].s); });
  tx.addEventListener('dblclick', e => { const sp = e.target.closest('.w'); if (sp) editWord(+sp.dataset.i); });
  $('#wt').addEventListener('click', e => {
    const a = e.target.closest('[data-a]')?.dataset.a; if (!a) return;
    if (E.sel < 0) return toast('Click a word in the transcript first.');
    const w = E.words[E.sel];
    if (a === 'edit') editWord(E.sel);
    if (a === 'hide') { w.hide = !w.hide; wordsChanged(); }
    if (a === 'emph') { w.emph = !w.emph; wordsChanged(); }
    if (a === 'start') { if (E.end - w.s < 1) return toast('Start must be before the end.', true); E.start = w.s; dirty({ start: E.start }); refreshOverlay(); markTx(); drawTl(); }
    if (a === 'end') { if (w.e - E.start < 1) return toast('End must be after the start.', true); E.end = w.e; dirty({ end: E.end }); refreshOverlay(); markTx(); drawTl(); }
  });
  const onKey = e => {
    if (e.target.matches('input,textarea,select')) return;
    if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
    if ((e.key === 'Delete' || e.key === 'Backspace') && E.sel >= 0) { E.words[E.sel].hide = !E.words[E.sel].hide; wordsChanged(); }
  };
  document.addEventListener('keydown', onKey); S.cleanup.push(() => document.removeEventListener('keydown', onKey));

  /* inspector */
  const insp = $('#insp');
  let syncInsp = () => {};
  function showTab(t) {
    $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.t === t));
    if (t === 'post') {
      insp.innerHTML = `<div class="sec"><div class="row"><b class="grow">AI score</b><span class="pill live">${c.score}/100</span></div><div class="sub small">${esc(c.reason || '')}</div></div>
        <div class="sec"><label class="f">Hook (on-screen text)<textarea id="hk" rows="2">${esc(E.hook)}</textarea></label>
        <label class="f">Caption for the post<textarea id="cp" rows="4">${esc(E.c.caption || '')}</textarea></label>
        <label class="f">Hashtags (no #, comma separated)<input type="text" id="hs" value="${esc((E.c.hashtags || []).join(', '))}"></label></div>
        <div class="sec"><b>Posts</b>${(c.posts || []).length ? c.posts.map(p => `<div class="row small"><span class="plat">${PLAT[p.platform].icon}</span>${pill(p.status)}<span class="muted">${when(p.scheduled_at)}</span>${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">open</a>` : ''}</div>`).join('') : '<span class="sub small">Not posted yet.</span>'}</div>`;
      $('#hk').oninput = e => { E.hook = e.target.value; refreshOverlay(); dirty({ hook: E.hook }); };
      $('#cp').oninput = e => { E.c.caption = e.target.value; dirty({ caption: E.c.caption }); };
      $('#hs').oninput = e => { E.c.hashtags = e.target.value.split(',').map(s => s.trim().replace(/^#/, '')).filter(Boolean); dirty({ hashtags: E.c.hashtags }); };
      return;
    }
    insp.innerHTML = (t === 'hook' ? `<label class="f">Hook text<textarea id="hk2" rows="2">${esc(E.hook)}</textarea></label>` : '') + INSPECTOR[t]();
    const hk2 = $('#hk2'); if (hk2) hk2.oninput = e => { E.hook = e.target.value; refreshOverlay(); dirty({ hook: E.hook }); };
    syncInsp = bindStyle(insp, () => E.style, st => { E.style = st; refreshOverlay(); dirty({ style: st }); });
  }
  $('#tabs').onclick = e => { const b = e.target.closest('button'); if (b) showTab(b.dataset.t); };
  showTab('captions');
  $('#ttl').oninput = e => dirty({ title: e.target.value });
  $('#tplsel').onchange = e => {
    const t = S.templates.find(x => x.id === e.target.value); e.target.value = '';
    if (!t) return;
    const keep = E.style.brand.logo;
    E.style = clone(t.data); if (keep && !E.style.brand.logo) E.style.brand.logo = keep;
    refreshOverlay(); syncInsp(); dirty({ style: E.style, template_id: t.id }); toast(`Applied "${t.name}"`);
  };
  $('#tpl').onclick = async () => {
    const m = modal('Save as template', '<label class="f">Template name<input type="text" id="tn" value="My style"></label>', '<button class="btn" data-x>Cancel</button><button class="btn pri" id="ok">Save</button>');
    $('#ok', m.el).onclick = async () => { try { const t = await api('/api/templates', { method: 'POST', body: { name: $('#tn', m.el).value, data: E.style } }); S.templates.push(t); m.close(); toast('Template saved'); } catch (e) { fail(e); } };
  };

  /* framing */
  const frSeg = $('#fr');
  const frMode = () => E.framing.mode === 'fit' ? 'fit' : E.framing.track === false ? 'manual' : 'track';
  const syncFr = () => { $$('button', frSeg).forEach(b => b.classList.toggle('on', b.dataset.v === frMode())); stage.classList.toggle('drag', E.framing.mode !== 'fit'); $('#hint').textContent = E.framing.mode === 'fit' ? 'Fit: whole frame over a blurred copy' : 'Drag sideways to reframe'; };
  syncFr();
  frSeg.onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    const v = b.dataset.v;
    if (v === 'fit') E.framing.mode = 'fit';
    else { E.framing.mode = 'fill'; E.framing.track = v === 'track'; if (v === 'manual' && E.framing.x == null) E.framing.x = 0.5; }
    syncFr(); dirty({ framing: { mode: E.framing.mode, track: E.framing.track, x: E.framing.x } });
  };
  let drag = null;
  stage.addEventListener('pointerdown', e => {
    if (E.framing.mode === 'fit' || !src.videoWidth) return;
    const vw = src.videoWidth, vh = src.videoHeight;
    if (vw / vh <= 9 / 16) return;
    const cx = E.framing.track === false ? E.framing.x : xAt(E.framing.path, srcT, E.framing.cuts);
    drag = { x0: e.clientX, cx, span: (vh * 9 / 16) / vw };
    stage.setPointerCapture(e.pointerId);
  });
  stage.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = (e.clientX - drag.x0) / stage.clientWidth * drag.span;
    E.framing.track = false;
    E.framing.x = clamp(drag.cx - dx, drag.span / 2, 1 - drag.span / 2);
    syncFr();
  });
  stage.addEventListener('pointerup', () => { if (drag) { drag = null; dirty({ framing: { mode: 'fill', track: false, x: +E.framing.x.toFixed(4) } }); } });

  /* playback */
  function togglePlay() {
    if (!$('#fin').hidden) { fin.paused ? fin.play() : fin.pause(); return; }
    if (src.paused) { if (srcT >= E.end - 0.05 || srcT < E.start) seek(E.start); src.play().catch(fail); } else src.pause();
  }
  $('#play').onclick = togglePlay;
  src.onplay = () => { E.playing = true; $('#play').textContent = '❚❚ Pause'; };
  src.onpause = () => { E.playing = false; $('#play').textContent = '▶ Play'; };
  $('#pv').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    const fv = b.dataset.v === 'final';
    if (fv && !E.c.video_url) return toast('Render the clip first.');
    if (fv && E.c.status === 'edited') toast('This render is older than your latest edits.');
    $$('#pv button').forEach(x => x.classList.toggle('on', x === b));
    src.pause(); fin.hidden = !fv; cv.hidden = fv; $('#ov').hidden = fv;
    if (fv) { fin.src = E.c.video_url + '?t=' + Date.now(); fin.controls = true; fin.play().catch(() => {}); } else { fin.pause(); fin.removeAttribute('src'); }
  };

  /* timeline */
  const tl = $('#tl');
  const span = pEnd - pStart;
  const xOf = t => (t - pStart) / span * tl.clientWidth;
  const tOf = x => pStart + clamp(x / tl.clientWidth, 0, 1) * span;
  function drawTl() {
    const W = tl.clientWidth; if (!W) return;
    const step = span > 240 ? 30 : span > 120 ? 15 : span > 60 ? 10 : 5;
    let ticks = '';
    for (let t = Math.ceil(pStart / step) * step; t <= pEnd; t += step) ticks += `<div class="tick" style="left:${xOf(t)}px">${fmtT(t).replace(/\.\d$/, '')}</div>`;
    const marks = E.words.map(w => `<div class="wd ${w.s >= E.start && w.e <= E.end ? 'in' : ''}" style="left:${xOf(w.s)}px;height:${8 + Math.min(30, (w.e - w.s) * 40)}px;top:auto;bottom:${12}px"></div>`).join('');
    tl.innerHTML = `<div class="ruler">${ticks}</div>${marks}<div class="sel" style="left:${xOf(E.start)}px;width:${xOf(E.end) - xOf(E.start)}px"><div class="hdl l" data-h="l"></div><div class="hdl r" data-h="r"></div></div><div class="lbl" style="left:${xOf(E.start) + 8}px">${fmtDur(E.end - E.start)}</div><div class="ph" id="ph"></div>`;
    $('#tlinfo').textContent = `${fmtT(E.start)} → ${fmtT(E.end)} of the source · drag the green handles to trim`;
  }
  drawTl();
  const ro = new ResizeObserver(() => { drawTl(); sizeCanvas(); });
  ro.observe(tl); ro.observe(stage);
  S.cleanup.push(() => ro.disconnect());
  let tdrag = null;
  tl.addEventListener('pointerdown', e => {
    const h = e.target.closest('[data-h]');
    if (h) { tdrag = h.dataset.h; tl.setPointerCapture(e.pointerId); return; }
    const r = tl.getBoundingClientRect(); seek(clamp(tOf(e.clientX - r.left), E.start, E.end));
  });
  tl.addEventListener('pointermove', e => {
    if (!tdrag) return;
    const r = tl.getBoundingClientRect(); let t = tOf(e.clientX - r.left);
    const pool = E.words.map(w => tdrag === 'l' ? w.s : w.e);
    const near = pool.reduce((a, b) => Math.abs(b - t) < Math.abs(a - t) ? b : a, t);
    if (!e.altKey && Math.abs(near - t) < 0.6) t = near;
    if (tdrag === 'l') E.start = clamp(t, pStart, E.end - 1); else E.end = clamp(t, E.start + 1, pEnd);
    refreshOverlay(); drawTl(); markTx(); seek(tdrag === 'l' ? E.start : Math.max(E.start, E.end - 1.5));
  });
  tl.addEventListener('pointerup', () => { if (tdrag) { tdrag = null; dirty({ start: +E.start.toFixed(3), end: +E.end.toFixed(3) }); } });

  /* render + post */
  $('#rnd').onclick = async () => {
    clearTimeout(saveT); await save();
    try { const r = await api(`/api/clips/${cid}/render`, { method: 'POST' }); setStatus(r.status); toast('Rendering…'); } catch (e) { fail(e); }
  };
  $('#post').onclick = () => publishDialog({ ...E.c, title: $('#ttl').value, hook: E.hook });
  every(async () => {
    if (!['queued', 'rendering'].includes(E.c.status)) return;
    const r = await api(`/api/clips/${cid}`).catch(() => null); if (!r) return;
    E.c.video_url = r.video_url; setStatus(r.status);
    if (r.status === 'rendering') svEl.textContent = `Rendering ${Math.round(r.progress * 100)}%`;
    if (r.status === 'ready') { svEl.textContent = 'Rendered'; toast('Render finished. Download or post it.'); }
    if (r.status === 'error') toast(r.error || 'Render failed', true);
  }, 1500);

  /* canvas sizing + draw loop */
  function sizeCanvas() { const r = stage.getBoundingClientRect(); const dpr = Math.min(2, window.devicePixelRatio || 1); cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr); }
  sizeCanvas();
  let raf = 0;
  const loop = () => {
    raf = requestAnimationFrame(loop);
    if (src.readyState >= 1) srcT = pStart + src.currentTime;
    if (E.playing && srcT >= E.end) { src.pause(); seek(E.start); }
    if (src.readyState >= 2) drawFrame(ctx, src, E.framing, srcT, small);
    ov.render(srcT, stage.clientHeight);
    $('#tm').textContent = `${fmtT(srcT - E.start)} / ${fmtT(E.end - E.start)}`;
    const ph = $('#ph'); if (ph) ph.style.left = `${xOf(srcT)}px`;
    markNow(srcT);
  };
  loop();
  S.cleanup.push(() => { cancelAnimationFrame(raf); src.pause(); src.removeAttribute('src'); });
}

/* ------------------------------------------------------------ queue */
async function viewQueue() {
  const el = page(`<div class="head"><div class="grow"><h1>Posting queue</h1><div class="sub">Everything waiting to post, scheduled, or already out.</div></div></div><div id="ql"></div>`);
  const groups = [['Needs your OK', ['review']], ['Scheduled', ['scheduled']], ['Posting now', ['queued', 'uploading', 'processing']], ['Failed', ['error']], ['Posted', ['published', 'sent_to_inbox']]];
  const load = async () => {
    const posts = await api('/api/posts');
    const box = $('#ql', el); if (!box) return;
    if (!posts.filter(p => p.status !== 'cancelled').length) { box.innerHTML = '<div class="empty">Nothing here yet. Post a clip from a project, or turn on Autopilot.</div>'; return; }
    box.innerHTML = groups.map(([label, sts]) => {
      const ps = posts.filter(p => sts.includes(p.status));
      if (!ps.length) return '';
      return `<h2 style="margin:22px 0 10px">${label} <span class="muted small">${ps.length}</span></h2><div class="list">${ps.map(p => `
        <div class="li"><div class="th" style="${p.thumb_url ? `background-image:url('${p.thumb_url}')` : ''}"></div>
          <div class="meta"><div class="row"><span class="plat">${PLAT[p.platform].icon}${PLAT[p.platform].name}</span>${pill(p.status)}</div>
            <div style="font-weight:600">${esc(p.title || p.clip_title)}</div>
            <div class="sub small">${p.scheduled_at ? (p.status === 'scheduled' ? 'Posts ' : '') + when(p.scheduled_at) : 'Waiting for your approval'}${p.error ? ` · <span style="color:var(--bad)">${esc(p.error)}</span>` : ''}${p.options?.note ? ` · ${esc(p.options.note)}` : ''}</div></div>
          <div class="acts">${p.status === 'review' ? `<button class="btn sm pri" data-a="approve" data-id="${p.id}">Approve</button>` : ''}
            ${['review', 'scheduled', 'error'].includes(p.status) ? `<button class="btn sm" data-a="now" data-id="${p.id}">${p.status === 'error' ? 'Retry' : 'Post now'}</button><button class="btn sm bad" data-a="cancel" data-id="${p.id}">${p.status === 'review' ? 'Skip' : 'Cancel'}</button>` : ''}
            ${p.url ? `<a class="btn sm" href="${esc(p.url)}" target="_blank" rel="noopener">Open</a>` : ''}</div></div>`).join('')}</div>`;
    }).join('');
  };
  el.addEventListener('click', async e => {
    const b = e.target.closest('[data-a]'); if (!b) return;
    const { a, id } = b.dataset;
    try {
      if (a === 'approve') await api(`/api/posts/${id}/approve`, { method: 'POST' });
      if (a === 'now') await api(`/api/posts/${id}/now`, { method: 'POST' });
      if (a === 'cancel') await api(`/api/posts/${id}`, { method: 'DELETE' });
      load(); refreshQueueDot();
    } catch (er) { fail(er); }
  });
  await load();
  every(() => { load().catch(() => {}); refreshQueueDot(); }, 4000);
}

/* ------------------------------------------------------------ templates */
const SAMPLE = (() => {
  const text = 'Most people never start because they wait for the perfect moment. Here is the secret: start messy, then fix it.';
  let t = 0.3; return text.split(' ').map(w => { const d = 0.2 + 0.035 * w.length; const o = { w, s: +t.toFixed(2), e: +(t + d).toFixed(2), emph: /secret|never/i.test(w) }; t += d + (/[.:]$/.test(w) ? 0.4 : 0.05); return o; });
})();
const SAMPLE_END = SAMPLE[SAMPLE.length - 1].e + 0.6;
function paintSample(canvas) {
  const g = canvas.getContext('2d'), W = canvas.width, H = canvas.height;
  const bg = g.createLinearGradient(0, 0, W, H); bg.addColorStop(0, '#3b2a5c'); bg.addColorStop(1, '#16404f');
  g.fillStyle = bg; g.fillRect(0, 0, W, H);
  g.fillStyle = 'rgba(255,255,255,.06)'; for (let i = 0; i < 6; i++) g.fillRect(W * (i / 6), 0, W / 12, H);
  g.fillStyle = '#d9a37e'; g.beginPath(); g.arc(W / 2, H * 0.36, W * 0.16, 0, Math.PI * 2); g.fill();
  g.fillStyle = '#2b2b33'; g.beginPath(); g.ellipse(W / 2, H * 0.3, W * 0.17, W * 0.1, 0, Math.PI, 0); g.fill();
  g.fillStyle = '#1e5c8a'; g.beginPath(); g.ellipse(W / 2, H * 0.78, W * 0.42, H * 0.25, 0, Math.PI, 0); g.fill();
}
function miniStage(holder, style, hook = 'Start before you feel ready') {
  holder.innerHTML = '<canvas width="270" height="480" style="position:absolute;inset:0;width:100%;height:100%"></canvas><div class="ov" style="position:absolute;inset:0;pointer-events:none"></div>';
  paintSample($('canvas', holder));
  const ov = new Overlay($('.ov', holder)); ov.set(SAMPLE, style, 0, SAMPLE_END, hook);
  return ov;
}
async function viewTemplates() {
  const el = page(`<div class="head"><div class="grow"><h1>Templates</h1><div class="sub">Caption style, hook box and branding, reused across clips. Pick one when you start a project.</div></div><button class="btn" id="nt">New template</button></div>
    <div class="tplgrid" id="tg"></div>
    <div class="card" id="te" style="margin-top:22px;display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:22px"></div>`);
  let cur = S.templates.find(t => t.id === S.settings.default_template) || S.templates[0];
  const minis = [];
  let t0 = performance.now();
  function grid() {
    $('#tg', el).innerHTML = S.templates.map(t => `<button class="tpl ${t.id === cur.id ? 'on' : ''}" data-id="${t.id}"><div class="sw" style="aspect-ratio:9/16"></div><div class="nm">${esc(t.name)}${t.id === S.settings.default_template ? '<span class="pill live">default</span>' : ''}</div></button>`).join('');
    minis.length = 0;
    $$('.tpl', el).forEach(b => { const t = S.templates.find(x => x.id === b.dataset.id); minis.push(miniStage($('.sw', b), t.data)); });
  }
  function editor() {
    const box = $('#te', el);
    box.innerHTML = `<div style="display:grid;gap:14px;align-content:start">
        <div class="row"><input type="text" id="tn" value="${esc(cur.name)}" ${cur.builtin ? 'disabled' : ''} style="max-width:320px"><span style="flex:1"></span>
          <button class="btn sm" id="dup">Duplicate</button>${cur.builtin ? '' : '<button class="btn sm bad" id="del">Delete</button>'}<button class="btn sm" id="def">Use by default</button>${cur.builtin ? '' : '<button class="btn sm pri" id="sv">Save</button>'}</div>
        ${cur.builtin ? '<div class="note small">Built-in templates are read-only. <b>Duplicate</b> this one to make your own version.</div>' : ''}
        <div class="tabs" id="ttabs"><button class="on" data-t="captions">Captions</button><button data-t="hook">Hook</button><button data-t="brand">Brand</button></div><div class="insp" id="ti" style="padding:0"></div></div>
      <div><div class="stage" id="tstage" style="height:auto;width:100%"></div></div>`;
    const big = miniStage($('#tstage', box), cur.data);
    minis.push(big);
    const show = t => {
      $$('#ttabs button', box).forEach(b => b.classList.toggle('on', b.dataset.t === t));
      $('#ti', box).innerHTML = INSPECTOR[t]();
      bindStyle($('#ti', box), () => cur.data, st => { cur.data = st; minis.forEach(m => { if (m.style === st) m.set(SAMPLE, st, 0, SAMPLE_END, m.hook); }); });
      if (cur.builtin) $$('#ti input,#ti select,#ti button', box).forEach(i => { i.disabled = true; });
    };
    $('#ttabs', box).onclick = e => { const b = e.target.closest('button'); if (b) show(b.dataset.t); };
    show('captions');
    $('#dup', box).onclick = async () => { const t = await api('/api/templates', { method: 'POST', body: { name: `${cur.name} copy`, data: cur.data } }); S.templates.push(t); cur = t; grid(); editor(); toast('Duplicated. Edit away.'); };
    const del = $('#del', box); if (del) del.onclick = async () => { await api(`/api/templates/${cur.id}`, { method: 'DELETE' }); S.templates = S.templates.filter(x => x.id !== cur.id); cur = S.templates[0]; grid(); editor(); };
    $('#def', box).onclick = async () => { S.settings = await api('/api/settings', { method: 'PUT', body: { default_template: cur.id } }); grid(); toast(`"${cur.name}" is now the default`); };
    const sv = $('#sv', box); if (sv) sv.onclick = async () => { try { const t = await api(`/api/templates/${cur.id}`, { method: 'PUT', body: { name: $('#tn', box).value, data: cur.data } }); Object.assign(cur, t); grid(); editor(); toast('Template saved'); } catch (e) { fail(e); } };
  }
  $('#tg', el).onclick = e => { const b = e.target.closest('.tpl'); if (!b) return; cur = S.templates.find(t => t.id === b.dataset.id); grid(); editor(); };
  $('#nt', el).onclick = async () => { const t = await api('/api/templates', { method: 'POST', body: { name: 'My template', data: clone(cur.data) } }); S.templates.push(t); cur = t; grid(); editor(); };
  grid(); editor();
  let raf = 0;
  const loop = () => { raf = requestAnimationFrame(loop); const t = ((performance.now() - t0) / 1000) % (SAMPLE_END + 0.8); minis.forEach(m => m.render(t, m.root.clientHeight)); };
  loop(); S.cleanup.push(() => cancelAnimationFrame(raf));
}

/* ------------------------------------------------------------ autopilot */
async function viewAutopilot() {
  const ap = await api('/api/autopilot');
  const el = page(`<div class="head"><div class="grow"><h1>Autopilot</h1><div class="sub">Drop videos into a folder. Clipmill clips them with your template and posts on a schedule.</div></div>${ap.enabled ? '<span class="pill live">On</span>' : '<span class="pill">Off</span>'}</div>
    <div class="card" style="display:grid;gap:16px">
      <label class="check" style="font-size:16px"><input type="checkbox" id="en" ${ap.enabled ? 'checked' : ''}> Autopilot is on</label>
      <label class="f">Watch folder<input type="text" id="wd" value="${esc(ap.watch_dir)}"></label>
      <div class="sub small">${ap.status.folder_exists ? `Folder found. ${ap.status.waiting.length ? `Waiting: ${esc(ap.status.waiting.join(', '))}` : 'No new videos waiting.'}` : 'The folder will be created when Autopilot turns on.'} Finished files move into a <code>done</code> subfolder.${ap.status.last_scan ? ` Last checked ${ago(ap.status.last_scan)}.` : ''}${ap.status.error ? ` <span style="color:var(--bad)">${esc(ap.status.error)}</span>` : ''}</div>
      <div class="grid3"><label class="f">Template<select id="tp">${tplOptions(ap.template_id)}</select></label>
        <label class="f">Clips per video<input type="number" id="cn" min="1" max="30" value="${ap.clips_per_video}"></label>
        <label class="f">Length (seconds)<div class="row" style="flex-wrap:nowrap"><input type="number" id="mn" value="${ap.min_len}"><span class="muted">to</span><input type="number" id="mx" value="${ap.max_len}"></div></label></div>
      <hr style="margin:0"><b>Post to</b><div style="display:grid;gap:8px">${platformChecks(ap.platforms)}</div>
      <label class="check"><input type="checkbox" id="rv" ${ap.require_review ? 'checked' : ''}> Hold every clip for my approval in the Posting queue</label>
      <div class="grid3"><label class="f">Posts per day, per platform<input type="number" id="pd" min="1" max="50" value="${ap.posts_per_day}"></label>
        <label class="f">Posting window (24h)<div class="row" style="flex-wrap:nowrap"><input type="number" id="ws" min="0" max="23" value="${ap.window_start}"><span class="muted">to</span><input type="number" id="we" min="1" max="24" value="${ap.window_end}"></div></label>
        <label class="f">Minutes between posts<input type="number" id="gp" min="0" max="1440" value="${ap.min_gap_minutes}"></label></div>
      <div class="note small">TikTok caps API posts at roughly 15 per day per creator account, and Instagram allows up to 100 API posts per 24 hours. Posting a lot of near-identical clips can also get accounts flagged, so keep the schedule human.</div>
      <div class="row"><span style="flex:1"></span><button class="btn pri" id="sv">Save Autopilot</button></div></div>`);
  $('#sv', el).onclick = async () => {
    const body = { enabled: $('#en', el).checked, watch_dir: $('#wd', el).value.trim(), template_id: $('#tp', el).value,
      clips_per_video: +$('#cn', el).value, min_len: +$('#mn', el).value, max_len: +$('#mx', el).value,
      platforms: $$('input[name=plat]:checked', el).map(x => x.value), require_review: $('#rv', el).checked,
      posts_per_day: +$('#pd', el).value, window_start: +$('#ws', el).value, window_end: +$('#we', el).value, min_gap_minutes: +$('#gp', el).value };
    try { await api('/api/autopilot', { method: 'PUT', body }); toast('Autopilot saved'); viewAutopilot(); } catch (e) { fail(e); }
  };
}

/* ------------------------------------------------------------ accounts */
async function viewAccounts() {
  const acc = S.accounts = await api('/api/accounts');
  const q = new URLSearchParams((location.hash.split('?')[1]) || '');
  if (q.get('connected')) toast(`${PLAT[q.get('connected')]?.name || q.get('connected')} connected`);
  if (q.get('error')) toast(`Couldn't connect: ${q.get('error')}`, true);
  const st = a => a.connected ? `<span class="pill ok">Connected${a.name ? ` · ${esc(a.name)}` : ''}</span>` : '<span class="pill">Not connected</span>';
  const el = page(`<div class="head"><div class="grow"><h1>Accounts</h1><div class="sub">Clipmill posts through each platform's official API with your own developer keys. Keys stay in <code>data/accounts.json</code> on this computer.</div></div></div>
  <div class="acc">
    <div class="card"><div class="row"><span class="plat">${PLAT.youtube.icon}<h2>YouTube Shorts</h2></span><span style="flex:1"></span>${st(acc.youtube)}</div>
      <ol class="steps"><li>In <b>Google Cloud Console</b>, create a project and enable <b>YouTube Data API v3</b>.</li><li>Set up the <b>OAuth consent screen</b> (External) and add yourself as a test user.</li><li>Create an <b>OAuth client ID</b> of type <b>Web application</b> with this redirect URI:<br><code>${esc(acc.youtube.redirect_uri)}</code></li><li>Paste the client ID and secret, save, then connect.</li></ol>
      <label class="f">Client ID<input type="text" id="yid" value="${esc(acc.youtube.fields.client_id || '')}"></label>
      <label class="f">Client secret<input type="password" id="ysec" value="${esc(acc.youtube.fields.client_secret || '')}"></label>
      <div class="note small">Google locks uploads from <b>unverified</b> API projects to private until the project passes YouTube's API audit. Until then, set each video public in YouTube Studio.</div>
      <div class="row"><button class="btn" id="ysave">Save keys</button><a class="btn pri" href="/auth/youtube/start">${acc.youtube.connected ? 'Reconnect' : 'Connect'}</a>${acc.youtube.connected ? '<button class="btn bad" data-dc="youtube">Disconnect</button>' : ''}</div></div>
    <div class="card"><div class="row"><span class="plat">${PLAT.tiktok.icon}<h2>TikTok</h2></span><span style="flex:1"></span>${st(acc.tiktok)}</div>
      <ol class="steps"><li>On <b>developers.tiktok.com</b>, create an app and add <b>Login Kit</b> (Desktop) and the <b>Content Posting API</b>.</li><li>Register this redirect URI in Login Kit:<br><code>${esc(acc.tiktok.redirect_uri)}</code></li><li>Request the scopes <code>user.info.basic</code>, <code>video.upload</code> and <code>video.publish</code>.</li><li>Paste the client key and secret, save, then connect.</li></ol>
      <label class="f">Client key<input type="text" id="tkey" value="${esc(acc.tiktok.fields.client_key || '')}"></label>
      <label class="f">Client secret<input type="password" id="tsec" value="${esc(acc.tiktok.fields.client_secret || '')}"></label>
      <label class="f">How to post<select id="tmode"><option value="draft">Send to my TikTok drafts (works right away)</option><option value="direct">Post directly to my profile</option></select></label>
      <label class="f">Privacy for direct posts<select id="tpriv"><option value="PUBLIC_TO_EVERYONE">Everyone</option><option value="MUTUAL_FOLLOW_FRIENDS">Friends</option><option value="FOLLOWER_OF_CREATOR">Followers</option><option value="SELF_ONLY">Only me</option></select></label>
      <div class="note small">Until TikTok audits your app, direct posts can only go to a <b>private</b> account as "Only me". Draft mode avoids that: the clip lands in your TikTok inbox and you tap post.</div>
      <div class="row"><button class="btn" id="tsave">Save keys</button><a class="btn pri" href="/auth/tiktok/start">${acc.tiktok.connected ? 'Reconnect' : 'Connect'}</a>${acc.tiktok.connected ? '<button class="btn bad" data-dc="tiktok">Disconnect</button>' : ''}</div></div>
    <div class="card"><div class="row"><span class="plat">${PLAT.instagram.icon}<h2>Instagram Reels</h2></span><span style="flex:1"></span>${st(acc.instagram)}</div>
      <ol class="steps"><li>Your Instagram must be a <b>professional</b> account linked to a <b>Facebook Page</b>.</li><li>Create a Meta app (Business) and add <b>Instagram API with Facebook Login</b>.</li><li>In <b>Graph API Explorer</b>, generate a user token with <code>instagram_basic</code>, <code>instagram_content_publish</code>, <code>pages_show_list</code>, <code>pages_read_engagement</code>.</li><li>Paste it below. Add the app ID and secret to stretch it to a ~60-day token.</li></ol>
      ${acc.instagram.connected ? `<div class="note small">Posting as <b>@${esc(acc.instagram.name)}</b> via ${esc(acc.instagram.page)}${acc.instagram.days_left != null ? `. Token expires in ${acc.instagram.days_left} days.` : '.'}</div>` : ''}
      <label class="f">Access token<input type="password" id="itok" placeholder="EAAG…"></label>
      <div class="grid2"><label class="f">App ID (optional)<input type="text" id="iapp" value="${esc(acc.instagram.fields.app_id || '')}"></label><label class="f">App secret (optional)<input type="password" id="isec"></label></div>
      <div class="row"><button class="btn pri" id="icon">${acc.instagram.connected ? 'Replace token' : 'Connect'}</button>${acc.instagram.connected ? '<button class="btn bad" data-dc="instagram">Disconnect</button>' : ''}</div></div>
  </div>`);
  $('#tmode', el).value = acc.tiktok.fields.mode || 'draft';
  $('#tpriv', el).value = acc.tiktok.fields.privacy || 'PUBLIC_TO_EVERYONE';
  const put = async (p, body) => { try { S.accounts = await api(`/api/accounts/${p}`, { method: 'PUT', body }); toast('Saved'); } catch (e) { fail(e); } };
  $('#ysave', el).onclick = () => put('youtube', { client_id: $('#yid', el).value, client_secret: $('#ysec', el).value });
  $('#tsave', el).onclick = () => put('tiktok', { client_key: $('#tkey', el).value, client_secret: $('#tsec', el).value, mode: $('#tmode', el).value, privacy: $('#tpriv', el).value });
  $('#tmode', el).onchange = () => put('tiktok', { mode: $('#tmode', el).value });
  $('#tpriv', el).onchange = () => put('tiktok', { privacy: $('#tpriv', el).value });
  $('#icon', el).onclick = async () => {
    try { S.accounts = await api('/api/accounts/instagram/connect', { method: 'POST', body: { token: $('#itok', el).value, app_id: $('#iapp', el).value, app_secret: $('#isec', el).value } }); toast('Instagram connected'); history.replaceState(null, '', '#/accounts'); viewAccounts(); } catch (e) { fail(e); }
  };
  el.addEventListener('click', async e => { const b = e.target.closest('[data-dc]'); if (!b) return; S.accounts = await api(`/api/accounts/${b.dataset.dc}`, { method: 'DELETE' }); toast('Disconnected'); history.replaceState(null, '', '#/accounts'); viewAccounts(); });
  if (q.toString()) history.replaceState(null, '', '#/accounts');
}

/* ------------------------------------------------------------ settings */
async function viewSettings() {
  const s = S.settings = await api('/api/settings');
  const opt = (v, cur, l) => `<option value="${v}" ${String(v) === String(cur) ? 'selected' : ''}>${l || v}</option>`;
  const el = page(`<div class="head"><div class="grow"><h1>Settings</h1></div></div>
    <div class="card" style="display:grid;gap:14px"><h2>AI moment picker</h2>
      <div class="sub">With a Claude API key, Claude reads the transcript and picks the moments, writes hooks, titles, captions and hashtags. Without one, an offline scorer picks moments from hooks, pace and energy.</div>
      <div class="grid2"><label class="f">Claude API key ${s.has_api_key ? '<span class="pill ok">saved</span>' : ''}<input type="password" id="key" value="${esc(s.anthropic_api_key)}" placeholder="sk-ant-…"></label>
        <label class="f">Model<select id="model">${opt('claude-sonnet-5-5', s.claude_model, 'Claude Sonnet 5.5 (fast, recommended)')}${opt('claude-opus-5-5', s.claude_model, 'Claude Opus 5.5 (sharpest picks)')}${opt('claude-haiku-5-5', s.claude_model, 'Claude Haiku 5.5 (cheapest)')}</select></label></div>
      <div class="sub">Optional: send the picker through a <a href="https://github.com/BytesofTay/modelmux" target="_blank" rel="noopener">modelmux</a> gateway instead. It chooses the model, falls back to another provider if one fails, and reports what each video cost. If it can't be reached, Clipmill uses the Claude key above, then the offline scorer.</div>
      <div class="grid2"><label class="f">modelmux address<input type="text" id="mmu" value="${esc(s.modelmux_url || '')}" placeholder="http://localhost:8787"></label>
        <label class="f">Route or model<input type="text" id="mmr" value="${esc(s.modelmux_route || '')}" placeholder="quality, fast, or provider/model"></label></div>
      <div class="row"><button class="btn" id="mmt">Test connection</button><span class="sub" id="mmo"></span></div></div>
    <div class="card" style="display:grid;gap:14px"><h2>Transcription</h2>
      <div class="grid3"><label class="f">Whisper model<select id="wm">${['tiny', 'base', 'small', 'medium', 'large-v3-turbo', 'large-v3'].map(v => opt(v, s.whisper_model, { tiny: 'tiny (fastest)', small: 'small (good default)', 'large-v3-turbo': 'large-v3-turbo (best with a GPU)' }[v])).join('')}</select></label>
        <label class="f">Run on<select id="dev">${opt('auto', s.whisper_device, 'Auto (GPU if available)')}${opt('cpu', s.whisper_device, 'CPU')}${opt('cuda', s.whisper_device, 'NVIDIA GPU (CUDA)')}</select></label>
        <label class="f">Language<input type="text" id="lang" value="${esc(s.language)}" placeholder="auto-detect, or en, es, de…"></label></div></div>
    <div class="card" style="display:grid;gap:14px"><h2>Defaults and output</h2>
      <div class="grid3"><label class="f">Clips per video<input type="number" id="cpv" value="${s.clips_per_video}"></label><label class="f">Shortest clip (s)<input type="number" id="mn" value="${s.min_len}"></label><label class="f">Longest clip (s)<input type="number" id="mx" value="${s.max_len}"></label></div>
      <div class="grid3"><label class="f">Frame rate<select id="fps">${opt(30, s.fps, '30 fps')}${opt(60, s.fps, '60 fps')}</select></label>
        <label class="f">Quality (lower = sharper, bigger files)<div class="rng"><input type="range" id="crf" min="16" max="28" value="${s.crf}"><output id="crfo">${s.crf}</output></div></label>
        <label class="f">Encoder speed<select id="pre">${['veryfast', 'faster', 'fast', 'medium', 'slow'].map(v => opt(v, s.preset)).join('')}</select></label></div>
      <label class="check"><input type="checkbox" id="ln" ${s.loudnorm ? 'checked' : ''}> Normalize loudness to -14 LUFS (what the apps play back at)</label>
      <div class="grid2"><label class="f">YouTube privacy<select id="yp">${opt('public', s.youtube_privacy, 'Public')}${opt('unlisted', s.youtube_privacy, 'Unlisted')}${opt('private', s.youtube_privacy, 'Private')}</select></label>
        <label class="f">Instagram Graph API version<input type="text" id="igv" value="${esc(s.instagram_api_version)}"></label></div>
      <div class="row"><span style="flex:1"></span><button class="btn pri" id="sv">Save settings</button></div></div>`);
  $('#crf', el).oninput = e => { $('#crfo', el).textContent = e.target.value; };
  $('#mmt', el).onclick = async () => {
    const out = $('#mmo', el); out.textContent = 'Checking…';
    try {
      const r = await api('/api/modelmux/test', { method: 'POST', body: { url: $('#mmu', el).value.trim() } });
      out.textContent = `Connected. Providers with keys: ${r.providers.join(', ') || 'none'}. Routes: ${r.routes.join(', ')}.`;
    } catch (e) { out.textContent = e.message || 'Could not connect.'; }
  };
  $('#sv', el).onclick = async () => {
    const body = { anthropic_api_key: $('#key', el).value.trim(), claude_model: $('#model', el).value, modelmux_url: $('#mmu', el).value.trim(), modelmux_route: $('#mmr', el).value.trim(), whisper_model: $('#wm', el).value,
      whisper_device: $('#dev', el).value, language: $('#lang', el).value.trim(), clips_per_video: +$('#cpv', el).value,
      min_len: +$('#mn', el).value, max_len: +$('#mx', el).value, fps: +$('#fps', el).value, crf: +$('#crf', el).value,
      preset: $('#pre', el).value, loudnorm: $('#ln', el).checked, youtube_privacy: $('#yp', el).value, instagram_api_version: $('#igv', el).value.trim() };
    try { S.settings = await api('/api/settings', { method: 'PUT', body }); toast('Settings saved'); viewSettings(); } catch (e) { fail(e); }
  };
}

/* ------------------------------------------------------------ boot */
(async () => {
  try {
    const b = await api('/api/bootstrap');
    installFonts(b.fonts);
    S.templates = b.templates; S.accounts = b.accounts; S.settings = b.settings;
    await document.fonts.ready;
  } catch (e) { fail(e); }
  window.addEventListener('hashchange', route);
  route();
  refreshQueueDot();
})();
}
