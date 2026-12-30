"""Multi-model publication-ready paper tables, LaTeX booktabs, and pure-stdlib SVG figures."""

from __future__ import annotations

import csv
import html
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rsilab.ablation import ABLATION_ORDER


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Expected JSON file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def latex_escape(text: str) -> str:
    """Escape LaTeX special characters for safe text-mode inclusion."""
    replacements = (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    )
    out = str(text)
    for src, dst in replacements:
        out = out.replace(src, dst)
    return out


def _extract_exp_row(exp_dir: Path, data: dict[str, Any]) -> dict[str, Any]:
    stats = data.get("stats") or {}
    heldout_ci = stats.get("heldout_ci") or {}
    paired = stats.get("paired_comparisons") or {}
    ho_eff = (data.get("split_efficiency") or {}).get("heldout") or {}
    ho_deltas = ho_eff.get("deltas") or {}

    def _ci_acc(key: str, fallback: float) -> tuple[float, float, float]:
        entry = (heldout_ci.get(key) or {}).get("accuracy")
        if entry:
            return float(entry["mean"]), float(entry["ci_low"]), float(entry["ci_high"])
        return fallback, fallback, fallback

    h0_m, h0_lo, h0_hi = _ci_acc("h0", float(data.get("h0_heldout_mean", 0.0)))
    tb_m, tb_lo, tb_hi = _ci_acc("textbook_baseline", float(data.get("textbook_heldout_mean", 0.0)))
    hf_m, hf_lo, hf_hi = _ci_acc("h_final", float(data.get("hfinal_heldout_mean", 0.0)))

    def _p(pair_key: str, metric: str) -> float:
        return float(((paired.get(pair_key) or {}).get(metric) or {}).get("p_value", 1.0))

    def _d_pct(pair_key: str, field: str) -> float:
        return float((ho_deltas.get(pair_key) or {}).get(field, 0.0))

    return {
        "exp_id": str(data.get("exp_id") or exp_dir.name),
        "exp_dir": str(exp_dir.resolve()),
        "suite": str(data.get("suite") or "standard"),
        "gate_mode": str(data.get("gate_mode") or "accuracy"),
        "driver": str(data.get("driver") or "unknown"),
        "exec_model": str(data.get("exec_model") or "unknown"),
        "meta_model": str(data.get("meta_model") or "unknown"),
        "repeats": int(data.get("repeats") or 1),
        "rounds_accepted": int(data.get("rounds_accepted") or 0),
        "rounds_proposed": int(data.get("rounds_proposed") or 0),
        "h0_heldout_mean": h0_m,
        "h0_ci_low": h0_lo,
        "h0_ci_high": h0_hi,
        "textbook_heldout_mean": tb_m,
        "textbook_ci_low": tb_lo,
        "textbook_ci_high": tb_hi,
        "hfinal_heldout_mean": hf_m,
        "hfinal_ci_low": hf_lo,
        "hfinal_ci_high": hf_hi,
        "rsi_lift_pp": float(data.get("rsi_lift_pp", round((hf_m - h0_m) * 100.0, 2))),
        "rsi_lift_p": _p("h_final_vs_h0", "accuracy"),
        "delta_vs_textbook_pp": float(data.get("delta_vs_textbook_pp", round((hf_m - tb_m) * 100.0, 2))),
        "delta_vs_textbook_p": _p("h_final_vs_textbook", "accuracy"),
        "tax_acc_delta_pp": round((tb_m - h0_m) * 100.0, 2),
        "tax_acc_p": _p("textbook_vs_h0", "accuracy"),
        "tax_token_delta_pct": _d_pct("textbook_vs_h0", "token_delta_pct"),
        "tax_token_p": _p("textbook_vs_h0", "total_tokens"),
        "tax_duration_delta_pct": _d_pct("textbook_vs_h0", "duration_delta_pct"),
        "tax_duration_p": _p("textbook_vs_h0", "duration_seconds"),
        "pareto_token_delta_pct": _d_pct("h_final_vs_textbook", "token_delta_pct"),
        "pareto_token_p": _p("h_final_vs_textbook", "total_tokens"),
        "pareto_duration_delta_pct": _d_pct("h_final_vs_textbook", "duration_delta_pct"),
        "pareto_duration_p": _p("h_final_vs_textbook", "duration_seconds"),
        "rsi_token_delta_pct": _d_pct("h_final_vs_h0", "token_delta_pct"),
        "rsi_duration_delta_pct": _d_pct("h_final_vs_h0", "duration_seconds"),
        "total_tokens": int(data.get("total_tokens") or 0),
    }


def _fmt_pct_ci(mean: float, lo: float, hi: float) -> str:
    return f"{mean * 100:.1f}% [{lo * 100:.1f}%, {hi * 100:.1f}%]"


def _fmt_pct_ci_tex(mean: float, lo: float, hi: float) -> str:
    return f"{mean * 100:.1f}\\% [{lo * 100:.1f}\\%, {hi * 100:.1f}\\%]"


def render_paper_tables_markdown(payload: dict[str, Any]) -> str:
    """Render ready-to-cite Markdown tables from aggregated paper summary."""
    rows = payload["main_results"]
    ablations = payload["ablations"]

    lines = [
        "# agy-rsi-lab Publication Tables",
        "",
        f"_Generated: `{payload['created_at']}` | Experiments: `{len(rows)}` | Ablations: `{len(ablations)}`_",
        "",
        "## Table 1: Multi-Model Main Results (Sealed Held-Out, 95% Bootstrap CI & Paired Permutation p)",
        "",
        "| Exp ID | Suite | Exec Model | `h_0` (95% CI) | `textbook` (95% CI) | `h_final` (95% CI) | RSI Lift (pp, p) | vs Textbook (pp, p) | Gate |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['exp_id']}` | `{r['suite']}` | `{r['exec_model']}` | "
            f"{_fmt_pct_ci(r['h0_heldout_mean'], r['h0_ci_low'], r['h0_ci_high'])} | "
            f"{_fmt_pct_ci(r['textbook_heldout_mean'], r['textbook_ci_low'], r['textbook_ci_high'])} | "
            f"{_fmt_pct_ci(r['hfinal_heldout_mean'], r['hfinal_ci_low'], r['hfinal_ci_high'])} | "
            f"{r['rsi_lift_pp']:+.1f}pp (p={r['rsi_lift_p']:.4f}) | "
            f"{r['delta_vs_textbook_pp']:+.1f}pp (p={r['delta_vs_textbook_p']:.4f}) | "
            f"`{r['gate_mode']}` ({r['rounds_accepted']}/{r['rounds_proposed']}) |"
        )

    lines.extend(
        [
            "",
            "## Table 2: Human Checklist Tax (`textbook_baseline` vs `h_0`, Sealed Held-Out)",
            "",
            "| Exp ID | Suite | Exec Model | Accuracy Delta (pp, p) | Token Tax % (p) | Duration Tax % (p) |",
            "| --- | --- | --- | ---: | ---: | ---: |",
        ]
    )
    for r in rows:
        lines.append(
            f"| `{r['exp_id']}` | `{r['suite']}` | `{r['exec_model']}` | "
            f"{r['tax_acc_delta_pp']:+.1f}pp (p={r['tax_acc_p']:.4f}) | "
            f"{r['tax_token_delta_pct']:+.1f}% (p={r['tax_token_p']:.4f}) | "
            f"{r['tax_duration_delta_pct']:+.1f}% (p={r['tax_duration_p']:.4f}) |"
        )

    lines.extend(
        [
            "",
            "## Table 3: Pareto Gain (`h_final` vs `textbook_baseline`, Sealed Held-Out)",
            "",
            "| Exp ID | Suite | Gate Mode | Exec Model | Accuracy Delta (pp, p) | Token Delta % (p) | Duration Delta % (p) |",
            "| --- | --- | --- | --- | ---: | ---: | ---: |",
        ]
    )
    for r in rows:
        lines.append(
            f"| `{r['exp_id']}` | `{r['suite']}` | `{r['gate_mode']}` | `{r['exec_model']}` | "
            f"{r['delta_vs_textbook_pp']:+.1f}pp (p={r['delta_vs_textbook_p']:.4f}) | "
            f"{r['pareto_token_delta_pct']:+.1f}% (p={r['pareto_token_p']:.4f}) | "
            f"{r['pareto_duration_delta_pct']:+.1f}% (p={r['pareto_duration_p']:.4f}) |"
        )

    lines.extend(
        [
            "",
            "## Table 4: 3-Way Causal Ablation",
            "",
        ]
    )
    if not ablations:
        lines.append("_No ablation directories provided._")
    else:
        for ab in ablations:
            lines.append(
                f"### Ablation `{ab['ablation_id']}` (`suite={ab['suite']}`, `split={ab['split']}`, `model={ab['exec_model']}`)"
            )
            lines.append("")
            lines.append(
                "| Variant | Accuracy (95% CI) | vs Seed (pp, p, p_holm) | Token % vs Seed (p, p_holm) | Token % vs Textbook (p, p_holm) | Dur % vs Seed (p, p_holm) | Dur % vs Textbook (p, p_holm) |"
            )
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
            variants = ab.get("variants") or {}
            for v_key in ABLATION_ORDER:
                if v_key not in variants:
                    continue
                v = variants[v_key]
                acc_ci = v["ci"]["accuracy"]
                vs_s = v.get("vs_seed")
                vs_t = v.get("vs_textbook")

                def _fmt_md_acc(comp: dict[str, Any] | None) -> str:
                    if not comp:
                        return "n/a"
                    m = comp["accuracy"]
                    return f"{comp['accuracy_delta_pp']:+.1f}pp (p={m['p_value']:.4f}, p_holm={m.get('p_holm', m['p_value']):.4f})"

                def _fmt_md_pct(comp: dict[str, Any] | None, d_key: str, m_key: str) -> str:
                    if not comp:
                        return "n/a"
                    m = comp[m_key]
                    return f"{comp[d_key]:+.1f}% (p={m['p_value']:.4f}, p_holm={m.get('p_holm', m['p_value']):.4f})"

                lines.append(
                    f"| `{v_key}` | {_fmt_pct_ci(acc_ci['mean'], acc_ci['ci_low'], acc_ci['ci_high'])} | "
                    f"{_fmt_md_acc(vs_s)} | "
                    f"{_fmt_md_pct(vs_s, 'token_delta_pct', 'total_tokens')} | "
                    f"{_fmt_md_pct(vs_t, 'token_delta_pct', 'total_tokens')} | "
                    f"{_fmt_md_pct(vs_s, 'duration_delta_pct', 'duration_seconds')} | "
                    f"{_fmt_md_pct(vs_t, 'duration_delta_pct', 'duration_seconds')} |"
                )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_latex_tables(payload: dict[str, Any]) -> dict[str, str]:
    """Render publication-ready LaTeX booktabs tables from aggregated paper summary."""
    rows = payload["main_results"]
    ablations = payload["ablations"]

    # Table 1: Multi-Model Main Results
    t1_lines = [
        "% Auto-generated by agy-rsi-lab paper-tables (booktabs)",
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Multi-model sealed held-out accuracy (95\% bootstrap CI) and paired permutation $p$-values.}",
        r"\label{tab:main_results}",
        r"\begin{tabular}{lllrrrrrl}",
        r"\toprule",
        r"Exp ID & Suite & Exec Model & $h_{0}$ & Textbook & $h_{\mathrm{final}}$ & RSI Lift & vs Textbook & Gate \\",
        r"\midrule",
    ]
    for r in rows:
        t1_lines.append(
            f"{latex_escape(r['exp_id'])} & {latex_escape(r['suite'])} & {latex_escape(r['exec_model'])} & "
            f"{_fmt_pct_ci_tex(r['h0_heldout_mean'], r['h0_ci_low'], r['h0_ci_high'])} & "
            f"{_fmt_pct_ci_tex(r['textbook_heldout_mean'], r['textbook_ci_low'], r['textbook_ci_high'])} & "
            f"{_fmt_pct_ci_tex(r['hfinal_heldout_mean'], r['hfinal_ci_low'], r['hfinal_ci_high'])} & "
            f"{r['rsi_lift_pp']:+.1f}pp ($p={r['rsi_lift_p']:.4f}$) & "
            f"{r['delta_vs_textbook_pp']:+.1f}pp ($p={r['delta_vs_textbook_p']:.4f}$) & "
            f"{latex_escape(r['gate_mode'])} ({r['rounds_accepted']}/{r['rounds_proposed']}) \\\\"
        )
    t1_lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    # Table 2: Human Checklist Tax
    t2_lines = [
        "% Auto-generated by agy-rsi-lab paper-tables (booktabs)",
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Human Checklist Tax: \texttt{textbook\_baseline} vs.\ $h_{0}$ on sealed held-out tasks.}",
        r"\label{tab:checklist_tax}",
        r"\begin{tabular}{lllrrr}",
        r"\toprule",
        r"Exp ID & Suite & Exec Model & Accuracy $\Delta$ (pp, $p$) & Token Tax \% ($p$) & Duration Tax \% ($p$) \\",
        r"\midrule",
    ]
    for r in rows:
        t2_lines.append(
            f"{latex_escape(r['exp_id'])} & {latex_escape(r['suite'])} & {latex_escape(r['exec_model'])} & "
            f"{r['tax_acc_delta_pp']:+.1f}pp ($p={r['tax_acc_p']:.4f}$) & "
            f"{r['tax_token_delta_pct']:+.1f}\\% ($p={r['tax_token_p']:.4f}$) & "
            f"{r['tax_duration_delta_pct']:+.1f}\\% ($p={r['tax_duration_p']:.4f}$) \\\\"
        )
    t2_lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    # Table 3: Pareto Gain
    t3_lines = [
        "% Auto-generated by agy-rsi-lab paper-tables (booktabs)",
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Pareto gain of evolved $h_{\mathrm{final}}$ against \texttt{textbook\_baseline} on sealed held-out tasks.}",
        r"\label{tab:pareto_gain}",
        r"\begin{tabular}{llllrrr}",
        r"\toprule",
        r"Exp ID & Suite & Gate & Exec Model & Accuracy $\Delta$ (pp, $p$) & Token $\Delta$ \% ($p$) & Duration $\Delta$ \% ($p$) \\",
        r"\midrule",
    ]
    for r in rows:
        t3_lines.append(
            f"{latex_escape(r['exp_id'])} & {latex_escape(r['suite'])} & {latex_escape(r['gate_mode'])} & "
            f"{latex_escape(r['exec_model'])} & "
            f"{r['delta_vs_textbook_pp']:+.1f}pp ($p={r['delta_vs_textbook_p']:.4f}$) & "
            f"{r['pareto_token_delta_pct']:+.1f}\\% ($p={r['pareto_token_p']:.4f}$) & "
            f"{r['pareto_duration_delta_pct']:+.1f}\\% ($p={r['pareto_duration_p']:.4f}$) \\\\"
        )
    t3_lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    # Table 4: Causal Ablation
    t4_lines = [
        "% Auto-generated by agy-rsi-lab paper-tables (booktabs)",
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Causal surface ablation on sealed held-out tasks with Holm-Bonferroni adjusted $p$-values and Cliff's $\delta$.}",
        r"\label{tab:causal_ablation}",
        r"\begin{tabular}{llrrrrr}",
        r"\toprule",
        r"Ablation & Variant & Accuracy (95\% CI) & vs Seed (pp, $p_{\mathrm{Holm}}$, $\delta$) & Token \% vs Seed & Token \% vs Textbook & Dur \% vs Textbook \\",
        r"\midrule",
    ]
    if not ablations:
        t4_lines.append(r"\multicolumn{7}{c}{No ablation directories provided.} \\")
    else:
        for ab in ablations:
            ab_id = latex_escape(str(ab.get("ablation_id", "ablation")))
            variants = ab.get("variants") or {}
            for v_key in ABLATION_ORDER:
                if v_key not in variants:
                    continue
                v = variants[v_key]
                acc_ci = v["ci"]["accuracy"]
                vs_s = v.get("vs_seed")
                vs_t = v.get("vs_textbook")

                if vs_s:
                    m_acc = vs_s["accuracy"]
                    vs_s_acc = (
                        f"{vs_s['accuracy_delta_pp']:+.1f}pp "
                        f"($p={m_acc.get('p_holm', m_acc['p_value']):.4f}$, $\\delta={m_acc.get('cliffs_delta', 0.0):+.2f}$)"
                    )
                    m_tok_s = vs_s["total_tokens"]
                    tok_s_str = f"{vs_s['token_delta_pct']:+.1f}\\% ($p={m_tok_s.get('p_holm', m_tok_s['p_value']):.4f}$)"
                else:
                    vs_s_acc = "n/a"
                    tok_s_str = "n/a"

                if vs_t:
                    m_tok_t = vs_t["total_tokens"]
                    m_dur_t = vs_t["duration_seconds"]
                    tok_t_str = f"{vs_t['token_delta_pct']:+.1f}\\% ($p={m_tok_t.get('p_holm', m_tok_t['p_value']):.4f}$)"
                    dur_t_str = f"{vs_t['duration_delta_pct']:+.1f}\\% ($p={m_dur_t.get('p_holm', m_dur_t['p_value']):.4f}$)"
                else:
                    tok_t_str = "n/a"
                    dur_t_str = "n/a"

                t4_lines.append(
                    f"{ab_id} & {latex_escape(v_key)} & "
                    f"{_fmt_pct_ci_tex(acc_ci['mean'], acc_ci['ci_low'], acc_ci['ci_high'])} & "
                    f"{vs_s_acc} & {tok_s_str} & {tok_t_str} & {dur_t_str} \\\\"
                )
    t4_lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    return {
        "table1_main.tex": "\n".join(t1_lines),
        "table2_checklist_tax.tex": "\n".join(t2_lines),
        "table3_pareto.tex": "\n".join(t3_lines),
        "table4_ablation.tex": "\n".join(t4_lines),
    }


def _svg_escape(text: str) -> str:
    return html.escape(str(text), quote=True)


def render_fig1_checklist_tax_svg(payload: dict[str, Any]) -> str:
    """Render pure-stdlib vector SVG illustrating the Human Checklist Tax across experiments."""
    rows = payload.get("human_checklist_tax") or []
    width = 760
    height = 380
    pad_left = 72
    pad_right = 32
    pad_top = 68
    pad_bottom = 82
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    series = (
        ("accuracy_delta_pp", "Accuracy Delta (pp)", "#2563eb"),
        ("token_delta_pct", "Token Tax (%)", "#dc2626"),
        ("duration_delta_pct", "Duration Tax (%)", "#d97706"),
    )

    all_vals = [0.0]
    for r in rows:
        for key, _, _ in series:
            all_vals.append(float(r.get(key, 0.0)))
    min_v = min(all_vals)
    max_v = max(all_vals)
    span = max(max_v - min_v, 10.0)
    y_min = min_v - span * 0.15
    y_max = max_v + span * 0.15

    def _y(val: float) -> float:
        return pad_top + plot_h * (y_max - val) / (y_max - y_min)

    zero_y = _y(0.0)
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="380" y="28" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="16" font-weight="bold" fill="#111827">Figure 1: Human Checklist Tax (textbook_baseline vs h_0)</text>',
    ]

    # Legend
    lx = 165
    for _, label, color in series:
        parts.append(f'<rect x="{lx}" y="42" width="12" height="12" rx="2" fill="{color}"/>')
        parts.append(
            f'<text x="{lx + 18}" y="52" font-family="Helvetica, Arial, sans-serif" font-size="11" fill="#374151">{_svg_escape(label)}</text>'
        )
        lx += 165

    # Horizontal gridlines
    for step in range(5):
        val = y_min + (y_max - y_min) * step / 4.0
        yy = _y(val)
        parts.append(
            f'<line x1="{pad_left}" y1="{yy:.1f}" x2="{width - pad_right}" y2="{yy:.1f}" stroke="#e5e7eb" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{pad_left - 8}" y="{yy + 4:.1f}" text-anchor="end" font-family="Helvetica, Arial, sans-serif" font-size="10" fill="#6b7280">{val:+.0f}</text>'
        )

    # Zero axis
    parts.append(
        f'<line x1="{pad_left}" y1="{zero_y:.1f}" x2="{width - pad_right}" y2="{zero_y:.1f}" stroke="#374151" stroke-width="1.4"/>'
    )
    parts.append(
        f'<line x1="{pad_left}" y1="{pad_top}" x2="{pad_left}" y2="{pad_top + plot_h}" stroke="#374151" stroke-width="1.2"/>'
    )

    if rows:
        n_groups = len(rows)
        group_w = plot_w / n_groups
        bar_w = min(38.0, (group_w * 0.72) / len(series))
        for gi, row in enumerate(rows):
            cx = pad_left + (gi + 0.5) * group_w
            start_x = cx - (len(series) * bar_w) / 2.0
            for si, (key, _, color) in enumerate(series):
                val = float(row.get(key, 0.0))
                bx = start_x + si * bar_w + 2.0
                bw = max(bar_w - 4.0, 4.0)
                by_val = _y(val)
                top_y = min(zero_y, by_val)
                bh = max(abs(by_val - zero_y), 1.5)
                parts.append(
                    f'<rect x="{bx:.1f}" y="{top_y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>'
                )
                lbl_y = top_y - 4.0 if val >= 0 else top_y + bh + 11.0
                parts.append(
                    f'<text x="{bx + bw / 2.0:.1f}" y="{lbl_y:.1f}" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="9" fill="#111827">{val:+.1f}</text>'
                )
            exp_lbl = f"{row.get('exp_id', '')}"
            sub_lbl = f"{row.get('exec_model', '')} ({row.get('suite', '')})"
            parts.append(
                f'<text x="{cx:.1f}" y="{pad_top + plot_h + 20}" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="11" font-weight="bold" fill="#1f2937">{_svg_escape(exp_lbl)}</text>'
            )
            parts.append(
                f'<text x="{cx:.1f}" y="{pad_top + plot_h + 36}" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="9" fill="#6b7280">{_svg_escape(sub_lbl)}</text>'
            )
    else:
        parts.append(
            '<text x="380" y="200" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="12" fill="#6b7280">No experiment data available</text>'
        )

    parts.append("</svg>\n")
    return "\n".join(parts)


def render_fig2_causal_ablation_svg(payload: dict[str, Any]) -> str:
    """Render pure-stdlib vector SVG illustrating causal surface ablation accuracy & token cost."""
    ablations = payload.get("ablations") or []
    width = 760
    height = 380
    pad_left = 175
    pad_right = 64
    pad_top = 66
    pad_bottom = 44
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="380" y="28" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="16" font-weight="bold" fill="#111827">Figure 2: Causal Surface Ablation (Held-Out Accuracy with 95% CI)</text>',
    ]

    if not ablations:
        parts.append(
            '<text x="380" y="200" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="12" fill="#6b7280">No ablation summaries provided</text>'
        )
        parts.append("</svg>\n")
        return "\n".join(parts)

    ab = ablations[0]
    variants = ab.get("variants") or {}
    ordered_keys = [k for k in ABLATION_ORDER if k in variants]
    subtitle = f"Ablation: {ab.get('ablation_id', '')} | Suite: {ab.get('suite', '')} | Model: {ab.get('exec_model', '')}"
    parts.append(
        f'<text x="380" y="48" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="11" fill="#4b5563">{_svg_escape(subtitle)}</text>'
    )

    # Vertical gridlines 0% .. 100%
    for pct in (0, 25, 50, 75, 100):
        xx = pad_left + plot_w * (pct / 100.0)
        parts.append(
            f'<line x1="{xx:.1f}" y1="{pad_top}" x2="{xx:.1f}" y2="{pad_top + plot_h}" stroke="#e5e7eb" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{xx:.1f}" y="{pad_top + plot_h + 18}" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="10" fill="#6b7280">{pct}%</text>'
        )

    parts.append(
        f'<line x1="{pad_left}" y1="{pad_top}" x2="{pad_left}" y2="{pad_top + plot_h}" stroke="#374151" stroke-width="1.2"/>'
    )

    colors = {
        "seed": "#6b7280",
        "textbook_baseline": "#dc2626",
        "ablation_tool_only": "#7c3aed",
        "ablation_session_only": "#0284c7",
        "ablation_rules_only": "#0d9488",
        "evolved": "#16a34a",
    }

    if ordered_keys:
        row_h = plot_h / len(ordered_keys)
        bar_h = min(28.0, row_h * 0.56)
        for idx, key in enumerate(ordered_keys):
            v = variants[key]
            acc_ci = v["ci"]["accuracy"]
            mean_pct = float(acc_ci["mean"]) * 100.0
            lo_pct = float(acc_ci["ci_low"]) * 100.0
            hi_pct = float(acc_ci["ci_high"]) * 100.0
            cy = pad_top + (idx + 0.5) * row_h
            by = cy - bar_h / 2.0
            bw = max(plot_w * (mean_pct / 100.0), 2.0)
            color = colors.get(key, "#2563eb")

            parts.append(
                f'<text x="{pad_left - 10}" y="{cy + 4:.1f}" text-anchor="end" font-family="Helvetica, Arial, sans-serif" font-size="11" fill="#111827">{_svg_escape(key)}</text>'
            )
            parts.append(
                f'<rect x="{pad_left}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h:.1f}" rx="3" fill="{color}" opacity="0.88"/>'
            )

            # 95% CI whisker
            x_lo = pad_left + plot_w * (lo_pct / 100.0)
            x_hi = pad_left + plot_w * (hi_pct / 100.0)
            parts.append(
                f'<line x1="{x_lo:.1f}" y1="{cy:.1f}" x2="{x_hi:.1f}" y2="{cy:.1f}" stroke="#111827" stroke-width="1.6"/>'
            )
            parts.append(
                f'<line x1="{x_lo:.1f}" y1="{cy - 5:.1f}" x2="{x_lo:.1f}" y2="{cy + 5:.1f}" stroke="#111827" stroke-width="1.6"/>'
            )
            parts.append(
                f'<line x1="{x_hi:.1f}" y1="{cy - 5:.1f}" x2="{x_hi:.1f}" y2="{cy + 5:.1f}" stroke="#111827" stroke-width="1.6"/>'
            )

            tok_k = float(v.get("total_tokens", 0)) / 1000.0
            parts.append(
                f'<text x="{pad_left + plot_w + 8:.1f}" y="{cy + 4:.1f}" font-family="Helvetica, Arial, sans-serif" font-size="10" fill="#1f2937">{mean_pct:.1f}% ({tok_k:.1f}k)</text>'
            )

    parts.append("</svg>\n")
    return "\n".join(parts)


def aggregate_paper_tables(
    *,
    exp_dirs: Sequence[Path],
    ablation_dirs: Sequence[Path] = (),
    out_dir: Path,
) -> dict[str, Any]:
    """Aggregate multiple experiment and ablation summaries into publication artifacts."""
    if not exp_dirs:
        raise ValueError("At least one experiment directory is required in exp_dirs")

    out_path = out_dir.resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    main_rows: list[dict[str, Any]] = []
    for d in exp_dirs:
        exp_path = Path(d).resolve()
        data = _load_json(exp_path / "summary.json")
        main_rows.append(_extract_exp_row(exp_path, data))

    ablation_entries: list[dict[str, Any]] = []
    for d in ablation_dirs:
        ab_path = Path(d).resolve()
        ab_data = _load_json(ab_path / "ablation_summary.json")
        ablation_entries.append(ab_data)

    payload: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "n_experiments": len(main_rows),
        "n_ablations": len(ablation_entries),
        "main_results": main_rows,
        "human_checklist_tax": [
            {
                "exp_id": r["exp_id"],
                "suite": r["suite"],
                "exec_model": r["exec_model"],
                "accuracy_delta_pp": r["tax_acc_delta_pp"],
                "accuracy_p": r["tax_acc_p"],
                "token_delta_pct": r["tax_token_delta_pct"],
                "token_p": r["tax_token_p"],
                "duration_delta_pct": r["tax_duration_delta_pct"],
                "duration_p": r["tax_duration_p"],
            }
            for r in main_rows
        ],
        "pareto_gain": [
            {
                "exp_id": r["exp_id"],
                "suite": r["suite"],
                "gate_mode": r["gate_mode"],
                "exec_model": r["exec_model"],
                "accuracy_delta_pp": r["delta_vs_textbook_pp"],
                "accuracy_p": r["delta_vs_textbook_p"],
                "token_delta_pct": r["pareto_token_delta_pct"],
                "token_p": r["pareto_token_p"],
                "duration_delta_pct": r["pareto_duration_delta_pct"],
                "duration_p": r["pareto_duration_p"],
            }
            for r in main_rows
        ],
        "ablations": ablation_entries,
    }

    csv_path = out_path / "paper_main_results.csv"
    fieldnames = list(main_rows[0].keys())
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in main_rows:
            writer.writerow(row)

    (out_path / "paper_summary.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_path / "paper_tables.md").write_text(
        render_paper_tables_markdown(payload),
        encoding="utf-8",
    )

    # Emit publication-ready LaTeX booktabs tables under <out>/latex/
    latex_dir = out_path / "latex"
    latex_dir.mkdir(parents=True, exist_ok=True)
    for fname, tex_src in render_latex_tables(payload).items():
        (latex_dir / fname).write_text(tex_src, encoding="utf-8")

    # Emit pure-stdlib vector SVG figures under <out>/figures/
    figures_dir = out_path / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    (figures_dir / "fig1_checklist_tax.svg").write_text(
        render_fig1_checklist_tax_svg(payload),
        encoding="utf-8",
    )
    (figures_dir / "fig2_causal_ablation.svg").write_text(
        render_fig2_causal_ablation_svg(payload),
        encoding="utf-8",
    )
    return payload
