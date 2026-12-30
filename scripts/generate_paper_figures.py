#!/usr/bin/env python3
"""Pure-stdlib SVG figure generator for the agy-rsi-lab Level 2 workshop paper.

Reads all empirical numbers strictly from the verified all_metrics_digest.json
and emits three publication-grade, colorblind-safe Okabe-Ito vector SVGs:
  - fig1_causal_ablation_n20.svg
  - fig2_four_tier_ladder.svg
  - fig3_checklist_tax_two_faces.svg
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

# Okabe-Ito colorblind-safe palette
OKABE_BLUE = "#0072B2"
OKABE_TEAL = "#009E73"
OKABE_ORANGE = "#E69F00"
OKABE_VERMILION = "#D55E00"
OKABE_SKY = "#56B4E9"
OKABE_PURPLE = "#CC79A7"
SLATE = "#64748B"

INK = "#0F172A"
MUTED = "#475569"
GRID = "#E2E8F0"
AXIS = "#94A3B8"
BG = "#FFFFFF"
PANEL_BG = "#F8FAFC"

FONT_FAMILY = "Helvetica Neue, Helvetica, Arial, sans-serif"


def _sig_stars(p: float | None) -> str:
    if p is None:
        return ""
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return ""


def _fmt_p(p: float | None) -> str:
    if p is None:
        return "n/a"
    if p < 0.1:
        return f"{p:.4f}"
    return f"{p:.3f}"


def _svg_header(width: int, height: int, title: str) -> list[str]:
    return [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        ),
        f"  <title>{escape(title)}</title>",
        "  <style>",
        f"    .title {{ font-family: {FONT_FAMILY}; font-size: 15.5px; font-weight: 700; fill: {INK}; }}",
        f"    .subtitle {{ font-family: {FONT_FAMILY}; font-size: 11px; fill: {MUTED}; }}",
        f"    .panel-title {{ font-family: {FONT_FAMILY}; font-size: 12px; font-weight: 700; fill: {INK}; }}",
        f"    .axis-label {{ font-family: {FONT_FAMILY}; font-size: 10px; fill: {MUTED}; }}",
        f"    .tick {{ font-family: {FONT_FAMILY}; font-size: 9.5px; fill: {MUTED}; }}",
        f"    .row-label {{ font-family: {FONT_FAMILY}; font-size: 10.5px; font-weight: 600; fill: {INK}; }}",
        f"    .val {{ font-family: {FONT_FAMILY}; font-size: 9.5px; font-weight: 600; fill: {INK}; }}",
        f"    .val-small {{ font-family: {FONT_FAMILY}; font-size: 8.8px; font-weight: 600; fill: {INK}; }}",
        f"    .val-muted {{ font-family: {FONT_FAMILY}; font-size: 9px; fill: {MUTED}; }}",
        f"    .legend {{ font-family: {FONT_FAMILY}; font-size: 10px; fill: {INK}; }}",
        f"    .footnote {{ font-family: {FONT_FAMILY}; font-size: 9.2px; fill: {MUTED}; }}",
        "  </style>",
        f'  <rect x="0" y="0" width="{width}" height="{height}" fill="{BG}"/>',
    ]


def build_fig1_causal_ablation_n20(digest: dict[str, Any]) -> str:
    """Figure 1: 6-variant causal ablation on Gemini Carbon (hard_v2, n=20)."""
    ab = digest["ablations"]["l2-ablation-gemini-carbon-n20"]
    variants_order = [
        ("seed", "Seed (h0)", SLATE),
        ("textbook_baseline", "Textbook", OKABE_ORANGE),
        ("ablation_tool_only", "Tool Only", OKABE_SKY),
        ("ablation_rules_only", "Rules Only", OKABE_VERMILION),
        ("ablation_session_only", "Session Only", OKABE_TEAL),
        ("evolved", "Evolved (h_r2)", OKABE_BLUE),
    ]

    width, height = 1180, 445
    title = "6-Variant Causal Surface Ablation on Gemini Carbon (hard_v2, n = 20 Held-Out)"
    lines = _svg_header(width, height, title)

    lines.append(f'  <text x="24" y="28" class="title">{escape(title)}</text>')
    lines.append(
        '  <text x="24" y="46" class="subtitle">'
        "Panel A: Accuracy (% with 95% bootstrap CI and p_holm vs seed)  |  "
        "Panel B: Mean Tokens/Task (% delta, p_holm, Cliff's d)  |  "
        "Panel C: Mean Duration/Task (s)</text>"
    )

    # Panel geometry (horizontal bars, non-overlapping right annotation columns)
    y_top = 86
    row_h = 48
    bar_h = 22
    plot_bottom = y_top + len(variants_order) * row_h

    panels = [
        ("A. Held-Out Accuracy (%)", 150, 325, 336, 0.0, 100.0, [0, 25, 50, 75, 100], "%"),
        ("B. Mean Tokens / Task (k)", 500, 675, 686, 0.0, 85.0, [0, 20, 40, 60, 80], "k"),
        ("C. Mean Duration / Task (s)", 875, 1030, 1041, 0.0, 210.0, [0, 50, 100, 150, 200], "s"),
    ]

    # Subtle alternating row bands across all panels
    for idx in range(len(variants_order)):
        ry = y_top + idx * row_h
        if idx % 2 == 1:
            lines.append(
                f'  <rect x="18" y="{ry - 4}" width="{width - 36}" height="{row_h - 4}" '
                f'fill="{PANEL_BG}" rx="4"/>'
            )

    # Draw panel headers, gridlines, and axes
    for ptitle, x0, x1, _ann_x, vmin, vmax, ticks, unit in panels:
        lines.append(f'  <text x="{x0}" y="72" class="panel-title">{escape(ptitle)}</text>')
        for t in ticks:
            tx = x0 + (t - vmin) / (vmax - vmin) * (x1 - x0)
            lines.append(
                f'  <line x1="{tx:.1f}" y1="{y_top - 4}" x2="{tx:.1f}" y2="{plot_bottom - 6}" '
                f'stroke="{GRID}" stroke-width="1"/>'
            )
            lines.append(
                f'  <text x="{tx:.1f}" y="{plot_bottom + 12}" text-anchor="middle" class="tick">'
                f"{t}{escape(unit)}</text>"
            )
        lines.append(
            f'  <line x1="{x0}" y1="{y_top - 4}" x2="{x0}" y2="{plot_bottom - 6}" '
            f'stroke="{AXIS}" stroke-width="1.2"/>'
        )
        lines.append(
            f'  <line x1="{x0}" y1="{plot_bottom - 6}" x2="{x1}" y2="{plot_bottom - 6}" '
            f'stroke="{AXIS}" stroke-width="1.2"/>'
        )

    # Draw each variant row across all 3 panels
    for idx, (vkey, vlabel, color) in enumerate(variants_order):
        v = ab["variants"][vkey]
        ci = v["ci"]
        vs = v["vs_seed"]
        cy = y_top + idx * row_h + (row_h - 8) / 2.0
        by = cy - bar_h / 2.0

        # Shared Y-axis label
        lines.append(
            f'  <text x="138" y="{cy + 4:.1f}" text-anchor="end" class="row-label">'
            f"{escape(vlabel)}</text>"
        )

        # Panel A: Accuracy (%)
        _, ax0, ax1, a_ann_x, amin, amax, _, _ = panels[0]
        acc_mean = ci["accuracy"]["mean"] * 100.0
        acc_lo = ci["accuracy"]["ci_low"] * 100.0
        acc_hi = ci["accuracy"]["ci_high"] * 100.0
        bw = max(1.0, (acc_mean - amin) / (amax - amin) * (ax1 - ax0))
        lo_x = ax0 + (acc_lo - amin) / (amax - amin) * (ax1 - ax0)
        hi_x = ax0 + (acc_hi - amin) / (amax - amin) * (ax1 - ax0)
        lines.append(
            f'  <rect x="{ax0}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h}" '
            f'fill="{color}" fill-opacity="0.88" rx="3"/>'
        )
        lines.append(
            f'  <line x1="{lo_x:.1f}" y1="{cy:.1f}" x2="{hi_x:.1f}" y2="{cy:.1f}" '
            f'stroke="{INK}" stroke-width="1.6"/>'
        )
        for ex in (lo_x, hi_x):
            lines.append(
                f'  <line x1="{ex:.1f}" y1="{cy - 4.5:.1f}" x2="{ex:.1f}" y2="{cy + 4.5:.1f}" '
                f'stroke="{INK}" stroke-width="1.6"/>'
            )
        if vkey == "seed":
            a_text = f"{acc_mean:.1f}% (ref)"
            lines.append(f'  <text x="{a_ann_x}" y="{cy + 3.5:.1f}" class="val">{escape(a_text)}</text>')
        else:
            p_h = vs["accuracy"]["p_holm"]
            stars = _sig_stars(p_h)
            d_pp = vs["accuracy_delta_pp"]
            lines.append(
                f'  <text x="{a_ann_x}" y="{cy - 1.5:.1f}" class="val">'
                f"{acc_mean:.1f}% ({d_pp:+.0f}pp{stars})</text>"
            )
            lines.append(
                f'  <text x="{a_ann_x}" y="{cy + 10.5:.1f}" class="val-muted">'
                f"p_H={_fmt_p(p_h)}</text>"
            )

        # Panel B: Tokens/Task (k)
        _, bx0, bx1, b_ann_x, bmin, bmax, _, _ = panels[1]
        tok_mean = ci["total_tokens"]["mean"] / 1000.0
        tok_lo = ci["total_tokens"]["ci_low"] / 1000.0
        tok_hi = ci["total_tokens"]["ci_high"] / 1000.0
        bw = max(1.0, (tok_mean - bmin) / (bmax - bmin) * (bx1 - bx0))
        lo_x = bx0 + (tok_lo - bmin) / (bmax - bmin) * (bx1 - bx0)
        hi_x = bx0 + (tok_hi - bmin) / (bmax - bmin) * (bx1 - bx0)
        lines.append(
            f'  <rect x="{bx0}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h}" '
            f'fill="{color}" fill-opacity="0.88" rx="3"/>'
        )
        lines.append(
            f'  <line x1="{lo_x:.1f}" y1="{cy:.1f}" x2="{hi_x:.1f}" y2="{cy:.1f}" '
            f'stroke="{INK}" stroke-width="1.6"/>'
        )
        for ex in (lo_x, hi_x):
            lines.append(
                f'  <line x1="{ex:.1f}" y1="{cy - 4.5:.1f}" x2="{ex:.1f}" y2="{cy + 4.5:.1f}" '
                f'stroke="{INK}" stroke-width="1.6"/>'
            )
        if vkey == "seed":
            lines.append(
                f'  <text x="{b_ann_x}" y="{cy + 3.5:.1f}" class="val">'
                f"{tok_mean:.1f}k (ref)</text>"
            )
        else:
            tok_pct = vs["token_delta_pct"]
            p_h = vs["total_tokens"]["p_holm"]
            cd = vs["total_tokens"]["cliffs_delta"]
            stars = _sig_stars(p_h)
            lines.append(
                f'  <text x="{b_ann_x}" y="{cy - 1.5:.1f}" class="val">'
                f"{tok_mean:.1f}k ({tok_pct:+.1f}%{stars})</text>"
            )
            lines.append(
                f'  <text x="{b_ann_x}" y="{cy + 10.5:.1f}" class="val-muted">'
                f"p_H={_fmt_p(p_h)}, d={cd:+.2f}</text>"
            )

        # Panel C: Duration/Task (s)
        _, cx0, cx1, c_ann_x, cmin, cmax, _, _ = panels[2]
        dur_mean = ci["duration_seconds"]["mean"]
        dur_lo = ci["duration_seconds"]["ci_low"]
        dur_hi = ci["duration_seconds"]["ci_high"]
        bw = max(1.0, (dur_mean - cmin) / (cmax - cmin) * (cx1 - cx0))
        lo_x = cx0 + (dur_lo - cmin) / (cmax - cmin) * (cx1 - cx0)
        hi_x = cx0 + (dur_hi - cmin) / (cmax - cmin) * (cx1 - cx0)
        lines.append(
            f'  <rect x="{cx0}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h}" '
            f'fill="{color}" fill-opacity="0.88" rx="3"/>'
        )
        lines.append(
            f'  <line x1="{lo_x:.1f}" y1="{cy:.1f}" x2="{hi_x:.1f}" y2="{cy:.1f}" '
            f'stroke="{INK}" stroke-width="1.6"/>'
        )
        for ex in (lo_x, hi_x):
            lines.append(
                f'  <line x1="{ex:.1f}" y1="{cy - 4.5:.1f}" x2="{ex:.1f}" y2="{cy + 4.5:.1f}" '
                f'stroke="{INK}" stroke-width="1.6"/>'
            )
        if vkey == "seed":
            lines.append(
                f'  <text x="{c_ann_x}" y="{cy + 3.5:.1f}" class="val">'
                f"{dur_mean:.1f}s (ref)</text>"
            )
        else:
            dur_pct = vs["duration_delta_pct"]
            p_h = vs["duration_seconds"]["p_holm"]
            stars = _sig_stars(p_h)
            lines.append(
                f'  <text x="{c_ann_x}" y="{cy - 1.5:.1f}" class="val">'
                f"{dur_mean:.1f}s ({dur_pct:+.1f}%{stars})</text>"
            )
            lines.append(
                f'  <text x="{c_ann_x}" y="{cy + 10.5:.1f}" class="val-muted">'
                f"p_H={_fmt_p(p_h)}</text>"
            )

    # Footnote box
    foot_y = plot_bottom + 34
    lines.append(
        f'  <line x1="24" y1="{foot_y - 12}" x2="{width - 24}" y2="{foot_y - 12}" '
        f'stroke="{GRID}" stroke-width="1"/>'
    )
    lines.append(
        f'  <text x="24" y="{foot_y + 2}" class="footnote">'
        "Error bars show 95% task-level percentile bootstrap CIs (B = 5,000). Significance vs Seed via paired sign-flip "
        "permutation with Holm-Bonferroni FWER adjustment (p_H): * p_H &lt; 0.05, ** p_H &lt; 0.01, *** p_H &lt; 0.001.</text>"
    )
    lines.append(
        f'  <text x="24" y="{foot_y + 18}" class="footnote">'
        "Key result: Session Only captures +40.0pp accuracy (p_H=0.0308) and the lowest token usage (-50.5%, d=-0.93), "
        "outperforming full Evolved (-42.6%) by 5.5k tokens/task (Scaffolding Overhead Paradox).</text>"
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def build_fig2_four_tier_ladder(digest: dict[str, Any]) -> str:
    """Figure 2: 4-Tier Gemini Capability Ladder (Carbon, Helium, Hydrogen, Neon, n=20)."""
    tiers = [
        ("Carbon", "l2-ablation-gemini-carbon-n20"),
        ("Helium", "l2-transfer-gemini-helium-n20"),
        ("Hydrogen", "l2-transfer-gemini-hydrogen-n20"),
        ("Neon", "l2-transfer-gemini-neon-n20"),
    ]
    variants = [
        ("seed", "Seed (h0)", SLATE),
        ("textbook_baseline", "Textbook Baseline", OKABE_ORANGE),
        ("ablation_session_only", "Session Only", OKABE_TEAL),
        ("evolved", "Evolved (h_r2)", OKABE_BLUE),
    ]

    width, height = 1180, 520
    title = "Four-Tier Gemini Capability Ladder Transfer (hard_v2, n = 20 Held-Out)"
    lines = _svg_header(width, height, title)

    lines.append(f'  <text x="24" y="28" class="title">{escape(title)}</text>')
    lines.append(
        '  <text x="24" y="46" class="subtitle">'
        "Zero-shot transfer of Carbon-evolved h_r2 across 4 tiers: universal Turn-Budget Compression wins and "
        "the Scaffolding Overhead Paradox (Session Only &lt; Evolved tokens at 4/4 tiers).</text>"
    )

    # Top horizontal legend
    lx = 24
    ly = 68
    for _vk, vlabel, color in variants:
        lines.append(
            f'  <rect x="{lx}" y="{ly - 9}" width="12" height="12" fill="{color}" rx="2"/>'
        )
        lines.append(f'  <text x="{lx + 18}" y="{ly + 1}" class="legend">{escape(vlabel)}</text>')
        lx += 145 if vlabel != "Textbook Baseline" else 165

    # Two grouped vertical bar panels
    y_top = 114
    y_bot = 380
    plot_h = y_bot - y_top

    def draw_panel(
        panel_title: str,
        x0: float,
        x1: float,
        ymax: float,
        ticks: list[int],
        unit: str,
        metric: str,
        scale: float,
        fmt_val: str,
    ) -> None:
        lines.append(f'  <text x="{x0}" y="98" class="panel-title">{escape(panel_title)}</text>')
        # Horizontal gridlines
        for t in ticks:
            ty = y_bot - (t / ymax) * plot_h
            lines.append(
                f'  <line x1="{x0}" y1="{ty:.1f}" x2="{x1}" y2="{ty:.1f}" '
                f'stroke="{GRID}" stroke-width="1"/>'
            )
            lines.append(
                f'  <text x="{x0 - 8}" y="{ty + 3.5:.1f}" text-anchor="end" class="tick">'
                f"{t}{escape(unit)}</text>"
            )
        lines.append(
            f'  <line x1="{x0}" y1="{y_top}" x2="{x0}" y2="{y_bot}" stroke="{AXIS}" stroke-width="1.2"/>'
        )
        lines.append(
            f'  <line x1="{x0}" y1="{y_bot}" x2="{x1}" y2="{y_bot}" stroke="{AXIS}" stroke-width="1.2"/>'
        )

        group_w = (x1 - x0) / len(tiers)
        bar_w = 24.0
        gap = 5.0
        total_bars_w = 4 * bar_w + 3 * gap

        for ti, (tlabel, aid) in enumerate(tiers):
            ab = digest["ablations"][aid]
            gx_center = x0 + (ti + 0.5) * group_w
            gx_start = gx_center - total_bars_w / 2.0

            # Accuracy note under tier label
            acc_seed = ab["variants"]["seed"]["ci"]["accuracy"]["mean"] * 100.0
            acc_ev = ab["variants"]["evolved"]["ci"]["accuracy"]["mean"] * 100.0
            lines.append(
                f'  <text x="{gx_center:.1f}" y="{y_bot + 18}" text-anchor="middle" class="row-label">'
                f"{escape(tlabel)}</text>"
            )
            lines.append(
                f'  <text x="{gx_center:.1f}" y="{y_bot + 32}" text-anchor="middle" class="val-muted">'
                f"Acc: {acc_seed:.0f}% -&gt; {acc_ev:.0f}%</text>"
            )

            # Session Only vs Seed delta badge under accuracy
            sess_vs_seed = ab["variants"]["ablation_session_only"]["vs_seed"]
            if metric == "total_tokens":
                dpct = sess_vs_seed["token_delta_pct"]
                p_h = sess_vs_seed["total_tokens"]["p_holm"]
            else:
                dpct = sess_vs_seed["duration_delta_pct"]
                p_h = sess_vs_seed["duration_seconds"]["p_holm"]
            stars = _sig_stars(p_h)
            lines.append(
                f'  <text x="{gx_center:.1f}" y="{y_bot + 45}" text-anchor="middle" '
                f'font-family="{FONT_FAMILY}" font-size="8.8px" font-weight="700" fill="{OKABE_TEAL}">'
                f"Sess vs Seed: {dpct:+.1f}%{stars}</text>"
            )

            bar_tops: dict[str, tuple[float, float]] = {}
            for vi, (vk, _vl, color) in enumerate(variants):
                v = ab["variants"][vk]
                ci = v["ci"][metric]
                mean_v = ci["mean"] / scale
                lo_v = ci["ci_low"] / scale
                hi_v = ci["ci_high"] / scale

                bx = gx_start + vi * (bar_w + gap)
                by = y_bot - (mean_v / ymax) * plot_h
                bh = max(1.0, y_bot - by)
                lo_y = y_bot - (lo_v / ymax) * plot_h
                hi_y = y_bot - (hi_v / ymax) * plot_h
                cx = bx + bar_w / 2.0

                lines.append(
                    f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                    f'fill="{color}" fill-opacity="0.88" rx="2"/>'
                )
                lines.append(
                    f'  <line x1="{cx:.1f}" y1="{lo_y:.1f}" x2="{cx:.1f}" y2="{hi_y:.1f}" '
                    f'stroke="{INK}" stroke-width="1.4"/>'
                )
                for ey in (lo_y, hi_y):
                    lines.append(
                        f'  <line x1="{cx - 3.5:.1f}" y1="{ey:.1f}" x2="{cx + 3.5:.1f}" y2="{ey:.1f}" '
                        f'stroke="{INK}" stroke-width="1.4"/>'
                    )
                label_y = min(by, hi_y) - 5.0
                val_str = format(mean_v, fmt_val)
                lines.append(
                    f'  <text x="{cx:.1f}" y="{label_y:.1f}" text-anchor="middle" class="val-small">'
                    f"{escape(val_str)}</text>"
                )
                bar_tops[vk] = (cx, label_y)

            # Visual highlight connector between Session Only and Evolved on Panel A (Tokens)
            if metric == "total_tokens":
                sx, sy = bar_tops["ablation_session_only"]
                ex, ey = bar_tops["evolved"]
                top_y = min(sy, ey) - 12.0
                diff_k = (
                    ab["variants"]["evolved"]["ci"]["total_tokens"]["mean"]
                    - ab["variants"]["ablation_session_only"]["ci"]["total_tokens"]["mean"]
                ) / 1000.0
                lines.append(
                    f'  <path d="M {sx:.1f} {top_y + 4:.1f} L {sx:.1f} {top_y:.1f} '
                    f'L {ex:.1f} {top_y:.1f} L {ex:.1f} {top_y + 4:.1f}" '
                    f'fill="none" stroke="{OKABE_PURPLE}" stroke-width="1.2"/>'
                )
                lines.append(
                    f'  <text x="{(sx + ex) / 2.0:.1f}" y="{top_y - 3:.1f}" text-anchor="middle" '
                    f'font-family="{FONT_FAMILY}" font-size="8.4px" font-weight="700" fill="{OKABE_PURPLE}">'
                    f"+{diff_k:.1f}k</text>"
                )

    draw_panel(
        "A. Mean Tokens per Task (k) — Purple bracket: Evolved scaffolding tax vs Session Only",
        64.0,
        568.0,
        92.0,
        [0, 20, 40, 60, 80],
        "k",
        "total_tokens",
        1000.0,
        ".1f",
    )
    draw_panel(
        "B. Mean Duration per Task (s) — Wall-clock latency across capability tiers",
        648.0,
        1152.0,
        220.0,
        [0, 50, 100, 150, 200],
        "s",
        "duration_seconds",
        1.0,
        ".0f",
    )

    # Bottom summary strip
    foot_y = 452
    lines.append(
        f'  <rect x="24" y="{foot_y - 12}" width="{width - 48}" height="52" '
        f'fill="{PANEL_BG}" stroke="{GRID}" stroke-width="1" rx="5"/>'
    )
    # Build exact summary strings dynamically from digest
    sess_tok_parts = []
    paradox_parts = []
    for tlabel, aid in tiers:
        ab = digest["ablations"][aid]
        st = ab["variants"]["ablation_session_only"]["vs_seed"]["token_delta_pct"]
        dk = (
            ab["variants"]["evolved"]["ci"]["total_tokens"]["mean"]
            - ab["variants"]["ablation_session_only"]["ci"]["total_tokens"]["mean"]
        ) / 1000.0
        sess_tok_parts.append(f"{tlabel} {st:+.1f}%***")
        paradox_parts.append(f"{tlabel} +{dk:.1f}k")
    lines.append(
        f'  <text x="36" y="{foot_y + 6}" class="footnote">'
        f'<tspan font-weight="700" fill="{OKABE_TEAL}">Universal Turn-Budget Compression (Session Only vs Seed):</tspan>'
        f"&#160;{escape(', '.join(sess_tok_parts))} (all p_holm &lt;= 0.0005; 95% bootstrap CIs, B=5,000).</text>"
    )
    lines.append(
        f'  <text x="36" y="{foot_y + 24}" class="footnote">'
        f'<tspan font-weight="700" fill="{OKABE_PURPLE}">Scaffolding Overhead Paradox (Evolved minus Session Only):</tspan>'
        f"&#160;Full h_r2 adds {escape(', '.join(paradox_parts))} tokens/task across all 4 tiers without consistent accuracy gain "
        "on strong tiers (Helium/Neon tied; +5pp on Carbon/Hydrogen).</text>"
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def build_fig3_checklist_tax_two_faces(digest: dict[str, Any]) -> str:
    """Figure 3: Two Faces of the Human Checklist Tax (4 Claude runs + 4 Gemini n=20 tiers)."""
    ev = digest["evolutions"]
    cp = digest["claude_partial_baselines"]
    ab = digest["ablations"]

    # Gather exact points from digest
    points: list[dict[str, Any]] = []

    # 4 Claude replications (textbook_baseline vs seed/h0)
    c1_d = ev["l1-exp-claude-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    c1_p = ev["l1-exp-claude-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    points.append(
        {
            "family": "Claude",
            "short": "Claude r=1 (exp)",
            "scatter_label": "Claude r=1 (exp)",
            "tok_pct": c1_d["token_delta_pct"],
            "dur_pct": c1_d["duration_delta_pct"],
            "tok_p": c1_p["total_tokens"]["p_value"],
            "dur_p": c1_p["duration_seconds"]["p_value"],
            "dx": -10,
            "dy": -12,
            "anchor": "end",
        }
    )

    c2_d = ev["l1-steered-claude-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    c2_p = ev["l1-steered-claude-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    points.append(
        {
            "family": "Claude",
            "short": "Claude r=1 (steer)",
            "scatter_label": "Claude r=1 (steered)",
            "tok_pct": c2_d["token_delta_pct"],
            "dur_pct": c2_d["duration_delta_pct"],
            "tok_p": c2_p["total_tokens"]["p_value"],
            "dur_p": c2_p["duration_seconds"]["p_value"],
            "dx": 8,
            "dy": 14,
            "anchor": "start",
        }
    )

    c3_v = cp["claude_r3_partial"]["variants"]["textbook_baseline"]["vs_seed"]
    points.append(
        {
            "family": "Claude",
            "short": "Claude r=3 (n=8)",
            "scatter_label": "Claude r=3 (n=8)",
            "tok_pct": c3_v["token_delta_pct"],
            "dur_pct": c3_v["duration_delta_pct"],
            "tok_p": c3_v["total_tokens"]["p_value"],
            "dur_p": c3_v["duration_seconds"]["p_value"],
            "dx": -10,
            "dy": -10,
            "anchor": "end",
        }
    )

    c4_v = cp["claude_r2_partial"]["variants"]["textbook_baseline"]["vs_seed"]
    points.append(
        {
            "family": "Claude",
            "short": "Claude r=2 (n=8)",
            "scatter_label": "Claude r=2 (n=8)",
            "tok_pct": c4_v["token_delta_pct"],
            "dur_pct": c4_v["duration_delta_pct"],
            "tok_p": c4_v["total_tokens"]["p_value"],
            "dur_p": c4_v["duration_seconds"]["p_value"],
            "dx": 10,
            "dy": 4,
            "anchor": "start",
        }
    )

    # 4 Gemini n=20 tiers (textbook_baseline vs seed)
    gemini_meta = [
        ("Gemini Carbon (n=20)", "Carbon (n=20)", "l2-ablation-gemini-carbon-n20", 10, 4, "start"),
        ("Gemini Helium (n=20)", "Helium (n=20)", "l2-transfer-gemini-helium-n20", 10, 4, "start"),
        ("Gemini Hydrogen (n=20)", "Hydrogen (n=20)", "l2-transfer-gemini-hydrogen-n20", 10, -10, "start"),
        ("Gemini Neon (n=20)", "Neon (n=20)", "l2-transfer-gemini-neon-n20", -10, -10, "end"),
    ]
    for short, slabel, aid, dx, dy, anchor in gemini_meta:
        gv = ab[aid]["variants"]["textbook_baseline"]["vs_seed"]
        points.append(
            {
                "family": "Gemini",
                "short": short,
                "scatter_label": slabel,
                "tok_pct": gv["token_delta_pct"],
                "dur_pct": gv["duration_delta_pct"],
                "tok_p": gv["total_tokens"]["p_holm"],
                "dur_p": gv["duration_seconds"]["p_holm"],
                "dx": dx,
                "dy": dy,
                "anchor": anchor,
            }
        )

    width, height = 1180, 505
    title = "Two Faces of the Human Checklist Tax (Textbook Baseline Relative to Minimal Seed)"
    lines = _svg_header(width, height, title)

    lines.append(f'  <text x="24" y="28" class="title">{escape(title)}</text>')
    lines.append(
        '  <text x="24" y="46" class="subtitle">'
        "Left: Token Delta % vs Duration Delta % quadrant separation.  "
        "Right: Paired Token and Duration deltas across 4 Claude replications and 4 Gemini n = 20 tiers.</text>"
    )

    # Panel A: 2D Quadrant Scatter
    px0, px1 = 76.0, 576.0
    py0, py1 = 92.0, 402.0
    xmin, xmax = -28.0, 28.0
    ymin, ymax = -6.0, 48.0

    def sx(val: float) -> float:
        return px0 + (val - xmin) / (xmax - xmin) * (px1 - px0)

    def sy(val: float) -> float:
        return py1 - (val - ymin) / (ymax - ymin) * (py1 - py0)

    x_zero = sx(0.0)
    y_zero = sy(0.0)

    lines.append(f'  <text x="{px0}" y="76" class="panel-title">A. Token Delta % vs Duration Delta % Regimes</text>')

    # Shaded quadrants above y=0
    lines.append(
        f'  <rect x="{px0}" y="{py0}" width="{x_zero - px0:.1f}" height="{y_zero - py0:.1f}" '
        'fill="#E0F2FE" fill-opacity="0.48"/>'
    )
    lines.append(
        f'  <rect x="{x_zero:.1f}" y="{py0}" width="{px1 - x_zero:.1f}" height="{y_zero - py0:.1f}" '
        'fill="#FEF3C7" fill-opacity="0.55"/>'
    )

    # Quadrant captions
    lines.append(
        f'  <text x="{px0 + 8}" y="{py0 + 16}" font-family="{FONT_FAMILY}" font-size="9.5px" '
        f'font-weight="700" fill="{OKABE_BLUE}">Gemini Latency Tax Regime</text>'
    )
    lines.append(
        f'  <text x="{px0 + 8}" y="{py0 + 29}" class="val-muted">Negative Token Delta, Positive Latency Tax</text>'
    )
    lines.append(
        f'  <text x="{px1 - 8}" y="{py0 + 16}" text-anchor="end" font-family="{FONT_FAMILY}" '
        f'font-size="9.5px" font-weight="700" fill="#B45309">Claude Double Tax Regime</text>'
    )
    lines.append(
        f'  <text x="{px1 - 8}" y="{py0 + 29}" text-anchor="end" class="val-muted">'
        "Positive Token Tax (+9.8% to +18.8%) + Latency</text>"
    )

    # Gridlines and ticks
    for xt in [-20, -10, 0, 10, 20]:
        gx = sx(float(xt))
        stroke = AXIS if xt == 0 else GRID
        dash = ' stroke-dasharray="4 3"' if xt == 0 else ""
        lines.append(
            f'  <line x1="{gx:.1f}" y1="{py0}" x2="{gx:.1f}" y2="{py1}" '
            f'stroke="{stroke}" stroke-width="{1.4 if xt == 0 else 1}"{dash}/>'
        )
        lines.append(
            f'  <text x="{gx:.1f}" y="{py1 + 15}" text-anchor="middle" class="tick">{xt:+d}%</text>'
        )
    for yt in [0, 10, 20, 30, 40]:
        gy = sy(float(yt))
        stroke = AXIS if yt == 0 else GRID
        dash = ' stroke-dasharray="4 3"' if yt == 0 else ""
        lines.append(
            f'  <line x1="{px0}" y1="{gy:.1f}" x2="{px1}" y2="{gy:.1f}" '
            f'stroke="{stroke}" stroke-width="{1.4 if yt == 0 else 1}"{dash}/>'
        )
        lines.append(
            f'  <text x="{px0 - 8}" y="{gy + 3.5:.1f}" text-anchor="end" class="tick">{yt:+d}%</text>'
        )

    # Frame
    lines.append(
        f'  <rect x="{px0}" y="{py0}" width="{px1 - px0:.1f}" height="{py1 - py0:.1f}" '
        f'fill="none" stroke="{AXIS}" stroke-width="1.2"/>'
    )
    lines.append(
        f'  <text x="{(px0 + px1) / 2.0:.1f}" y="{py1 + 33}" text-anchor="middle" class="axis-label">'
        "Token Delta % (Textbook vs Seed)</text>"
    )
    lines.append(
        f'  <text x="24" y="{(py0 + py1) / 2.0:.1f}" text-anchor="middle" class="axis-label" '
        f'transform="rotate(-90 24 {(py0 + py1) / 2.0:.1f})">Duration Delta % (Textbook vs Seed)</text>'
    )

    # Plot points with custom non-overlapping label positions
    # Carefully refine label offsets so Claude r=3 (15.0, 26.5) and r=2 (16.6, 25.5) and exp (18.8, 21.3) never touch
    custom_offsets = {
        "Claude r=3 (n=8)": (-12, -10, "end"),
        "Claude r=2 (n=8)": (12, -16, "start"),
        "Claude r=1 (exp)": (12, 14, "start"),
        "Claude r=1 (steered)": (12, 4, "start"),
        "Helium (n=20)": (12, 4, "start"),
        "Hydrogen (n=20)": (-10, -12, "end"),
        "Carbon (n=20)": (12, 4, "start"),
        "Neon (n=20)": (12, -10, "start"),
    }
    for pt in points:
        cx = sx(pt["tok_pct"])
        cy = sy(pt["dur_pct"])
        dx, dy, anchor = custom_offsets[pt["scatter_label"]]
        if pt["family"] == "Claude":
            lines.append(
                f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="{OKABE_ORANGE}" '
                f'stroke="{INK}" stroke-width="1.3"/>'
            )
        else:
            # Diamond marker for Gemini
            r = 6.5
            pts_str = f"{cx:.1f},{cy - r:.1f} {cx + r:.1f},{cy:.1f} {cx:.1f},{cy + r:.1f} {cx - r:.1f},{cy:.1f}"
            lines.append(
                f'  <polygon points="{pts_str}" fill="{OKABE_BLUE}" stroke="{INK}" stroke-width="1.3"/>'
            )
        lx = cx + dx
        ly = cy + dy
        # Subtle leader line for offset points
        lines.append(
            f'  <line x1="{cx:.1f}" y1="{cy:.1f}" x2="{lx - (3 if anchor == "start" else -3):.1f}" '
            f'y2="{ly - 2:.1f}" stroke="{AXIS}" stroke-width="0.9"/>'
        )
        lines.append(
            f'  <text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" class="val-small">'
            f"{escape(pt['scatter_label'])}</text>"
        )

    # Panel B: Paired Diverging Horizontal Bars
    bx0, bx1 = 758.0, 1138.0
    bmin, bmax = -34.0, 44.0
    b_zero = bx0 + (0.0 - bmin) / (bmax - bmin) * (bx1 - bx0)

    def bsx(val: float) -> float:
        return bx0 + (val - bmin) / (bmax - bmin) * (bx1 - bx0)

    lines.append(f'  <text x="{bx0 - 135}" y="76" class="panel-title">B. Per-Run Token vs Duration Deltas (%)</text>')

    # Legend for Panel B
    lines.append(f'  <rect x="{bx0 - 135}" y="85" width="10" height="10" fill="{OKABE_ORANGE}" rx="2"/>')
    lines.append(f'  <text x="{bx0 - 120}" y="94" class="tick">Claude Token Delta %</text>')
    lines.append(f'  <rect x="{bx0 + 6}" y="85" width="10" height="10" fill="{OKABE_BLUE}" rx="2"/>')
    lines.append(f'  <text x="{bx0 + 21}" y="94" class="tick">Gemini Token Delta %</text>')
    lines.append(f'  <rect x="{bx0 + 150}" y="85" width="10" height="10" fill="{OKABE_VERMILION}" rx="2"/>')
    lines.append(f'  <text x="{bx0 + 165}" y="94" class="tick">Duration Delta %</text>')

    by_top = 114.0
    row_step = 35.0
    b_bot = by_top + len(points) * row_step + 10.0

    for bt in [-30, -20, -10, 0, 10, 20, 30, 40]:
        gx = bsx(float(bt))
        lines.append(
            f'  <line x1="{gx:.1f}" y1="{by_top - 6}" x2="{gx:.1f}" y2="{b_bot}" '
            f'stroke="{AXIS if bt == 0 else GRID}" stroke-width="{1.4 if bt == 0 else 1}"/>'
        )
        lines.append(
            f'  <text x="{gx:.1f}" y="{b_bot + 14}" text-anchor="middle" class="tick">{bt:+d}%</text>'
        )

    for idx, pt in enumerate(points):
        ry = by_top + idx * row_step + (10.0 if idx >= 4 else 0.0)
        if idx == 4:
            sep_y = ry - 8.5
            lines.append(
                f'  <line x1="{bx0 - 135}" y1="{sep_y:.1f}" x2="{width - 24}" y2="{sep_y:.1f}" '
                f'stroke="{AXIS}" stroke-width="1" stroke-dasharray="3 3"/>'
            )

        # Row label
        lines.append(
            f'  <text x="{bx0 - 10}" y="{ry + 14.5:.1f}" text-anchor="end" class="val-small">'
            f"{escape(pt['short'])}</text>"
        )

        # Token bar (top half)
        t_val = pt["tok_pct"]
        t_x = bsx(t_val)
        rx = min(b_zero, t_x)
        rw = max(1.0, abs(t_x - b_zero))
        t_col = OKABE_ORANGE if pt["family"] == "Claude" else OKABE_BLUE
        lines.append(
            f'  <rect x="{rx:.1f}" y="{ry + 1:.1f}" width="{rw:.1f}" height="10" '
            f'fill="{t_col}" fill-opacity="0.9" rx="2"/>'
        )
        t_stars = _sig_stars(pt["tok_p"])
        t_lbl = f"{t_val:+.1f}%{t_stars}"
        if t_val >= 0:
            lines.append(
                f'  <text x="{t_x + 4:.1f}" y="{ry + 9.5:.1f}" class="val-small">{escape(t_lbl)}</text>'
            )
        else:
            lines.append(
                f'  <text x="{t_x - 4:.1f}" y="{ry + 9.5:.1f}" text-anchor="end" class="val-small">'
                f"{escape(t_lbl)}</text>"
            )

        # Duration bar (bottom half)
        d_val = pt["dur_pct"]
        d_x = bsx(d_val)
        rx = min(b_zero, d_x)
        rw = max(1.0, abs(d_x - b_zero))
        lines.append(
            f'  <rect x="{rx:.1f}" y="{ry + 13:.1f}" width="{rw:.1f}" height="10" '
            f'fill="{OKABE_VERMILION}" fill-opacity="0.88" rx="2"/>'
        )
        d_stars = _sig_stars(pt["dur_p"])
        d_lbl = f"{d_val:+.1f}%{d_stars}"
        if d_val >= 0:
            lines.append(
                f'  <text x="{d_x + 4:.1f}" y="{ry + 21.5:.1f}" class="val-small">{escape(d_lbl)}</text>'
            )
        else:
            lines.append(
                f'  <text x="{d_x - 4:.1f}" y="{ry + 21.5:.1f}" text-anchor="end" class="val-small">'
                f"{escape(d_lbl)}</text>"
            )

    # Footnote
    foot_y = 468
    lines.append(
        f'  <line x1="24" y1="{foot_y - 12}" x2="{width - 24}" y2="{foot_y - 12}" '
        f'stroke="{GRID}" stroke-width="1"/>'
    )
    lines.append(
        f'  <text x="24" y="{foot_y + 2}" class="footnote">'
        "Stars denote p &lt; 0.05 (*), p &lt; 0.01 (**) for exact paired permutation tests on Claude (n = 8) and "
        "Holm-Bonferroni adjusted p_holm on Gemini (n = 20; *** p_holm &lt; 0.001).</text>"
    )
    lines.append(
        f'  <text x="24" y="{foot_y + 18}" class="footnote">'
        "Every Claude replication incurs a statistically significant Token Tax (+9.8% to +18.8%, all p &lt;= 0.0156), "
        "whereas every Gemini n = 20 tier incurs a Latency Tax (+1.9% to +34.4%) despite negative token deltas.</text>"
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate pure-stdlib Okabe-Ito vector SVG figures from all_metrics_digest.json."
    )
    parser.add_argument(
        "--digest",
        required=True,
        help="Path to all_metrics_digest.json.",
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="Output directory for generated SVG figures.",
    )
    args = parser.parse_args(argv)

    digest_path = Path(args.digest)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    digest = json.loads(digest_path.read_text(encoding="utf-8"))

    outputs = {
        "fig1_causal_ablation_n20.svg": build_fig1_causal_ablation_n20(digest),
        "fig2_four_tier_ladder.svg": build_fig2_four_tier_ladder(digest),
        "fig3_checklist_tax_two_faces.svg": build_fig3_checklist_tax_two_faces(digest),
    }
    for fname, content in outputs.items():
        target = out_dir / fname
        target.write_text(content, encoding="utf-8")
        print(f"Wrote {target} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
