const $ = s => document.querySelector(s);
const fileUrl = id => (window.FILE_URL || (i => '/file/' + i))(id);
const view = $('#view'), audio = $('#audio');
let queue = [], qi = 0, cwd = 1;

const art = name => {
  let h = 0; for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `linear-gradient(135deg,hsl(${h} 70% 38%),hsl(${(h + 60) % 360} 60% 14%))`;
};
const esc = s => s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const clean = n => n.replace(/\.[^.]+$/, '');
const kb = n => n > 1e6 ? (n / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB';
const api = async (url, opt) => {
  const r = await fetch(url, opt), j = await r.json();
  if (!r.ok) { toast(j.error || 'Something went wrong.'); throw new Error(j.error); }
  return j;
};
function toast(m) { const t = $('#toast'); t.textContent = m; t.style.display = 'block'; setTimeout(() => t.style.display = 'none', 3200); }

function card(f, extra = '') {
  const icon = f.is_dir ? '' : f.mime.startsWith('audio') ? '♪' : f.mime.startsWith('video') ? '▶' : f.mime.startsWith('image') ? '▣' : '↓';
  return `<button class="card ${f.is_dir ? 'folder' : ''}" style="--art:${f.is_dir ? '#2a2a2a' : art(f.name)}" data-id="${f.id}">
    <span class="play">${icon}</span>${extra}
    <b>${esc(f.is_dir ? f.name : clean(f.name))}</b>
    <small>${f.is_dir ? 'Folder' : f.mime.split('/')[0] + ' · ' + kb(f.size)}</small></button>`;
}
// A carousel row. With a hint, the row always shows, with an add tile when it is empty.
const row = (title, items, hint) => {
  if (!items.length && !hint) return '';
  const body = items.length ? items.map(i => card(i)).join('')
    : `<button class="addcard" data-addfiles>${hint}</button>`;
  const arrows = items.length ? `<button class="arrow l" data-dir="-1" aria-label="Scroll ${title} left">‹</button>
      <button class="arrow r" data-dir="1" aria-label="Scroll ${title} right">›</button>` : '';
  return `<section class="row"><h2>${title}</h2><div class="carousel">${arrows}<div class="track">${body}</div></div></section>`;
};
const slide = b => { const t = b.parentElement.querySelector('.track'); t.scrollBy({left: b.dataset.dir * t.clientWidth * .85, behavior: 'smooth'}); };

async function home() {
  setTab('home');
  const [music, video, other, hist] = await Promise.all([api('/api/media?kind=audio'), api('/api/media?kind=video'), api('/api/media?kind=other'), api('/api/history')]);
  const hero = music[0];
  view.innerHTML = (hero ? `<header class="hero" style="--art:${art(hero.name)}">
      <h1>${esc(clean(hero.name))}</h1>
      <p>Your whole library is stored in one SQLite file. Start with this track, or add your own in Files.</p>
      <div><button class="btn w" id="heroPlay">▶ Play</button><button class="btn g" id="goFiles">Browse files</button></div>
    </header>` : `<header class="hero" style="--art:${art('x')}"><h1>Your library is empty</h1><p>Add music and videos in Files.</p>
      <div><button class="btn w" id="goFiles">Open files</button></div></header>`)
    + `<main>${row('Continue listening', hist)}${row('Music', music, 'No music yet. Add songs in Files.')}${row('Movies and videos', video, 'No movies yet. Add videos in Files.')}${row('Other files', other, 'No other files yet. Add documents or images in Files.')}</main>`;
  const all = {}; [...music, ...video, ...other, ...hist].forEach(f => all[f.id] = f);
  view.onclick = e => {
    if (e.target.closest('[data-addfiles]')) return files(1);
    const ar = e.target.closest('.arrow'); if (ar) return slide(ar);
    if (e.target.id === 'heroPlay') return playQueue(music, 0);
    if (e.target.id === 'goFiles') return files(1);
    const c = e.target.closest('.card'); if (!c) return;
    const f = all[c.dataset.id];
    f.mime.startsWith('audio') ? playQueue(music, music.findIndex(m => m.id === f.id)) : open(f);
  };
}

async function files(id) {
  cwd = id; setTab('files');
  const {path, items} = await api('/api/ls?parent=' + id);
  view.innerHTML = `<div class="files">
    <div class="crumbs">${path.map((p, i) => `<button data-go="${p.id}">${i ? esc(p.name) : 'All files'}</button>`).join(' / ')}</div>
    <div class="bar"><button class="btn w" id="up">Upload files</button><button class="btn g" id="mk">New folder</button></div>
    ${items.length ? `<div class="grid">${items.map(i => card(i, `<span class="del" data-del="${i.id}" role="button" aria-label="Delete ${esc(i.name)}">✕</span>`)).join('')}</div>`
      : '<p class="empty">This folder is empty. Upload files or create a folder.</p>'}</div>`;
  const by = {}; items.forEach(f => by[f.id] = f);
  view.onclick = async e => {
    const g = e.target.closest('[data-go]'); if (g) return files(+g.dataset.go);
    if (e.target.id === 'up') return $('#pick').click();
    if (e.target.id === 'mk') {
      const name = prompt('Folder name'); if (!name) return;
      await api('/api/mkdir', {method: 'POST', body: JSON.stringify({parent: cwd, name})}); return files(cwd);
    }
    const d = e.target.closest('[data-del]');
    if (d) { const f = by[d.dataset.del];
      if (confirm(`Delete "${f.name}"${f.is_dir ? ' and everything in it' : ''}?`)) { await api('/api/node/' + f.id, {method: 'DELETE'}); files(cwd); }
      return; }
    const c = e.target.closest('.card'); if (!c) return;
    const f = by[c.dataset.id];
    if (f.is_dir) return files(f.id);
    if (f.mime.startsWith('audio')) { const a = items.filter(x => !x.is_dir && x.mime.startsWith('audio')); return playQueue(a, a.findIndex(x => x.id === f.id)); }
    open(f);
  };
}

$('#pick').onchange = async e => {
  for (const f of e.target.files)
    await api(`/api/upload?parent=${cwd}&name=${encodeURIComponent(f.name)}`, {method: 'POST', body: f}).catch(() => {});
  e.target.value = ''; files(cwd);
};

function open(f) {
  const m = $('#modal'), src = fileUrl(f.id);
  if (f.mime.startsWith('video')) { audio.pause(); m.innerHTML = `<video src="${src}" controls autoplay></video>`; api('/api/play?id=' + f.id, {method: 'POST'}); }
  else if (f.mime.startsWith('image')) m.innerHTML = `<img src="${src}" alt="${esc(f.name)}">`;
  else return window.FILE_URL ? toast('Downloads work in the real app.') : location.href = src + '?dl=1';
  m.classList.add('on');
}
$('#modal').onclick = e => { if (e.target.id === 'modal') { e.currentTarget.classList.remove('on'); e.currentTarget.innerHTML = ''; } };

function playQueue(list, i) { queue = list; qi = Math.max(0, i); load(); }
function load() {
  const f = queue[qi]; if (!f) return;
  audio.src = fileUrl(f.id); audio.play();
  $('#player').classList.add('on');
  $('#title').textContent = clean(f.name);
  $('#sub').textContent = `${qi + 1} of ${queue.length}`;
  $('#art').style.setProperty('--art', art(f.name));
  api('/api/play?id=' + f.id, {method: 'POST'});
}
$('#next').onclick = () => { qi = (qi + 1) % queue.length; load(); };
$('#prev').onclick = () => { qi = (qi - 1 + queue.length) % queue.length; load(); };
audio.onended = () => $('#next').click();

function setTab(t) { $('#t-home').classList.toggle('on', t === 'home'); $('#t-files').classList.toggle('on', t === 'files'); }
$('#t-home').onclick = home; $('#t-files').onclick = () => files(1);
home();
