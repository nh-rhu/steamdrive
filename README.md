# StreamDrive

A self-hosted media library with a Netflix-style interface. It stores a virtual file system in a single SQLite database, so your music, videos and documents live in one file you can back up.

![StreamDrive home screen](docs/preview.png)

**[Try the live demo](https://nh-rhu.github.io/streamdrive/)** (sample data only, nothing is saved)

## Features

- Carousels for music, movies and other files, with arrow buttons and swipe support
- Music player bar with queue, next/previous and seeking
- Video and image viewer
- Folders: create, browse, upload and delete, with breadcrumbs
- "Continue listening" row built from your play history
- One SQLite file holds everything. No other services needed
- Python standard library only. No packages to install

## Install

Requires Python 3.8 or newer. The one-liner below is for Linux and macOS. Windows steps are further down.

```bash
curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/install.sh | bash
cd ~/streamdrive && python3 streamdrive.py
```

Open http://localhost:8000.

To install and start it as a systemd service on Linux, add `--service`:

```bash
curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/install.sh | bash -s -- --service
```

### Windows

In PowerShell:

```powershell
irm https://raw.githubusercontent.com/nh-rhu/streamdrive/main/install.ps1 | iex
```

Then double-click `run.bat` in the new `streamdrive` folder in your user folder. It starts the server and opens your browser.

No PowerShell? Click **Code → Download ZIP** on the GitHub page, unzip it, and double-click `run.bat`.

### Manual install

```bash
git clone https://github.com/nh-rhu/streamdrive.git
cd streamdrive
python3 streamdrive.py
```

On Windows use `py streamdrive.py` if `python3` is not found.

### Proxmox

Run this in the Proxmox shell (**Datacenter → your node → Shell**). It creates a small Debian container, installs StreamDrive and starts it as a service:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/proxmox/streamdrive-lxc.sh)"
```

When it finishes it prints the address, for example `http://192.168.1.50:8000`.

Defaults: next free container ID, 1 core, 512 MB RAM, 8 GB disk, bridge `vmbr0`, DHCP. Change them by setting variables first:

```bash
CTID=120 DISK_GB=32 RAM_MB=1024 STORAGE=local-lvm bash -c "$(curl -fsSL https://raw.githubusercontent.com/nh-rhu/streamdrive/main/proxmox/streamdrive-lxc.sh)"
```

Update later with `pct exec <CTID> -- update-streamdrive`. Your library stays in `/var/lib/streamdrive/library.db` inside the container, so updates never touch it. Back it up with a normal Proxmox backup of the container. Uploads are stored inside the database, so size the disk for your music and videos.

### Docker

```bash
docker build -t streamdrive .
docker run -d -p 8000:8000 -v streamdrive-data:/data streamdrive
```

## Configuration

Set these as environment variables.

| Variable | Default | What it does |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Address to listen on. Use `0.0.0.0` to allow other devices on your network |
| `PORT` | `8000` | Port to listen on |
| `STREAMDRIVE_DB` | `library.db` next to `streamdrive.py` | Where the database is stored |

Example: `HOST=0.0.0.0 PORT=9000 python3 streamdrive.py`

## Security

StreamDrive has no login. Anyone who can reach it can upload and delete files. Keep it on `127.0.0.1`, or put it behind a reverse proxy that adds a password and HTTPS (nginx with `auth_basic` works well) before exposing it to the internet.

## Backup and limits

- Back up by copying `library.db` while the server is stopped.
- Files are stored inside the database and loaded into memory when played or uploaded. This suits music, photos and short clips. Multi-gigabyte movies are not a good fit.

## How it works

StreamDrive is one file, `streamdrive.py`. The HTTP server, the SQLite schema and the whole interface (HTML, CSS and JavaScript, at the bottom of the file) are all inside it. `docs/index.html` is a separate standalone demo for GitHub Pages.

The database has two tables: `nodes` (folders and files, with file contents as a BLOB) and `plays` (play history). Deleting a folder deletes everything inside it.

## Contributing

Issues and pull requests are welcome. Keep it dependency-free if you can.

## License

[MIT](LICENSE)
