(() => {
  'use strict';

  const tokenMeta = document.querySelector('meta[name="xiaoya-token"]');
  const SESSION_TOKEN = tokenMeta ? tokenMeta.getAttribute('content') : '';

  const PAGE_META = {
    pending: { title: '学习队列', subtitle: '严格依据平台 100% 进度与完成标记核验' },
    history: { title: '已完成', subtitle: '仅保留已通过平台完成标记与离页复查的学习记录' },
    quiz: { title: 'AI 答题', subtitle: '读取正式答题页并生成建议，回读确认后由你手动交卷' },
  };

  const state = {
    snapshot: null,
    activePage: 'pending',
    quizSubview: 'queue',
    selectedPending: new Set(),
    selectedHistory: new Set(),
    selectedQuizTask: '',
    selectedQuizQuestions: new Set(),
    focusedQuestionId: '',
    speed: 4,
    experimental: false,
    pendingSearch: '',
    historySearch: '',
    quizSearch: '',
    logOpen: false,
    bannerDismissed: false,
    activeModal: null,
    eventSource: null,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(text) {
    return String(text ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function maskAccount(name) {
    const raw = String(name || '').trim();
    if (!raw) return '';
    if (raw.length <= 5) return raw;
    return `${raw.slice(0, 3)}••••${raw.slice(-2)}`;
  }

  function showToast(message, variant = '') {
    const root = $('toast-root');
    const el = document.createElement('div');
    el.className = 'toast' + (variant ? ` toast-${variant}` : '');
    el.textContent = message;
    root.appendChild(el);
    setTimeout(() => el.remove(), 2600);
  }

  async function copyText(text, label = '已复制到剪贴板') {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      showToast(label, 'ok');
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      document.execCommand('copy');
      area.remove();
      showToast(label, 'ok');
    }
  }

  async function api(method, path, body = null) {
    const headers = { 'X-Xiaoya-Token': SESSION_TOKEN };
    const options = { method, headers };
    if (body !== null) {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    const resp = await fetch(path, options);
    return resp.json();
  }

  // Theme switcher (Light / Obsidian Dark)
  function applyTheme(theme) {
    const isDark = theme === 'dark';
    document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
    $('icon-theme-moon')?.classList.toggle('hidden', isDark);
    $('icon-theme-sun')?.classList.toggle('hidden', !isDark);
    try { localStorage.setItem('xiaoya-theme', isDark ? 'dark' : 'light'); } catch {}
  }

  function initTheme() {
    let saved = 'light';
    try { saved = localStorage.getItem('xiaoya-theme') || 'light'; } catch {}
    applyTheme(saved);
  }

  // Modals
  function openModal(modalId) {
    const backdrop = $('modal-backdrop');
    backdrop.querySelectorAll('.modal-card').forEach((c) => c.classList.add('hidden'));
    const target = $(modalId);
    if (!target) return;
    target.classList.remove('hidden');
    backdrop.classList.remove('hidden');
    state.activeModal = modalId;
  }

  function closeModal() {
    $('modal-backdrop').classList.add('hidden');
    state.activeModal = null;
  }

  // Rendering
  function renderTrustPillars(pillars) {
    const list = pillars || [];
    const setupGrid = $('setup-trust-grid');
    if (setupGrid) {
      setupGrid.innerHTML = list.map((p) => `
        <div class="trust-tile">
          <div class="trust-tile-title">${escapeHtml(p.title)}</div>
          <p class="trust-tile-desc">${escapeHtml(p.detail)}</p>
        </div>
      `).join('');
    }
    const modalList = $('modal-trust-list');
    if (modalList) {
      modalList.innerHTML = list.map((p) => `
        <div class="trust-detail-item">
          <strong>${escapeHtml(p.title)}</strong>
          <p>${escapeHtml(p.detail)}</p>
        </div>
      `).join('');
    }
  }

  function renderStage() {
    const snap = state.snapshot;
    if (!snap) return;

    $('stage-setup').classList.toggle('hidden', snap.stage !== 'setup_data');
    $('stage-locked').classList.toggle('hidden', snap.stage !== 'instance_locked');
    $('stage-license').classList.toggle('hidden', snap.stage !== 'license');
    $('stage-workspace').classList.toggle('hidden', snap.stage !== 'workspace');

    const verLabel = `v${snap.version}`;
    const activeSchool = snap.school?.active;
    const schoolShort = (activeSchool && activeSchool.id !== 'example' && activeSchool.short_name)
      ? activeSchool.short_name
      : '单账号';
    $('setup-version-badge').textContent = verLabel;
    $('license-version-badge').textContent = verLabel;
    $('sidebar-version').textContent = `${verLabel} · ${schoolShort}`;
    const licNav = $('license-nav-label');
    if (licNav) licNav.textContent = snap.access_mode === 'open' ? '模式与资料' : '本机授权';

    renderTrustPillars(snap.trust_pillars);

    if (snap.stage === 'setup_data') {
      const err = $('setup-error-banner');
      err.textContent = snap.setup_error || '';
      err.classList.toggle('hidden', !snap.setup_error);
    } else if (snap.stage === 'instance_locked') {
      $('locked-message').textContent = snap.lock_error || '该实例已在运行中。';
    } else if (snap.stage === 'license') {
      const lic = snap.license || {};
      const upd = snap.update || {};
      const onlineReady = Boolean(lic.online_configured);
      $('license-machine-input').value = lic.machine_code || '';
      $('license-mode-badge').textContent = onlineReady ? '卡密激活 · 离线宽限' : '离线授权激活';
      $('license-online-hint').classList.toggle('hidden', onlineReady);
      const legacyFold = $('legacy-offline-details');
      if (legacyFold && !onlineReady) legacyFold.open = true;
      const err = $('license-error-banner');
      err.textContent = lic.message || '';
      err.classList.toggle('hidden', !lic.message);
      const canRetryRefresh = Boolean(onlineReady && lic.has_local_lease && lic.blocked_code !== 'upgrade_required');
      const portalTarget = upd.download_url || upd.portal_url || '';
      const showPortal = Boolean(portalTarget && (lic.blocked_code === 'upgrade_required' || upd.status === 'update_available'));
      $('btn-retry-lease-refresh')?.classList.toggle('hidden', !canRetryRefresh);
      $('btn-license-open-portal')?.classList.toggle('hidden', !showPortal);
      $('license-recovery-actions')?.classList.toggle('hidden', !canRetryRefresh && !showPortal);
    } else if (snap.stage === 'workspace') {
      renderWorkspace();
    }
  }

  function renderWorkspace() {
    if (!state.snapshot) return;
    renderStatus();
    renderLoginBadge();
    renderQueue();
    renderQuizTasks();
    renderQuizPaper();
    renderDeepSeekBadge();
    renderLogs();
    renderUpdateUI();
    renderBusyControls();
  }

  function renderBusyControls() {
    const busy = Boolean(state.snapshot?.busy || state.snapshot?.closing);
    document.querySelectorAll('[data-busy-disable="true"]').forEach((el) => { el.disabled = busy; });
    document.querySelectorAll('#speed-segmented .seg-item').forEach((el) => { el.disabled = busy; });
    $('chk-experimental').disabled = busy;
    $('btn-stop').disabled = !busy || Boolean(state.snapshot?.closing);
    $('busy-indicator').classList.toggle('hidden', !busy);

    const bar = $('footer-progress-bar');
    const prog = Number(state.snapshot?.progress || 0);
    if (busy && prog <= 0) {
      bar.classList.add('indeterminate');
      bar.style.width = '32%';
    } else {
      bar.classList.remove('indeterminate');
      bar.style.width = `${Math.max(0, Math.min(100, busy || prog > 0 ? prog : 0))}%`;
    }
  }

  function renderStatus() {
    const snap = state.snapshot;
    const el = $('status-text');
    el.textContent = snap.status_text || '准备就绪。';
    el.className = 'footer-msg';
    if (snap.status_level && snap.status_level !== 'info') {
      el.classList.add(`level-${snap.status_level}`);
    }
    renderBusyControls();
  }

  function renderLoginBadge() {
    const login = state.snapshot?.login;
    const ok = Boolean(login?.has_saved);
    $('login-dot').classList.toggle('ok', ok);
    $('header-account-dot').classList.toggle('ok', ok);
    $('header-account-label').textContent = ok ? `账号 ${maskAccount(login.username)}` : '未保存登录账号';
  }

  function renderDeepSeekBadge() {
    const ds = state.snapshot?.deepseek;
    const ok = Boolean(ds?.configured);
    $('deepseek-dot').classList.toggle('ok', ok);
    $('deepseek-status-text').textContent = ok ? `DeepSeek · ${ds.model}` : 'DeepSeek 未配置';
  }

  function statePillHtml(text, { playable = true, review = false } = {}) {
    if (!playable) return `<span class="pill pill-neutral">${escapeHtml(text)}</span>`;
    if (review) return `<span class="pill pill-warn">${escapeHtml(text)}</span>`;
    if (text.includes('正在')) return `<span class="pill pill-accent">${escapeHtml(text)}</span>`;
    if (text.includes('完成') || text.includes('通过')) return `<span class="pill pill-ok">${escapeHtml(text)}</span>`;
    return `<span class="pill pill-neutral">${escapeHtml(text)}</span>`;
  }

  function isVideoTitle(title) {
    return /\.(mp4|m4v|webm|mov|mkv|avi)(?:$|\s)/i.test(title || '');
  }

  function filteredPending() {
    const pending = state.snapshot?.queue?.pending || [];
    const terms = state.pendingSearch.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return pending;
    return pending.filter((r) => terms.every((t) => `${r.title} ${r.course} ${r.kind} ${r.state}`.toLowerCase().includes(t)));
  }

  function filteredHistory() {
    const history = state.snapshot?.queue?.history || [];
    const terms = state.historySearch.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return history;
    return history.filter((r) => terms.every((t) => `${r.title} ${r.course} ${r.verified_label}`.toLowerCase().includes(t)));
  }

  function renderQueue() {
    const q = state.snapshot?.queue || { pending: [], history: [], removed_count: 0 };
    const validPending = new Set(q.pending.map((r) => r.uid));
    state.selectedPending = new Set([...state.selectedPending].filter((id) => validPending.has(id)));
    const validHistory = new Set(q.history.map((r) => r.uid));
    state.selectedHistory = new Set([...state.selectedHistory].filter((id) => validHistory.has(id)));

    $('nav-count-pending').textContent = String(q.pending.length);
    $('nav-count-history').textContent = String(q.history.length);

    const remBadge = $('removed-badge');
    remBadge.textContent = String(q.removed_count || 0);
    remBadge.classList.toggle('hidden', !q.removed_count);

    // Pending view
    const rows = filteredPending();
    const hasRows = rows.length > 0;
    $('pending-table-container').classList.toggle('hidden', !hasRows);
    $('pending-empty').classList.toggle('hidden', hasRows);
    $('pending-batch-bar').classList.toggle('hidden', !q.pending.length && !q.removed_count);

    $('pending-tbody').innerHTML = rows.map((row) => {
      const checked = state.selectedPending.has(row.uid);
      const pct = row.progress == null ? null : Math.max(0, Math.min(100, Number(row.progress)));
      const pctLabel = pct == null ? '未知' : `${Number(pct.toFixed(1))}%`;
      const isVid = isVideoTitle(row.title);
      const iconSvg = isVid
        ? '<svg viewBox="0 0 24 24" fill="currentColor"><polygon points="8 5 19 12 8 19 8 5"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>';
      const cls = [
        checked ? 'selected' : '',
        row.is_current ? 'current-task' : '',
        !row.playable ? 'manual-row' : '',
      ].filter(Boolean).join(' ');
      return `
        <tr class="${cls}" data-uid="${escapeHtml(row.uid)}">
          <td class="w-chk"><input type="checkbox" class="row-check-pending" data-uid="${escapeHtml(row.uid)}" ${checked ? 'checked' : ''} /></td>
          <td class="w-idx">${row.order}</td>
          <td>
            <div class="task-cell">
              <span class="media-badge ${isVid ? '' : 'media-badge-doc'}">${iconSvg}</span>
              <div class="task-text">
                <div class="task-title" title="${escapeHtml(row.title)}">${escapeHtml(row.title)}</div>
                <div class="task-sub"><span>${escapeHtml(row.course)}</span>${row.is_current ? '<span class="pill pill-accent">当前断点</span>' : ''}</div>
              </div>
            </div>
          </td>
          <td class="w-kind"><span class="pill ${row.playable ? 'pill-accent' : 'pill-neutral'}">${escapeHtml(row.kind || '任务')}</span></td>
          <td class="w-prog">
            <div class="prog-inline">
              <div class="prog-track"><div class="prog-bar ${pct >= 100 ? 'full' : ''}" style="width:${pct == null ? 0 : pct}%"></div></div>
              <span>${pctLabel}</span>
            </div>
          </td>
          <td class="w-state" title="${escapeHtml(row.review_error || row.state)}">${statePillHtml(row.state, { playable: row.playable, review: row.review })}</td>
        </tr>
      `;
    }).join('');
    $('pending-selection-meta').textContent = `已选 ${state.selectedPending.size} 项`;
    $('chk-pending-all').checked = hasRows && rows.every((r) => state.selectedPending.has(r.uid));

    // History view
    const hRows = filteredHistory();
    const hasHist = hRows.length > 0;
    $('stat-history-total').textContent = String(q.history.length);
    $('stat-history-verified').textContent = String(q.history.filter((r) => r.verified).length);
    $('history-table-container').classList.toggle('hidden', !hasHist);
    $('history-empty').classList.toggle('hidden', hasHist);
    $('history-tbody').innerHTML = hRows.map((row) => {
      const checked = state.selectedHistory.has(row.uid);
      return `
        <tr class="${checked ? 'selected' : ''}" data-uid="${escapeHtml(row.uid)}" title="${escapeHtml(row.evidence || '')}">
          <td class="w-chk"><input type="checkbox" class="row-check-history" data-uid="${escapeHtml(row.uid)}" ${checked ? 'checked' : ''} /></td>
          <td>
            <div class="task-cell">
              <span class="media-badge media-badge-ok">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="20 6 9 17 4 12"/></svg>
              </span>
              <div class="task-text">
                <div class="task-title" title="${escapeHtml(row.title)}">${escapeHtml(row.title)}</div>
                <div class="task-sub">${escapeHtml(row.course)}</div>
              </div>
            </div>
          </td>
          <td class="w-time">${escapeHtml(row.completed_at)}</td>
          <td class="w-verified"><span class="pill ${row.verified ? 'pill-ok' : 'pill-neutral'}">${row.verified ? '✓ ' : ''}${escapeHtml(row.verified_label)}</span></td>
        </tr>
      `;
    }).join('');
    $('chk-history-all').checked = hasHist && hRows.every((r) => state.selectedHistory.has(r.uid));
  }

  function renderQuizTasks() {
    const tasks = state.snapshot?.quiz_tasks || [];
    $('nav-count-quiz').textContent = String(tasks.length);
    const terms = state.quizSearch.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const visible = terms.length
      ? tasks.filter((t) => terms.every((term) => `${t.title} ${t.course} ${t.kind}`.toLowerCase().includes(term)))
      : tasks;

    if (visible.length && !visible.some((t) => t.uid === state.selectedQuizTask)) {
      state.selectedQuizTask = visible[0].uid;
    } else if (!visible.length) {
      state.selectedQuizTask = '';
    }

    const hasTasks = visible.length > 0;
    $('quiz-tasks-table-container').classList.toggle('hidden', !hasTasks);
    $('quiz-tasks-empty').classList.toggle('hidden', hasTasks);

    $('quiz-tasks-tbody').innerHTML = visible.map((task) => {
      const selected = task.uid === state.selectedQuizTask;
      const badge = task.ambiguous
        ? `<span class="pill pill-warn">${escapeHtml(task.kind)} · 重名需手动打开</span>`
        : `<span class="pill pill-accent">${escapeHtml(task.kind)}</span>`;
      return `
        <tr class="${selected ? 'selected' : ''}" data-quiz-uid="${escapeHtml(task.uid)}">
          <td>
            <div class="task-cell">
              <span class="media-badge">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
              </span>
              <div class="task-text">
                <div class="task-title" title="${escapeHtml(task.title)}">${escapeHtml(task.title)}</div>
                <div class="task-sub">${escapeHtml(task.course)}</div>
              </div>
            </div>
          </td>
          <td class="w-kind-wide">${badge}</td>
        </tr>
      `;
    }).join('');
  }

  function setQuizSubview(view) {
    const hasPaper = Boolean(state.snapshot?.quiz_paper?.questions?.length);
    if (view === 'paper' && !hasPaper) return;
    state.quizSubview = view;
    $('tab-quiz-queue').classList.toggle('active', view === 'queue');
    $('tab-quiz-paper').classList.toggle('active', view === 'paper');
    $('quiz-subview-queue').classList.toggle('hidden', view !== 'queue');
    $('quiz-subview-paper').classList.toggle('hidden', view !== 'paper');
    $('quiz-queue-top-actions').classList.toggle('hidden', view !== 'queue');
    $('quiz-paper-top-actions').classList.toggle('hidden', view !== 'paper');
  }

  function renderQuizPaper() {
    const paper = state.snapshot?.quiz_paper || { questions: [] };
    const questions = paper.questions || [];
    const hasPaper = questions.length > 0;
    $('tab-quiz-paper').disabled = !hasPaper;
    const countBadge = $('tab-paper-count');
    countBadge.textContent = String(questions.length);
    countBadge.classList.toggle('hidden', !hasPaper);

    if (!hasPaper) {
      state.selectedQuizQuestions.clear();
      state.focusedQuestionId = '';
      if (state.quizSubview === 'paper') setQuizSubview('queue');
      return;
    }

    const validIds = new Set(questions.map((q) => q.id));
    state.selectedQuizQuestions = new Set([...state.selectedQuizQuestions].filter((id) => validIds.has(id)));
    if (!state.focusedQuestionId || !validIds.has(state.focusedQuestionId)) {
      state.focusedQuestionId = questions[0].id;
    }

    $('quiz-paper-title').textContent = paper.title || '当前题卷';
    $('quiz-paper-summary').textContent = `${questions.length} 题 · ${paper.state || '已读取'}`;
    $('quiz-select-hint').textContent = state.selectedQuizQuestions.size
      ? `已勾选 ${state.selectedQuizQuestions.size} 题`
      : '不勾选则处理全部未答题';

    $('quiz-questions-list').innerHTML = questions.map((q) => {
      const checked = state.selectedQuizQuestions.has(q.id);
      const focused = state.focusedQuestionId === q.id;
      const pillCls = q.state === '已填写并回读'
        ? 'pill-ok'
        : (q.state === '已生成建议' ? 'pill-accent' : 'pill-warn');
      return `
        <div class="q-nav-item ${focused ? 'active' : ''}" data-qid="${escapeHtml(q.id)}">
          <input type="checkbox" class="row-check-quiz" data-qid="${escapeHtml(q.id)}" ${checked ? 'checked' : ''} />
          <div class="q-nav-body">
            <div class="q-nav-top">
              <span class="q-nav-meta">第 ${q.ordinal} 题 <span class="pill pill-neutral">${escapeHtml(q.kind_label || '其他')}</span></span>
              <span class="pill ${pillCls}">${escapeHtml(q.state)}</span>
            </div>
            <div class="q-nav-stem" title="${escapeHtml(q.stem)}">${escapeHtml(q.stem)}</div>
            ${q.answer ? `<div class="q-nav-ans">AI：${escapeHtml(q.answer)}</div>` : ''}
          </div>
        </div>
      `;
    }).join('');
    $('chk-quiz-all').checked = questions.length > 0 && questions.every((q) => state.selectedQuizQuestions.has(q.id));
    renderQuestionDetail();
  }

  function renderQuestionDetail() {
    const questions = state.snapshot?.quiz_paper?.questions || [];
    const q = questions.find((item) => item.id === state.focusedQuestionId) || questions[0];
    const container = $('question-detail-body');
    if (!q) {
      container.innerHTML = '<div class="zen-empty zen-empty-sm"><p>选择左侧任意题目查看完整题干、选项高亮与 AI 建议。</p></div>';
      return;
    }
    const answerParts = (q.answer || '').split('；').map((s) => s.trim()).filter(Boolean);
    const optionsHtml = (q.options && q.options.length)
      ? `<div class="detail-section">选项对照</div><div class="opt-list">${
          q.options.map((opt) => {
            const matched = answerParts.includes(opt.trim());
            return `<div class="opt-card ${matched ? 'matched' : ''}"><span class="opt-mark">${matched ? '✓' : ''}</span><span>${escapeHtml(opt)}</span></div>`;
          }).join('')
        }</div>`
      : '';
    const blanksHtml = q.blank_count
      ? `<div class="detail-section">填空空位</div><span class="pill pill-accent">共 ${q.blank_count} 个空位</span>`
      : '';
    const pillCls = q.state === '已填写并回读'
      ? 'pill-ok'
      : (q.state === '已生成建议' ? 'pill-accent' : 'pill-warn');
    container.innerHTML = `
      <div class="detail-head">
        <div class="btn-row">
          <span class="pill pill-accent">第 ${q.ordinal} 题</span>
          <span class="pill pill-neutral">${escapeHtml(q.kind_label || '其他')}</span>
        </div>
        <span class="pill ${pillCls}">${escapeHtml(q.state)}</span>
      </div>
      <p class="detail-stem">${escapeHtml(q.stem)}</p>
      ${optionsHtml}
      ${blanksHtml}
      <div class="detail-section">AI 建议结论</div>
      <div class="ai-callout ${q.answer ? '' : 'empty'}">${escapeHtml(q.answer || '尚未生成答案建议')}</div>
    `;
  }

  function renderLogs() {
    const logs = state.snapshot?.logs || [];
    $('log-count').textContent = String(logs.length);
    const pre = $('log-content');
    pre.textContent = logs.join('\n');
    if (state.logOpen) pre.scrollTop = pre.scrollHeight;
  }

  function renderUpdateUI() {
    const upd = state.snapshot?.update || {};
    const hasUpdate = upd.status === 'update_available';
    const announcement = (upd.announcement || '').trim();
    $('update-dot').classList.toggle('update-ready', hasUpdate);
    $('update-nav-label').textContent = hasUpdate ? `新版 v${upd.latest_version}` : '检查更新';

    const banner = $('update-banner');
    const shouldShow = !state.bannerDismissed && (hasUpdate || Boolean(announcement));
    banner.classList.toggle('hidden', !shouldShow);
    if (shouldShow) {
      $('update-banner-tag').textContent = hasUpdate ? `发现 v${upd.latest_version}` : '平台公告';
      $('update-banner-text').textContent = hasUpdate
        ? (announcement || '建议前往官网下载标准安装包覆盖升级，自动保留本机授权、账号配置与断点。')
        : announcement;
      $('btn-banner-download').classList.toggle('hidden', !(upd.download_url || upd.portal_url));
    }

    $('upd-current').textContent = `v${upd.current_version || state.snapshot?.version || ''}`;
    $('upd-latest').textContent = `v${upd.latest_version || state.snapshot?.version || ''}`;
    $('upd-message').textContent = upd.message || '准备就绪。';

    const notes = upd.changelog || [];
    $('upd-changelog-wrap').classList.toggle('hidden', notes.length === 0);
    $('upd-changelog-list').innerHTML = notes.map((line) => `<li>${escapeHtml(line)}</li>`).join('');

    $('upd-sha-wrap').classList.toggle('hidden', !upd.sha256);
    $('upd-sha-text').textContent = upd.sha256 || '';
    $('btn-open-portal').classList.toggle('hidden', !upd.portal_url);
    $('btn-open-download').classList.toggle('hidden', !upd.download_url);
  }

  function showPage(name) {
    if (!PAGE_META[name]) return;
    state.activePage = name;
    document.querySelectorAll('.nav-link').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.page === name);
    });
    ['pending', 'history', 'quiz'].forEach((p) => {
      $(`page-${p}`).classList.toggle('hidden', p !== name);
    });
    $('page-title').textContent = PAGE_META[name].title;
    $('page-subtitle').textContent = PAGE_META[name].subtitle;
  }

  function selectPlayablePending() {
    const playable = (state.snapshot?.queue?.pending || []).filter((r) => r.playable).map((r) => r.uid);
    state.selectedPending = new Set(playable);
    renderQueue();
  }

  // SSE stream
  function connectEvents() {
    if (state.eventSource) state.eventSource.close();
    const es = new EventSource(`/api/events?token=${encodeURIComponent(SESSION_TOKEN)}`);
    state.eventSource = es;

    es.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      const { type, data } = msg;
      if (type === 'snapshot') {
        state.snapshot = data;
        renderStage();
        return;
      }
      if (!state.snapshot) return;

      if (type === 'status') {
        state.snapshot.status_text = data.text;
        state.snapshot.status_level = data.level;
        state.snapshot.busy = data.busy;
        if (typeof data.progress === 'number') state.snapshot.progress = data.progress;
        renderStatus();
      } else if (type === 'queue') {
        state.snapshot.queue = data;
        renderQueue();
      } else if (type === 'observation') {
        state.snapshot.observation = data.observation;
        state.snapshot.progress = data.progress;
        state.snapshot.status_text = data.status_text;
        state.snapshot.status_level = 'info';
        renderStatus();
      } else if (type === 'task_progress') {
        const target = (state.snapshot.queue?.pending || []).find((r) => r.uid === data.uid);
        if (target) { target.progress = data.progress; renderQueue(); }
      } else if (type === 'log') {
        state.snapshot.logs.push(data.entry);
        if (state.snapshot.logs.length > 500) state.snapshot.logs = state.snapshot.logs.slice(-500);
        state.snapshot.status_text = data.summary;
        state.snapshot.status_level = 'info';
        renderLogs();
        renderStatus();
      } else if (type === 'quiz_tasks') {
        state.snapshot.quiz_tasks_loaded = data.loaded;
        state.snapshot.quiz_tasks = data.tasks;
        renderQuizTasks();
      } else if (type === 'quiz') {
        const prevId = state.snapshot.quiz_paper?.paper_id || '';
        state.snapshot.quiz_paper = data;
        renderQuizPaper();
        if (data.questions?.length && data.paper_id !== prevId) setQuizSubview('paper');
      } else if (type === 'deepseek') {
        state.snapshot.deepseek = data;
        renderDeepSeekBadge();
      } else if (type === 'login') {
        state.snapshot.login = data;
        renderLoginBadge();
      } else if (type === 'update') {
        state.snapshot.update = data;
        renderUpdateUI();
        if (state.snapshot.stage === 'license') renderStage();
      } else if (type === 'license') {
        state.snapshot.license = data;
        if (state.activeModal === 'modal-license-info') renderLicenseInfoModal(data);
      } else if (type === 'school') {
        state.snapshot.school = data;
        const schoolShort = (data?.active && data.active.id !== 'example' && data.active.short_name)
          ? data.active.short_name
          : '单账号';
        $('sidebar-version').textContent = `v${state.snapshot.version} · ${schoolShort}`;
        if (state.activeModal === 'modal-login') renderSchoolSelect();
      } else if (type === 'telemetry') {
        state.snapshot.telemetry = data;
        if (state.activeModal === 'modal-feedback') renderFeedbackModal(data);
      } else if (type === 'action' && data.name === 'auto_select_pending') {
        selectPlayablePending();
      } else if (type === 'alert') {
        $('alert-modal-title').textContent = data.title || '任务已暂停';
        $('alert-modal-message').textContent = data.message || '';
        openModal('modal-alert');
      }
    };
  }

  function renderSchoolSelect() {
    const sel = $('login-school-select');
    const hostEl = $('login-school-host');
    if (!sel) return;
    const info = state.snapshot?.school || {};
    const schools = info.schools || [];
    const activeId = info.active?.id || 'example';
    sel.innerHTML = schools.map((s) => (
      `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}${s.verified ? '' : '（社区适配）'}</option>`
    )).join('');
    sel.value = activeId;
    if (hostEl && info.active) {
      hostEl.textContent = `当前白名单域名：${info.active.learning_host}（认证页 ${info.active.auth_host}）`;
    }
  }

  // Modal openers
  async function openLoginModal(warningMsg = '') {
    const res = await api('GET', '/api/login-settings');
    const login = res.login || state.snapshot?.login || {};
    renderSchoolSelect();
    $('login-username').value = login.username || '';
    $('login-password').value = '';
    $('login-password').type = 'password';
    $('btn-toggle-login-pwd').textContent = '显示';
    $('login-enabled').checked = login.enabled !== false;
    $('login-pwd-hint').classList.toggle('hidden', !login.has_saved);
    $('btn-login-switch').classList.toggle('hidden', !login.can_switch);
    const alertBox = $('login-modal-alert');
    const msg = warningMsg || login.notice || '';
    alertBox.textContent = msg;
    alertBox.classList.toggle('hidden', !msg);
    openModal('modal-login');
    $('login-username').focus();
  }

  async function openDeepSeekModal() {
    const res = await api('GET', '/api/deepseek-settings');
    const ds = res.deepseek || state.snapshot?.deepseek || {};
    $('ds-api-key').value = '';
    $('ds-api-key').type = 'password';
    $('btn-toggle-ds-key').textContent = '显示';
    $('ds-model').value = ds.model || 'deepseek-flash';
    $('ds-batch').value = ds.batch_size ?? 12;
    $('ds-concurrency').value = ds.concurrency ?? 2;
    $('ds-timeout').value = ds.timeout ?? 35;
    const hint = $('ds-key-hint');
    if (ds.configured) {
      hint.textContent = `当前已保存密钥（${ds.masked_key}）。留空可保留原密钥，输入新密钥将覆盖。`;
      hint.classList.remove('hidden');
    } else {
      hint.classList.add('hidden');
    }
    $('deepseek-modal-alert').classList.add('hidden');
    openModal('modal-deepseek');
    $('ds-api-key').focus();
  }

  function renderLicenseInfoModal(lic) {
    const isOpen = lic.mode === 'open';
    const isOnline = lic.mode === 'online_lease';
    $('lic-info-subtitle').textContent = isOpen
      ? '开源免激活模式：有自己的小雅账号即可直接使用，所有凭据仅在本机加密。'
      : (isOnline
        ? '在线卡密激活，内置 Ed25519 短期离线宽限与换机自助解绑。'
        : 'Ed25519 离线签名验证，无需联网即可启动。');
    $('lic-info-mode').textContent = isOpen ? '开源免激活' : (isOnline ? '在线卡密 · 离线宽限' : '旧版离线授权');
    $('lic-info-mode').className = `pill ${isOpen ? 'pill-ok' : (isOnline ? 'pill-accent' : 'pill-neutral')}`;
    $('lic-info-status').textContent = lic.authorized ? (lic.message || '本机已授权') : (lic.message || '未授权');
    $('lic-info-status').className = lic.authorized ? 'text-ok' : 'text-danger';
    $('lic-info-plan').textContent = lic.plan || (isOpen ? '开源免费版' : (isOnline ? '在线卡密' : '旧版离线授权'));
    $('lic-row-key').classList.toggle('hidden', !isOnline || !lic.key_masked);
    $('lic-info-key').textContent = lic.key_masked || '';
    $('lic-info-expires').textContent = lic.expires || '—';
    $('lic-row-devices').classList.toggle('hidden', !isOnline);
    $('lic-info-devices').textContent = `${lic.bound_devices || 1} / ${lic.max_devices || 1} 台`;
    $('lic-row-lease').classList.toggle('hidden', !isOnline || !lic.lease_until);
    $('lic-info-lease').textContent = lic.lease_until || '—';
    $('lic-row-machine')?.classList.toggle('hidden', isOpen || !lic.machine_code);
    $('lic-info-machine').textContent = lic.machine_code || '';
    $('lic-info-dir').textContent = lic.data_dir || '';
    $('btn-license-refresh').classList.toggle('hidden', !isOnline || !lic.online_configured);
    $('btn-license-unbind').classList.toggle('hidden', !isOnline || !lic.can_unbind);
    $('lic-unbind-confirm').classList.add('hidden');
    $('lic-modal-alert').classList.add('hidden');
  }

  function renderFeedbackModal(tel) {
    const info = tel || state.snapshot?.telemetry || {};
    $('chk-telemetry-enabled').checked = info.enabled !== false;
    $('telemetry-install-id').textContent = info.install_id || '—';
    $('telemetry-payload-preview').textContent = JSON.stringify(info.sample_payload || {}, null, 2);
    const notice = $('fb-community-notice');
    const noticeText = info.maintenance_enabled
      ? `服务提示：${info.maintenance_message || '当前服务端处于维护公告状态。'}`
      : (info.community_notice || '');
    notice.textContent = noticeText;
    notice.classList.toggle('hidden', !noticeText);
    $('btn-fb-github').classList.toggle('hidden', !info.github_url);
    $('btn-fb-community').classList.toggle('hidden', !info.community_url);
    const errLbl = $('fb-include-err-label');
    if (errLbl) {
      errLbl.textContent = info.last_error_code
        ? `附带最近一次脱敏错误分类码（当前：${info.last_error_code}）`
        : '附带最近一次脱敏错误分类码（当前暂无异常记录）';
    }
  }

  async function openFeedbackModal() {
    const res = await api('GET', '/api/telemetry');
    const tel = res.telemetry || state.snapshot?.telemetry || {};
    if (state.snapshot) state.snapshot.telemetry = tel;
    renderFeedbackModal(tel);
    $('fb-alert').classList.add('hidden');
    openModal('modal-feedback');
  }

  async function openLicenseInfoModal() {
    const res = await api('GET', '/api/license');
    const lic = res.license || state.snapshot?.license || {};
    renderLicenseInfoModal(lic);
    $('lic-switch-input').value = '';
    $('lic-switch-details').open = false;
    openModal('modal-license-info');
  }

  // Event bindings
  function bindEvents() {
    $('btn-theme-toggle').addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      applyTheme(current === 'dark' ? 'light' : 'dark');
    });

    $('btn-setup-default').addEventListener('click', async () => {
      const res = await api('POST', '/api/setup/default', {});
      if (res.snapshot) { state.snapshot = res.snapshot; renderStage(); }
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('btn-setup-existing').addEventListener('click', async () => {
      const res = await api('POST', '/api/setup/existing', {});
      if (res.snapshot) { state.snapshot = res.snapshot; renderStage(); }
      if (!res.ok && !res.cancelled && res.error) showToast(res.error, 'danger');
    });

    $('btn-copy-machine-stage').addEventListener('click', () => copyText($('license-machine-input').value, '机器码已复制'));

    async function submitActivation(code, deviceLabel, triggerBtn) {
      const err = $('license-error-banner');
      err.classList.add('hidden');
      if (triggerBtn) triggerBtn.disabled = true;
      try {
        const res = await api('POST', '/api/license/activate', {
          code,
          device_label: deviceLabel || 'Windows 设备',
        });
        if (!res.ok) {
          err.textContent = res.error || '授权验证失败。';
          err.classList.remove('hidden');
          return;
        }
        if (res.snapshot) { state.snapshot = res.snapshot; renderStage(); }
        showToast('本机授权激活成功', 'ok');
      } finally {
        if (triggerBtn) triggerBtn.disabled = false;
      }
    }

    $('btn-activate-card').addEventListener('click', () => submitActivation(
      $('license-card-input').value,
      $('license-device-label').value.trim(),
      $('btn-activate-card'),
    ));
    $('license-card-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        $('btn-activate-card').click();
      }
    });
    $('btn-activate-license').addEventListener('click', () => submitActivation(
      $('license-code-textarea').value,
      '',
      $('btn-activate-license'),
    ));
    $('btn-retry-lease-refresh')?.addEventListener('click', async () => {
      const btn = $('btn-retry-lease-refresh');
      const err = $('license-error-banner');
      btn.disabled = true;
      btn.textContent = '刷新中…';
      try {
        const res = await api('POST', '/api/license/refresh', {});
        if (res.snapshot) {
          state.snapshot = res.snapshot;
          renderStage();
        }
        if (!res.ok) {
          err.textContent = res.error || '联网刷新失败，请检查网络或重新输入卡密。';
          err.classList.remove('hidden');
          return;
        }
        showToast(res.message || '授权状态已刷新', 'ok');
      } finally {
        btn.disabled = false;
        btn.textContent = '联网刷新本机已有授权';
      }
    });
    $('btn-license-open-portal')?.addEventListener('click', () => {
      const upd = state.snapshot?.update || {};
      const target = upd.download_url || upd.portal_url;
      if (target) api('POST', '/api/system/open-url', { url: target });
    });

    document.querySelectorAll('.nav-link').forEach((btn) => btn.addEventListener('click', () => showPage(btn.dataset.page)));

    $('btn-open-trust').addEventListener('click', () => openModal('modal-trust'));
    $('btn-login-settings').addEventListener('click', () => openLoginModal());
    $('header-account-pill').addEventListener('click', () => openLoginModal());
    $('btn-empty-login-cfg').addEventListener('click', () => openLoginModal());
    $('btn-rebind-account').addEventListener('click', () => openModal('modal-rebind'));
    $('btn-license-info').addEventListener('click', () => openLicenseInfoModal());
    $('btn-feedback-modal').addEventListener('click', () => openFeedbackModal());
    $('btn-update-modal').addEventListener('click', () => { renderUpdateUI(); openModal('modal-update'); });

    $('login-school-select').addEventListener('change', async (e) => {
      const res = await api('POST', '/api/school/select', { school_id: e.target.value });
      if (!res.ok) {
        showToast(res.error || '切换学校失败', 'danger');
        renderSchoolSelect();
        return;
      }
      if (res.school && state.snapshot) {
        state.snapshot.school = res.school;
        renderSchoolSelect();
      }
      showToast('已切换所属学校配置', 'ok');
    });

    $('chk-telemetry-enabled').addEventListener('change', async (e) => {
      const res = await api('POST', '/api/telemetry/toggle', { enabled: Boolean(e.target.checked) });
      if (res.ok && res.telemetry) {
        if (state.snapshot) state.snapshot.telemetry = res.telemetry;
        renderFeedbackModal(res.telemetry);
        showToast(res.telemetry.enabled ? '已开启匿名使用统计' : '已关闭匿名使用统计');
      }
    });

    $('btn-telemetry-reset').addEventListener('click', async () => {
      const res = await api('POST', '/api/telemetry/reset-id', {});
      if (res.ok && res.telemetry) {
        if (state.snapshot) state.snapshot.telemetry = res.telemetry;
        renderFeedbackModal(res.telemetry);
        showToast('已重置本机随机匿名 ID', 'ok');
      }
    });

    $('btn-fb-github').addEventListener('click', () => {
      const url = state.snapshot?.telemetry?.github_url;
      if (url) api('POST', '/api/system/open-url', { url });
    });
    $('btn-fb-community').addEventListener('click', () => {
      const url = state.snapshot?.telemetry?.community_url;
      if (url) api('POST', '/api/system/open-url', { url });
    });
    $('btn-fb-submit').addEventListener('click', async () => {
      const alertBox = $('fb-alert');
      alertBox.classList.add('hidden');
      const btn = $('btn-fb-submit');
      btn.disabled = true;
      btn.textContent = '提交中…';
      try {
        const res = await api('POST', '/api/feedback/submit', {
          category: $('fb-category').value,
          message: $('fb-message').value.trim(),
          contact: $('fb-contact').value.trim(),
          include_error_code: $('fb-include-err').checked,
        });
        if (!res.ok) {
          alertBox.textContent = res.error || '提交反馈失败。';
          alertBox.classList.remove('hidden');
          return;
        }
        $('fb-message').value = '';
        showToast(res.message || '反馈已送达，感谢！', 'ok');
      } finally {
        btn.disabled = false;
        btn.textContent = '提交反馈';
      }
    });

    $('btn-banner-dismiss').addEventListener('click', () => { state.bannerDismissed = true; $('update-banner').classList.add('hidden'); });
    $('btn-banner-details').addEventListener('click', () => { renderUpdateUI(); openModal('modal-update'); });
    $('btn-banner-download').addEventListener('click', () => {
      const upd = state.snapshot?.update || {};
      const target = upd.download_url || upd.portal_url;
      if (target) api('POST', '/api/system/open-url', { url: target });
    });

    async function triggerLoginRead() {
      const res = await api('POST', '/api/queue/login-read', {});
      if (res.needs_login_settings) openLoginModal(res.error);
      else if (!res.ok && res.error) showToast(res.error, 'danger');
    }
    $('btn-login-read').addEventListener('click', triggerLoginRead);
    $('btn-empty-login-read').addEventListener('click', triggerLoginRead);
    $('btn-read-pending').addEventListener('click', () => api('POST', '/api/queue/read', {}));

    document.querySelectorAll('#speed-segmented .seg-item').forEach((btn) => {
      btn.addEventListener('click', () => {
        const val = Number(btn.dataset.speed);
        state.speed = val;
        if (val > 4 && !$('chk-experimental').checked) showToast('8 倍速需勾选右侧“实验”开关后再启动');
        document.querySelectorAll('#speed-segmented .seg-item').forEach((b) => b.classList.toggle('active', b === btn));
      });
    });
    $('chk-experimental').addEventListener('change', (e) => { state.experimental = Boolean(e.target.checked); });

    $('btn-select-playable').addEventListener('click', selectPlayablePending);
    $('btn-edit-remove').addEventListener('click', () => api('POST', '/api/queue/edit', { action: 'remove', ids: [...state.selectedPending] }));
    $('btn-edit-restore').addEventListener('click', () => api('POST', '/api/queue/edit', { action: 'restore', ids: [] }));
    $('btn-edit-reset').addEventListener('click', () => api('POST', '/api/queue/edit', { action: 'reset', ids: [...state.selectedPending] }));

    $('pending-search').addEventListener('input', (e) => { state.pendingSearch = e.target.value; renderQueue(); });
    $('chk-pending-all').addEventListener('change', (e) => {
      const rows = filteredPending();
      if (e.target.checked) rows.forEach((r) => state.selectedPending.add(r.uid));
      else rows.forEach((r) => state.selectedPending.delete(r.uid));
      renderQueue();
    });
    $('pending-tbody').addEventListener('click', (e) => {
      const tr = e.target.closest('tr[data-uid]');
      if (!tr) return;
      const uid = tr.dataset.uid;
      if (e.target.classList.contains('row-check-pending')) {
        if (e.target.checked) state.selectedPending.add(uid); else state.selectedPending.delete(uid);
      } else {
        if (state.selectedPending.has(uid)) state.selectedPending.delete(uid); else state.selectedPending.add(uid);
      }
      renderQueue();
    });

    $('btn-start-selected').addEventListener('click', async () => {
      const res = await api('POST', '/api/queue/start', { ids: [...state.selectedPending], speed: state.speed, experimental: state.experimental, preview: false });
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('btn-start-from').addEventListener('click', async () => {
      const res = await api('POST', '/api/queue/start-from', { ids: [...state.selectedPending], speed: state.speed, experimental: state.experimental });
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('btn-resume').addEventListener('click', async () => {
      const res = await api('POST', '/api/queue/resume', { speed: state.speed, experimental: state.experimental });
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('btn-preview-10s').addEventListener('click', async () => {
      const res = await api('POST', '/api/queue/start', { ids: [...state.selectedPending], speed: state.speed, experimental: state.experimental, preview: true });
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });

    $('btn-review-completed').addEventListener('click', () => api('POST', '/api/history/review', { ids: [...state.selectedHistory] }));
    $('history-search').addEventListener('input', (e) => { state.historySearch = e.target.value; renderQueue(); });
    $('chk-history-all').addEventListener('change', (e) => {
      const rows = filteredHistory();
      if (e.target.checked) rows.forEach((r) => state.selectedHistory.add(r.uid));
      else rows.forEach((r) => state.selectedHistory.delete(r.uid));
      renderQueue();
    });
    $('history-tbody').addEventListener('click', (e) => {
      const tr = e.target.closest('tr[data-uid]');
      if (!tr) return;
      const uid = tr.dataset.uid;
      if (e.target.classList.contains('row-check-history')) {
        if (e.target.checked) state.selectedHistory.add(uid); else state.selectedHistory.delete(uid);
      } else {
        if (state.selectedHistory.has(uid)) state.selectedHistory.delete(uid); else state.selectedHistory.add(uid);
      }
      renderQueue();
    });

    // Quiz bindings
    $('tab-quiz-queue').addEventListener('click', () => setQuizSubview('queue'));
    $('tab-quiz-paper').addEventListener('click', () => setQuizSubview('paper'));
    $('btn-quiz-back').addEventListener('click', () => setQuizSubview('queue'));
    $('btn-deepseek-pill').addEventListener('click', () => openDeepSeekModal());
    $('btn-quiz-refresh').addEventListener('click', () => api('POST', '/api/quiz/tasks', {}));
    $('btn-empty-quiz-refresh').addEventListener('click', () => api('POST', '/api/quiz/tasks', {}));
    $('btn-quiz-read').addEventListener('click', () => api('POST', '/api/quiz/read', { bound: false }));
    $('btn-empty-quiz-read').addEventListener('click', () => api('POST', '/api/quiz/read', { bound: false }));
    $('btn-quiz-reread').addEventListener('click', () => api('POST', '/api/quiz/read', { bound: true }));
    $('btn-quiz-open').addEventListener('click', async () => {
      const res = await api('POST', '/api/quiz/open', { uid: state.selectedQuizTask });
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('quiz-search').addEventListener('input', (e) => { state.quizSearch = e.target.value; renderQuizTasks(); });
    $('quiz-tasks-tbody').addEventListener('click', (e) => {
      const tr = e.target.closest('tr[data-quiz-uid]');
      if (!tr) return;
      state.selectedQuizTask = tr.dataset.quizUid;
      renderQuizTasks();
    });
    $('quiz-tasks-tbody').addEventListener('dblclick', (e) => {
      const tr = e.target.closest('tr[data-quiz-uid]');
      if (!tr || state.snapshot?.busy) return;
      state.selectedQuizTask = tr.dataset.quizUid;
      api('POST', '/api/quiz/open', { uid: state.selectedQuizTask });
    });

    async function runQuizAnswer(mode) {
      const res = await api('POST', '/api/quiz/answer', { mode, ids: [...state.selectedQuizQuestions] });
      if (res.needs_deepseek_settings) openDeepSeekModal();
      else if (!res.ok && res.error) showToast(res.error, 'danger');
    }
    $('btn-quiz-fast').addEventListener('click', () => runQuizAnswer('quiz_fast'));
    $('btn-quiz-generate').addEventListener('click', () => runQuizAnswer('quiz_generate'));
    $('btn-quiz-fill').addEventListener('click', () => runQuizAnswer('quiz_fill'));

    $('chk-quiz-all').addEventListener('change', (e) => {
      const qs = state.snapshot?.quiz_paper?.questions || [];
      if (e.target.checked) qs.forEach((q) => state.selectedQuizQuestions.add(q.id));
      else state.selectedQuizQuestions.clear();
      renderQuizPaper();
    });
    $('quiz-questions-list').addEventListener('click', (e) => {
      const item = e.target.closest('.q-nav-item[data-qid]');
      if (!item) return;
      const qid = item.dataset.qid;
      state.focusedQuestionId = qid;
      if (e.target.classList.contains('row-check-quiz')) {
        if (e.target.checked) state.selectedQuizQuestions.add(qid);
        else state.selectedQuizQuestions.delete(qid);
      }
      renderQuizPaper();
    });

    $('btn-toggle-log').addEventListener('click', () => {
      state.logOpen = !state.logOpen;
      $('log-drawer').classList.toggle('hidden', !state.logOpen);
      if (state.logOpen) renderLogs();
    });
    $('btn-copy-log').addEventListener('click', () => copyText((state.snapshot?.logs || []).join('\n'), '运行日志已复制'));
    $('btn-stop').addEventListener('click', () => api('POST', '/api/worker/stop', {}));

    document.querySelectorAll('.modal-close').forEach((btn) => btn.addEventListener('click', closeModal));
    $('modal-backdrop').addEventListener('click', (e) => { if (e.target === $('modal-backdrop')) closeModal(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.activeModal) closeModal(); });

    $('btn-toggle-login-pwd').addEventListener('click', () => {
      const input = $('login-password');
      const hidden = input.type === 'password';
      input.type = hidden ? 'text' : 'password';
      $('btn-toggle-login-pwd').textContent = hidden ? '隐藏' : '显示';
    });
    $('btn-login-save').addEventListener('click', async () => {
      const res = await api('POST', '/api/login-settings/save', {
        username: $('login-username').value,
        password: $('login-password').value,
        enabled: $('login-enabled').checked,
        keep_existing_password: Boolean(state.snapshot?.login?.has_saved),
      });
      if (!res.ok) {
        const box = $('login-modal-alert');
        box.textContent = res.error || '保存失败。';
        box.classList.remove('hidden');
        return;
      }
      $('login-password').value = '';
      closeModal();
      showToast('登录资料已加密保存', 'ok');
    });
    $('btn-login-switch').addEventListener('click', async () => {
      const res = await api('POST', '/api/login-settings/switch', {
        username: $('login-username').value,
        password: $('login-password').value,
        enabled: $('login-enabled').checked,
      });
      if (!res.ok) {
        const box = $('login-modal-alert');
        box.textContent = res.error || '切换失败。';
        box.classList.remove('hidden');
        return;
      }
      $('login-password').value = '';
      closeModal();
      showToast('正在备份旧资料并切换账号…');
    });
    $('btn-login-clear').addEventListener('click', async () => {
      const res = await api('POST', '/api/login-settings/clear', {});
      if (!res.ok) {
        const box = $('login-modal-alert');
        box.textContent = res.error || '清除失败。';
        box.classList.remove('hidden');
        return;
      }
      $('login-password').value = '';
      closeModal();
      showToast('已清除保存的登录资料');
    });

    $('btn-toggle-ds-key').addEventListener('click', () => {
      const input = $('ds-api-key');
      const hidden = input.type === 'password';
      input.type = hidden ? 'text' : 'password';
      $('btn-toggle-ds-key').textContent = hidden ? '隐藏' : '显示';
    });
    $('btn-ds-save').addEventListener('click', async () => {
      const res = await api('POST', '/api/deepseek-settings/save', {
        api_key: $('ds-api-key').value,
        model: $('ds-model').value,
        batch_size: Number($('ds-batch').value),
        concurrency: Number($('ds-concurrency').value),
        timeout: Number($('ds-timeout').value),
        keep_existing_key: Boolean(state.snapshot?.deepseek?.configured),
      });
      if (!res.ok) {
        const box = $('deepseek-modal-alert');
        box.textContent = res.error || '保存失败。';
        box.classList.remove('hidden');
        return;
      }
      $('ds-api-key').value = '';
      closeModal();
      showToast('DeepSeek 设置已加密保存', 'ok');
    });

    $('btn-confirm-rebind').addEventListener('click', async () => {
      closeModal();
      const res = await api('POST', '/api/account/rebind', {});
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });

    $('btn-copy-machine-modal').addEventListener('click', () => copyText($('lic-info-machine').textContent, '机器码已复制'));
    $('btn-open-data-dir').addEventListener('click', async () => {
      const res = await api('POST', '/api/system/open-data-dir', {});
      if (!res.ok && res.error) showToast(res.error, 'danger');
    });
    $('btn-license-refresh').addEventListener('click', async () => {
      const btn = $('btn-license-refresh');
      btn.disabled = true;
      btn.textContent = '刷新中…';
      try {
        const res = await api('POST', '/api/license/refresh', {});
        if (res.snapshot) {
          state.snapshot = res.snapshot;
          closeModal();
          renderStage();
        }
        if (!res.ok) {
          const box = $('lic-modal-alert');
          box.textContent = res.error || '刷新失败。';
          box.classList.remove('hidden');
          return;
        }
        if (res.license) renderLicenseInfoModal(res.license);
        showToast(res.message || '授权状态已刷新', 'ok');
      } finally {
        btn.disabled = false;
        btn.textContent = '刷新授权';
      }
    });
    $('btn-lic-switch-apply').addEventListener('click', async () => {
      const code = $('lic-switch-input').value.trim();
      const box = $('lic-modal-alert');
      box.classList.add('hidden');
      const res = await api('POST', '/api/license/activate', { code });
      if (!res.ok) {
        box.textContent = res.error || '更换卡密失败。';
        box.classList.remove('hidden');
        return;
      }
      if (res.snapshot) {
        state.snapshot = res.snapshot;
        renderLicenseInfoModal(res.snapshot.license || {});
      }
      $('lic-switch-input').value = '';
      $('lic-switch-details').open = false;
      showToast('已更换并激活新授权', 'ok');
    });
    $('btn-license-unbind').addEventListener('click', () => {
      $('lic-unbind-confirm').classList.remove('hidden');
    });
    $('btn-unbind-cancel').addEventListener('click', () => {
      $('lic-unbind-confirm').classList.add('hidden');
    });
    $('btn-unbind-confirm').addEventListener('click', async () => {
      const btn = $('btn-unbind-confirm');
      btn.disabled = true;
      try {
        const res = await api('POST', '/api/license/unbind', {});
        if (!res.ok) {
          const box = $('lic-modal-alert');
          box.textContent = res.error || '解绑失败。';
          box.classList.remove('hidden');
          $('lic-unbind-confirm').classList.add('hidden');
          return;
        }
        closeModal();
        if (res.snapshot) {
          state.snapshot = res.snapshot;
          renderStage();
        }
        showToast(res.message || '本机已解绑', 'ok');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-check-updates-now').addEventListener('click', async () => {
      const btn = $('btn-check-updates-now');
      btn.disabled = true;
      btn.textContent = '检查中…';
      try {
        const res = await api('POST', '/api/updates/check', {});
        if (res.update && state.snapshot) {
          state.snapshot.update = res.update;
          state.bannerDismissed = false;
          renderUpdateUI();
        }
      } finally {
        btn.disabled = false;
        btn.textContent = '立即检查更新';
      }
    });
    $('btn-copy-sha').addEventListener('click', () => copyText($('upd-sha-text').textContent, 'SHA-256 已复制'));
    $('btn-open-portal').addEventListener('click', () => {
      const url = state.snapshot?.update?.portal_url;
      if (url) api('POST', '/api/system/open-url', { url });
    });
    $('btn-open-download').addEventListener('click', () => {
      const url = state.snapshot?.update?.download_url;
      if (url) api('POST', '/api/system/open-url', { url });
    });
  }

  async function init() {
    initTheme();
    bindEvents();
    try {
      const res = await api('GET', '/api/state');
      if (res.snapshot) {
        state.snapshot = res.snapshot;
        renderStage();
      }
    } catch {
      showToast('无法连接本机界面服务，请重新启动应用。', 'danger');
    }
    connectEvents();
  }

  init();
})();
