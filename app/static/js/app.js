/*
 * FormRelay 管理画面のスクリプト
 * JavaScript が無効でも主な操作はできるように作っています（これは使い勝手を良くするためのもの）。
 */
(function () {
  'use strict';
  document.documentElement.classList.remove('no-js');

  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  // --- スマホのメニュー ------------------------------------------------------
  $all('[data-nav-toggle]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var open = document.body.classList.toggle('nav-open');
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  });
  $all('.backdrop').forEach(function (el) {
    el.addEventListener('click', function () { document.body.classList.remove('nav-open'); });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { document.body.classList.remove('nav-open'); }
  });

  // --- 確認ダイアログ（data-confirm） -----------------------------------------
  document.addEventListener('submit', function (e) {
    var form = e.target;
    var submitter = e.submitter;
    var msg = (submitter && submitter.getAttribute('data-confirm')) || form.getAttribute('data-confirm');
    if (msg && !window.confirm(msg)) {
      e.preventDefault();
      return;
    }
    // 二重送信を防ぐ
    if (!e.defaultPrevented && !form.hasAttribute('data-allow-resubmit')) {
      setTimeout(function () {
        $all('button[type="submit"], button:not([type])', form).forEach(function (b) { b.disabled = true; });
      }, 0);
    }
  });
  $all('a[data-confirm]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      if (!window.confirm(a.getAttribute('data-confirm'))) { e.preventDefault(); }
    });
  });

  // --- 選択すると送信（data-autosubmit） --------------------------------------
  $all('[data-autosubmit]').forEach(function (el) {
    el.addEventListener('change', function () { el.form && el.form.submit(); });
  });

  // --- 一覧の一括選択 --------------------------------------------------------
  var bulk = document.querySelector('[data-bulk]');
  if (bulk) {
    var formId = bulk.getAttribute('data-bulk');
    var boxes = $all('input[type="checkbox"][form="' + formId + '"]');
    var all = document.querySelector('[data-check-all]');
    var counter = bulk.querySelector('[data-count]');
    var update = function () {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      bulk.classList.toggle('show', n > 0);
      if (counter) { counter.textContent = n + ' 件を選択中'; }
      if (all) {
        all.checked = n > 0 && n === boxes.length;
        all.indeterminate = n > 0 && n < boxes.length;
      }
    };
    boxes.forEach(function (b) { b.addEventListener('change', update); });
    if (all) {
      all.addEventListener('change', function () {
        boxes.forEach(function (b) { b.checked = all.checked; });
        update();
      });
    }
    $all('[data-clear-selection]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        boxes.forEach(function (b) { b.checked = false; });
        update();
      });
    });
    update();
  }

  // --- コピー（data-copy="要素のid"） ------------------------------------------
  $all('[data-copy]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var target = document.getElementById(btn.getAttribute('data-copy'));
      if (!target) { return; }
      var text = 'value' in target && target.tagName !== 'PRE' ? target.value : target.textContent;
      var done = function () {
        var label = btn.querySelector('[data-copy-label]');
        if (!label) { return; }
        var original = label.textContent;
        label.textContent = 'コピーしました';
        setTimeout(function () { label.textContent = original; }, 1600);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done);
      } else {
        var ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); done(); } catch (err) { /* 何もしない */ }
        document.body.removeChild(ta);
      }
    });
  });

  // --- お知らせを自動で閉じる ------------------------------------------------
  $all('[data-dismiss]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var el = btn.closest('.alert');
      if (el) { el.remove(); }
    });
  });
  $all('.toast.alert-success').forEach(function (el) {
    setTimeout(function () { el.remove(); }, 5000);
  });
})();
