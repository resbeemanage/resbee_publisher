"""Generates the public article pages, citation files and the archive index."""
import datetime as dt
import html as _html
import json
import os
import re
import shutil
import tempfile

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import config, db

_env = Environment(
    loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "templates")),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def issue_slug(issue):
    return "v%di%d" % (issue["volume"], issue["number"])


def article_paths(issue, art):
    j = issue["journal"]
    base = "%s/archive/%s" % (j, issue_slug(issue))
    n = art["seq"]
    return {
        "html": "%s/a%d.html" % (base, n),
        "pdf": "%s/a%d/p%d.pdf" % (base, n, n),
        "bib": "%s/a%d.bib" % (base, n),
        "ris": "%s/a%d.ris" % (base, n),
    }


def _write(rel, data, mode="w"):
    full = os.path.join(config.SITE_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".tmp-")
    with os.fdopen(fd, mode + ("b" if isinstance(data, bytes) else "")) as f:
        f.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, full)


def _date_parts(s):
    for fmt in ("%Y-%m-%d",):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except (TypeError, ValueError):
            pass
    return None


def human_date(s):
    d = _date_parts(s)
    return d.strftime("%B %-d, %Y") if d else (s or "")


def pub_date(issue, art):
    d = _date_parts(art.get("published_date") or "")
    if d:
        return d
    month = config.MONTHS.index(issue["month"]) + 1 if issue["month"] in config.MONTHS else 1
    return dt.date(int(issue["year"]), month, 1)


def ref_lines(text):
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def doi_url(doi):
    doi = (doi or "").strip()
    if not doi:
        return ""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
    return "https://doi.org/" + doi


def _split_name(full):
    parts = full.strip().split()
    if len(parts) < 2:
        return full.strip(), ""
    return parts[-1], " ".join(parts[:-1])


def citations(issue, art):
    j = config.JOURNALS[issue["journal"]]
    names = [a["name"] for a in art["authors"] if a.get("name")]
    year = int(issue["year"])
    pages = "%s–%s" % (art["first_page"], art["last_page"]) if art["first_page"] and art["last_page"] else ""

    def apa_name(n):
        last, first = _split_name(n)
        initials = " ".join(p[0] + "." for p in first.replace("-", " ").split() if p)
        return "%s, %s" % (last, initials) if initials else last

    apa_auth = [apa_name(n) for n in names]
    if len(apa_auth) > 1:
        apa_a = ", ".join(apa_auth[:-1]) + ", & " + apa_auth[-1]
    else:
        apa_a = apa_auth[0] if apa_auth else ""
    apa = "%s (%d). %s. %s, %d(%d)%s.%s" % (
        apa_a, year, art["title"].rstrip("."), j["name"], issue["volume"], issue["number"],
        (", " + pages) if pages else "", (" " + doi_url(art["doi"])) if art["doi"] else "")

    key = re.sub(r"[^A-Za-z]", "", _split_name(names[0])[0] if names else "article") + str(year)
    bib = ["@article{%s," % key,
           "  title = {%s}," % art["title"],
           "  author = {%s}," % " and ".join(names),
           "  journal = {%s}," % j["name"],
           "  volume = {%d}," % issue["volume"],
           "  number = {%d}," % issue["number"],
           "  year = {%d}," % year]
    if pages:
        bib.append("  pages = {%s--%s}," % (art["first_page"], art["last_page"]))
    if art["doi"]:
        bib.append("  doi = {%s}," % doi_url(art["doi"]).replace("https://doi.org/", ""))
    bib.append("  publisher = {%s}," % config.PUBLISHER)
    bib.append("  url = {%s/%s}" % (config.BASE_URL, article_paths(issue, art)["html"]))
    bib.append("}")

    ris = ["TY  - JOUR", "TI  - " + art["title"]]
    ris += ["AU  - " + n for n in names]
    ris += ["JO  - " + j["name"], "VL  - %d" % issue["volume"], "IS  - %d" % issue["number"],
            "PY  - %d" % year]
    if art["first_page"]:
        ris.append("SP  - " + art["first_page"])
    if art["last_page"]:
        ris.append("EP  - " + art["last_page"])
    if art["doi"]:
        ris.append("DO  - " + doi_url(art["doi"]).replace("https://doi.org/", ""))
    ris += ["PB  - " + config.PUBLISHER, "UR  - %s/%s" % (config.BASE_URL, article_paths(issue, art)["html"]), "ER  - "]
    return apa, "\n".join(bib) + "\n", "\r\n".join(ris) + "\r\n"


def render_article(issue, art, preview=False):
    j = config.JOURNALS[issue["journal"]]
    paths = article_paths(issue, art)
    apa, _, _ = citations(issue, art)
    refs = ref_lines(art["refs"])
    return _env.get_template("article_page.html").render(
        j=j, issue=issue, art=art, paths=paths, base=config.BASE_URL,
        pub_date=pub_date(issue, art), human_date=human_date,
        refs_first=refs[:2], refs_more=refs[2:], apa=apa, doi=doi_url(art["doi"]),
        keywords=art["keywords"], preview=preview, publisher=config.PUBLISHER)


def missing_fields(art):
    miss = []
    if not art["title"].strip():
        miss.append("title")
    if not any(a.get("name", "").strip() for a in art["authors"]):
        miss.append("author")
    if not art["abstract"].strip():
        miss.append("abstract")
    if not art["pdf_file"]:
        miss.append("PDF")
    if (not art["first_page"] or not art["last_page"]) and not art["legacy"]:
        miss.append("pages")
    return miss


def publish_issue(issue_id, progress=None):
    """Write every article page, PDF and citation file of one issue, then rebuild the archive index."""
    with db.tx() as con:
        issue = dict(con.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone())
        arts = [db.article_dict(r) for r in con.execute(
            "SELECT * FROM articles WHERE issue_id=? ORDER BY seq", (issue_id,))]
    problems = {a["seq"]: missing_fields(a) for a in arts if missing_fields(a)}
    if not arts:
        raise ValueError("The issue has no articles.")
    if problems:
        raise ValueError("Some articles are missing details: " + "; ".join(
            "article %d (%s)" % (k, ", ".join(v)) for k, v in problems.items()))
    total = len(arts)
    for i, art in enumerate(arts, 1):
        p = article_paths(issue, art)
        src = os.path.join(config.DATA_DIR, "pdf", art["pdf_file"])
        dst = os.path.join(config.SITE_ROOT, p["pdf"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst + ".tmp")
        os.chmod(dst + ".tmp", 0o644)
        os.replace(dst + ".tmp", dst)
        if not art["legacy"]:
            _write(p["html"], render_article(issue, art))
        _, bib, ris = citations(issue, art)
        _write(p["bib"], bib)
        _write(p["ris"], ris)
        if progress:
            progress(int(i * 90 / total))
    now = int(dt.datetime.now().timestamp())
    with db.tx() as con:
        con.execute("UPDATE issues SET status='published', published_at=COALESCE(published_at, ?), updated=? WHERE id=?",
                    (now, now, issue_id))
    write_archive_index()
    if progress:
        progress(100)


def write_archive_index():
    """archive.json is read by archiveList.php, which feeds the Archive tab on each journal page."""
    out = {}
    with db.tx() as con:
        for key, j in config.JOURNALS.items():
            issues = con.execute(
                "SELECT * FROM issues WHERE journal=? AND status='published' ORDER BY volume, number", (key,)).fetchall()
            lst = []
            for iss in issues:
                iss = dict(iss)
                arts = [db.article_dict(r) for r in con.execute(
                    "SELECT * FROM articles WHERE issue_id=? ORDER BY seq", (iss["id"],))]
                lst.append({
                    "id": issue_slug(iss),
                    "title": "Volume %d, Issue %d, %s %d" % (iss["volume"], iss["number"], iss["month"], iss["year"]),
                    "articles": [{
                        "title": _html.escape(a["title"], quote=False),
                        "author": _html.escape(_author_line([x["name"] for x in a["authors"] if x.get("name")]), quote=False),
                        "path": article_paths(iss, a)["html"],
                    } for a in arts],
                })
            out[str(j["id"])] = lst
    os.makedirs(os.path.join(config.SITE_ROOT, "data"), exist_ok=True)
    _write("data/archive.json", json.dumps(out, ensure_ascii=False, indent=1))


def _author_line(names):
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]
