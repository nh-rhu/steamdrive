"""StreamDrive: a virtual file system stored in SQLite, served as a Netflix-style media library.
Run:  python server.py   then open http://localhost:8000
No third-party packages needed."""
import io, json, math, mimetypes, os, sqlite3, struct, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "library.db")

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

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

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
        if u.path in STATIC:
            name, ctype = STATIC[u.path]
            body = open(os.path.join(HERE, name), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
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


if __name__ == "__main__":
    seed()
    print("StreamDrive running at http://localhost:8000")
    ThreadingHTTPServer(("", 8000), Handler).serve_forever()
