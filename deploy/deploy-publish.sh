#!/bin/bash
# Installs Resbee Publish (publisher.resbee.org/publish/) on resbee-web-1. Safe to run again.
set -euo pipefail
B=$(cd "$(dirname "$0")/../publish" && pwd)
W=/var/www/publisher.resbee.org
A=/home/ubuntu/apps/rbpublish
D=/home/ubuntu/data/rbpublish
N=/etc/nginx/sites-available/publisher.resbee.org
PORT=8006
JOURNALS="mr jcmps jnacs"
step(){ echo; echo "== $* =="; }

if ss -ltn | grep -q ":$PORT "; then systemctl is-active --quiet rbpublish || { echo "port $PORT is busy"; exit 1; }; fi

step "1/6 Article page assets"
sudo mkdir -p $W/assets/article/css $W/assets/article/img
SRC=$W/mr/archive/v9i4/
echo "template from: $SRC"
sudo cp ${SRC}css/bootstrap.min.css ${SRC}css/style.css $W/assets/article/css/
sudo cp ${SRC}css/font-awesome.min.css $W/assets/article/css/ 2>/dev/null || sudo cp /var/www/journal.rpinnacle.com/assets/article/css/font-awesome.min.css $W/assets/article/css/
sudo cp ${SRC}img/* $W/assets/article/img/ 2>/dev/null || true
LOGO=$(grep -oE 'src="[^"]*logo[^"]*\.(png|jpg|webp|svg)"' $W/index.php | head -1 | sed -E 's/src="\/?//;s/"$//')
echo "logo: $LOGO"; sudo cp "$W/$LOGO" $W/assets/article/img/resbee-logo.png
sudo cp $W/images/favicon.png $W/assets/article/img/rb-icon.png
sudo cp $B/rpublish/assets/article-extra.css $W/assets/article/css/
sudo chown -R root:www-data $W/assets; sudo find $W/assets -type f -exec chmod 644 {} +
ls $W/assets/article/img | tr '\n' ' '; echo

step "2/6 Let the app write journal pages"
sudo mkdir -p /var/backups/archive/resbee-publisher $W/data
sudo cp -n $W/data/archive.json /var/backups/archive/resbee-publisher/archive.json.before-publish 2>/dev/null || true
sudo tar czf /var/backups/archive/resbee-publisher/journals-before-publish.tgz -C $W $JOURNALS data 2>/dev/null || true
echo "-- Volume 4 Issue 3 to static pages"
sudo python3 "$(dirname "$0")/v4i3-to-static.py" $W
sudo cp $W/data/archive.json /var/backups/archive/resbee-publisher/archive.json.after-v4i3
for j in $JOURNALS; do sudo chown -R ubuntu:www-data $W/$j; done; sudo chown -R ubuntu:www-data $W/data

step "3/6 App"
mkdir -p $A $D
rsync -a --delete --exclude='.venv' --exclude='.env' --exclude='site' --exclude='deploy' $B/ $A/
[ -d $A/.venv ] || python3 -m venv $A/.venv
$A/.venv/bin/pip install -q -r $A/requirements.txt
if [ ! -f $A/.env ]; then
  printf 'RP_SECRET=%s\nRP_DATA_DIR=%s\nRP_SITE_ROOT=%s\nRP_BASE_URL=https://publisher.resbee.org\nRP_COOKIE_SECURE=1\n' "$(openssl rand -hex 32)" "$D" "$W" > $A/.env
  for code in MR JCMPS JNACS; do p=$(echo $code | tr A-Z a-z); v=$(sudo mysql -N resbee_pub_ojs -e "SELECT s.setting_value FROM journal_settings s JOIN journals j ON j.journal_id=s.journal_id WHERE j.path='$p' AND s.setting_name IN ('onlineIssn','printIssn') AND s.setting_value<>'' ORDER BY s.setting_name='onlineIssn' DESC LIMIT 1" 2>/dev/null); [ -n "$v" ] && echo "RP_ISSN_$code=$v" >> $A/.env; done
fi
chmod 600 $A/.env
sudo cp "$(dirname "$0")/rbpublish.service" /etc/systemd/system/rbpublish.service
sudo systemctl daemon-reload; sudo systemctl enable --now rbpublish >/dev/null 2>&1; sudo systemctl restart rbpublish

step "4/6 Import the existing issues"
set -a; . $A/.env; set +a
cd $A
if [ "$(.venv/bin/python -c 'from rpublish import db;db.init();c=db.connect();print(c.execute("select count(*) from issues").fetchone()[0])')" = "0" ]; then
  .venv/bin/python -m rpublish.cli import-legacy $W | grep -v ' | ' || true
fi
.venv/bin/python -c 'from rpublish import db;c=db.connect();print("issues:",c.execute("select journal,count(*) from issues group by journal").fetchall(),"articles:",c.execute("select count(*) from articles").fetchone()[0],"missing pdf:",c.execute("select count(*) from articles where pdf_file=\"\"").fetchone()[0])'
cd - >/dev/null
python3 - $W/data/archive.json /var/backups/archive/resbee-publisher/archive.json.before-publish <<'PY'
import json,sys
def cnt(p):
    try: d=json.load(open(p))
    except Exception: return "-"
    return {k:(len(v),sum(len(i["articles"]) for i in v)) for k,v in d.items()}
print("archive now   :",cnt(sys.argv[1])); print("archive before:",cnt(sys.argv[2]))
PY

step "5/6 Web server"
sudo cp $N /root/rb-nginx.bak-publish
if ! sudo grep -q 'location ^~ /publish/' $N; then
  sudo python3 - $N <<'PY'
import sys
p=sys.argv[1]; s=open(p).read()
blk="    location ^~ /publish/ { proxy_pass http://127.0.0.1:8006; proxy_set_header Host $host; proxy_set_header X-Real-IP $remote_addr; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header X-Forwarded-Proto $scheme; proxy_read_timeout 120s; client_max_body_size 60m; }\n"
k="location = /mail.php { return 410; }"
n=0; out=[]; i=0
while True:
    j=s.find(k,i)
    if j<0: out.append(s[i:]); break
    e=s.index("\n",j)+1; out.append(s[i:e]+blk); i=e; n+=1
open(p,"w").write("".join(out)); print("publish block added to",n,"server blocks")
PY
fi
sudo nginx -t && sudo systemctl reload nginx

echo "-- backups"
if sudo grep -q tpublish /usr/local/bin/site-backup.sh && ! sudo grep -q rbpublish /usr/local/bin/site-backup.sh; then
  sudo cp -n /usr/local/bin/site-backup.sh /usr/local/bin/site-backup.sh.bak-rbpublish
  sudo grep tpublish /usr/local/bin/site-backup.sh | sed 's/tpublish/rbpublish/g; s/tekigate/resbee-publisher/g' | sudo tee -a /usr/local/bin/site-backup.sh
fi
sudo grep -n "rbpublish" /usr/local/bin/site-backup.sh || echo "(no publish backup line found: add $D to backups)"

step "6/6 Checks"
sleep 4
H=publisher.resbee.org
for u in /publish/login /publish/ /publish/static/admin.css /mr/archive/v9i4/a1.html /mr/archive/v9i4/a1/p1.pdf /mr/archive/v4i3/a1.html /mr/archive/v4i3/a1/p1.pdf /assets/article/img/resbee-logo.png /assets/article/css/article-extra.css /Multimedia-research-free-international-journal.php /admin/index.php/mr; do
  printf "%-50s %s\n" "$u" "$(curl -s -o /dev/null -w '%{http_code} %{size_download}b' --resolve $H:443:127.0.0.1 https://$H$u)"; done
for n in 1 2 3; do printf "archive list journal %s: %.160s\n" $n "$(curl -s --resolve $H:443:127.0.0.1 -d "journal=$n&pagtyp=archive" https://$H/archiveList.php)"; done
python3 - $W/data/archive.json /var/backups/archive/resbee-publisher/archive.json.after-v4i3 <<'PY'
import json,sys,re
n=lambda s: re.sub(r"\s+"," ",s).strip()
a=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); diffs=0
for k in b:
    ia={i["id"]:i for i in a.get(k,[])}
    for i in b[k]:
        x=ia.get(i["id"])
        if not x or n(x["title"])!=n(i["title"]): print("ISSUE DIFF",k,i["id"],i["title"],"->",x and x["title"]); diffs+=1; continue
        xa={y["path"]:y for y in x["articles"]}
        for art in i["articles"]:
            y=xa.get(art["path"])
            if not y: print("MISSING",art["path"]); diffs+=1
            elif n(y["title"])!=n(art["title"]) or n(y["author"])!=n(art["author"]): print("CHANGED",art["path"],"|",n(art["title"])[:50],"|",n(art["author"])[:40],"=>",n(y["title"])[:50],"|",n(y["author"])[:40]); diffs+=1
        if [y["path"] for y in x["articles"]]!=[y["path"] for y in i["articles"]]: print("ORDER/EXTRA",k,i["id"]); diffs+=1
print("listing differences:",diffs)
PY
systemctl is-active rbpublish spublish tpublish cpublish rpublish nginx | paste -sd' '
echo RBPUBLISH-DONE
