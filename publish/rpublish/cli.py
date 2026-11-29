"""Admin commands, run on the server:
  python -m rpublish.cli add-user EMAIL        prints a one-time password link (valid 24 hours)
  python -m rpublish.cli import-legacy FOLDER  imports the old article pages and PDFs
  python -m rpublish.cli dry-import FOLDER     shows what would be imported
  python -m rpublish.cli rebuild-index         rewrites data/archive.json
"""
import hashlib
import secrets
import sys
import time

from . import build, config, db, legacy


def add_user(email):
    email = email.strip().lower()
    token = secrets.token_urlsafe(32)
    with db.tx() as con:
        row = con.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        h = hashlib.sha256(token.encode()).hexdigest()
        exp = int(time.time()) + 24 * 3600
        if row:
            con.execute("UPDATE users SET setup_hash=?, setup_expires=? WHERE id=?", (h, exp, row["id"]))
        else:
            con.execute("INSERT INTO users(email, setup_hash, setup_expires, created) VALUES(?,?,?,?)",
                        (email, h, exp, int(time.time())))
    print("%s/publish/setup/%s" % (config.BASE_URL, token))


def main(argv):
    db.init()
    if len(argv) >= 2 and argv[0] == "add-user":
        add_user(argv[1])
    elif len(argv) >= 2 and argv[0] in ("import-legacy", "dry-import"):
        for line in legacy.import_site(argv[1], dry=argv[0] == "dry-import"):
            print(line)
        if argv[0] == "import-legacy":
            build.write_archive_index()
    elif argv and argv[0] == "rebuild-index":
        build.write_archive_index()
        print("archive.json written")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
