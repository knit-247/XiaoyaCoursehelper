(() => {
  'use strict';

  const MOON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
  const SUN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';

  const BASE_QUEUE = [
    { id: 'v1', title: '4.2 二叉树遍历与线索化.mp4', course: '数据结构与算法', kind: '自主观看', progress: 32, playable: true, checked: true, state: '待处理' },
    { id: 'v2', title: '3.3 TCP 拥塞控制与滑动窗口.mp4', course: '计算机网络', kind: '自主观看', progress: 15, playable: true, checked: true, state: '待处理' },
    { id: 'd1', title: '第5章 敏捷开发与迭代实践.pptx', course: '软件工程导论', kind: '自主观看', progress: 0, playable: true, checked: true, state: '待处理' },
    { id: 'v3', title: '2.4 连续型随机变量与正态分布.mp4', course: '概率论与数理统计', kind: '自主观看', progress: 42, playable: true, checked: true, state: '待处理' },
    { id: 'hw1', title: '实验报告三：进程调度算法仿真', course: '操作系统原理', kind: '作业', progress: null, playable: false, checked: false, state: '需手动处理' },
  ];

  const BASE_DONE = [
    { id: 'done1', title: '4.1 树的基本概念与存储结构.mp4', course: '数据结构与算法', evidence: '平台进度 100% · 资源页完成标记确认 · 离页复查通过', fresh: false },
    { id: 'done2', title: '3.1 传输层多路复用与 UDP 协议.mp4', course: '计算机网络', evidence: '平台进度 100% · 资源页完成标记确认 · 离页复查通过', fresh: false },
  ];

  const BASE_QUIZ = [
    {
      id: 'q1', num: 1, type: '单选', kind: 'single',
      stem: '关于时间片轮转（Round-Robin）调度算法，下列说法正确的是？',
      options: [
        'A. 时间片越大，系统交互响应速度越快',
        'B. 时间片过大时会退化为先来先服务（FCFS）算法',
        'C. 该算法无法支持多道分时系统',
        'D. 短作业总是严格优先于长作业完成',
      ],
      picked: [1],
      summary: 'B. 时间片过大时会退化为先来先服务（FCFS）算法',
    },
    {
      id: 'q2', num: 2, type: '多选', kind: 'multi',
      stem: '系统发生死锁必须同时满足的四个必要条件包括以下哪些？',
      options: ['A. 互斥条件', 'B. 请求并保持条件', 'C. 不可剥夺条件', 'D. 循环等待条件'],
      picked: [0, 1, 2, 3],
      summary: 'A. 互斥条件；B. 请求并保持条件；C. 不可剥夺条件；D. 循环等待条件',
    },
    {
      id: 'q3', num: 3, type: '判断', kind: 'tf',
      stem: '在分页存储管理系统中，页表用于建立逻辑页号与物理内存块号之间的映射关系。',
      options: ['正确', '错误'],
      picked: [0],
      summary: '正确',
    },
    {
      id: 'q4', num: 4, type: '填空', kind: 'blank',
      stem: '银行家算法在分配资源前先检查系统是否处于 ____ 状态以避免死锁，所有共享资源的分配与回收由 ____ 统一协调。',
      blanks: ['安全', '操作系统'],
      summary: '第1空：安全 · 第2空：操作系统',
    },
  ];

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const winEl = $('demo-window');
  const mainBody = $('demo-main-body');
  if (!winEl || !mainBody) return;

  const state = {
    theme: 'light',
    view: 'queue',
    scene: 'queue',
    playing: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    autoCycle: true,
    speed: 4,
    protectSpeed: false,
    phase: 'play1',
    elapsedMs: 0,
    queue: [],
    done: [],
    activeTaskId: 'v1',
    archivingId: '',
    evidenceStep: 0,
    quizStates: ['idle', 'idle', 'idle', 'idle'],
    selectedQ: 0,
    timer: null,
    lastTick: 0,
  };

  function resetQueueData() {
    state.queue = BASE_QUEUE.map((t) => ({ ...t }));
    state.done = BASE_DONE.map((d) => ({ ...d }));
    state.activeTaskId = 'v1';
    state.archivingId = '';
    state.protectSpeed = false;
    state.evidenceStep = 0;
    state.phase = 'play1';
    state.speed = 4;
  }

  function resetQuizData(filledAll = false) {
    state.quizStates = filledAll ? ['done', 'done', 'done', 'done'] : ['idle', 'idle', 'idle', 'idle'];
    state.selectedQ = 0;
  }

  function setStatus(text, tone, badgeText, narration, stepBadge) {
    const dot = $('demo-status-dot');
    const txt = $('demo-status-text');
    const pill = $('demo-status-pill');
    const nar = $('demo-narration-text');
    const sBadge = $('demo-step-badge');
    if (dot) dot.className = 'status-pulse' + (tone ? ` ${tone}` : '');
    if (txt) txt.textContent = text;
    if (pill && badgeText) pill.textContent = badgeText;
    if (nar && narration) nar.textContent = narration;
    if (sBadge && stepBadge) sBadge.textContent = stepBadge;
  }

  function updateCounts(popDone = false) {
    const qEl = $('demo-count-queue');
    const dEl = $('demo-count-done');
    if (qEl) qEl.textContent = String(state.queue.length);
    if (dEl) {
      dEl.textContent = String(state.done.length);
      if (popDone) {
        dEl.classList.add('pop');
        setTimeout(() => dEl.classList.remove('pop'), 360);
      }
    }
  }

  function updateHeaderAndNav() {
    const meta = {
      queue: ['学习队列', '严格依据平台 100% 进度与完成标记核验'],
      done: ['已完成记录', '每项均已通过平台 100% 进度、完成标记与离页复查'],
      quiz: ['AI 答题', '读取正式答题页并生成建议，回读确认后由你手动交卷'],
    }[state.view];
    $('demo-page-title').textContent = meta[0];
    $('demo-page-sub').textContent = meta[1];

    document.querySelectorAll('.demo-nav-item').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.nav === state.view);
    });
    document.querySelectorAll('.demo-scene-tab').forEach((tab) => {
      const active = tab.dataset.scene === state.scene;
      tab.classList.toggle('active', active);
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }

  function renderQueueView() {
    const speeds = [1, 2, 4];
    const effectiveSpeed = state.protectSpeed ? 2 : state.speed;
    const speedBtns = speeds.map((sp) => {
      const isProtect = state.protectSpeed && sp === 2;
      const cls = isProtect ? 'active-warn' : (effectiveSpeed === sp ? 'active' : '');
      return `<button type="button" class="${cls}" data-speed="${sp}">${sp}×</button>`;
    }).join('');

    const rows = state.queue.map((t) => {
      const isActive = t.id === state.activeTaskId;
      const isArchiving = t.id === state.archivingId;
      let rowCls = 'dq-row';
      if (!t.playable) rowCls += ' is-manual';
      else if (isArchiving) rowCls += ' is-verified is-archiving';
      else if (isActive && state.phase === 'verified') rowCls += ' is-verified';
      else if (isActive && state.protectSpeed) rowCls += ' is-protect';
      else if (isActive) rowCls += ' is-active';

      let stateTag = `<span class="d-tag d-tag-muted">${esc(t.state)}</span>`;
      if (isActive && state.phase === 'play1') stateTag = `<span class="d-tag d-tag-blue">播放中 ${state.speed}×</span>`;
      else if (isActive && state.phase === 'protect') stateTag = '<span class="d-tag d-tag-warn">片尾降 2×</span>';
      else if (isActive && state.phase === 'verify') stateTag = '<span class="d-tag d-tag-blue">离页复查…</span>';
      else if (isActive && (state.phase === 'verified' || isArchiving)) stateTag = '<span class="d-tag d-tag-ok">已核实完成 ✓</span>';
      else if (isActive && state.phase === 'play2') stateTag = `<span class="d-tag d-tag-blue">播放中 ${state.speed}×</span>`;

      let fillCls = 'dq-bar-fill';
      if (isActive && (state.phase === 'play1' || state.phase === 'play2') && state.playing) fillCls += ' shimmer';
      else if (isActive && state.phase === 'protect') fillCls += ' warn';
      else if (isActive && (state.phase === 'verify' || state.phase === 'verified')) fillCls += ' ok';

      const pct = t.progress === null ? '—' : `${Math.round(t.progress)}%`;
      const fillW = t.progress === null ? 0 : Math.min(100, Math.max(0, t.progress));
      const bpTag = isActive ? '<span class="d-tag d-tag-blue">当前断点</span>' : '';
      const typeTag = t.playable
        ? '<span class="d-tag d-tag-blue">自主观看</span>'
        : '<span class="d-tag d-tag-muted">作业</span>';

      return `
        <div class="${rowCls}" data-task-id="${t.id}">
          <span class="dq-check ${t.checked ? 'checked' : ''}">${t.checked ? '✓' : ''}</span>
          <div class="dq-task-main">
            <div class="dq-task-title">${esc(t.title)}</div>
            <div class="dq-task-sub"><span>${esc(t.course)}</span>${bpTag}</div>
          </div>
          <div class="dq-col-type">${typeTag}</div>
          <div class="dq-prog">
            <div class="dq-bar-track"><div class="${fillCls}" data-bar="${t.id}" style="width:${fillW}%"></div></div>
            <span class="dq-pct" data-pct="${t.id}">${pct}</span>
          </div>
          <div class="dq-col-state">${stateTag}</div>
        </div>`;
    }).join('');

    const evHtml = state.evidenceStep > 0
      ? `<div class="dq-evidence-bar">
           <span class="${state.evidenceStep >= 1 ? 'ev-ok' : ''}">100% 进度 ${state.evidenceStep >= 1 ? '✓' : '·'}</span>
           <span class="${state.evidenceStep >= 2 ? 'ev-ok' : ''}">完成标记 ${state.evidenceStep >= 2 ? '✓' : '·'}</span>
           <span class="${state.evidenceStep >= 3 ? 'ev-ok' : ''}">离页复查 ${state.evidenceStep >= 3 ? '✓' : '·'}</span>
         </div>`
      : '<div class="dq-evidence-bar"><span>仅凭平台真实完成标记归档 · 作业项自动跳过</span></div>';

    mainBody.innerHTML = `
      <div class="dq-bar">
        <div class="dq-bar-left">
          <button type="button" class="dq-btn dq-btn-ink" data-action="toggle-play">${state.playing ? '⏸ 暂停并保留断点' : '▶ 开始所选自主观看'}</button>
          <button type="button" class="dq-btn" data-action="trial">10 秒试播</button>
        </div>
        <div class="dq-speed-wrap">
          <span>倍速</span>
          <div class="dq-speed-seg">${speedBtns}</div>
        </div>
      </div>
      <div class="dq-table">
        <div class="dq-thead">
          <span></span>
          <span>学习任务与课程</span>
          <span class="dq-col-type">任务类型</span>
          <span>平台进度</span>
          <span class="dq-col-state">状态</span>
        </div>
        ${rows}
      </div>
      <div class="dq-dock">
        <div class="dq-dock-btns">
          <button type="button" class="dq-btn dq-btn-accent" data-action="switch-quiz">切换体验 AI 答题 →</button>
        </div>
        ${evHtml}
      </div>`;
  }

  function renderDoneView() {
    const cards = state.done.map((d) => `
      <div class="dh-card ${d.fresh ? 'dh-new' : ''}">
        <div>
          <div class="dh-title">${esc(d.title)} <span class="d-tag d-tag-muted">${esc(d.course)}</span></div>
          <div class="dh-ev">✓ ${esc(d.evidence)}</div>
        </div>
        <span class="d-tag d-tag-ok">${d.fresh ? '刚刚归档' : '已核验'}</span>
      </div>`).join('');
    mainBody.innerHTML = `
      <div class="dh-list">${cards}</div>
      <div class="dq-dock" style="margin-top:auto">
        <button type="button" class="dq-btn dq-btn-ink" data-action="back-queue">← 返回实时学习队列</button>
        <span class="dq-evidence-bar"><span class="ev-ok">共 ${state.done.length} 项通过离页复查</span></span>
      </div>`;
  }

  function renderQuizView() {
    const doneCount = state.quizStates.filter((s) => s === 'done').length;
    const cards = BASE_QUIZ.map((q, idx) => {
      const st = state.quizStates[idx];
      const active = idx === state.selectedQ ? 'active' : '';
      let badge = '<span class="d-tag d-tag-muted">待处理</span>';
      if (st === 'thinking') badge = '<span class="d-tag d-tag-blue">生成中…</span>';
      else if (st === 'filling') badge = '<span class="d-tag d-tag-warn">回填回读…</span>';
      else if (st === 'done') badge = '<span class="d-tag d-tag-ok">已填写并回读</span>';

      const ansLine = st === 'done' || st === 'filling'
        ? `<div class="qz-card-ans">AI: ${esc(q.summary)}</div>`
        : '<div class="qz-card-ans" style="opacity:0.5">等待 DeepSeek 读取题干…</div>';

      return `
        <button type="button" class="qz-card ${active}" data-q-idx="${idx}">
          <div class="qz-card-top">
            <span class="qz-card-left">第 ${q.num} 题 <span class="d-tag d-tag-muted">${q.type}</span></span>
            ${badge}
          </div>
          <div class="qz-card-stem">${esc(q.stem)}</div>
          ${ansLine}
        </button>`;
    }).join('');

    const cur = BASE_QUIZ[state.selectedQ];
    const curSt = state.quizStates[state.selectedQ];
    const showAnswer = curSt === 'filling' || curSt === 'done';

    let bodyHtml = '';
    if (cur.kind === 'blank') {
      bodyHtml = `<div class="qz-blanks">${cur.blanks.map((val, bi) => `
        <div class="qz-blank-row">
          <span class="d-tag d-tag-muted">第 ${bi + 1} 空</span>
          <span class="qz-blank-slot">${showAnswer ? esc(val) : '等待回填…'}</span>
        </div>`).join('')}</div>`;
    } else {
      const sq = cur.kind === 'multi' ? ' sq' : '';
      bodyHtml = `<div class="qz-options">${cur.options.map((opt, oi) => {
        const picked = showAnswer && cur.picked.includes(oi);
        return `<div class="qz-opt ${picked ? 'picked' : ''}">
          <span class="qz-opt-dot${sq}">${picked ? '✓' : ''}</span>
          <span>${esc(opt)}</span>
        </div>`;
      }).join('')}</div>`;
    }

    let aiBox = '<div class="qz-ai-box thinking">等待 AI 生成建议（仅读取当前题干与选项，不接触账号信息）</div>';
    if (curSt === 'thinking') aiBox = '<div class="qz-ai-box thinking">DeepSeek 正在解析题干并比对选项…</div>';
    else if (curSt === 'filling') aiBox = `<div class="qz-ai-box thinking">正在写入页面控件并逐项回读核对：${esc(cur.summary)}</div>`;
    else if (curSt === 'done') aiBox = `<div class="qz-ai-box">✓ 已填写并回读一致：${esc(cur.summary)}</div>`;

    mainBody.innerHTML = `
      <div class="qz-head">
        <div class="qz-title-group">
          <strong>第三章 进程调度与死锁随堂测验</strong>
          <span class="d-tag ${doneCount === 4 ? 'd-tag-ok' : 'd-tag-blue'}">已回填并回读 ${doneCount}/4 题</span>
        </div>
        <span class="d-tag d-tag-ok"><i class="dot-ok"></i> AI 答题助手 · 已就绪</span>
      </div>
      <div class="qz-split">
        <div class="qz-list">${cards}</div>
        <div class="qz-detail">
          <div class="qz-detail-head">
            <span><span class="d-tag d-tag-blue">第 ${cur.num} 题</span> <span class="d-tag d-tag-muted">${cur.type}</span></span>
            <span class="d-tag ${curSt === 'done' ? 'd-tag-ok' : 'd-tag-muted'}">${curSt === 'done' ? '已填写并回读' : (curSt === 'idle' ? '待处理' : '处理中…')}</span>
          </div>
          <div class="qz-stem">${esc(cur.stem)}</div>
          ${bodyHtml}
          ${aiBox}
        </div>
      </div>
      <div class="qz-footer">
        <div class="dq-dock-btns">
          <button type="button" class="dq-btn dq-btn-accent" data-action="replay-quiz">⚡ 快速答题（生成并回填）</button>
          <button type="button" class="dq-btn" data-action="back-queue">返回学习队列</button>
        </div>
        <span class="qz-safety">✓ 仅回填页面控件，绝不自动交卷，请人工核对后提交</span>
      </div>`;
  }

  function renderCurrentView() {
    updateHeaderAndNav();
    updateCounts();
    if (state.view === 'queue') renderQueueView();
    else if (state.view === 'done') renderDoneView();
    else renderQuizView();
  }

  window.__xiaoyaDemoState = { state, BASE_QUIZ, MOON_SVG, SUN_SVG, resetQueueData, resetQuizData, setStatus, updateCounts, renderCurrentView };
})();

(() => {
  'use strict';

  const ctx = window.__xiaoyaDemoState;
  if (!ctx) return;

  const { state, MOON_SVG, SUN_SVG, resetQueueData, resetQuizData, setStatus, updateCounts, renderCurrentView } = ctx;
  const $ = (id) => document.getElementById(id);
  const winEl = $('demo-window');
  const mainBody = $('demo-main-body');

  const QUEUE_DURATION = 11200;
  const QUIZ_DURATION = 10400;

  function applyTheme(theme) {
    state.theme = theme === 'dark' ? 'dark' : 'light';
    winEl.dataset.theme = state.theme;
    const switchBtn = $('demo-theme-switch');
    const railBtn = $('demo-rail-theme');
    if (switchBtn) {
      switchBtn.querySelector('.ctrl-theme-label').textContent = state.theme === 'dark' ? '浅瓷白外观' : '曜石深色';
    }
    if (railBtn) {
      railBtn.innerHTML = state.theme === 'dark' ? SUN_SVG : MOON_SVG;
    }
  }

  function updatePlayButton() {
    const btn = $('demo-play-toggle');
    const lbl = $('demo-play-label');
    if (btn) btn.setAttribute('aria-pressed', state.playing ? 'true' : 'false');
    if (lbl) lbl.textContent = state.playing ? '暂停演示' : '继续演示';
  }

  function setSceneProgress(pct) {
    document.querySelectorAll('.demo-scene-tab').forEach((tab) => {
      tab.style.setProperty('--scene-pct', tab.dataset.scene === state.scene ? `${Math.min(100, Math.max(0, pct))}%` : '0%');
    });
  }

  function patchBar(taskId, pct) {
    const bar = mainBody.querySelector(`[data-bar="${taskId}"]`);
    const label = mainBody.querySelector(`[data-pct="${taskId}"]`);
    if (bar) bar.style.width = `${Math.min(100, Math.max(0, pct))}%`;
    if (label) label.textContent = `${Math.round(pct)}%`;
  }

  function startScene(scene, manual = false) {
    state.scene = scene;
    state.view = scene;
    state.elapsedMs = 0;
    if (manual) state.autoCycle = false;

    if (scene === 'queue') {
      resetQueueData();
      setStatus(
        '正在 4× 自主观看：4.2 二叉树遍历与线索化.mp4 · 实时读取平台进度',
        '',
        '播放中 4×',
        '步骤 1/4：默认 4× 稳速播放，持续跟踪平台真实回传进度',
        '智能队列演示'
      );
    } else {
      resetQuizData(!state.playing);
      setStatus(
        'AI 答题助手已就绪：读取 4 道随堂测验题干，不接触账号信息',
        '',
        'AI 分栏审阅',
        '步骤 1/4：左右分栏完整呈现题干，逐题生成建议并回填回读',
        'AI 答题演示'
      );
    }
    setSceneProgress(0);
    renderCurrentView();
  }

  function stepQueueTimeline(ms) {
    const v1 = state.queue.find((t) => t.id === 'v1');
    const v2 = state.queue.find((t) => t.id === 'v2');

    if (ms < 3200) {
      const p = 32 + (ms / 3200) * 56;
      if (v1) v1.progress = p;
      if (state.phase !== 'play1') {
        state.phase = 'play1';
        state.protectSpeed = false;
        state.evidenceStep = 0;
        renderCurrentView();
      } else if (state.view === 'queue') {
        patchBar('v1', p);
      }
      return;
    }

    if (ms < 5200) {
      const p = 88 + ((ms - 3200) / 2000) * 12;
      if (v1) v1.progress = Math.min(100, p);
      if (state.phase !== 'protect') {
        state.phase = 'protect';
        state.protectSpeed = true;
        setStatus(
          '检测到短片尾，自动降速至 2× 保护 · 保障平台完整回传 100%',
          'warn',
          '片尾降 2× 保护',
          '步骤 2/4：接近片尾或进度停滞时自动降 2× 保护，避免漏判进度',
          '智能队列演示'
        );
        renderCurrentView();
      } else if (state.view === 'queue') {
        patchBar('v1', Math.min(100, p));
      }
      return;
    }

    if (ms < 7000) {
      if (v1) v1.progress = 100;
      const evStep = ms < 5800 ? 1 : (ms < 6400 ? 2 : 3);
      if (state.phase !== 'verify' || state.evidenceStep !== evStep) {
        state.phase = 'verify';
        state.protectSpeed = false;
        state.evidenceStep = evStep;
        setStatus(
          '进度已达 100%，正在返回任务列表执行离页复查与完成标记核验…',
          'ok',
          '三重证据核验',
          '步骤 3/4：核实 100% 进度 + 资源页完成标记 + 离页复查通过后才归档',
          '智能队列演示'
        );
        renderCurrentView();
      }
      return;
    }

    if (ms < 7850) {
      if (state.phase !== 'verified') {
        state.phase = 'verified';
        state.evidenceStep = 3;
        state.archivingId = 'v1';
        setStatus(
          '核验通过！已归档「4.2 二叉树遍历与线索化.mp4」至已完成列表',
          'ok',
          '已核实完成 ✓',
          '步骤 4/4：确认平台真实完成后自动归档，并无缝衔接下一项任务',
          '智能队列演示'
        );
        renderCurrentView();
      }
      return;
    }

    if (state.phase !== 'play2') {
      state.phase = 'play2';
      state.archivingId = '';
      state.queue = state.queue.filter((t) => t.id !== 'v1');
      if (!state.done.some((d) => d.id === 'v1')) {
        state.done.unshift({
          id: 'v1',
          title: '4.2 二叉树遍历与线索化.mp4',
          course: '数据结构与算法',
          evidence: '平台进度 100% · 资源页完成标记确认 · 离页复查通过',
          fresh: true,
        });
      }
      state.activeTaskId = 'v2';
      updateCounts(true);
      setStatus(
        '自动衔接下一项：正在 4× 观看「3.3 TCP 拥塞控制与滑动窗口.mp4」',
        '',
        '自动连播中',
        '步骤 4/4：已归档至「已完成」（可点左侧栏查看），并自动续播下一节',
        '智能队列演示'
      );
      renderCurrentView();
    }

    const p2 = 15 + ((ms - 7850) / (QUEUE_DURATION - 7850)) * 45;
    if (v2) v2.progress = Math.min(62, p2);
    if (state.view === 'queue') patchBar('v2', Math.min(62, p2));
  }

  function stepQuizTimeline(ms) {
    // 4 questions paced across ~8.2s, followed by final read-back hold
    const perQ = 1950;
    const idx = Math.min(3, Math.floor(ms / perQ));
    const local = ms - idx * perQ;
    let changed = false;

    for (let i = 0; i < 4; i += 1) {
      let target = 'idle';
      if (ms >= perQ * 4) target = 'done';
      else if (i < idx) target = 'done';
      else if (i === idx) target = local < 650 ? 'thinking' : (local < 1300 ? 'filling' : 'done');
      if (state.quizStates[i] !== target) {
        state.quizStates[i] = target;
        changed = true;
      }
    }

    if (ms < perQ * 4 && state.selectedQ !== idx) {
      state.selectedQ = idx;
      changed = true;
    }

    if (changed) {
      const doneN = state.quizStates.filter((s) => s === 'done').length;
      if (doneN === 4) {
        setStatus(
          '4/4 题已回填并回读一致 · 绝不自动交卷，请人工核对后手动提交',
          'ok',
          '等待人工交卷',
          '全部 4 题（单选/多选/判断/填空）已完成回填并回读校验，绝不自动交卷',
          'AI 答题演示'
        );
      } else {
        const curType = ['单选', '多选', '判断', '填空'][idx];
        const act = state.quizStates[idx] === 'thinking' ? 'DeepSeek 正在解析题干' : '写入页面控件并逐项回读核对';
        setStatus(
          `正在处理第 ${idx + 1} 题（${curType}）：${act}…`,
          state.quizStates[idx] === 'filling' ? 'warn' : '',
          `已回读 ${doneN}/4 题`,
          `步骤 ${idx + 1}/4：支持单选、多选、判断与多空填空，逐题写入并回读核验`,
          'AI 答题演示'
        );
      }
      renderCurrentView();
    }
  }

  function tick() {
    const now = performance.now();
    const dt = Math.min(180, now - state.lastTick);
    state.lastTick = now;

    if (state.playing && state.view === state.scene) {
      state.elapsedMs += dt;
      const total = state.scene === 'queue' ? QUEUE_DURATION : QUIZ_DURATION;
      setSceneProgress((state.elapsedMs / total) * 100);

      if (state.scene === 'queue') stepQueueTimeline(state.elapsedMs);
      else stepQuizTimeline(state.elapsedMs);

      if (state.elapsedMs >= total) {
        if (state.autoCycle) {
          startScene(state.scene === 'queue' ? 'quiz' : 'queue', false);
        } else {
          startScene(state.scene, false);
        }
      }
    }
    state.timer = requestAnimationFrame(tick);
  }

  // Event bindings
  document.querySelectorAll('.demo-scene-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      state.playing = true;
      updatePlayButton();
      startScene(tab.dataset.scene, true);
    });
  });

  document.querySelectorAll('.demo-nav-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.nav;
      state.autoCycle = false;
      if (target === 'done') {
        state.view = 'done';
        setStatus(`已完成列表：共 ${state.done.length} 项通过平台三重证据核验`, 'ok', '已完成归档', '点击「学习队列」或「AI 答题」可继续观看实时动态演示', '自由探索');
        renderCurrentView();
      } else {
        state.playing = true;
        updatePlayButton();
        startScene(target, true);
      }
    });
  });

  const toggleTheme = () => applyTheme(state.theme === 'dark' ? 'light' : 'dark');
  const themeSwitch = $('demo-theme-switch');
  const railTheme = $('demo-rail-theme');
  if (themeSwitch) themeSwitch.addEventListener('click', toggleTheme);
  if (railTheme) railTheme.addEventListener('click', toggleTheme);

  const playToggle = $('demo-play-toggle');
  if (playToggle) {
    playToggle.addEventListener('click', () => {
      state.playing = !state.playing;
      updatePlayButton();
      if (state.view === 'queue') renderCurrentView();
    });
  }

  const replayBtn = $('demo-replay-btn');
  if (replayBtn) {
    replayBtn.addEventListener('click', () => {
      state.playing = true;
      updatePlayButton();
      startScene(state.scene, true);
    });
  }

  mainBody.addEventListener('click', (e) => {
    const speedBtn = e.target.closest('[data-speed]');
    if (speedBtn) {
      state.speed = Number(speedBtn.dataset.speed) || 4;
      state.protectSpeed = false;
      setStatus(`已切换播放倍速为 ${state.speed}× · 短片尾仍自动启用 2× 保护`, '', `倍速 ${state.speed}×`);
      renderCurrentView();
      return;
    }

    const qCard = e.target.closest('[data-q-idx]');
    if (qCard) {
      state.autoCycle = false;
      state.playing = false;
      updatePlayButton();
      state.selectedQ = Number(qCard.dataset.qIdx) || 0;
      if (state.quizStates[state.selectedQ] === 'idle') state.quizStates[state.selectedQ] = 'done';
      renderCurrentView();
      return;
    }

    const actionEl = e.target.closest('[data-action]');
    if (actionEl) {
      const act = actionEl.dataset.action;
      if (act === 'toggle-play') {
        state.playing = !state.playing;
        updatePlayButton();
        setStatus(state.playing ? '已从断点恢复播放…' : '已暂停并保留当前学习断点', state.playing ? '' : 'warn', state.playing ? '播放中' : '已暂停');
        renderCurrentView();
      } else if (act === 'trial') {
        setStatus('10 秒试运行已启动 · 到时自动暂停，绝不把本机计时当作平台完成', 'warn', '10 秒试播');
      } else if (act === 'switch-quiz') {
        state.playing = true;
        updatePlayButton();
        startScene('quiz', true);
      } else if (act === 'back-queue') {
        state.playing = true;
        updatePlayButton();
        startScene('queue', true);
      } else if (act === 'replay-quiz') {
        state.playing = true;
        updatePlayButton();
        startScene('quiz', true);
      }
      return;
    }

    const taskRow = e.target.closest('[data-task-id]');
    if (taskRow) {
      const id = taskRow.dataset.taskId;
      const item = state.queue.find((t) => t.id === id);
      if (item && !item.playable) {
        setStatus('「实验报告三」属于手动作业，队列会自动跳过，绝不误操作', 'warn', '安全隔离');
      } else if (item) {
        item.checked = !item.checked;
        renderCurrentView();
      }
    }
  });

  applyTheme('light');
  updatePlayButton();
  startScene('queue', false);
  state.lastTick = performance.now();
  state.timer = requestAnimationFrame(tick);
})();
