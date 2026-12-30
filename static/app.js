/* app.js — minimal global helpers */

/* ── Shared API failure handling ──────────────────────────────────────────────
 * Every /api/* route returns 401 JSON when the session expires and 402 JSON
 * when the licence lapses. None of the stream readers checked resp.ok, so both
 * cases produced a silently empty reply, a progress bar stuck forever, or a
 * "BUILD FAILED" with an empty log — with no way for the user to know why.
 *
 * ebFetch is the default for JSON calls: non-2xx throws with .status set, so
 * a 402 cannot render as an empty vault / empty scan / "no tunnel". New fetch
 * sites should use ebFetch (JSON) or ebCheck (streams), not raw fetch.
 */
window.ebReason = function (body) {
  if (!body || typeof body !== 'object') return null;
  if (typeof body.reason === 'string' && body.reason.trim()) return body.reason.trim();
  const d = body.detail;
  if (typeof d === 'string' && d.trim() && d !== 'license required') return d.trim();
  if (d && typeof d === 'object') {
    if (typeof d.reason === 'string' && d.reason.trim()) return d.reason.trim();
    if (typeof d.message === 'string' && d.message.trim()) return d.message.trim();
  }
  if (typeof body.error === 'string' && body.error.trim()) return body.error.trim();
  if (typeof body.message === 'string' && body.message.trim()) return body.message.trim();
  return null;
};

window.ebApiError = function (resp, body) {
  if (resp.ok) return null;
  if (resp.status === 401) return 'Your session expired. Reload the page and log in again.';
  if (resp.status === 402) {
    // 402 is every blocking licence state, not only an ended trial.
    // unverifiable (key on disk, cryptography missing) used to be mapped
    // to "your trial has ended" and told a paying customer to pay again.
    const reason = window.ebReason(body);
    const tail = ' Your memories are still on this machine. Visit the License page.';
    if (reason) return reason + tail;
    return 'This install is not currently entitled to run.' + tail;
  }
  if (resp.status === 404) return 'That endpoint is missing — the app may need updating.';
  return `The server returned an error (HTTP ${resp.status}).`;
};

window.ebCheck = function (resp, body) {
  const msg = window.ebApiError(resp, body);
  if (msg) {
    const err = new Error(msg);
    err.status = resp.status;
    err.body = body || null;
    throw err;
  }
  return resp;
};

// The open chats this browser holds. Each page sends its copy along with the next message, so forgetting the saved chats
// means forgetting these too. Only the turns themselves (always a list): that an AI ended a conversation is kept.
window.ebChatCopies = function () {
  const out = [];
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k !== 'eb_room_history' && !k.startsWith('kin_chat_') && !k.startsWith('eb_home_')) continue;
      try { const v = JSON.parse(localStorage.getItem(k)); if (Array.isArray(v) && v.length) out.push(k); } catch (e) {}
    }
  } catch (e) {}
  return out;
};
window.ebForgetChatCopies = function () {
  const keys = ebChatCopies();
  keys.forEach(k => localStorage.removeItem(k));
  try { localStorage.setItem('eb_chats_forgotten', String(Date.now())); } catch (e) {}     // tells the other open tabs
  return keys.length;
};
window.addEventListener('storage', function (e) {
  if (e.key === 'eb_chats_forgotten' && document.querySelector('#chat-log, #room-log, #home')) {
    location.reload();
  }
});

window.ebFetch = async function (url, opts) {
  const r = await fetch(url, opts);
  const ct = r.headers.get('content-type') || '';
  const isJson = ct.indexOf('application/json') !== -1;
  let body = null;
  if (isJson) {
    body = await r.json().catch(() => null);
  }
  window.ebCheck(r, body);
  return isJson ? body : r;
};

// Auto-refresh dashboard cluster status every 60 seconds
if (document.querySelector('.dashboard')) {
  setInterval(async () => {
    try {
      const data = await ebFetch('/api/cluster');
      for (const node of data.nodes) {
        const cards = document.querySelectorAll('.node-card');
        for (const card of cards) {
          if (card.querySelector('.node-name')?.textContent === node.name) {
            card.classList.toggle('node-up',   node.up);
            card.classList.toggle('node-down', !node.up);
          }
        }
      }
    } catch(e) {}
  }, 60000);
}

/* ── Help agent (product docs, not a Kin) ──────────────────────────────────
 * Lives in the nav so it is available on every authenticated page, including
 * SETUP — that is the screen people are looking at when they need it.
 * Separate busy-lock and presence name on the server; this client lock only
 * stops a double-click from firing two requests.
 */
(function () {
  const openBtn = document.getElementById('help-open');
  const backdrop = document.getElementById('help-backdrop');
  const closeBtn = document.getElementById('help-close');
  const askBtn = document.getElementById('help-ask');
  const questionEl = document.getElementById('help-question');
  const warnEl = document.getElementById('help-warn');
  const errEl = document.getElementById('help-err');
  const metaEl = document.getElementById('help-meta');
  const resultEl = document.getElementById('help-result');
  if (!openBtn || !backdrop || !askBtn || !questionEl) return;

  let asking = false;

  function setHidden(el, on) {
    if (!el) return;
    el.hidden = !!on;
  }

  function showErr(msg) {
    errEl.textContent = msg || '';
    setHidden(errEl, !msg);
  }

  function showWarn(msg) {
    warnEl.textContent = msg || '';
    setHidden(warnEl, !msg);
  }

  function openHelp() {
    backdrop.hidden = false;
    openBtn.setAttribute('aria-expanded', 'true');
    questionEl.focus();
  }

  function closeHelp() {
    backdrop.hidden = true;
    openBtn.setAttribute('aria-expanded', 'false');
    openBtn.focus();
  }

  async function askHelp() {
    const question = (questionEl.value || '').trim();
    showErr('');
    if (!question) {
      showErr('Empty question');
      return;
    }
    if (asking) return;
    asking = true;
    askBtn.disabled = true;
    setHidden(resultEl, true);
    setHidden(metaEl, true);
    showWarn('');
    metaEl.textContent = 'Working...';
    setHidden(metaEl, false);
    try {
      const d = await ebFetch('/api/agent/help', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: question }),
      });
      if (d.warning) showWarn(d.warning);
      if (!d.ok) {
        showErr(d.error || (d.busy ? 'Already answering another help question.' : 'Help failed'));
        setHidden(metaEl, true);
        return;
      }
      resultEl.textContent = d.result || '';
      setHidden(resultEl, false);
      const bits = [];
      if (d.handed_off === false && d.author) bits.push(d.author);
      else bits.push('Agent');
      if (d.model) bits.push(d.model);
      metaEl.textContent = bits.join(' · ');
      setHidden(metaEl, false);
    } catch (e) {
      showErr(e.message || String(e));
      setHidden(metaEl, true);
    } finally {
      asking = false;
      askBtn.disabled = false;
    }
  }

  openBtn.addEventListener('click', openHelp);
  if (closeBtn) closeBtn.addEventListener('click', closeHelp);
  askBtn.addEventListener('click', askHelp);
  backdrop.addEventListener('click', function (e) {
    if (e.target === backdrop) closeHelp();
  });
  document.addEventListener('keydown', function (e) {
    if (backdrop.hidden) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      closeHelp();
    }
  });
  questionEl.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      askHelp();
    }
  });
  if (window.location.hash === '#help') openHelp();
})();

/* ── Problem report ────────────────────────────────────────────────────────
 * Preview first, send second. The tester sees the exact text that will
 * leave. GET /api/report/preview and POST /api/report are Claude's half;
 * this panel 404s honestly until those exist.
 */
(function () {
  const openBtn = document.getElementById('report-open');
  const backdrop = document.getElementById('report-backdrop');
  const closeBtn = document.getElementById('report-close');
  const previewBtn = document.getElementById('report-preview');
  const sendBtn = document.getElementById('report-send');
  const cancelBtn = document.getElementById('report-cancel');
  const whatEl = document.getElementById('report-what');
  const errEl = document.getElementById('report-err');
  const metaEl = document.getElementById('report-meta');
  const payloadEl = document.getElementById('report-payload');
  const sendRow = document.getElementById('report-send-row');
  if (!openBtn || !backdrop || !previewBtn || !whatEl) return;

  let sending = false;

  function setHidden(el, on) {
    if (!el) return;
    el.hidden = !!on;
  }

  function showErr(msg) {
    if (!errEl) return;
    errEl.textContent = msg || '';
    setHidden(errEl, !msg);
  }

  function resetPreview() {
    setHidden(payloadEl, true);
    setHidden(sendRow, true);
    setHidden(metaEl, true);
    if (payloadEl) payloadEl.textContent = '';
  }

  function openReport() {
    backdrop.hidden = false;
    openBtn.setAttribute('aria-expanded', 'true');
    showErr('');
    resetPreview();
    whatEl.focus();
  }

  function closeReport() {
    backdrop.hidden = true;
    openBtn.setAttribute('aria-expanded', 'false');
    openBtn.focus();
  }

  async function loadPreview() {
    showErr('');
    resetPreview();
    if (metaEl) {
      metaEl.textContent = 'Reading logs on this machine…';
      setHidden(metaEl, false);
    }
    try {
      const q = encodeURIComponent((whatEl.value || '').trim());
      const url = q ? '/api/report/preview?description=' + q : '/api/report/preview';
      const d = await ebFetch(url);
      const text = d.preview || '';
      if (payloadEl) {
        payloadEl.textContent = text;
        setHidden(payloadEl, false);
      }
      const attached = d.attached;
      const missing = (d.missing || []).length;
      if (metaEl) {
        metaEl.textContent = (attached || 0) + ' log file(s) attached, '
          + missing + ' looked-for and missing. Scroll the box. Then send or cancel.';
        setHidden(metaEl, false);
      }
      setHidden(sendRow, false);
    } catch (e) {
      showErr(e.message || String(e));
      setHidden(metaEl, true);
    }
  }

  async function sendReport() {
    if (sending) return;
    sending = true;
    if (sendBtn) sendBtn.disabled = true;
    showErr('');
    try {
      const d = await ebFetch('/api/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ description: (whatEl.value || '').trim() }),
      });
      if (!d.ok) {
        showErr(d.error || 'Send failed');
        return;
      }
      if (metaEl) {
        metaEl.textContent = 'Sent. Don has it.';
        setHidden(metaEl, false);
      }
      setHidden(sendRow, true);
    } catch (e) {
      showErr(e.message || String(e));
    } finally {
      sending = false;
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  openBtn.addEventListener('click', openReport);
  if (closeBtn) closeBtn.addEventListener('click', closeReport);
  previewBtn.addEventListener('click', loadPreview);
  if (sendBtn) sendBtn.addEventListener('click', sendReport);
  if (cancelBtn) cancelBtn.addEventListener('click', function () {
    resetPreview();
    closeReport();
  });
  backdrop.addEventListener('click', function (e) {
    if (e.target === backdrop) closeReport();
  });
  document.addEventListener('keydown', function (e) {
    if (backdrop.hidden) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      closeReport();
    }
  });
  if (window.location.hash === '#report') openReport();
})();

/* ── The AI ended the conversation (quiet-watcher E8) ───────────────────────────
 * One plain line, a plain statement of when a new conversation opens, and a button.
 *   ebEnded(container, {coolOff: seconds, key: 'storage key', text, onNew: fn})
 * The wait is measured against a stored "opens at" time (key), not a timer that a reload resets.
 * Nothing here is sent anywhere. ebEndedRemaining(key) = seconds still to wait (0 if none).
 * Returns the element it added. onNew runs when the person starts the new conversation. */
window.ebEndedRemaining = function (key) {
  try {
    const v = JSON.parse(localStorage.getItem(key) || 'null');
    if (!v || typeof v.until !== 'number') return 0;
    return Math.max(0, Math.ceil((v.until - Date.now()) / 1000));
  } catch (e) { return 0; }
};
window.ebEndedFmt = function (sec) {
  sec = Math.max(0, sec | 0);
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
};
window.ebEnded = function (container, opts) {
  opts = opts || {};
  let until = Date.now() + Math.max(0, parseInt(opts.coolOff, 10) || 0) * 1000;
  if (opts.key) {
    try {
      const v = JSON.parse(localStorage.getItem(opts.key) || 'null');
      if (opts.restore && v && typeof v.until === 'number') until = v.until;           // a reload does not restart or skip the wait
      else localStorage.setItem(opts.key, JSON.stringify({until: until}));
    } catch (e) {}
  }
  const wrap = document.createElement('div');
  wrap.className = 'eb-ended';
  wrap.setAttribute('role', 'status');
  const line = document.createElement('div');
  line.className = 'eb-ended-line';
  line.textContent = opts.text || 'This conversation was ended.';
  const when = document.createElement('div');
  when.className = 'eb-ended-when';
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'eb-ended-new';
  btn.textContent = 'New conversation';
  wrap.appendChild(line); wrap.appendChild(when); wrap.appendChild(btn);
  container.appendChild(wrap);
  let timer = null;
  const paint = () => {
    const left = Math.max(0, Math.ceil((until - Date.now()) / 1000));
    btn.disabled = left > 0;
    when.textContent = left > 0 ? 'You can start a new conversation in ' + window.ebEndedFmt(left) + '.' : '';
    when.style.display = left > 0 ? '' : 'none';
    if (left <= 0 && timer) { clearInterval(timer); timer = null; }
    return left;
  };
  if (paint() > 0) timer = setInterval(paint, 1000);
  btn.addEventListener('click', () => {
    if (Math.ceil((until - Date.now()) / 1000) > 0) return;                          // still waiting
    if (timer) clearInterval(timer);
    if (opts.key) { try { localStorage.removeItem(opts.key); } catch (e) {} }
    wrap.remove();
    if (opts.onNew) opts.onNew();
  });
  if (container.scrollTop !== undefined) container.scrollTop = 99999;
  return wrap;
};
