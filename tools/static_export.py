#!/usr/bin/env python3
"""Run Mosaic Pro's static export (1.0.15+) without wp-admin and save the ZIP.

    python tools/static_export.py --config c.json --out site-static.zip
    python tools/static_export.py --config c.json --theme <themeID> --out site.zip --max-minutes 40

Mosaic 1.0.15 renders the whole site into static files and hands them to a deploy
target: `zip` (the default), `folder` (a directory on the server) or `cloudflare`.
There is no WP-CLI command for it; this drives the same REST milestone flow the
admin page does, POST /wp-json/mosaic/v<version>/theme/<themeID>/staticExport:

  1. {themeID, mode: "build"} -> {type: "Start", ID, milestones, destination, fileName}
     or {type: "StaticExportRefused", message} (Plain permalinks, a non-Mosaic active
     theme, another run still holding the lock, a missing theme or destination);
  2. each milestone in order until it says isCompleted: staticExportCheckServer,
     staticExportFindPages, staticExportRenderPages, staticExportCollectFiles,
     deploy-zip-zip, download. `download` is the theme export's download milestone:
     multipart replies, each carrying the piece of the archive at the byte `offset`
     the client posts.

This tool only takes ZIPs. The destination is the site's saved setting, not a
request parameter, so a site whose static export is set to `folder` or `cloudflare`
would publish there: when the start reply names any destination but `zip`, the run
is cancelled before its first milestone and nothing is built or deployed.

The pages are rendered as a logged-out visitor. The archive holds what any visitor
of the public site can see: guest nonces (WooCommerce, wp.apiFetch), relative
/wp-admin/admin-ajax.php URLs, public e-mail addresses, plugin settings printed into
the page. Afterwards it is checked for the signs of a logged-in render (the admin
bar, a `logged-in` body class); any one of them fails the run (exit 1) and the ZIP
is kept for inspection. A form on a static copy cannot post to WordPress: Mosaic marks
it `data-is-static-export` and shows a fallback message, or sends straight to a
webhook action from the browser (which puts that webhook's URL into the HTML).

Measured on the test site (1.0.15, 90 published pages, two runs): 585-635 files,
115 of them HTML, 19.7-21.8 MB, 2.5-3 minutes, rendering 120-150 s of it. A run
leaves its row in wp_mosaic_locks with an expiry about five minutes out; until then
a new start is refused. The expired row stays in the table and the next run takes
its place. Exit codes: 0 done, 1 failed or a logged-in render, 2 refused.

Run it where the session is: on the server, `wp eval-file tools/mint_session.php -
2` gives the cookie and nonce for the config; delete that output after the run (and,
for a scheduled backup, end the session rather than leaving it to its expiry).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mosaic_config  # noqa: E402
import theme_zip  # noqa: E402

LOGGED_IN = (
    (re.compile(rb'id="wpadminbar"'), "admin bar"),
    (re.compile(rb'<body[^>]*class="[^"]*\blogged-in\b'), "logged-in body class"),
)


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


def export(cfg, theme, out_path, max_minutes):
    url = "%s/wp-json/mosaic/v%s/theme/%s/staticExport" % (cfg["base"].rstrip("/"), cfg["version"], theme)
    flow = theme_zip.Flow(cfg)
    base = {"themeID": theme, "mode": "build"}

    start, _ = flow.post(url, base)
    if start.get("type") == "StaticExportRefused":
        print("refused: %s" % start.get("message"))
        return 2
    if start.get("type") != "Start":
        print("did not start: %s" % json.dumps(start)[:400])
        return 2
    pid = start["ID"]

    def cancel(why):
        flow.post(url, dict(base, processingID=pid, isCancel="1"))
        print("cancelled: %s" % why)

    if start.get("destination") != "zip":
        cancel("the site's static export destination is %r, not 'zip' - this tool only "
               "takes archives; nothing was built or deployed" % start.get("destination"))
        return 2

    ids = [m["id"] for m in start["milestones"]]
    print("export theme %s -> %s, %d milestones: %s" % (theme, start.get("fileName"), len(ids), ", ".join(ids)))
    out = open(out_path, "wb")
    got = 0
    deadline = time.time() + max_minutes * 60
    for mid in ids:
        t0, calls = time.time(), 0
        while True:
            fields = dict(base, processingID=pid, milestoneID=mid)
            if mid == "download":
                fields["offset"] = got
            resp, files = flow.post(url, fields)
            calls += 1
            for data in files.values():
                out.write(data)
                got += len(data)
            if resp.get("type") in ("error", "batchError"):
                out.close()
                print("  %-28s FAILED after %d call(s): %s"
                      % (mid, calls, "; ".join(resp.get("messages") or ["?"])))
                return 1
            if resp.get("isCompleted"):
                break
            if time.time() > deadline:
                out.close()
                cancel("over %d minutes" % max_minutes)
                return 1
        print("  %-28s ok  (%d call%s, %.1fs)" % (mid, calls, "" if calls == 1 else "s", time.time() - t0))
    out.close()
    return check(out_path, got, cfg["base"])


def check(path, got, base):
    if got < 4 or open(path, "rb").read(2) != b"PK":
        print("no archive came back (%d bytes)" % got)
        return 1
    z = zipfile.ZipFile(path)
    names = z.namelist()
    html = [n for n in names if n.endswith(".html")]
    host = re.sub(r"^https?://", "", base.rstrip("/")).encode()
    found, absolute, static_forms = {}, 0, 0
    for n in html:
        d = z.read(n)
        for rx, label in LOGGED_IN:
            if rx.search(d):
                found.setdefault(label, []).append(n)
        absolute += d.count(host)
        static_forms += 1 if b"data-is-static-export" in d else 0
    print("wrote %s  (%d bytes; %d files, %d html, %d uncompressed)"
          % (path, got, len(names), len(html), sum(i.file_size for i in z.infolist())))
    print("  pages with a static-export form: %d; mentions of the site's host: %d" % (static_forms, absolute))
    if found:
        for label, pages in found.items():
            print("  LOGGED-IN RENDER: %s in %d page(s), e.g. %s" % (label, len(pages), pages[0]))
        return 1
    print("  no admin bar or logged-in page: rendered as a visitor")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config",
                    help="JSON with base/cookie/nonce/version/themeID; or the MOSAIC_* environment variables")
    ap.add_argument("--theme", help="themeID; default is the config's (the live theme)")
    ap.add_argument("--out", required=True, help="where to write the ZIP")
    ap.add_argument("--max-minutes", type=float, default=25,
                    help="cancel the run after this long (default 25)")
    a = ap.parse_args()
    cfg = mosaic_config.load(a.config, require=("base", "cookie", "nonce", "version"))
    if version_tuple(cfg["version"]) < (1, 0, 15):
        sys.exit("static export needs Mosaic 1.0.15 or later (config says %s)" % cfg["version"])
    theme = a.theme or cfg.get("themeID")
    if not theme:
        sys.exit("no theme: pass --theme or put themeID in the config")
    sys.exit(export(cfg, theme, a.out, a.max_minutes))


if __name__ == "__main__":
    main()
