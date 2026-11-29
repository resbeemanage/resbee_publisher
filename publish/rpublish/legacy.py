"""Imports the existing article pages (a1.html ... with PDFs) into the Publish admin."""
import datetime as dt
import glob
import json
import os
import re
import secrets
import shutil
import time

from bs4 import BeautifulSoup, Comment

from . import config, db

# Issues, months and article list come from the live Archive (data/archive.json) at import time,
# so only articles that are listed on the site are imported (old unused aN.html templates are skipped).
ISSUE_DATES = {}


def _fix(s):
    """Tidy a title/author line from the live list: undo UTF-8 read as cp1252 (â€™ -> ’), squeeze spaces."""
    s = re.sub(r"\s+", " ", s or "").strip()
    if re.search("[âÃ][\u0080-\u203a]", s):
        try:
            s = s.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return s


def _listed(src_root):
    """Returns {(journal_key, vol, num): ((month, year), {seq, ...})} from the site's data/archive.json."""
    path = os.path.join(src_root, "data", "archive.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    by_id = {str(j["id"]): k for k, j in config.JOURNALS.items()}
    out = {}
    for jid, issues in data.items():
        key = by_id.get(jid)
        if not key:
            continue
        for iss in issues:
            m = re.fullmatch(r"v(\d+)i(\d+)", iss["id"])
            if not m:
                continue
            t = re.search(r"(%s)\s+(\d{4})" % "|".join(config.MONTHS), iss.get("title", ""))
            when = (t.group(1), int(t.group(2))) if t else ("January", 2025)
            seqs = {}
            for a in iss.get("articles", []):
                n = re.search(r"/a(\d+)\.html$", a.get("path", ""))
                if n:
                    seqs[int(n.group(1))] = (_fix(a.get("title", "")), _fix(a.get("author", "")))
            out[(key, int(m.group(1)), int(m.group(2)))] = (when, seqs)
    return out


def _txt(el):
    if el is None:
        return ""
    for c in el.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    return re.sub(r"\s+", " ", el.get_text(" ")).strip()


def _date(s):
    s = (s or "").strip().replace(",", "")
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%Y/%m/%d", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def split_authors(line):
    line = re.sub(r"\s+", " ", line or "").strip().rstrip(",")
    out = []
    for part in re.split(r"\s+and\s+|\s*&\s*", line):
        part = part.strip(" ,")
        if not part:
            continue
        pieces = [p.strip() for p in part.split(",") if p.strip()]
        if len(pieces) > 1 and all(len(p.split()) >= 2 for p in pieces):
            out.extend(pieces)
        else:
            out.append(part)
    return out


def parse_page(html):
    soup = BeautifulSoup(html, "lxml")
    meta = {m.get("name"): m.get("content", "") for m in soup.find_all("meta") if m.get("name")}
    title = _txt(soup.find("h1")) or meta.get("citation_title", "")
    srl = soup.find_all("ul", class_="srl")
    names = []
    if srl:
        for li in srl[0].find_all("li"):
            names.extend(split_authors(_txt(li)))
    bbs = soup.find_all("div", class_="bbs")
    abstract = ""
    refs = []
    for b in bbs:
        h = _txt(b.find(["h2", "h3"]))
        if h.lower().startswith("abstract"):
            abstract = "\n\n".join(_txt(p) for p in b.find_all("p") if _txt(p))
        elif h.lower().startswith("reference"):
            refs = [_txt(li) for li in b.find_all("li") if _txt(li)]
    aff, email = "", ""
    dates = {}
    keywords = ""
    doi = ""
    for sb in soup.find_all("div", class_="sidebar"):
        h = _txt(sb.find("h3"))
        if h.lower().startswith("author"):
            p = sb.find("p")
            if p:
                m = p.find("a", href=re.compile(r"^mailto:", re.I))
                if m:
                    email = m.get("href")[7:].strip()
                    m.extract()
                aff = _txt(p).strip(" ,")
        if h.lower().startswith("publisher"):
            for li in sb.select("ul.pdet li"):
                label = _txt(li).split(" ")[0].lower()
                dates[label] = _date(_txt(li.find("p")))
            keywords = _txt(sb.find("h5"))
        vis = _txt(sb)
        m = re.search(r"(10\.\d{4,9}/[^\s<>\"]+)", vis)
        if m and not doi:
            doi = m.group(1).rstrip(".")
    authors = [{"name": n, "email": "", "affiliation": "", "corresponding": False} for n in names]
    if authors:
        authors[0].update({"email": email, "affiliation": aff, "corresponding": True})
    pd = _date(meta.get("citation_publication_date", ""))
    return {
        "title": title, "authors": authors, "abstract": abstract, "refs": "\n".join(refs),
        "keywords": keywords, "doi": doi,
        "first_page": meta.get("citation_firstpage", ""), "last_page": meta.get("citation_lastpage", ""),
        "received": dates.get("received", ""), "revised": dates.get("revised", ""),
        "accepted": dates.get("accepted", ""), "published_date": pd,
    }


def _plain(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def import_site(src_root, dry=False):
    """src_root: web root of the journal site (holds data/archive.json and one folder per journal)."""
    report = []
    listed = _listed(src_root)
    os.makedirs(os.path.join(config.DATA_DIR, "pdf"), exist_ok=True)
    for key in config.JOURNALS:
        for d in sorted(glob.glob(os.path.join(src_root, key, "archive", "v*i*"))):
            m = re.fullmatch(r"v(\d+)i(\d+)", os.path.basename(d))
            if not m:
                continue
            vol, num = int(m.group(1)), int(m.group(2))
            if (key, vol, num) not in listed:
                report.append("%s v%di%d | not on the live Archive, skipped" % (key, vol, num))
                continue
            (month, year), seqs = listed[(key, vol, num)]
            pages = sorted([p for p in glob.glob(os.path.join(d, "a*.html"))
                            if re.search(r"/a(\d+)\.html$", p) and int(re.search(r"a(\d+)\.html$", p).group(1)) in seqs],
                           key=lambda p: int(re.search(r"a(\d+)\.html$", p).group(1)))
            if not pages:
                continue
            parsed = []
            for p in pages:
                seq = int(re.search(r"a(\d+)\.html$", p).group(1))
                with open(p, encoding="utf-8", errors="replace") as f:
                    data = parse_page(f.read())
                pdf = os.path.join(d, "a%d" % seq, "p%d.pdf" % seq)
                data["seq"] = seq
                # The live Archive list is what readers see; where the old page disagrees, keep the list.
                l_title, l_author = seqs.get(seq, ("", ""))
                if l_title and _plain(l_title) != _plain(data["title"]):
                    data["title"] = l_title
                if l_author:
                    names = split_authors(l_author)
                    first = data["authors"][0] if data["authors"] else {}
                    data["authors"] = [{"name": n, "email": "", "affiliation": "", "corresponding": False} for n in names]
                    if data["authors"] and first and _plain(first.get("name", "")) == _plain(names[0]):
                        data["authors"][0].update({k: first[k] for k in ("email", "affiliation", "corresponding")})
                data["pdf_src"] = pdf if os.path.exists(pdf) else ""
                parsed.append(data)
                report.append("%s v%di%d a%d | %s | %d authors | refs %d | pdf %s" % (
                    key, vol, num, seq, data["title"][:60], len(data["authors"]),
                    len(data["refs"].splitlines()), "yes" if data["pdf_src"] else "MISSING"))
            if dry:
                continue
            now = int(time.time())
            with db.tx() as con:
                row = con.execute("SELECT id FROM issues WHERE journal=? AND volume=? AND number=?", (key, vol, num)).fetchone()
                if row:
                    report.append("  skipped: issue already in the admin")
                    continue
                iid = con.execute("INSERT INTO issues(journal,volume,number,month,year,status,published_at,updated) "
                                  "VALUES(?,?,?,?,?,'published',?,?)", (key, vol, num, month, year, now, now)).lastrowid
                for a in parsed:
                    name, size = "", 0
                    if a["pdf_src"]:
                        name = "legacy-%s-v%di%d-a%d-%s.pdf" % (key, vol, num, a["seq"], secrets.token_hex(4))
                        shutil.copyfile(a["pdf_src"], os.path.join(config.DATA_DIR, "pdf", name))
                        size = os.path.getsize(a["pdf_src"])
                    con.execute("""INSERT INTO articles(issue_id,seq,title,authors,abstract,keywords,refs,first_page,last_page,doi,
                                   received,revised,accepted,published_date,pdf_file,pdf_size,pdf_name,legacy,updated)
                                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                                (iid, a["seq"], a["title"], json.dumps(a["authors"], ensure_ascii=False), a["abstract"],
                                 a["keywords"], a["refs"], a["first_page"], a["last_page"], a["doi"], a["received"],
                                 a["revised"], a["accepted"], a["published_date"], name, size,
                                 "p%d.pdf" % a["seq"] if name else "", now))
    return report
