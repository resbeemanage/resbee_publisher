#!/bin/bash
# Clean rebuild of publisher.resbee.org (static site + OJS 3.3 under /admin) on resbee-web-1. Safe to run again. DNS not touched.
# Based on the journal.tekigate.com deploy (same site template).
set -uo pipefail
B=$(cd "$(dirname "$0")" && pwd)
J=/home/ubuntu/rbstage/site/publisher
DUMP=$(ls /home/ubuntu/rbstage/db/resbeeor_journaldb-*.sql.gz | tail -1)
W=/var/www/publisher.resbee.org
FILES=/var/lib/ojs/resbee-publisher
KEEP=/var/backups/archive/resbee-publisher
OJS=3.3.0-17
DB=resbee_pub_ojs
RO=resbee_pub_ro
LOG=/home/ubuntu/rbstage/deploy-publisher-$(date +%F-%H%M).log
exec > >(tee -a "$LOG") 2>&1
step(){ echo; echo "== $* =="; }

step "1/10 Fresh official OJS $OJS"
cd /tmp
[ -s ojs-$OJS.tar.gz ] || curl -fsSL -o ojs-$OJS.tar.gz https://pkp.sfu.ca/ojs/download/ojs-$OJS.tar.gz
rm -rf /tmp/ojs-new && mkdir /tmp/ojs-new && tar xzf ojs-$OJS.tar.gz -C /tmp/ojs-new --strip-components=1
echo "fresh: $(grep -o '<release>[^<]*' /tmp/ojs-new/dbscripts/xml/version.xml), old: $(grep -o '<release>[^<]*' $J/admin/dbscripts/xml/version.xml)"
( cd $J/admin/plugins && find . -mindepth 2 -maxdepth 2 -type d | sort ) > /tmp/p-old
( cd /tmp/ojs-new/plugins && find . -mindepth 2 -maxdepth 2 -type d | sort ) > /tmp/p-new
echo "plugins only in old install (not copied): $(comm -23 /tmp/p-old /tmp/p-new | xargs)"
cd ~

step "2/10 Clean copy of the site"
sudo mkdir -p $W $FILES $KEEP
sudo rsync -a --delete \
  --exclude='/admin/' --exclude='/journal/' --exclude='/sql/' --exclude='/site-old/' --exclude='/php/' --exclude='/cgi-bin/' --exclude='/jnacs-old/' \
  --exclude='/uploads/' --exclude='/assets/article/' --exclude='/data/' --exclude='/imgs/*.php' \
  --exclude='.htaccess' --exclude='.git*' --exclude='error_log' --exclude='README.md' --exclude='*.bak-*' \
  --exclude='*.phpa' --exclude='*.pht' --exclude='*.phtml' --exclude='*.phar' --exclude='*.php[0-9]' --exclude='*.shtml' --exclude='*.aspx' \
  --exclude='*.disabled-*' --exclude='*.infected-*' \
  --exclude='/test.php' --exclude='/check.php' --exclude='/sql_query.php' --exclude='/article1.php' --exclude='/phpinfo-test.php' \
  --exclude='/journal.php' --exclude='/journal1.php' --exclude='/index2.php' --exclude='/index1.html' --exclude='/index2.html' --exclude='/archiveList6.php' \
  --exclude='/Journal-publishing-service1.php' --exclude='/about.php' --exclude='/admin.php' --exclude='/send.php' \
  --exclude='/mail.php' --exclude='/archiveList.php' --exclude='/dbcon.php' --exclude='/vendor/' \
  $J/ $W/
echo "php removed from sub-folders:"; sudo find $W -mindepth 2 -name '*.php' -print -delete | sed "s#$W/#  #"
sudo rsync -a /tmp/ojs-new/ $W/admin/
sudo rsync -a --exclude='*.php*' --exclude='*.pht*' --exclude='*.phar' --exclude='.htaccess' --exclude='*.shtml' $J/admin/public/ $W/admin/public/
sudo cp $J/admin/config.inc.php $W/admin/config.inc.php
sudo cp $B/../archiveList.php $W/archiveList.php
sudo sed -i "s/\$journal    =   \$_GET\['journal'\];/\$journal    =   preg_replace('\/[^A-Za-z0-9_-]\/', '', (string)\$_GET['journal']);/" $W/Journal-publishing-service.php
echo "Journal-publishing-service sanitised: $(grep -c "preg_replace('/\[^A-Za-z0-9_-\]/'" $W/Journal-publishing-service.php)"
sudo rsync -a --delete --exclude='*.php*' --exclude='*.pht*' --exclude='*.phar' --exclude='.htaccess' --exclude='*.shtml' --exclude='*.aspx' --exclude='*.inc' \
  --exclude='/usageStats/' --exclude='/scheduledTaskLogs/' --exclude='/temp/' $J/journal/ $FILES/
sudo mkdir -p $FILES/usageStats $FILES/scheduledTaskLogs $FILES/temp
echo "old uploads kept outside the web root (documents only):"
sudo rsync -a --include='*/' --include='*.pdf' --include='*.PDF' --include='*.doc' --include='*.docx' --include='*.DOC' --include='*.DOCX' --exclude='*' $J/uploads/ $KEEP/uploads/
[ -d $J/assets/article ] && sudo rsync -a --include='*/' --include='*.pdf' --include='*.doc' --include='*.docx' --exclude='*' $J/assets/article/ $KEEP/assets-article/
sudo du -sh $KEEP
echo "top-level php kept: $(ls $W/*.php | xargs -n1 basename | xargs)"
echo "php outside top level and admin/: $(sudo find $W -mindepth 2 -name '*.php' -not -path "$W/admin/*" | wc -l)"
echo "php-like files in OJS store: $(sudo find $FILES -iname '*.ph*' -o -iname '*.shtml' | wc -l)"
echo "UPDATE/INSERT/DELETE left in kept site pages: $(grep -liE '(UPDATE|INSERT INTO|DELETE FROM)[^;]{0,40}(journal|setting|users)' $W/*.php | xargs)"

step "3/10 Database"
DBP=$(openssl rand -hex 24); ROP=$(openssl rand -hex 24)
sudo mysql -e "CREATE DATABASE IF NOT EXISTS $DB CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
 CREATE USER IF NOT EXISTS '$DB'@'localhost' IDENTIFIED BY '$DBP'; ALTER USER '$DB'@'localhost' IDENTIFIED BY '$DBP';
 GRANT ALL PRIVILEGES ON $DB.* TO '$DB'@'localhost';
 CREATE USER IF NOT EXISTS '$RO'@'localhost' IDENTIFIED BY '$ROP'; ALTER USER '$RO'@'localhost' IDENTIFIED BY '$ROP';
 GRANT SELECT ON $DB.* TO '$RO'@'localhost'; FLUSH PRIVILEGES;"
if [ "$(sudo mysql -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$DB'")" = "0" ]; then
  zcat $DUMP | sed -E 's/DEFINER=`[^`]+`@`[^`]+`//g' | sudo mysql $DB
fi
echo "tables: $(sudo mysql -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$DB'"), submissions: $(sudo mysql -N $DB -e 'SELECT COUNT(*) FROM submissions'), users: $(sudo mysql -N $DB -e 'SELECT COUNT(*) FROM users'), journals: $(sudo mysql -N $DB -e 'SELECT GROUP_CONCAT(path) FROM journals'), db version: $(sudo mysql -N $DB -e "SELECT CONCAT(major,'.',minor,'.',revision,'-',build) FROM versions WHERE product='ojs2' AND current=1")"

step "4/10 Point OJS and the site at the new database"
sudo python3 - "$W/admin/config.inc.php" "$DBP" "$FILES" "$DB" <<'PY'
import re, sys
p, pw, files, db = sys.argv[1:5]
s = open(p).read()
out, sect = [], ""
for line in s.split("\n"):
    m = re.match(r"^\[(\w+)\]", line)
    if m: sect = m.group(1)
    def setv(k, v):
        return re.sub(r"^(\s*%s\s*=).*$" % k, lambda mm: mm.group(1) + " " + v, line)
    if sect == "database":
        if re.match(r"^\s*host\s*=", line): line = setv("host", "localhost")
        elif re.match(r"^\s*username\s*=", line): line = setv("username", db)
        elif re.match(r"^\s*password\s*=", line): line = setv("password", '"%s"' % pw)
        elif re.match(r"^\s*name\s*=", line): line = setv("name", db)
    elif sect == "general" and re.match(r"^\s*base_url\s*=", line): line = setv("base_url", '"https://test-publisher.resbee.org/admin"')
    elif sect == "general" and re.match(r"^\s*installed\s*=", line): line = setv("installed", "On")
    elif sect == "files" and re.match(r"^\s*files_dir\s*=", line): line = setv("files_dir", '"%s"' % files)
    out.append(line)
open(p, "w").write("\n".join(out))
PY
cat <<PHP | sudo tee $W/dbcon.php >/dev/null
<?php
mysqli_report(MYSQLI_REPORT_OFF);
\$con = mysqli_connect('localhost', '$RO', '$ROP', '$DB');
if (!\$con) { http_response_code(500); exit('Database unavailable'); }
mysqli_set_charset(\$con, 'utf8mb4');
\$__h = (isset(\$_SERVER['HTTP_HOST']) && \$_SERVER['HTTP_HOST'] === 'test-publisher.resbee.org') ? 'test-publisher.resbee.org' : 'publisher.resbee.org';
\$baseurl = "https://\$__h/admin";
\$journal_url = "https://\$__h/journal";
PHP
sudo grep -nE '^\s*(host|username|name|base_url|files_dir|installed)\s*=' $W/admin/config.inc.php | head -8
echo "mail settings in OJS config: $(sudo grep -E '^\s*(smtp|smtp_server|smtp_port|smtp_auth|default_envelope_sender|force_default_envelope_sender)\s*=' $W/admin/config.inc.php | sed -E 's/(password\s*=).*/\1***/' | xargs)"

step "5/10 Owners and permissions"
sudo chown -R root:www-data $W
sudo find $W -type d -exec chmod 755 {} +; sudo find $W -type f -exec chmod 644 {} +
sudo chmod 640 $W/admin/config.inc.php $W/dbcon.php
sudo mkdir -p $W/admin/cache/t_cache $W/admin/cache/t_config $W/admin/cache/t_compile $W/admin/cache/_db
sudo chown -R www-data:www-data $W/admin/cache $W/admin/public $FILES

step "6/10 OJS database upgrade 3.3.0.2 -> $OJS"
cd $W/admin && sudo -u www-data php8.1 tools/upgrade.php check 2>&1 | tail -4
sudo -u www-data php8.1 tools/upgrade.php upgrade 2>&1 | tail -6
cd ~
echo "db version now: $(sudo mysql -N $DB -e "SELECT CONCAT(major,'.',minor,'.',revision,'-',build) FROM versions WHERE product='ojs2' AND current=1")"

step "7/10 Archive list data"
rm -rf /tmp/pbx && mkdir /tmp/pbx && cp $J/archiveList.php /tmp/pbx/ && cp $B/mk-archive.php /tmp/pbx/
printf '<?php\nmysqli_report(MYSQLI_REPORT_OFF);\n$con = mysqli_connect("localhost", "%s", "%s", "%s");\nmysqli_set_charset($con, "utf8mb4");\n$baseurl = "x"; $journal_url = "/nonexistent";\n' "$RO" "$ROP" "$DB" > /tmp/pbx/dbcon.php
sudo mkdir -p $W/data
( cd /tmp/pbx && php8.1 mk-archive.php /tmp/pbx/archive.json )
sudo cp /tmp/pbx/archive.json $W/data/archive.json; sudo chown root:www-data $W/data/archive.json; sudo chmod 644 $W/data/archive.json
rm -rf /tmp/pbx
unset DBP ROP

step "8/10 Web server"
sudo cp $B/nginx-publisher-resbee.conf /etc/nginx/sites-available/publisher.resbee.org
sudo ln -sf /etc/nginx/sites-available/publisher.resbee.org /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

step "9/10 Checks (served locally, DNS not changed)"
H=test-publisher.resbee.org
t(){ printf "%-66s %s\n" "$2" "$(curl -s -o /dev/null -w '%{http_code} %{size_download}b %{redirect_url}' -H "Host: $1" "http://127.0.0.1$2")"; }
for p in / /aims.php /editorial-board.php /indexing.php /instruction-for-authors.php /contact.php /contactus.php \
  /Multimedia-research-free-international-journal.php /Electrical-international-journal.php /Networking-international-journal.php \
  /mr.php /jcmpsc.php /jncs.php "/Journal-publishing-service.php?journal=mr" "/article.php?id=1" \
  /admin/index.php/mr /admin/index.php/jcmps /admin/index.php/jnacs /admin/index.php/mr/login /admin/index.php/jnacs/issue/archive \
  /admin/config.inc.php /dbcon.php /mail.php /send.php /sql_query.php /journal/journals/ /uploads/ /phpinfo-test.php; do t $H "$p"; done
for d in mr jcmps jnacs; do P=$(cd $W && find $d -name '*.pdf' 2>/dev/null | head -1); [ -n "$P" ] && t $H "/$P"; A=$(cd $W && find $d -name '*.html' 2>/dev/null | head -1); [ -n "$A" ] && t $H "/$A"; done
for j in 1 2 3; do printf "archive list journal %s: %.200s\n" $j "$(curl -s -H "Host: $H" -d "journal=$j&pagtyp=archive" http://127.0.0.1/archiveList.php)"; done
printf "injection test: %s\n" "$(curl -s -H "Host: $H" --data-urlencode "journal=1' OR '1'='1" -d 'pagtyp=archive' http://127.0.0.1/archiveList.php)"
printf "journal param injection: %s\n" "$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $H" "http://127.0.0.1/Journal-publishing-service.php?journal=mr%27%20OR%20%271%27=%271")"
echo "broken internal links on home + 3 journal pages:"
for pg in / /Multimedia-research-free-international-journal.php /Electrical-international-journal.php /Networking-international-journal.php; do
  curl -s -H "Host: $H" "http://127.0.0.1$pg" | grep -oE '(href|src)="[^"#]+"' | sed -E 's/^(href|src)="//;s/"$//' | grep -vE '^(https?:|//|mailto:|tel:|javascript:)' | sort -u | while read -r u; do
    case "$u" in /*) v="$u";; *) v="/$u";; esac
    c=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $H" "http://127.0.0.1$v"); [ "$c" = 200 ] || echo "  $pg -> $v $c"
  done
done

step "10/10 Malware scan of the new copy"
sudo clamscan -r -i --no-summary $W $FILES 2>/dev/null | head -10; echo "clam exit: $?"
echo "yara (outside OJS core):"; sudo yara -r ~/pmf/data/php.yar $W 2>/dev/null | grep -v " $W/admin/" | awk '{print $1, $2}' | sed "s#$W/##" | head -20
echo "shell patterns (whole site + files):"
sudo grep -rlsE 'eval\s*\(\s*(base64_decode|gzinflate|str_rot13|\$_)|FilesMan|shell_exec\s*\(\s*\$_|\$O0O|L66Rgr|51la|IDBTE4M' $W $FILES | grep -v '/lib/pkp/lib/vendor/' | sed 's#^#  #' | head -10
echo "files in web root by type:"; sudo find $W -type f -not -path "$W/admin/*" | sed -E 's/.*\.([A-Za-z0-9]{1,5})$/\1/;t;s/.*/(none)/' | tr A-Z a-z | sort | uniq -c | sort -rn | head -12
echo "sizes: site $(sudo du -sh $W | cut -f1), files $(sudo du -sh $FILES | cut -f1)"
echo "log: $LOG"
echo DEPLOY-DONE
