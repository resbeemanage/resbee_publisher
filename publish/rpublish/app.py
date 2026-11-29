"""Resbee Publish admin: create issues, upload article PDFs with metadata, publish pages."""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import build, config, db

app = Flask(__name__, static_url_path="/publish/static",
            static_folder=os.path.join(os.path.dirname(__file__), "static"))
app.config.update(
    SECRET_KEY=config.SECRET_KEY or secrets.token_hex(32),
    SESSION_COOKIE_NAME="rb_publish",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_PATH="/publish",
    PERMANENT_SESSION_LIFETIME=8 * 3600,
    MAX_CONTENT_LENGTH=(config.MAX_PDF_MB + 2) * 1024 * 1024,
)
db.init()

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PAGE_RE = re.compile(r"^[0-9]{1,5}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


# ---------- helpers ----------

def now():
    return int(time.time())


def audit(action):
    with db.tx() as con:
        con.execute("INSERT INTO log(at,user,action) VALUES(?,?,?)", (now(), session.get("email", "-"), action[:500]))


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["JOURNALS"] = config.JOURNALS
app.jinja_env.globals["MONTHS"] = config.MONTHS


@app.before_request
def _csrf():
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF", "")
        if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Your session expired. Reload the page and try again.")


@app.after_request
def _headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/publish") and not request.path.endswith("/preview"):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    resp.headers["Cache-Control"] = "no-store"
    return resp


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("uid"):
            return redirect(url_for("login", next=request.path))
        with db.tx() as con:
            u = con.execute("SELECT id,email FROM users WHERE id=? AND pw_hash IS NOT NULL", (session["uid"],)).fetchone()
        if not u:
            session.clear()
            return redirect(url_for("login"))
        g.user = u
        return f(*a, **kw)
    return wrapper


def get_issue(con, issue_id):
    row = con.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone()
    if not row:
        abort(404)
    return dict(row)


def get_article(con, art_id):
    row = con.execute("SELECT * FROM articles WHERE id=?", (art_id,)).fetchone()
    if not row:
        abort(404)
    return db.article_dict(row)


def clean(s, n=2000):
    return (s or "").replace("\r", "").strip()[:n]


# ---------- sign in ----------

@app.route("/publish/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = clean(request.form.get("email"), 254).lower()
        pw = request.form.get("password", "")
        with db.tx() as con:
            u = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if u and u["locked_until"] > now():
                flash("Too many wrong attempts. Try again in 15 minutes.", "error")
                return render_template("login.html", email=email), 429
            if u and u["pw_hash"] and check_password_hash(u["pw_hash"], pw):
                con.execute("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (u["id"],))
                session.clear()
                session.permanent = True
                session["uid"] = u["id"]
                session["email"] = u["email"]
                csrf_token()
                ok = True
            else:
                ok = False
            if u and not ok:
                failed = u["failed"] + 1
                con.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?",
                            (0 if failed >= 5 else failed, now() + 900 if failed >= 5 else 0, u["id"]))
        if ok:
            audit("signed in")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/publish/") and not nxt.startswith("//") else url_for("issues"))
        time.sleep(0.6)
        flash("The email or password is not correct.", "error")
        return render_template("login.html", email=email), 401
    return render_template("login.html", email="")


@app.route("/publish/logout", methods=["POST"])
def logout():
    audit("signed out")
    session.clear()
    return redirect(url_for("login"))


@app.route("/publish/setup/<token>", methods=["GET", "POST"])
def setup(token):
    h = hashlib.sha256(token.encode()).hexdigest()
    with db.tx() as con:
        u = con.execute("SELECT * FROM users WHERE setup_hash=? AND setup_expires>?", (h, now())).fetchone()
    if not u:
        return render_template("message.html", title="Link expired",
                               text="This password link has expired or was already used. Ask your administrator for a new one."), 410
    if request.method == "POST":
        p1, p2 = request.form.get("password", ""), request.form.get("password2", "")
        if len(p1) < 12:
            flash("Use at least 12 characters.", "error")
        elif p1 != p2:
            flash("The two passwords are not the same.", "error")
        else:
            with db.tx() as con:
                con.execute("UPDATE users SET pw_hash=?, setup_hash=NULL, setup_expires=NULL, failed=0 WHERE id=?",
                            (generate_password_hash(p1), u["id"]))
            flash("Password saved. Sign in now.", "ok")
            return redirect(url_for("login"))
    return render_template("setup.html", email=u["email"])


# ---------- issues ----------

@app.route("/publish/")
@login_required
def home():
    return redirect(url_for("issues"))


@app.route("/publish/issues")
@login_required
def issues():
    j = request.args.get("j", config.DEFAULT_JOURNAL)
    if j not in config.JOURNALS:
        abort(404)
    with db.tx() as con:
        rows = con.execute("""SELECT i.*, (SELECT COUNT(*) FROM articles a WHERE a.issue_id=i.id) n
                              FROM issues i WHERE journal=? ORDER BY volume DESC, number DESC""", (j,)).fetchall()
        drafts = con.execute("SELECT COUNT(*) FROM issues WHERE journal=? AND status='draft'", (j,)).fetchone()[0]
    return render_template("issues.html", j=j, rows=rows, drafts=drafts)


def _issue_form():
    f = request.form
    errors = {}
    try:
        vol = int(f.get("volume", ""))
        assert 1 <= vol <= 999
    except (ValueError, AssertionError):
        errors["volume"] = "Enter the volume number."
        vol = None
    try:
        num = int(f.get("number", ""))
        assert 1 <= num <= 99
    except (ValueError, AssertionError):
        errors["number"] = "Enter the issue number."
        num = None
    month = f.get("month", "")
    if month not in config.MONTHS:
        errors["month"] = "Choose the month."
    try:
        year = int(f.get("year", ""))
        assert 2000 <= year <= 2100
    except (ValueError, AssertionError):
        errors["year"] = "Enter the year, for example 2027."
        year = None
    return {"volume": vol, "number": num, "month": month, "year": year}, errors


@app.route("/publish/issues/new", methods=["GET", "POST"])
@login_required
def issue_new():
    j = request.values.get("j", config.DEFAULT_JOURNAL)
    if j not in config.JOURNALS:
        abort(404)
    if request.method == "POST":
        data, errors = _issue_form()
        if not errors:
            try:
                with db.tx() as con:
                    cur = con.execute("INSERT INTO issues(journal,volume,number,month,year,updated) VALUES(?,?,?,?,?,?)",
                                      (j, data["volume"], data["number"], data["month"], data["year"], now()))
                    iid = cur.lastrowid
                audit("created issue %s v%si%s" % (j, data["volume"], data["number"]))
                return redirect(url_for("issue", issue_id=iid))
            except Exception:
                errors["number"] = "This volume and issue already exists."
        return render_template("issue_new.html", j=j, data=data, errors=errors), 422
    with db.tx() as con:
        last = con.execute("SELECT volume, number FROM issues WHERE journal=? ORDER BY volume DESC, number DESC LIMIT 1",
                           (j,)).fetchone()
    data = {"volume": last["volume"] if last else 1, "number": (last["number"] + 1) if last else 1,
            "month": "", "year": time.localtime().tm_year}
    return render_template("issue_new.html", j=j, data=data, errors={})


@app.route("/publish/issues/<int:issue_id>", methods=["GET", "POST"])
@login_required
def issue(issue_id):
    with db.tx() as con:
        iss = get_issue(con, issue_id)
        errors = {}
        if request.method == "POST":
            data, errors = _issue_form()
            if not errors:
                try:
                    con.execute("UPDATE issues SET volume=?, number=?, month=?, year=?, updated=? WHERE id=?",
                                (data["volume"], data["number"], data["month"], data["year"], now(), issue_id))
                    flash("Issue details saved.", "ok")
                    return redirect(url_for("issue", issue_id=issue_id))
                except Exception:
                    errors["number"] = "This volume and issue already exists."
            iss.update({k: v for k, v in data.items() if v})
        arts = [db.article_dict(r) for r in con.execute(
            "SELECT * FROM articles WHERE issue_id=? ORDER BY seq", (issue_id,))]
    for a in arts:
        a["missing"] = build.missing_fields(a)
    ready = bool(arts) and all(not a["missing"] for a in arts)
    return render_template("issue.html", iss=iss, arts=arts, ready=ready, errors=errors,
                           slug=build.issue_slug(iss))


@app.route("/publish/issues/<int:issue_id>/delete", methods=["POST"])
@login_required
def issue_delete(issue_id):
    with db.tx() as con:
        iss = get_issue(con, issue_id)
        if iss["status"] != "draft":
            abort(400, "Published issues cannot be deleted here.")
        files = [r["pdf_file"] for r in con.execute("SELECT pdf_file FROM articles WHERE issue_id=?", (issue_id,))]
        con.execute("DELETE FROM issues WHERE id=?", (issue_id,))
    for fn in files:
        if fn:
            try:
                os.remove(os.path.join(config.DATA_DIR, "pdf", fn))
            except OSError:
                pass
    audit("deleted draft issue %d" % issue_id)
    flash("Draft issue deleted.", "ok")
    return redirect(url_for("issues", j=iss["journal"]))


# ---------- publishing (background job with real progress) ----------

def _job_path(job_id):
    return os.path.join(config.DATA_DIR, "jobs", job_id + ".json")


def _job_write(job_id, **kw):
    os.makedirs(os.path.join(config.DATA_DIR, "jobs"), exist_ok=True)
    tmp = _job_path(job_id) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(kw, f)
    os.replace(tmp, _job_path(job_id))


@app.route("/publish/issues/<int:issue_id>/publish", methods=["POST"])
@login_required
def issue_publish(issue_id):
    with db.tx() as con:
        get_issue(con, issue_id)
    job_id = uuid.uuid4().hex
    _job_write(job_id, percent=0, state="running", message="Starting")
    user = session.get("email")

    def run():
        try:
            build.publish_issue(issue_id, progress=lambda p: _job_write(job_id, percent=p, state="running",
                                                                        message="Writing pages"))
            _job_write(job_id, percent=100, state="done", message="Published")
            with db.tx() as con:
                con.execute("INSERT INTO log(at,user,action) VALUES(?,?,?)", (now(), user, "published issue %d" % issue_id))
        except Exception as e:  # report the reason to the page
            _job_write(job_id, percent=0, state="error", message=str(e)[:500])

    threading.Thread(target=run, daemon=True).start()
    return jsonify(job=job_id)


@app.route("/publish/jobs/<job_id>")
@login_required
def job(job_id):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        abort(404)
    try:
        with open(_job_path(job_id)) as f:
            return jsonify(json.load(f))
    except OSError:
        abort(404)


# ---------- articles ----------

@app.route("/publish/issues/<int:issue_id>/articles/new", methods=["POST"])
@login_required
def article_new(issue_id):
    with db.tx() as con:
        get_issue(con, issue_id)
        seq = (con.execute("SELECT COALESCE(MAX(seq),0) FROM articles WHERE issue_id=?", (issue_id,)).fetchone()[0]) + 1
        cur = con.execute("INSERT INTO articles(issue_id, seq, authors, updated) VALUES(?,?,?,?)",
                          (issue_id, seq, json.dumps([{"name": "", "email": "", "affiliation": "", "corresponding": True}]),
                           now()))
        aid = cur.lastrowid
    return redirect(url_for("article", art_id=aid))


def _article_form(art):
    f = request.form
    errors = {}
    authors = []
    names = f.getlist("a_name")
    emails = f.getlist("a_email")
    affs = f.getlist("a_aff")
    corr = set(f.getlist("a_corr"))
    for i, n in enumerate(names):
        n = clean(n, 200)
        e = clean(emails[i] if i < len(emails) else "", 254)
        a = clean(affs[i] if i < len(affs) else "", 400)
        if not (n or e or a):
            continue
        if not n:
            errors["authors"] = "Every author needs a name."
        if e and not EMAIL_RE.match(e):
            errors["authors"] = "Check the email address of %s." % (n or "an author")
        authors.append({"name": n, "email": e, "affiliation": a, "corresponding": str(i) in corr})
    data = {
        "title": clean(f.get("title"), 500),
        "abstract": clean(f.get("abstract"), 10000),
        "keywords": clean(f.get("keywords"), 1000),
        "refs": clean(f.get("refs"), 60000),
        "first_page": clean(f.get("first_page"), 5),
        "last_page": clean(f.get("last_page"), 5),
        "doi": clean(f.get("doi"), 200),
        "received": clean(f.get("received"), 10),
        "revised": clean(f.get("revised"), 10),
        "accepted": clean(f.get("accepted"), 10),
        "published_date": clean(f.get("published_date"), 10),
        "authors": authors,
    }
    try:
        seq = int(f.get("seq", art["seq"]))
        assert 1 <= seq <= 999
        data["seq"] = seq
    except (ValueError, AssertionError):
        errors["seq"] = "Enter the article number."
        data["seq"] = art["seq"]
    for k in ("first_page", "last_page"):
        if data[k] and not PAGE_RE.match(data[k]):
            errors["pages"] = "Pages must be numbers."
    if data["first_page"] and data["last_page"] and PAGE_RE.match(data["first_page"]) and PAGE_RE.match(data["last_page"]) \
            and int(data["last_page"]) < int(data["first_page"]):
        errors["pages"] = "The last page cannot be before the first page."
    for k in ("received", "revised", "accepted", "published_date"):
        if data[k] and not DATE_RE.match(data[k]):
            errors[k] = "Use a full date."
    if data["doi"] and not re.match(r"^(https?://(dx\.)?doi\.org/|doi:\s*)?10\.\d{4,9}/\S+$", data["doi"], re.I):
        errors["doi"] = "This does not look like a DOI, for example 10.1234/abcd.5678."
    return data, errors


@app.route("/publish/articles/<int:art_id>", methods=["GET", "POST"])
@login_required
def article(art_id):
    with db.tx() as con:
        art = get_article(con, art_id)
        iss = get_issue(con, art["issue_id"])
        errors = {}
        if request.method == "POST":
            data, errors = _article_form(art)
            if not errors:
                clash = con.execute("SELECT id FROM articles WHERE issue_id=? AND seq=? AND id<>?",
                                    (art["issue_id"], data["seq"], art_id)).fetchone()
                if clash:
                    errors["seq"] = "Another article in this issue already has number %d." % data["seq"]
            if not errors:
                con.execute("""UPDATE articles SET seq=?, title=?, authors=?, abstract=?, keywords=?, refs=?, first_page=?,
                               last_page=?, doi=?, received=?, revised=?, accepted=?, published_date=?, legacy=0, updated=?
                               WHERE id=?""",
                            (data["seq"], data["title"], json.dumps(data["authors"], ensure_ascii=False), data["abstract"],
                             data["keywords"], data["refs"], data["first_page"], data["last_page"], data["doi"],
                             data["received"], data["revised"], data["accepted"], data["published_date"], now(), art_id))
                saved = True
            else:
                art.update(data)
                saved = False
        else:
            saved = False
    if saved:
        audit("saved article %d" % art_id)
        if request.form.get("then") == "preview":
            return redirect(url_for("article_preview", art_id=art_id))
        flash("Article saved." + (" Publish the issue again to update the live page."
                                  if iss["status"] == "published" else ""), "ok")
        return redirect(url_for("issue", issue_id=iss["id"]))
    if not art["authors"]:
        art["authors"] = [{"name": "", "email": "", "affiliation": "", "corresponding": True}]
    return render_template("article.html", art=art, iss=iss, errors=errors,
                           max_mb=config.MAX_PDF_MB, slug=build.issue_slug(iss))


@app.route("/publish/articles/<int:art_id>/pdf", methods=["POST"])
@login_required
def article_pdf(art_id):
    f = request.files.get("pdf")
    if not f or not f.filename:
        return jsonify(error="Choose a PDF file."), 400
    head = f.stream.read(5)
    f.stream.seek(0)
    if head != b"%PDF-":
        return jsonify(error="This file is not a PDF."), 400
    os.makedirs(os.path.join(config.DATA_DIR, "pdf"), exist_ok=True)
    name = "a%d-%s.pdf" % (art_id, secrets.token_hex(6))
    full = os.path.join(config.DATA_DIR, "pdf", name)
    f.save(full)
    size = os.path.getsize(full)
    with open(full, "rb") as fh:
        fh.seek(max(0, size - 2048))
        if b"%%EOF" not in fh.read():
            os.remove(full)
            return jsonify(error="The PDF looks incomplete. Upload it again."), 400
    with db.tx() as con:
        art = get_article(con, art_id)
        old = art["pdf_file"]
        con.execute("UPDATE articles SET pdf_file=?, pdf_size=?, pdf_name=?, updated=? WHERE id=?",
                    (name, size, clean(os.path.basename(f.filename), 200), now(), art_id))
    if old and old != name:
        try:
            os.remove(os.path.join(config.DATA_DIR, "pdf", old))
        except OSError:
            pass
    audit("uploaded PDF for article %d (%d bytes)" % (art_id, size))
    return jsonify(ok=True, size=size, name=os.path.basename(f.filename))


@app.route("/publish/articles/<int:art_id>/pdf/view")
@login_required
def article_pdf_view(art_id):
    with db.tx() as con:
        art = get_article(con, art_id)
    if not art["pdf_file"]:
        abort(404)
    return send_file(os.path.join(config.DATA_DIR, "pdf", art["pdf_file"]), mimetype="application/pdf")


@app.route("/publish/articles/<int:art_id>/preview")
@login_required
def article_preview(art_id):
    with db.tx() as con:
        art = get_article(con, art_id)
        iss = get_issue(con, art["issue_id"])
    html = build.render_article(iss, art, preview=True)
    html = html.replace('href="/%s"' % build.article_paths(iss, art)["pdf"],
                        'href="%s"' % url_for("article_pdf_view", art_id=art_id))
    return html


@app.route("/publish/articles/<int:art_id>/delete", methods=["POST"])
@login_required
def article_delete(art_id):
    with db.tx() as con:
        art = get_article(con, art_id)
        iss = get_issue(con, art["issue_id"])
        if iss["status"] != "draft":
            abort(400, "Articles of a published issue cannot be deleted here.")
        con.execute("DELETE FROM articles WHERE id=?", (art_id,))
    if art["pdf_file"]:
        try:
            os.remove(os.path.join(config.DATA_DIR, "pdf", art["pdf_file"]))
        except OSError:
            pass
    audit("deleted article %d" % art_id)
    flash("Article removed.", "ok")
    return redirect(url_for("issue", issue_id=iss["id"]))


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
def _err(e):
    code = getattr(e, "code", 400)
    if code == 413:
        text = "The file is larger than %d MB." % config.MAX_PDF_MB
    else:
        text = getattr(e, "description", "Something went wrong.")
    if request.path.endswith("/pdf"):
        return jsonify(error=text), code
    return render_template("message.html", title="Not possible", text=text), code
