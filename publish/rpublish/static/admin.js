(function () {
  'use strict';

  // Busy state for every submit button: shows a spinner and stops double clicks.
  document.addEventListener('submit', function (e) {
    var form = e.target;
    var msg = form.getAttribute('data-confirm');
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    if (form.id === 'artForm') renumberAuthors();
    var btn = e.submitter || form.querySelector('button[type=submit]');
    if (btn) {
      if (btn.name) {
        var h = document.createElement('input');
        h.type = 'hidden'; h.name = btn.name; h.value = btn.value; form.appendChild(h);
      }
      setBusy(btn, btn.getAttribute('data-busy') || 'Working…');
      form.querySelectorAll('button[type=submit]').forEach(function (b) { b.disabled = true; });
    }
  });

  function setBusy(btn, text) {
    btn.dataset.label = btn.textContent;
    btn.classList.add('busy');
    btn.setAttribute('aria-busy', 'true');
    btn.textContent = text;
  }
  function clearBusy(btn) {
    btn.classList.remove('busy');
    btn.removeAttribute('aria-busy');
    if (btn.dataset.label) btn.textContent = btn.dataset.label;
    btn.disabled = false;
  }
  function showProgress(box, pct, text) {
    box.hidden = false;
    var bar = box.querySelector('.bar');
    bar.setAttribute('aria-valuenow', String(pct));
    bar.querySelector('span').style.width = pct + '%';
    box.querySelector('.ptext').textContent = text;
  }

  // Authors: add, remove, renumber.
  function renumberAuthors() {
    document.querySelectorAll('#authors .author').forEach(function (el, i) {
      el.querySelector('.n').textContent = String(i + 1);
      var cb = el.querySelector('input[name=a_corr]');
      if (cb) cb.value = String(i);
    });
  }
  var add = document.getElementById('addAuthor');
  if (add) {
    add.addEventListener('click', function () {
      var tpl = document.getElementById('authorTpl');
      var node = tpl.content.firstElementChild.cloneNode(true);
      document.getElementById('authors').appendChild(node);
      renumberAuthors();
      node.querySelector('input[name=a_name]').focus();
    });
    document.getElementById('authors').addEventListener('click', function (e) {
      if (!e.target.classList.contains('rm-author')) return;
      var all = document.querySelectorAll('#authors .author');
      var el = e.target.closest('.author');
      if (all.length === 1) { el.querySelectorAll('input').forEach(function (i) { if (i.type === 'checkbox') i.checked = true; else i.value = ''; }); return; }
      el.remove();
      renumberAuthors();
      add.focus();
    });
  }

  // Reference counter.
  var refs = document.getElementById('refs');
  if (refs) {
    var out = document.getElementById('refCount');
    var count = function () {
      var n = refs.value.split('\n').filter(function (l) { return l.trim(); }).length;
      out.textContent = n + (n === 1 ? ' reference' : ' references');
    };
    refs.addEventListener('input', count); count();
  }

  // PDF upload with real percentage.
  var up = document.getElementById('upload');
  if (up) {
    var input = document.getElementById('pdf');
    var box = document.getElementById('upProgress');
    input.addEventListener('change', function () {
      var file = input.files[0];
      if (!file) return;
      var max = parseInt(up.dataset.max, 10) * 1048576;
      if (!/\.pdf$/i.test(file.name)) { showProgress(box, 0, 'This file is not a PDF.'); box.classList.add('bad'); return; }
      if (file.size > max) { showProgress(box, 0, 'The file is larger than ' + up.dataset.max + ' MB.'); box.classList.add('bad'); return; }
      box.classList.remove('bad');
      var fd = new FormData(); fd.append('pdf', file);
      var xhr = new XMLHttpRequest();
      xhr.open('POST', up.dataset.url);
      xhr.setRequestHeader('X-CSRF', up.dataset.csrf);
      xhr.upload.onprogress = function (ev) {
        if (ev.lengthComputable) {
          var p = Math.round(ev.loaded * 100 / ev.total);
          showProgress(box, Math.min(p, 99), 'Uploading ' + file.name + ': ' + p + '%');
        }
      };
      xhr.onload = function () {
        var res = {};
        try { res = JSON.parse(xhr.responseText); } catch (e) {}
        if (xhr.status === 200 && res.ok) {
          showProgress(box, 100, 'Uploaded ' + file.name + ' (100%).');
          document.getElementById('pdfCurrent').textContent = 'Current file: ' + file.name + ' (' + (file.size / 1048576).toFixed(1) + ' MB)';
        } else {
          box.classList.add('bad');
          showProgress(box, 0, res.error || 'Upload failed. Try again.');
        }
      };
      xhr.onerror = function () { box.classList.add('bad'); showProgress(box, 0, 'Upload failed. Check the connection and try again.'); };
      showProgress(box, 0, 'Uploading ' + file.name + ': 0%');
      xhr.send(fd);
    });
  }

  // Publish with real percentage from the server.
  var pub = document.getElementById('publishBtn');
  if (pub) {
    pub.addEventListener('click', function () {
      if (pub.disabled) return;
      var box = document.getElementById('pubProgress');
      setBusy(pub, 'Publishing…'); pub.disabled = true;
      showProgress(box, 0, 'Publishing: 0%');
      fetch(pub.dataset.url, { method: 'POST', headers: { 'X-CSRF': pub.dataset.csrf }, credentials: 'same-origin' })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          var poll = function () {
            fetch(pub.dataset.job.replace('JOB', d.job), { credentials: 'same-origin' })
              .then(function (r) { return r.json(); })
              .then(function (s) {
                if (s.state === 'done') { showProgress(box, 100, 'Published (100%). Reloading…'); setTimeout(function () { location.reload(); }, 900); }
                else if (s.state === 'error') { box.classList.add('bad'); showProgress(box, 0, s.message); clearBusy(pub); }
                else { showProgress(box, s.percent, 'Publishing: ' + s.percent + '%'); setTimeout(poll, 400); }
              });
          };
          poll();
        })
        .catch(function () { box.classList.add('bad'); showProgress(box, 0, 'Publishing failed. Try again.'); clearBusy(pub); });
    });
  }

  var eb = document.getElementById('errbox');
  if (eb) eb.focus();
})();
