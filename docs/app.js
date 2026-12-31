/* agentmd v0.5.1 — Static Showcase Client Script
 * Zero dependencies, zero innerHTML, accessible keyboard + ARIA interactions.
 */
(function () {
  'use strict';

  /* 1. Theme Toggle (data-theme + localStorage + OS fallback) */
  var themeToggle = document.getElementById('theme-toggle');
  var root = document.documentElement;

  function applyTheme(theme, persist) {
    var next = theme === 'dark' ? 'dark' : 'light';
    root.setAttribute('data-theme', next);
    if (themeToggle) {
      var isDark = next === 'dark';
      themeToggle.setAttribute('aria-pressed', String(isDark));
      themeToggle.setAttribute(
        'aria-label',
        isDark ? 'Switch to light theme' : 'Switch to dark theme'
      );
      var lbl = themeToggle.querySelector('.theme-label');
      if (lbl) {
        lbl.textContent = isDark ? 'Light' : 'Dark';
      }
    }
    if (persist) {
      try {
        localStorage.setItem('agentmd-theme', next);
      } catch (_err) {
        /* ignore storage errors in restricted contexts */
      }
    }
  }

  var initialTheme = root.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  applyTheme(initialTheme, false);

  if (themeToggle) {
    themeToggle.addEventListener('click', function () {
      var current = root.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      applyTheme(current === 'dark' ? 'light' : 'dark', true);
    });
  }

  /* 2. Accessible 1-Click Copy with Clipboard API + Textarea Fallback */
  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    ta.style.pointerEvents = 'none';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (_err) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function showCopyFeedback(btn, statusEl, message) {
    var origLabel = btn.getAttribute('data-orig-label') || btn.textContent;
    btn.setAttribute('data-orig-label', origLabel);
    btn.textContent = 'Copied';
    if (statusEl) {
      statusEl.textContent = message;
    }
    window.setTimeout(function () {
      btn.textContent = origLabel;
      if (statusEl && statusEl.textContent === message) {
        statusEl.textContent = '';
      }
    }, 2200);
  }

  var copyButtons = document.querySelectorAll('[data-copy-target]');
  copyButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var targetId = btn.getAttribute('data-copy-target');
      var statusId = btn.getAttribute('data-status-target');
      var targetEl = targetId ? document.getElementById(targetId) : null;
      var statusEl = statusId ? document.getElementById(statusId) : null;
      if (!targetEl) return;
      var text = (targetEl.textContent || '').trim();
      if (!text) return;

      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(text).then(
          function () {
            showCopyFeedback(btn, statusEl, 'Copied to clipboard');
          },
          function () {
            var ok = fallbackCopy(text);
            showCopyFeedback(
              btn,
              statusEl,
              ok ? 'Copied to clipboard' : 'Select and copy command'
            );
          }
        );
      } else {
        var ok = fallbackCopy(text);
        showCopyFeedback(
          btn,
          statusEl,
          ok ? 'Copied to clipboard' : 'Select and copy command'
        );
      }
    });
  });

  /* 3. Interactive 3-Step Workflow Tabs (Click + ArrowLeft/Right/Home/End) */
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]'));

  function activateTab(tab, shouldFocus) {
    tabs.forEach(function (t) {
      var isTarget = t === tab;
      t.setAttribute('aria-selected', String(isTarget));
      t.setAttribute('tabindex', isTarget ? '0' : '-1');
      var panelId = t.getAttribute('aria-controls');
      var panel = panelId ? document.getElementById(panelId) : null;
      if (panel) {
        panel.hidden = !isTarget;
      }
    });
    if (shouldFocus) {
      tab.focus();
    }
  }

  tabs.forEach(function (tab, idx) {
    tab.addEventListener('click', function () {
      activateTab(tab, false);
    });
    tab.addEventListener('keydown', function (ev) {
      var nextIdx = null;
      if (ev.key === 'ArrowRight' || ev.key === 'ArrowDown') {
        nextIdx = (idx + 1) % tabs.length;
      } else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowUp') {
        nextIdx = (idx - 1 + tabs.length) % tabs.length;
      } else if (ev.key === 'Home') {
        nextIdx = 0;
      } else if (ev.key === 'End') {
        nextIdx = tabs.length - 1;
      }
      if (nextIdx !== null) {
        ev.preventDefault();
        activateTab(tabs[nextIdx], true);
      }
    });
  });

  /* 4. Interactive 5-Figure Evidence Gallery */
  var FIGURES = [
    {
      meta: 'Figure 1 of 5 · hard_v2 (n = 20, Gemini Carbon)',
      title: 'Figure 1: Six-Variant Causal Surface Ablation',
      src: './figures/fig1_causal_ablation_n20.svg',
      width: 1180,
      height: 445,
      alt: 'Six-variant causal surface ablation on Gemini Carbon (hard_v2, n=20): Session Only lifts accuracy from 45% to 85% (+40.0pp), cuts tokens by 50.5%, and cuts duration by 33.2%.',
      caption:
        'Isolating only the 2.7 KB workflow protocol (Session Only) captures nearly the entire accuracy jump (45.0% -> 85.0%, +40.0pp, p_H = 0.0308) and delivers the largest token (-50.5%) and duration (-33.2%) cuts — solving 11/12 (91.7%) strictly out-of-distribution tasks (hh09-hh20) authored after h_r2 was frozen.',
      takeaway:
        'Key signal: Rules alone (45%, +0.0pp) and tool wrappers alone (65%, p_H = 0.6506) do not reach statistical significance.'
    },
    {
      meta: 'Figure 2 of 5 · Symmetric 5 x 4 x 20 Transfer Matrix',
      title: 'Figure 2: Four Gemini Tiers + Claude Sonnet 5.5 (hard_v2, n = 20)',
      src: './figures/fig2_four_tier_ladder.svg',
      width: 1220,
      height: 535,
      alt: 'Symmetric 5 by 4 by 20 transfer matrix across four Gemini tiers and Claude Sonnet 5.5 showing Session Only compressing tokens by 31.6% to 50.5% on Gemini and beating full Evolved across 5 of 5 models.',
      caption:
        'Without re-evolving a single word, Session Only compresses all 4 Gemini tiers into a tight 30.3k-34.5k tokens/task band (-31.6% to -50.5%, all p_H <= 0.0005) and eliminates Claude Sonnet 5.5 checklist tax (-13.2% tokens, p_H = 0.0003; -21.1% duration, p_H = 0.0120 vs textbook).',
      takeaway:
        'Key signal: Purple brackets confirm the 5/5 n=20 Scaffolding Overhead Paradox (Evolved adds +0.8k to +5.5k tokens/task on Gemini and +2.86k at p = 0.0003 on Claude).'
    },
    {
      meta: 'Figure 3 of 5 · 11 Plotted Evaluations Across 3 Families',
      title: 'Figure 3: Two Faces of the Human Checklist Tax (Textbook vs Seed)',
      src: './figures/fig3_checklist_tax_two_faces.svg',
      width: 1180,
      height: 585,
      alt: 'Scatter plot of Human Checklist Tax showing 6 of 6 Claude replications in the Double Tax quadrant and 4 of 4 Gemini tiers plus OpenAI Codex in the Latency and Timeout Tax quadrant.',
      caption:
        'Comparing the exact same curated 6-step checklist (textbook_baseline) against a 2-line seed yields positive wall-clock Latency Tax on 11/11 plotted evaluations across all 3 families.',
      takeaway:
        'Key signal: 6/6 Claude replications incur Double Tax (+9.8% to +25.1% tokens, +11.5% to +34.2% duration), while 4/4 Gemini tiers and OpenAI Codex (2/8 timeouts, -12.5pp accuracy, +14.6% duration) incur Latency/Timeout Tax.'
    },
    {
      meta: 'Figure 4 of 5 · Claude n = 20, Codex n = 8 & Headroom Law',
      title: 'Figure 4: Cross-Family / Cross-Runtime Transfer & Verbosity Headroom',
      src: './figures/fig4_cross_family_transfer.svg',
      width: 1200,
      height: 560,
      alt: 'Cross-family transfer on Claude n=20 and cross-runtime transfer on OpenAI Codex n=8 alongside the Baseline Verbosity Headroom correlation (r=-0.942, rho=-1.000).',
      caption:
        'Panel A contrasts complete 4-variant zero-shot transfer on Claude Sonnet 5.5 (n=20, agy) and OpenAI Codex CLI (n=8, codex: 100% accuracy, 0 timeouts, -57.0% gross tokens, -41.3% duration; Evolved pays +26.8% overhead — making the paradox 6/6). Panel B plots Baseline Verbosity Headroom across all 5 n=20 models.',
      takeaway:
        'Key signal: Seed KV-cache reads predict Session Only savings with r = -0.942 (perfect rank correlation rho = -1.000), while Claude 95% CI width collapses -53.0% on tokens and -40.7% on duration.'
    },
    {
      meta: 'Figure 5 of 5 · Direct Tool Turns & KV-Cache Prefix Re-Reads',
      title: 'Figure 5: Mechanistic Proof — Turn-Budget Compression & Timeout Collapse',
      src: './figures/fig5_mechanistic_turns_cache.svg',
      width: 1200,
      height: 540,
      alt: 'Mechanistic proof showing Codex agentic turns correlating r=+0.929 with gross tokens and Gemini KV-cache prefix reads rising +11.7% to +25.7% under checklists while dropping -10.4% to -44.6% under Session Only.',
      caption:
        'Panel A shows direct Codex tool turns clustering inside the evolved 4-6 turn budget (4.62 mean turns, 0 timeouts) vs 8.29 (Seed) and 8.67 (Textbook), correlating r = +0.9293 with gross tokens and r = 0.99999 between cache reads and gross tokens. Panel B exposes +11.7% to +25.7% Gemini KV-cache re-read inflation under Textbook.',
      takeaway:
        'Key signal: Session Only slashes Gemini KV-cache re-reads by -10.4% to -44.6% and collapses timeouts on Carbon (55% -> 15%) and Codex (12.5%/25% -> 0%).'
    }
  ];

  var figButtons = Array.prototype.slice.call(document.querySelectorAll('[data-fig-index]'));
  var figImg = document.getElementById('fig-img');
  var figMeta = document.getElementById('fig-meta');
  var figTitle = document.getElementById('fig-title');
  var figCaption = document.getElementById('fig-caption');
  var figTakeaway = document.getElementById('fig-takeaway');
  var figRawLink = document.getElementById('fig-raw-link');
  var figPrev = document.getElementById('fig-prev');
  var figNext = document.getElementById('fig-next');
  var currentFig = 0;

  function renderFigure(index) {
    var safeIdx = ((index % FIGURES.length) + FIGURES.length) % FIGURES.length;
    var item = FIGURES[safeIdx];
    currentFig = safeIdx;

    if (figImg) {
      figImg.setAttribute('src', item.src);
      figImg.setAttribute('alt', item.alt);
      figImg.setAttribute('width', String(item.width));
      figImg.setAttribute('height', String(item.height));
    }
    if (figMeta) figMeta.textContent = item.meta;
    if (figTitle) figTitle.textContent = item.title;
    if (figCaption) figCaption.textContent = item.caption;
    if (figTakeaway) figTakeaway.textContent = item.takeaway;
    if (figRawLink) figRawLink.setAttribute('href', item.src);

    figButtons.forEach(function (btn, idx) {
      var active = idx === safeIdx;
      btn.setAttribute('aria-pressed', String(active));
      btn.classList.toggle('is-active', active);
    });
  }

  figButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var idx = Number(btn.getAttribute('data-fig-index'));
      if (!Number.isNaN(idx)) {
        renderFigure(idx);
      }
    });
  });

  if (figPrev) {
    figPrev.addEventListener('click', function () {
      renderFigure(currentFig - 1);
    });
  }
  if (figNext) {
    figNext.addEventListener('click', function () {
      renderFigure(currentFig + 1);
    });
  }

  /* 5. Benchmark Table Family Filter */
  var filterButtons = Array.prototype.slice.call(document.querySelectorAll('[data-filter]'));
  var tbody = document.getElementById('benchmark-tbody');
  var tableCount = document.getElementById('table-count');

  function applyFilter(family) {
    if (!tbody) return;
    var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
    var visible = 0;
    rows.forEach(function (row) {
      var rowFam = row.getAttribute('data-family');
      var show = family === 'all' || rowFam === family;
      row.hidden = !show;
      if (show) visible += 1;
    });
    if (tableCount) {
      tableCount.textContent = 'Showing ' + visible + ' of ' + rows.length + ' evaluations';
    }
    filterButtons.forEach(function (btn) {
      var active = btn.getAttribute('data-filter') === family;
      btn.setAttribute('aria-pressed', String(active));
      btn.classList.toggle('is-active', active);
    });
  }

  filterButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var fam = btn.getAttribute('data-filter') || 'all';
      applyFilter(fam);
    });
  });
})();
