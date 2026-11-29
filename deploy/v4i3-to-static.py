#!/usr/bin/env python3
"""Turns Volume 4 Issue 3 of MR, JCMPS and JNACS (served by article.php from the database)
into static pages a1.html ... with a1/p1.pdf, like every other issue, and updates data/archive.json
and the issue's index.html. Run as root on the server. Safe to run again (skips if already done)."""
import json
import os
import re
import shutil
import subprocess
import sys

W = sys.argv[1] if len(sys.argv) > 1 else "/var/www/publisher.resbee.org"
HOST = "publisher.resbee.org"
KEYS = {"1": "mr", "2": "jcmps", "3": "jnacs"}
SLUG = "v4i3"

path = os.path.join(W, "data", "archive.json")
data = json.load(open(path, encoding="utf-8"))
changed = False
for jid, issues in data.items():
    key = KEYS.get(jid)
    if not key:
        continue
    for iss in issues:
        if re.fullmatch(r"v\d+i\d+", iss["id"]):
            continue
        if not iss["title"].startswith("Volume 4, Issue 3,"):
            print("journal %s issue %s: unexpected title %r, left alone" % (jid, iss["id"], iss["title"]))
            continue
        d = os.path.join(W, key, "archive", SLUG)
        nxt = os.path.join(W, key, "archive", "v4i4")
        for sub in ("css", "img", "js"):
            if not os.path.isdir(os.path.join(d, sub)) and os.path.isdir(os.path.join(nxt, sub)):
                shutil.copytree(os.path.join(nxt, sub), os.path.join(d, sub))
        idx_path = os.path.join(d, "index.html")
        idx = open(idx_path, encoding="utf-8", errors="replace").read() if os.path.exists(idx_path) else ""
        for k, art in enumerate(iss["articles"], 1):
            m = re.fullmatch(r"article\.php\?id=(\d+)", art["path"])
            if not m:
                continue
            n = m.group(1)
            html = subprocess.run(["curl", "-s", "--resolve", HOST + ":443:127.0.0.1",
                                   "https://%s/article.php?id=%s" % (HOST, n)],
                                  capture_output=True, text=True, check=True).stdout
            if 'class="bbs"' not in html:
                print("%s a%d (id %s): page did not render, left alone" % (key, k, n))
                continue
            new_url = "https://%s/%s/archive/%s/a%d.html" % (HOST, key, SLUG, k)
            new_pdf = "https://%s/%s/archive/%s/a%d/p%d.pdf" % (HOST, key, SLUG, k, k)
            html = html.replace("assets/journal/css/", "css/").replace("assets/journal/img/", "img/")
            html = html.replace("assets/journal/js/", "js/").replace('href="images/favicon.png"', 'href="../../../images/favicon.png"')
            html = html.replace("https://%s/article.php?id=%s" % (HOST, n), new_url)
            html = re.sub(r"https://%s/journal/journals/\d+/articles/%s/[^\"']+\.pdf" % (re.escape(HOST), n), new_pdf, html)
            src = os.path.join(d, "journal", "p%s.pdf" % n)
            dst_dir = os.path.join(d, "a%d" % k)
            os.makedirs(dst_dir, exist_ok=True)
            if os.path.exists(src):
                shutil.copyfile(src, os.path.join(dst_dir, "p%d.pdf" % k))
            else:
                print("%s a%d: PDF journal/p%s.pdf missing" % (key, k, n))
            with open(os.path.join(d, "a%d.html" % k), "w", encoding="utf-8") as f:
                f.write(html)
            idx = idx.replace("../../../article.php?id=%s\"" % n, "a%d.html\"" % k)
            idx = idx.replace("journal/p%s.pdf\"" % n, "a%d/p%d.pdf\"" % (k, k))
            art["path"] = "%s/archive/%s/a%d.html" % (key, SLUG, k)
            print("%s %s a%d <- article.php?id=%s | %s" % (key, SLUG, k, n, art["title"][:60]))
        if idx:
            open(idx_path, "w", encoding="utf-8").write(idx)
        iss["id"] = SLUG
        changed = True

if changed:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print("archive.json updated")
else:
    print("nothing to convert (already done)")
