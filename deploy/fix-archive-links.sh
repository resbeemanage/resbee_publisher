#!/bin/bash
# Run after deploy.sh: point archive article links at the .html pages
# (the old .php copies are removed by deploy.sh).
W=/var/www/publisher.resbee.org; cd $W || exit 1
grep -rlE 'https://publisher\.resbee\.org/(mr|jcmps|jnacs)/archive/[^"]+\.php' mr jcmps jnacs --include=*.html |
  xargs -r sudo sed -i -E 's#(https://publisher\.resbee\.org/(mr|jcmps|jnacs)/archive/[^"]+)\.php#\1.html#g'
