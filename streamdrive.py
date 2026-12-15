"""StreamDrive: a virtual file system stored in SQLite, served as a Netflix-style media library.
This is the whole app in one file: server, database and the web interface (see the bottom).
Run:  python3 server.py   then open http://localhost:8000  (see README.md for HOST, PORT, STREAMDRIVE_DB)
No third-party packages needed."""
import io, json, math, mimetypes, os, sqlite3, struct, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("STREAMDRIVE_DB", os.path.join(HERE, "library.db"))
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id        INTEGER PRIMARY KEY,
    parent_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    is_dir    INTEGER NOT NULL DEFAULT 0,
    mime      TEXT,
    size      INTEGER NOT NULL DEFAULT 0,
    data      BLOB,
    created   REAL NOT NULL,
    UNIQUE (parent_id, name)
);
CREATE INDEX IF NOT EXISTS idx_nodes_parent ON nodes(parent_id);
CREATE TABLE IF NOT EXISTS plays (
    id      INTEGER PRIMARY KEY,
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    played  REAL NOT NULL
);
"""

COLS = "id, parent_id, name, is_dir, mime, size, created"


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def synth(pattern, bpm, rate=22050):
    """Render a list of (semitones from A4 or None, beats) into WAV bytes."""
    frames = bytearray()
    for semi, beats in pattern:
        n = int(rate * 60 / bpm * beats)
        f = 440 * 2 ** (semi / 12) if semi is not None else 0
        for i in range(n):
            t = i / rate
            env = min(1, i / 300) * math.exp(-2.5 * i / n)
            v = env * (0.6 * math.sin(2 * math.pi * f * t) + 0.25 * math.sin(4 * math.pi * f * t)) if f else 0
            frames += struct.pack("<h", int(v * 20000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def seed():
    con = db()
    con.executescript(SCHEMA)
    if con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]:
        return
    now = time.time()

    def add(parent, name, is_dir=0, mime=None, data=None):
        cur = con.execute(
            "INSERT INTO nodes (parent_id, name, is_dir, mime, size, data, created) VALUES (?,?,?,?,?,?,?)",
            (parent, name, is_dir, mime, len(data) if data else 0, data, now))
        return cur.lastrowid

    root = add(None, "/", 1)
    music, _, docs = add(root, "Music", 1), add(root, "Movies", 1), add(root, "Documents", 1)
    tracks = {
        "Neon Drive.wav": ([0, 3, 7, 12, 7, 3] * 4, 128),
        "Slow Tide.wav": ([-12, -5, 0, 4, 7, 4, 0, -5] * 3, 72),
        "Night Market.wav": ([0, 2, 4, 7, 9, 7, 4, 2, 12, 9, 7, 4] * 2, 150),
    }
    for name, (semis, bpm) in tracks.items():
        add(music, name, 0, "audio/wav", synth([(s, 1) for s in semis], bpm))
    add(docs, "README.txt", 0, "text/plain",
        b"Everything here lives in library.db. Upload your own music and videos from the Files tab.")
    con.commit()


def children(con, parent):
    return [dict(r) for r in con.execute(
        f"SELECT {COLS} FROM nodes WHERE parent_id=? ORDER BY is_dir DESC, name COLLATE NOCASE", (parent,))]


def path_of(con, node_id):
    out = []
    while node_id is not None:
        r = con.execute("SELECT id, parent_id, name FROM nodes WHERE id=?", (node_id,)).fetchone()
        if not r:
            break
        out.append({"id": r["id"], "name": r["name"]})
        node_id = r["parent_id"]
    return out[::-1]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        con = db()
        if u.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/ls":
            parent = int(q.get("parent") or 1)
            self.send_json({"path": path_of(con, parent), "items": children(con, parent)})
        elif u.path == "/api/media":
            kind = q.get("kind", "audio")
            where, args = ("mime NOT LIKE 'audio/%' AND mime NOT LIKE 'video/%'", ()) if kind == "other" else ("mime LIKE ?", (kind + "/%",))
            rows = con.execute(
                f"SELECT {COLS} FROM nodes WHERE is_dir=0 AND {where} ORDER BY name COLLATE NOCASE", args)
            self.send_json([dict(r) for r in rows])
        elif u.path == "/api/history":
            rows = con.execute(
                f"""SELECT {', '.join('n.' + c.strip() for c in COLS.split(','))} FROM nodes n
                    JOIN (SELECT node_id, MAX(played) p FROM plays GROUP BY node_id) h ON h.node_id = n.id
                    ORDER BY h.p DESC LIMIT 12""")
            self.send_json([dict(r) for r in rows])
        elif u.path.startswith("/file/"):
            self.serve_file(con, int(u.path.split("/")[2]), q.get("dl"))
        else:
            self.send_json({"error": "not found"}, 404)

    def serve_file(self, con, node_id, download):
        r = con.execute("SELECT name, mime, data FROM nodes WHERE id=? AND is_dir=0", (node_id,)).fetchone()
        if not r:
            return self.send_json({"error": "not found"}, 404)
        data, total = r["data"] or b"", len(r["data"] or b"")
        start, end, code = 0, total - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):  # needed so audio/video can seek
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else 0
            end = min(int(b), total - 1) if b else total - 1
            code = 206
        chunk = data[start:end + 1]
        self.send_response(code)
        self.send_header("Content-Type", r["mime"] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(chunk)))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{r["name"]}"')
        self.end_headers()
        try:
            self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_POST(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        con = db()
        try:
            if u.path == "/api/mkdir":
                d = json.loads(self.body())
                con.execute("INSERT INTO nodes (parent_id, name, is_dir, created) VALUES (?,?,1,?)",
                            (d["parent"], d["name"].strip(), time.time()))
            elif u.path == "/api/upload":
                data = self.body()
                name = q["name"]
                mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                con.execute("INSERT INTO nodes (parent_id, name, is_dir, mime, size, data, created) VALUES (?,?,0,?,?,?,?)",
                            (int(q["parent"]), name, mime, len(data), data, time.time()))
            elif u.path == "/api/play":
                con.execute("INSERT INTO plays (node_id, played) VALUES (?,?)", (int(q["id"]), time.time()))
            else:
                return self.send_json({"error": "not found"}, 404)
            con.commit()
            self.send_json({"ok": True})
        except sqlite3.IntegrityError:
            self.send_json({"error": "A file or folder with that name already exists here."}, 409)

    def do_DELETE(self):
        node_id = int(self.path.rsplit("/", 1)[1])
        con = db()
        if node_id == 1:
            return self.send_json({"error": "The root folder can't be deleted."}, 400)
        con.execute("DELETE FROM nodes WHERE id=?", (node_id,))  # cascades to children and plays
        con.commit()
        self.send_json({"ok": True})


# ---------------------------------------------------------------------------
# Web interface (HTML, CSS and JavaScript), served at "/"
# ---------------------------------------------------------------------------
HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StreamDrive</title>
<style>
__CSS__</style>
</head>
<body>
<nav>
  <span class="logo">STREAMDRIVE</span>
  <button id="t-home" class="on">Home</button>
  <button id="t-files">Files</button>
</nav>
<div id="view"></div>
<div id="player">
  <div id="art"></div>
  <div id="np"><b id="title"></b><br><small id="sub"></small></div>
  <button id="prev" aria-label="Previous track">⏮</button>
  <audio id="audio" controls></audio>
  <button id="next" aria-label="Next track">⏭</button>
</div>
<div id="modal"></div>
<div id="toast"></div>
<input type="file" id="pick" multiple hidden>

<script>
__JS__</script>
</body>
</html>
"""

CSS = r""":root{--bg:#141414;--panel:#181818;--red:#e50914;--text:#fff;--dim:#b3b3b3}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:var(--text);font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;padding-bottom:90px}
button{font:inherit;color:inherit;cursor:pointer;border:0;background:none}
:focus-visible{outline:2px solid #fff;outline-offset:2px}
nav{position:fixed;top:0;width:100%;z-index:10;display:flex;align-items:center;gap:28px;padding:16px 4%;background:linear-gradient(#000c,#0000)}
.logo{color:var(--red);font-weight:900;font-size:26px;letter-spacing:1px}
nav button{color:var(--dim);font-size:14px}
nav button.on,nav button:hover{color:#fff}
.hero{height:70vh;min-height:420px;display:flex;flex-direction:column;justify-content:flex-end;padding:0 4% 90px;background:linear-gradient(transparent 40%,var(--bg)),linear-gradient(90deg,#000b,#0000 70%),var(--art)}
.hero h1{font-size:clamp(36px,6vw,72px);font-weight:800;max-width:700px}
.hero p{color:var(--dim);margin:12px 0 22px;max-width:520px;font-size:18px}
.btn{padding:10px 26px;border-radius:4px;font-weight:700;font-size:17px;margin-right:10px}
.btn.w{background:#fff;color:#000}.btn.g{background:#6d6d6eb3}
.btn:hover{opacity:.8}
main{margin-top:-60px;position:relative}
.row{margin:0 0 34px;padding-left:4%}
.row h2{font-size:20px;margin-bottom:10px}
.track{display:flex;gap:8px;overflow-x:auto;padding:6px 4% 14px 0;scrollbar-width:none}
.carousel{position:relative}
.track{scroll-snap-type:x proximity}
.track .card{scroll-snap-align:start}
.addcard{flex:0 0 220px;aspect-ratio:16/9;border:2px dashed #555;border-radius:4px;color:var(--dim);padding:14px;font-size:14px}
.addcard:hover{border-color:#fff;color:#fff}
.arrow{position:absolute;top:6px;bottom:14px;width:4%;min-width:44px;z-index:3;font-size:38px;background:#000a;opacity:0;transition:opacity .2s}
.arrow.l{left:-4%}.arrow.r{right:0}
.carousel:hover .arrow,.arrow:focus-visible{opacity:1}
.arrow:hover{background:#000d}
@media(hover:none){.arrow{display:none}}
.card{flex:0 0 220px;aspect-ratio:16/9;border-radius:4px;background:var(--art);position:relative;text-align:left;padding:12px;display:flex;flex-direction:column;justify-content:flex-end;transition:transform .2s}
.card:hover{transform:scale(1.08);z-index:2;box-shadow:0 8px 24px #000a}
.card b{font-size:15px;text-shadow:0 1px 4px #000}
.card small{color:#ddd;text-shadow:0 1px 4px #000}
.card .play{position:absolute;top:10px;right:10px;font-size:20px;opacity:0}
.card:hover .play{opacity:1}
.card .del{position:absolute;top:8px;left:8px;background:#000a;border-radius:50%;width:26px;height:26px;opacity:0}
.card:hover .del{opacity:1}
.files{padding:110px 4% 0}
.crumbs{display:flex;gap:8px;align-items:center;margin-bottom:18px;color:var(--dim)}
.crumbs button:hover{color:#fff;text-decoration:underline}
.bar{display:flex;gap:10px;margin-bottom:22px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}
.grid .card{flex:none;width:auto}
.folder{background:#2a2a2a}
.empty{color:var(--dim);padding:40px 0}
#player{position:fixed;bottom:0;width:100%;background:#000e;backdrop-filter:blur(10px);display:none;align-items:center;gap:16px;padding:12px 4%;z-index:20}
#player.on{display:flex}
#art{width:50px;height:50px;border-radius:4px;background:var(--art)}
#np{min-width:150px}
#np small{color:var(--dim)}
audio{flex:1;height:36px;color-scheme:dark}
#modal{position:fixed;inset:0;background:#000d;display:none;z-index:30;align-items:center;justify-content:center}
#modal.on{display:flex}
#modal video,#modal img{max-width:92vw;max-height:88vh}
#toast{position:fixed;top:70px;right:4%;background:var(--red);padding:10px 16px;border-radius:4px;display:none;z-index:40}
@media(prefers-reduced-motion:reduce){.card{transition:none}}
"""

JS = r"""const $ = s => document.querySelector(s);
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
"""

PAGE = HTML.replace("__CSS__", CSS).replace("__JS__", JS)


if __name__ == "__main__":
    seed()
    print(f"StreamDrive running at http://{'localhost' if HOST in ('127.0.0.1', '0.0.0.0') else HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
