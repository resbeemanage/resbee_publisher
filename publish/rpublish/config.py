"""Settings for the Resbee Publish admin. Values come from the environment (.env on the server)."""
import os

BASE_URL = os.environ.get("RP_BASE_URL", "https://publisher.resbee.org").rstrip("/")
DATA_DIR = os.environ.get("RP_DATA_DIR", "/home/ubuntu/data/rbpublish")
SITE_ROOT = os.environ.get("RP_SITE_ROOT", "/var/www/publisher.resbee.org")
SECRET_KEY = os.environ.get("RP_SECRET", "")
COOKIE_SECURE = os.environ.get("RP_COOKIE_SECURE", "1") == "1"
MAX_PDF_MB = int(os.environ.get("RP_MAX_PDF_MB", "50"))
PUBLISHER = "Resbee Publishers"
DEFAULT_JOURNAL = "mr"


def _j(jid, key, code, name):
    return key, {"id": jid, "code": code, "name": name,
                 "issn": os.environ.get("RP_ISSN_" + code, "")}


# "id" is the journal number used by archiveList.php and data/archive.json on the public site.
JOURNALS = dict([
    _j(1, "mr", "MR", "Multimedia Research"),
    _j(2, "jcmps", "JCMPS", "Journal of Computational Mechanics, Power System and Control"),
    _j(3, "jnacs", "JNACS", "Journal of Networking and Communication Systems"),
])

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
