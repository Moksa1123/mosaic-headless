#!/usr/bin/env python3
"""Run Mosaic Pro's static export (1.0.15+) without wp-admin: a ZIP, or a folder on the server.

    python tools/static_export.py --config c.json --out site-static.zip
    python tools/static_export.py --config c.json --folder /home/<app>/private_html/static-20261201 \\
        --ssh <host> --fetch site-static.tgz --max-minutes 60
    python tools/static_export.py --scan site-static.tgz [--forms strip | --forms replace --form-url URL]

Mosaic 1.0.15 renders the whole site into static files and hands them to a deploy
target: `zip` (the default), `folder` (a directory on the server) or `cloudflare`.
There is no WP-CLI command for it; this drives the same REST milestone flow the
admin page does, POST /wp-json/mosaic/v<version>/theme/<themeID>/staticExport:

  1. {themeID, mode: "build"} -> {type: "Start", ID, milestones, destination, fileName}
     or {type: "StaticExportRefused", message} (Plain permalinks, a non-Mosaic active
     theme, another run still holding the lock, a missing theme or destination, a
     folder the server can't write to or that WordPress uses);
  2. each milestone in order until it says isCompleted: staticExportCheckServer,
     staticExportFindPages, staticExportRenderPages, staticExportCollectFiles, then
     the target's own: `deploy-zip-zip` + `download` (the theme export's download
     milestone, multipart pieces at the byte `offset` the client posts) for a ZIP;
     `deploy-folder-compare` + `deploy-folder-copy` for a folder.

**Which target.** The destination is the site's saved setting (one row in
mosaic_settings, the `staticExportSettingsEditorInstance` routes), not a request
parameter. Without `--folder` the tool takes ZIPs only: a start that names any
other destination is cancelled before its first milestone. With `--folder PATH` it
commits `destination: folder` and that path, starts the run, and puts the saved
settings back as they were right after the start reply - the run keeps its own copy
of the settings in its lock row, and the folder path is read from that copy, so the
site's setting is only changed for the seconds between those two commits. (If the
tool is killed in between, the setting stays on the folder; the admin page shows
it.) Cloudflare is never selected.

**Why a folder.** A big site can't come back as a ZIP: the `download` step pulls
the whole archive through PHP and the proxy's request limit, and on a 555 MB-uploads
site it timed out with nothing downloaded. The folder target writes on the server,
in 50-file batches. The path must be absolute and outside the web root: the tool
refuses a path with a public_html / www / htdocs / httpdocs / web / wwwroot segment,
or inside `--webroot`. Mosaic itself refuses only WordPress's own folders, so a
folder inside the web root would be published. Use a new, dated folder per run:
Mosaic deletes, in a folder it exported to before, the files the old export wrote
that the new one no longer has (and keeps every other file).

**Back to this machine.** `--ssh HOST` packs the folder on the server
(`tar -czf <folder>.tgz`, next to the folder, the `.mosaic-export.php` record left
out), streams it back over ssh to `--fetch` (default `<folder name>.tgz`) and checks
the size and SHA-256 at both ends (not scp: a host that chroots SFTP users, as
Cloudways does for application users, can't find the absolute path). Run on the server itself, leave out `--ssh`: the folder is
read in place and `--fetch` packs it locally. The folder and the server's .tgz stay
where they are; nothing on the server is deleted.

**Time.** Every request is retried up to three times on 502/503/504 or a dropped
connection (the batch is resumed, not restarted). `--max-minutes` bounds the whole
run: over it, the run is cancelled and the tool exits 1 instead of waiting. A
progress line is printed at least every `--progress` seconds while a milestone
runs. Measured: 90 pages to a ZIP in 2.5-3 min on the test site; a 1,627-page site to
a folder in about 35 min (rendering about 25).

**What the copy holds.** The pages are rendered as a logged-out visitor: guest
nonces (WooCommerce, wp.apiFetch), relative /wp-admin/admin-ajax.php URLs, public
e-mail addresses, plugin settings printed into the page. Afterwards every HTML file
is checked: an admin bar or a `logged-in` body class fails the run (exit 1, the
output is kept for inspection). A form on a static copy cannot post to WordPress:
Mosaic marks it `data-is-static-export` and shows a fallback message - or, for a
webhook (and Make, Formspree, Formspark...) action, puts that action's settings,
URL included, into the form's `data-mosaic-form-config` so the browser posts
straight to it. Every URL such an action carries is listed as a warning (a
`redirect` action only moves the visitor, so it is not); so is a `<form action>` URL
or any other URL whose host looks like a webhook service (n8n, hooks.*, webhook,
Zapier, Make, Pipedream, Formspree, Formspark, or `--webhook-pattern`) or whose path
has a /webhook/ segment - an article slug like /n8n-setup-guide/ is not a hit.
`--forms strip` removes the form actions that carry one (the form then shows
Mosaic's "can't be sent from this copy" message); `--forms replace --form-url URL`
points them at URL (which a later scan lists again, as where the form now posts). Both rewrite
the local copy only (the archive is rewritten in place; a folder's files are
edited); URLs elsewhere in a page are reported, not changed. The default is to warn.

A run leaves its row in wp_mosaic_locks with an expiry about five minutes out; until
then a new start is refused. The expired row stays in the table and the next run
takes its place. Exit codes: 0 done, 1 failed / timed out / a logged-in render,
2 refused.

Run it where the session is: on the server, `wp eval-file tools/mint_session.php -
2` gives the cookie and nonce for the config; delete that output after the run (and,
for a scheduled backup, end the session rather than leaving it to its expiry).
"""
from __future__ import annotations

import argparse
import hashlib
import html as htmllib
import io
import json
import os
import posixpath
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mosaic_config  # noqa: E402
import theme_zip  # noqa: E402

LOGGED_IN = (
    (re.compile(rb'id="wpadminbar"'), "admin bar"),
    (re.compile(rb'<body[^>]*class="[^"]*\blogged-in\b'), "logged-in body class"),
)
# A path segment that is a web root on common hosts (Cloudways, cPanel, Plesk, IIS).
WEBROOT_NAMES = {"public_html", "www", "htdocs", "httpdocs", "web", "wwwroot", "html"}
# Matched against a URL's host; the path only counts with a /webhook/ segment (n8n's
# /webhook/<id>, /webhook-test/<id>), so an article slug like /n8n-setup-guide/ is no hit.
WEBHOOK_HINTS = (r"n8n", r"(^|\.)hooks?\.", r"webhook", r"zapier\.com", r"(^|\.)make\.com",
                 r"integromat", r"pipedream", r"formspree\.io", r"submit-form\.com", r"formspark")
WEBHOOK_PATH = re.compile(r"(^|/)webhooks?(-test)?(/|$)", re.I)
# A static form action with one of these handlers only moves the visitor along; any
# other handler that carries a URL sends the form there from the browser.
NOT_SENDING = {"redirect"}
URL_RX = re.compile(r"https?:(?://|\\/\\/)[^\s\"'<>()\\]+(?:\\/[^\s\"'<>()\\]*)*")
FORM_CONFIG_RX = re.compile(rb'data-mosaic-form-config="([^"]*)"')
FORM_ACTION_RX = re.compile(rb'(<form\b[^>]*?\baction=")([^"]*)(")', re.I)
SETTINGS_ID = "b7c2e4a1-93d5-4f08-a6b1-2e8d5c7f4a39"   # the one staticExportSettings row
MANIFEST = ".mosaic-export.php"
RETRIES = 3


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


# ── the folder path ───────────────────────────────────────────────────────────
def folder_problem(path, webroot=None):
    """Why this folder must not take a static export, or None."""
    p = (path or "").strip().replace("\\", "/")
    if not p.startswith("/") and not re.match(r"^[A-Za-z]:/", p):
        return "the folder must be an absolute path on the server, got %r" % path
    parts = [s for s in p.split("/") if s]
    if ".." in parts:
        return "the folder must not contain '..'"
    hit = [s for s in parts if s.lower() in WEBROOT_NAMES]
    if hit:
        return ("%s has a %r segment - that is a web root on most hosts, and every file in it "
                "would be public. Use a folder next to it, e.g. .../private_html/static-<date>/"
                % (path, hit[0]))
    if webroot:
        w = webroot.strip().replace("\\", "/").rstrip("/").lower()
        q = p.rstrip("/").lower()
        if q == w or q.startswith(w + "/"):
            return "%s is inside the web root %s" % (path, webroot)
    return None


# ── transport ─────────────────────────────────────────────────────────────────
def post(flow, url, fields, log=print):
    """flow.post, retried on a proxy timeout or a dropped connection."""
    for attempt in range(RETRIES + 1):
        try:
            return flow.post(url, fields)
        except SystemExit as e:                       # theme_zip.Flow exits on an HTTP error
            msg = str(e.code if e.code is not None else "")
            if attempt == RETRIES or not re.match(r"HTTP (502|503|504)\b", msg):
                raise
            why = msg[:60]
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            if attempt == RETRIES:
                raise SystemExit("request failed %d times: %s" % (RETRIES + 1, e))
            why = str(e)[:60]
        log("    retry %d/%d after %s" % (attempt + 1, RETRIES, why))
        time.sleep(10 * (attempt + 1))


class Settings:
    """The static export settings row, through its editor instance."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.api = "%s/wp-json/mosaic/v%s/staticExportSettingsEditorInstance" % (
            cfg["base"].rstrip("/"), cfg["version"])

    def _call(self, url, form=None):
        data = urllib.parse.urlencode(form).encode() if form else None
        req = urllib.request.Request(url, data=data, method="POST" if form else "GET")
        req.add_header("Cookie", self.cfg["cookie"])
        req.add_header("X-WP-Nonce", self.cfg["nonce"])
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise SystemExit("settings: HTTP %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:300]))

    def read(self):
        """(the record, the whole instance) - the record is the one settings row."""
        env = self._call(self.api)
        doc = env.get("response", env)
        rows = [r for r in doc.get("staticExportSettings") or [] if r.get("ID") == SETTINGS_ID]
        if not rows:
            raise SystemExit("settings: no staticExportSettings row in %s" % json.dumps(doc)[:300])
        return rows[0], doc

    def write(self, data):
        record, doc = self.read()
        sync = {k: [[x["ID"], x["revision"]] for x in v]
                for k, v in doc.items() if isinstance(v, list) and v and isinstance(v[0], dict) and "revision" in v[0]}
        revs = {"staticExportSettings": [{"newRevisionRecord": dict(record, data=data),
                                          "originalRevisionRecord": record}]}
        env = self._call(self.api + "/commit", {"syncCheckEnvelopes": json.dumps(sync),
                                                "revisionEnvelopes": json.dumps(revs)})
        resp = env.get("response", env) if isinstance(env, dict) else {}
        errs = (env.get("exceptions") if isinstance(env, dict) else None) or (resp or {}).get("exceptions")
        if errs:
            raise SystemExit("settings commit refused: %s" % json.dumps(errs, ensure_ascii=False)[:300])
        got, _ = self.read()
        return got


def as_dict(data):
    return json.loads(json.dumps(data)) if isinstance(data, (dict, list)) else {}


# ── the run ──────────────────────────────────────────────────────────────────
def export(cfg, theme, out_path, max_minutes, folder=None, webroot=None, progress=60, log=print):
    """Run the export. ZIP: write it to out_path. Folder: leave it on the server.
    Returns (exit code, the folder or None)."""
    url = "%s/wp-json/mosaic/v%s/theme/%s/staticExport" % (cfg["base"].rstrip("/"), cfg["version"], theme)
    flow = theme_zip.Flow(cfg)
    base = {"themeID": theme, "mode": "build"}
    want = "folder" if folder else "zip"
    deadline = time.time() + max_minutes * 60

    restore = None
    if folder:
        why = folder_problem(folder, webroot)
        if why:
            log("refused before starting: " + why)
            return 2
        settings = Settings(cfg)
        record, _ = settings.read()
        saved = as_dict(record.get("data"))
        new = dict(saved, destination="folder")
        new["folderOptions"] = dict(saved.get("folderOptions") or {}, path=folder)
        if new != saved:
            settings.write(new)
            restore = (settings, saved)
            log("settings: destination folder -> %s (saved settings are put back after the start)" % folder)

    def put_back():
        nonlocal restore
        if restore:
            s, data = restore
            restore = None
            s.write(data)
            log("settings: put back (destination %s)" % (data.get("destination") or "zip (default)"))

    try:
        start, _ = post(flow, url, base, log)
        put_back()
    finally:
        put_back()
    if start.get("type") == "StaticExportRefused":
        log("refused: %s" % start.get("message"))
        return 2
    if start.get("type") != "Start":
        log("did not start: %s" % json.dumps(start)[:400])
        return 2
    pid = start["ID"]

    def cancel(why):
        try:
            post(flow, url, dict(base, processingID=pid, isCancel="1"), log)
        finally:
            log("cancelled: %s" % why)

    if start.get("destination") != want:
        cancel("the start reply says destination %r, not %r - nothing was built or deployed"
               % (start.get("destination"), want))
        return 2

    ids = [m["id"] for m in start["milestones"]]
    log("export theme %s -> %s, %d milestones: %s"
        % (theme, folder or start.get("fileName"), len(ids), ", ".join(ids)))
    out = open(out_path, "wb") if want == "zip" else None
    got = 0
    t_run = time.time()
    try:
        for mid in ids:
            t0, calls, said = time.time(), 0, time.time()
            while True:
                fields = dict(base, processingID=pid, milestoneID=mid)
                if mid == "download":
                    fields["offset"] = got
                try:
                    resp, files = post(flow, url, fields, log)
                except SystemExit as e:
                    cancel("request failed in %s: %s" % (mid, e))
                    return 1
                calls += 1
                for data in files.values():
                    if out:
                        out.write(data)
                    got += len(data)
                if resp.get("type") in ("error", "batchError"):
                    log("  %-28s FAILED after %d call(s): %s"
                        % (mid, calls, "; ".join(resp.get("messages") or ["?"])))
                    return 1
                if resp.get("isCompleted"):
                    break
                now = time.time()
                if now > deadline:
                    cancel("over %g minutes (in %s, %d calls) - raise --max-minutes for a bigger site"
                           % (max_minutes, mid, calls))
                    return 1
                if now - said >= progress:
                    said = now
                    log("  %-28s ... %d calls, %.0fs (run %.1f min of %g)"
                        % (mid, calls, now - t0, (now - t_run) / 60, max_minutes))
            log("  %-28s ok  (%d call%s, %.1fs)" % (mid, calls, "" if calls == 1 else "s", time.time() - t0))
    finally:
        if out:
            out.close()
    log("export finished in %.1f min" % ((time.time() - t_run) / 60))
    if want == "zip":
        with open(out_path, "rb") as f:
            magic = f.read(2)
        if got < 4 or magic != b"PK":
            log("no archive came back (%d bytes)" % got)
            return 1
    return 0


# ── server side: pack and fetch ──────────────────────────────────────────────
def run(cmd, timeout, log=print):
    log("  $ " + " ".join(cmd)[:200])
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise SystemExit("failed (%d): %s" % (p.returncode, (p.stderr or p.stdout)[-400:]))
    return p.stdout


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pack_remote(ssh, folder, dest, minutes, key=None, log=print):
    opt = ["-i", key] if key else []
    parent, name = posixpath.split(folder.rstrip("/"))
    tgz = posixpath.join(parent, name + ".tgz")
    script = ("set -e; cd %s; tar --exclude=%s -czf %s %s; stat -c %%s %s; sha256sum %s | cut -d' ' -f1"
              % (shlex.quote(parent), shlex.quote(name + "/" + MANIFEST), shlex.quote(name + ".tgz"),
                 shlex.quote(name), shlex.quote(name + ".tgz"), shlex.quote(name + ".tgz")))
    size, digest = run(["ssh"] + opt + [ssh, script], minutes * 60, log).split()[:2]
    log("  packed on the server: %s (%s bytes)" % (tgz, size))
    # Streamed over ssh, not scp: scp speaks SFTP, and a host that chroots SFTP users
    # (Cloudways' application users) can't find the absolute path the shell gave.
    log("  $ ssh ... cat %s > %s" % (tgz, dest))
    with open(dest, "wb") as f:
        p = subprocess.run(["ssh"] + opt + [ssh, "cat " + shlex.quote(tgz)], stdout=f,
                           stderr=subprocess.PIPE, timeout=minutes * 60)
    if p.returncode:
        raise SystemExit("fetch failed (%d): %s" % (p.returncode, p.stderr.decode("utf-8", "replace")[-400:]))
    if os.path.getsize(dest) != int(size) or sha256(dest) != digest:
        raise SystemExit("the copy of %s differs from the server's (SHA-256)" % tgz)
    log("  fetched %s, SHA-256 matches" % dest)
    return dest


def pack_local(folder, dest, log=print):
    name = os.path.basename(folder.rstrip("/\\"))
    with tarfile.open(dest, "w:gz") as t:
        t.add(folder, arcname=name, filter=lambda i: None if i.name.endswith("/" + MANIFEST) else i)
    log("  packed %s -> %s" % (folder, dest))
    return dest


# ── checks ───────────────────────────────────────────────────────────────────
def members(path):
    """(name, bytes) of every file in a ZIP, a .tgz/.tar or a folder."""
    if os.path.isdir(path):
        for root, _, names in os.walk(path):
            for n in names:
                full = os.path.join(root, n)
                with open(full, "rb") as f:
                    yield os.path.relpath(full, path).replace("\\", "/"), f.read()
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if not i.is_dir():
                    yield i.filename, z.read(i)
    else:
        with tarfile.open(path) as t:
            for i in t.getmembers():
                if i.isfile():
                    yield i.name, t.extractfile(i).read()


def webhook_rx(extra=()):
    return re.compile("|".join(list(WEBHOOK_HINTS) + list(extra)), re.I)


def is_hook(u, rx):
    p = urllib.parse.urlparse(u.replace("\\/", "/"))
    return bool(rx.search(p.netloc) or WEBHOOK_PATH.search(p.path))


def walk_urls(value):
    if isinstance(value, str):
        if re.match(r"https?://", value):
            yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from walk_urls(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_urls(v)


def swap_urls(value, repl):
    if isinstance(value, str):
        return repl if re.match(r"https?://", value) else value
    if isinstance(value, dict):
        return {k: swap_urls(v, repl) for k, v in value.items()}
    if isinstance(value, list):
        return [swap_urls(v, repl) for v in value]
    return value


def fix_forms(data, rx, mode, repl=None):
    """(new bytes, form-config URLs, form-action URLs, other URLs) for one HTML file.
    mode: warn (nothing changes), strip, replace."""
    cfg_urls, action_urls = [], []

    def one_config(m):
        raw = htmllib.unescape(m.group(1).decode("utf-8", "replace"))
        try:
            conf = json.loads(raw)
        except ValueError:
            return m.group(0)
        actions = conf.get("staticActions") if isinstance(conf, dict) else None
        if not isinstance(actions, list):
            return m.group(0)
        keep = []
        for a in actions:
            sends = isinstance(a, dict) and a.get("handler") not in NOT_SENDING
            hooks = list(walk_urls(a)) if sends else []
            cfg_urls.extend(hooks)
            if hooks and mode == "strip":
                continue
            keep.append(swap_urls(a, repl) if hooks and mode == "replace" else a)
        if mode == "warn" or keep == actions:
            return m.group(0)
        if keep:
            conf["staticActions"] = keep
        else:
            conf.pop("staticActions", None)
        enc = json.dumps(conf, ensure_ascii=False, separators=(",", ":"))
        return b'data-mosaic-form-config="' + htmllib.escape(enc, quote=True).encode("utf-8") + b'"'

    def one_action(m):
        u = htmllib.unescape(m.group(2).decode("utf-8", "replace"))
        if not (re.match(r"https?://", u) and is_hook(u, rx)):
            return m.group(0)
        action_urls.append(u)
        if mode == "strip":
            return m.group(1) + m.group(3)
        if mode == "replace":
            return m.group(1) + htmllib.escape(repl, quote=True).encode() + m.group(3)
        return m.group(0)

    new = FORM_CONFIG_RX.sub(one_config, data)
    new = FORM_ACTION_RX.sub(one_action, new)
    seen = {u.replace("\\/", "/") for u in cfg_urls + action_urls}
    text = htmllib.unescape(data.decode("utf-8", "replace"))
    other = [u.replace("\\/", "/") for u in URL_RX.findall(text)]
    other = [u for u in other if is_hook(u, rx) and u not in seen]
    return new, cfg_urls, action_urls, other


def rewrite(path, changed, log=print):
    """Write the changed HTML back into the ZIP, .tgz or folder."""
    if os.path.isdir(path):
        for name, data in changed.items():
            with open(os.path.join(path, name), "wb") as f:
                f.write(data)
    elif zipfile.is_zipfile(path):
        tmp = path + ".part"
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            for i in src.infolist():
                dst.writestr(i, changed.get(i.filename, src.read(i)))
        os.replace(tmp, path)
    else:
        tmp = path + ".part"
        with tarfile.open(path) as src, tarfile.open(tmp, "w:gz") as dst:
            for i in src.getmembers():
                if i.isfile():
                    data = changed.get(i.name, None)
                    if data is None:
                        data = src.extractfile(i).read()
                    i.size = len(data)
                    dst.addfile(i, io.BytesIO(data))
                else:
                    dst.addfile(i)
        os.replace(tmp, path)
    log("  rewrote %d page(s) in %s" % (len(changed), path))


def check(path, base=None, forms="warn", form_url=None, patterns=(), log=print):
    """Check a ZIP, .tgz or folder. 1 on a logged-in render or nothing to check."""
    rx = webhook_rx(patterns)
    host = re.sub(r"^https?://", "", (base or "").rstrip("/")).encode() if base else None
    names, html_n, size = 0, 0, 0
    found, absolute, static_forms = {}, 0, 0
    hooks, changed = {}, {}
    for name, data in members(path):
        names += 1
        size += len(data)
        if not name.endswith(".html"):
            continue
        html_n += 1
        for rxl, label in LOGGED_IN:
            if rxl.search(data):
                found.setdefault(label, []).append(name)
        if host:
            absolute += data.count(host)
        static_forms += 1 if b"data-is-static-export" in data else 0
        new, cu, au, ou = fix_forms(data, rx, forms, form_url)
        for kind, urls in (("form action (sent from the browser)", cu), ("<form action>", au), ("elsewhere", ou)):
            for u in urls:
                hooks.setdefault((kind, u.replace("\\/", "/")), []).append(name)
        if new != data:
            changed[name] = new
    if not names:
        log("nothing to check in %s" % path)
        return 1
    log("checked %s  (%d files, %d html, %d bytes uncompressed)" % (path, names, html_n, size))
    log("  pages with a static-export form: %d%s" % (
        static_forms, "; mentions of the site's host: %d" % absolute if host else ""))
    if hooks:
        log("  WARNING - webhook / form-service URLs in the copy (anyone who opens it sees them):")
        for (kind, u), pages in sorted(hooks.items()):
            log("    %-38s %s  (%d page%s, e.g. %s)" % (kind, u, len(pages), "" if len(pages) == 1 else "s", pages[0]))
        if forms == "warn":
            log("  nothing changed - before publishing the copy, rerun with --scan <copy> --forms strip, "
                "or --forms replace --form-url <url>")
    else:
        log("  no webhook or form-service URL found")
    if changed:
        rewrite(path, changed, log)
        left = [u for (k, u) in hooks if k == "elsewhere"]
        if left:
            log("  %d URL(s) outside a form were left as they are" % len(set(left)))
    if found:
        for label, pages in found.items():
            log("  LOGGED-IN RENDER: %s in %d page(s), e.g. %s" % (label, len(pages), pages[0]))
        return 1
    log("  no admin bar or logged-in page: rendered as a visitor")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config",
                    help="JSON with base/cookie/nonce/version/themeID; or the MOSAIC_* environment variables")
    ap.add_argument("--theme", help="themeID; default is the config's (the live theme)")
    ap.add_argument("--out", help="ZIP mode: where to write the ZIP")
    ap.add_argument("--folder", help="folder mode: absolute path on the server, outside the web root")
    ap.add_argument("--webroot", help="folder mode: also refuse a folder inside this path")
    ap.add_argument("--ssh", help="folder mode: ssh host (alias or user@host) to pack the folder on and fetch it from")
    ap.add_argument("--ssh-key", help="folder mode: identity file for ssh")
    ap.add_argument("--fetch", help="folder mode: local .tgz to write (default <folder name>.tgz)")
    ap.add_argument("--no-export", action="store_true",
                    help="folder mode: the folder is already exported; only pack, fetch and check it")
    ap.add_argument("--pack-minutes", type=float, default=20, help="time limit for tar and scp (default 20)")
    ap.add_argument("--max-minutes", type=float, default=None,
                    help="cancel the export after this long (default 25 for a ZIP, 60 for a folder)")
    ap.add_argument("--progress", type=float, default=60, help="seconds between progress lines (default 60)")
    ap.add_argument("--scan", help="only check an existing ZIP, .tgz or folder; no export")
    ap.add_argument("--forms", choices=("warn", "strip", "replace"), default="warn",
                    help="webhook URLs in forms: warn (default), strip the actions, or replace the URL")
    ap.add_argument("--form-url", help="with --forms replace: the URL to put in")
    ap.add_argument("--webhook-pattern", action="append", default=[],
                    help="another regex for webhook hosts or paths (repeatable)")
    a = ap.parse_args()
    if a.forms == "replace" and not a.form_url:
        ap.error("--forms replace needs --form-url")
    opts = dict(forms=a.forms, form_url=a.form_url, patterns=a.webhook_pattern)

    if a.scan:
        sys.exit(check(a.scan, None, **opts))
    if bool(a.out) == bool(a.folder):
        ap.error("pass --out (a ZIP) or --folder (a folder on the server), not both")
    if a.no_export and not a.folder:
        ap.error("--no-export goes with --folder")
    base = None
    if not a.no_export:                   # --no-export makes no REST call: the session may be gone
        cfg = mosaic_config.load(a.config, require=("base", "cookie", "nonce", "version"))
        if version_tuple(cfg["version"]) < (1, 0, 15):
            sys.exit("static export needs Mosaic 1.0.15 or later (config says %s)" % cfg["version"])
        theme = a.theme or cfg.get("themeID")
        if not theme:
            sys.exit("no theme: pass --theme or put themeID in the config")
        base = cfg["base"]
        minutes = a.max_minutes or (60 if a.folder else 25)
        if a.out:
            code = export(cfg, theme, a.out, minutes, progress=a.progress)
            sys.exit(check(a.out, base, **opts) if code == 0 else code)
        code = export(cfg, theme, None, minutes, folder=a.folder, webroot=a.webroot, progress=a.progress)
        if code:
            sys.exit(code)
    dest = a.fetch or os.path.basename(a.folder.rstrip("/")) + ".tgz"
    if a.ssh:
        pack_remote(a.ssh, a.folder, dest, a.pack_minutes, key=a.ssh_key)
    elif os.path.isdir(a.folder):
        if a.fetch:
            pack_local(a.folder, dest)
        else:
            dest = a.folder
    else:
        print("done; the files are in %s on the server. Pass --ssh <host> to pack and fetch them, "
              "then --scan the copy." % a.folder)
        sys.exit(0)
    sys.exit(check(dest, base, **opts))


if __name__ == "__main__":
    main()
