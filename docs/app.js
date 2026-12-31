/* agentmd v0.6.0 — Static Showcase Client Script (Paper v2.1)
 * Zero dependencies, safe textContent-only DOM updates, accessible keyboard + ARIA interactions.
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

  /* 3. Interactive 5-Step Workflow Tabs (Click + ArrowLeft/Right/Home/End) */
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

  /* 4. Interactive 6-Figure Evidence Gallery (Paper v2.1) */
  var FIGURES = [
    {
      meta: 'Figure 1 of 6 · hard_v2 (n = 20, Gemini Carbon)',
      title: 'Figure 1: Six-Variant Causal Surface Ablation',
      src: './figures/fig1_causal_ablation_n20.svg',
      width: 1180,
      height: 445,
      alt: 'Six-variant causal surface ablation on Gemini Carbon (hard_v2, n=20): Session Only lifts accuracy from 45% to 85% (+40.0pp), cuts uncached tokens by 50.5%, and cuts duration by 33.2%.',
      caption:
        'Isolating only the 2.7 KB workflow protocol (Session Only) captures nearly the entire accuracy jump (45.0% -> 85.0%, +40.0pp, p_H = 0.0308) and delivers the largest uncached token (-50.5%) and duration (-33.2%) cuts — solving 11/12 (91.7%) strictly out-of-distribution tasks (hh09-hh20) authored after h_r2 was frozen.',
      takeaway:
        'Key signal: Rules alone (45%, +0.0pp) and tool wrappers alone (65%, p_H = 0.6506) do not reach statistical significance.'
    },
    {
      meta: 'Figure 2 of 6 · Symmetric 5 x 4 x 20 AGY Transfer Matrix',
      title: 'Figure 2: Four Gemini Tiers + Claude Sonnet 5.5 (hard_v2, n = 20)',
      src: './figures/fig2_four_tier_ladder.svg',
      width: 1220,
      height: 535,
      alt: 'Symmetric 5 by 4 by 20 AGY transfer matrix across four Gemini tiers and Claude Sonnet 5.5 showing Session Only compressing uncached tokens by 31.6% to 50.5% on Gemini and beating full Evolved across 5 of 5 models.',
      caption:
        'Without re-evolving a single word, Session Only compresses all 4 Gemini tiers into a tight 30.3k-34.5k uncached tokens/task band (-31.6% to -50.5%, all p_H <= 0.0005) and eliminates Claude Sonnet 5.5 checklist tax (-13.2% tokens, p_H = 0.0003; -21.1% duration, p_H = 0.0120 vs textbook).',
      takeaway:
        'Key signal: Purple brackets confirm the 5/5 AGY Scaffolding Overhead Paradox (Evolved adds +0.8k to +5.5k uncached tokens/task on Gemini and +2.86k at p = 0.0003 on Claude), extending to 6/6 with Codex n = 20.'
    },
    {
      meta: 'Figure 3 of 6 · 11 Plotted Evaluations Across 3 Families',
      title: 'Figure 3: Two Faces of the Human Checklist Tax (Textbook vs Seed)',
      src: './figures/fig3_checklist_tax_two_faces.svg',
      width: 1180,
      height: 585,
      alt: 'Scatter plot of Human Checklist Tax showing 6 of 6 Claude replications and OpenAI Codex n=20 in the Double Tax quadrant, and 4 of 4 Gemini tiers in the Latency and KV-Cache Tax quadrant.',
      caption:
        'Comparing the exact same curated 6-step checklist (textbook_baseline) against a 2-line seed yields positive wall-clock Latency Tax (+1.9% to +34.4%), gross token tax (+4.0% to +15.0%), and output token tax (+6.6% to +12.7%) across all 6/6 n = 20 models.',
      takeaway:
        'Key signal: 6/6 Claude replications and OpenAI Codex n = 20 (+7.0% gross, +12.4% dur p_H = 0.0024; +3.7% uncached OOD p_H = 0.0068) land in Double Tax, while 4/4 Gemini tiers land in Latency / KV-Cache Tax.'
    },
    {
      meta: 'Figure 4 of 6 · Codex n = 20 + OOD n = 12 & 6/6 Headroom Law',
      title: 'Figure 4: Cross-Runtime Codex Transfer & 6-Model Verbosity Headroom',
      src: './figures/fig4_cross_family_transfer.svg',
      width: 1220,
      height: 585,
      alt: 'Cross-runtime OpenAI Codex CLI n=20 gross token reduction (-62.7%) and zero-timeout OOD n=12 normalized uncached reduction (-6.8%), alongside the perfect 6-model Baseline Verbosity Headroom rank correlation (rho = -1.000).',
      caption:
        'Panel A shows complete OpenAI Codex CLI n = 20 transport-clean gross tokens (-62.7%, 100% acc, 0 timeouts, p_H = 0.0003) and zero-timeout strictly OOD n = 12 normalized uncached tokens (-6.8%, p_H = 0.0015, delta = -1.00; Evolved adds +2.7% overhead at p = 0.0376). Panel B plots normalized Baseline Verbosity Headroom across all 6/6 n = 20 models.',
      takeaway:
        'Key signal: Baseline KV-cache verbosity obeys a perfect monotonic Spearman rank correlation of rho = -1.000 across all 6/6 models (cache & gross), alongside Claude -53.0% token / -40.7% duration CI collapse.'
    },
    {
      meta: 'Figure 5 of 6 · Direct Codex n = 20 Turns & 6/6 KV-Cache Re-Reads',
      title: 'Figure 5: Mechanistic Proof — Turn Compression (r = 0.9364) & KV-Cache',
      src: './figures/fig5_mechanistic_turns_cache.svg',
      width: 1220,
      height: 585,
      alt: 'Mechanistic proof plotting 80 Codex n=20 runs with turns correlating r=+0.9364 with gross tokens, plus KV-cache prefix re-reads rising under Textbook on 6 of 6 models and dropping up to -67.5% under Session Only.',
      caption:
        'Panel A plots direct agentic tool turns vs gross tokens across all 80 transport-clean Codex n = 20 runs: Session Only clusters inside the 4-6 turn budget (4.65 mean turns, 0 timeouts) vs 8.45 (Seed) and 9.10 (Textbook), correlating r = +0.9364 (rho = +0.9241) with gross tokens and r = +0.8435 with OOD uncached tokens. Panel B exposes KV-cache inflation on 6/6 models under Textbook.',
      takeaway:
        'Key signal: Session Only slashes KV-cache prefix reads up to -44.6% (Carbon) and -67.5% (Codex) and collapses timeouts (Carbon 55% -> 15%; Codex 5%/10% -> 0%).'
    },
    {
      meta: 'Figure 6 of 6 · Wild OSS Corpus (N = 100) & Multi-Repo fix vs prune (N = 3)',
      title: 'Figure 6: Wild OSS Defect Prevalence & Static-to-Causal Validity',
      src: './figures/fig6_wild_corpus_and_fix_vs_prune.svg',
      width: 1220,
      height: 565,
      alt: 'Panel A shows defect prevalence across 100 flagship GitHub repos (96% missing turn budget, 82% bloat, 63% checklist tax, 38 of 38 multi-tool prose drift); Panel B compares 0-token agentmd fix vs causal agentmd prune across 3 real repos.',
      caption:
        'Panel A charts static defect prevalence across 100 flagship GitHub repositories (533 instruction files, 0 LLM tokens; AMD004 excluded due to partial-tree inflation): 96% lack turn budgets, 82% exceed 3,000 chars, 63% embed Checklist Tax, and 38/38 multi-tool prose repos drift. Panel B compares 0-token agentmd fix (7.41ms) against causal prune (1.53M tok) across tech-sentiment-radar, agy-rsi-lab, and 2nd-cam.',
      takeaway:
        'Key signal: Zero-token fix recovers 93.1% uncached / 59.2% gross / 52.4% duration savings (100% AMD002 precision) and beats prune on 2nd-cam (4/4 vs 3/4), while prune rescues agy-rsi-lab (0% -> 25% acc, -43.6% gross).'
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
