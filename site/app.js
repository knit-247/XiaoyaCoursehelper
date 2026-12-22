(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);

  function showToast(text) {
    const el = $('toast');
    if (!el) return;
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add('hidden'), 2400);
  }

  async function copy(text, label) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      showToast(label);
    } catch {
      showToast('复制失败，请手动选中复制');
    }
  }

  let currentSha = '';

  function safeDownloadHref(url) {
    const value = String(url || '').trim();
    if (!value) return '';
    if (/^(https?:\/\/|\/|\.\/)/i.test(value)) return value;
    return '';
  }

  function safeExternalHttps(url) {
    const value = String(url || '').trim();
    return /^https:\/\/[^\s]+$/i.test(value) ? value : '';
  }

  async function loadManifest() {
    try {
      const resp = await fetch('./version.json', { cache: 'no-cache' });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || data.schema !== 1) return;

      const ver = `v${data.latest_version}`;
      if ($('hero-version')) $('hero-version').textContent = ver;
      if ($('demo-ver-badge')) $('demo-ver-badge').textContent = ver;
      if ($('demo-rail-ver')) $('demo-rail-ver').textContent = `${ver} · 多校通用`;

      if (data.released_at && $('hero-date')) {
        $('hero-date').textContent = `${data.released_at} · Windows 10/11 (64位)`;
      }
      if (data.installer_name) {
        if ($('ps-cmd')) $('ps-cmd').textContent = `Get-FileHash .\\${data.installer_name} -Algorithm SHA256`;
      }
      if (data.size_mb && Number(data.size_mb) > 0 && $('meta-size')) {
        $('meta-size').textContent = `约 ${data.size_mb} MB · 无需管理员权限`;
      }
      const dlHref = safeDownloadHref(data.download_url)
        || (data.installer_name ? `./downloads/${encodeURIComponent(data.installer_name)}` : '');
      if (dlHref) {
        if ($('btn-primary-download')) $('btn-primary-download').href = dlHref;
        if ($('nav-download-btn')) $('nav-download-btn').href = dlHref;
      }
      const sha = String(data.sha256 || '').trim().toLowerCase();
      if (/^[0-9a-f]{64}$/.test(sha)) {
        currentSha = sha;
        if ($('sha-value')) $('sha-value').textContent = sha;
      }
      if (data.announcement && $('site-announcement') && $('site-announcement-text')) {
        $('site-announcement-text').textContent = data.announcement;
        $('site-announcement').classList.remove('hidden');
      }
      const repoUrl = safeExternalHttps(data.repo_url);
      if (repoUrl) {
        ['nav-github-btn', 'hero-github-btn', 'footer-github-link'].forEach((id) => {
          const el = $(id);
          if (el) {
            el.href = repoUrl;
            el.classList.remove('hidden');
          }
        });
      }
      const icp = String(data.icp_number || '').trim();
      if (icp && $('footer-icp')) {
        $('footer-icp').textContent = icp;
        $('footer-icp').classList.remove('hidden');
      }
      if ($('cl-version')) $('cl-version').textContent = ver;
      if ($('cl-date')) $('cl-date').textContent = data.released_at || '';
      if (Array.isArray(data.changelog) && data.changelog.length && $('cl-list')) {
        const list = $('cl-list');
        list.innerHTML = '';
        data.changelog.forEach((line) => {
          const li = document.createElement('li');
          li.textContent = line;
          list.appendChild(li);
        });
      }
    } catch {
      // Static fallback text remains visible when opened via file://.
    }
  }

  const copyShaBtn = $('btn-copy-sha');
  if (copyShaBtn) {
    copyShaBtn.addEventListener('click', () => {
      if (!currentSha) {
        showToast('当前版本 SHA-256 尚未发布，请稍后再试');
        return;
      }
      copy(currentSha, 'SHA-256 指纹已复制');
    });
  }
  const copyCmdBtn = $('btn-copy-cmd');
  if (copyCmdBtn) {
    copyCmdBtn.addEventListener('click', () => copy($('ps-cmd').textContent, '校验命令已复制'));
  }

  loadManifest();
})();
