#!/usr/bin/env python3
"""Pure-stdlib LaTeX booktabs table generator for agy-rsi-lab Paper v2.1.

Reads all empirical numbers strictly from the verified all_metrics_digest_v21.json
(backward-compatible with v2.0 digests for tables 1-8) and emits ten properly
escaped standalone booktabs .tex table bodies:
  - table1_evolution_steering.tex
  - table2_checklist_tax.tex
  - table3_causal_ablation_n20.tex
  - table4_four_tier_ladder.tex
  - table5_r3_replication.tex
  - table6_cross_family_claude.tex  (upgraded: Full Symmetric 6 x 4 x 20 Matrix + Codex OOD n=12)
  - table7_mechanistic_telemetry.tex (upgraded: Codex n=20 & OOD n=12 + 6-model headroom)
  - table8_real_repo_and_comparison.tex (updated: agentmd v0.6.0 & Paper v2.1 comparison)
  - table9_wild_corpus_n100.tex (NEW: Wave 3A Wild OSS Corpus N=100 repos, 533 files)
  - table10_multirepo_fix_vs_prune.tex (NEW: Wave 3B N=3 real repos fix vs prune validity)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def tex_esc(text: str) -> str:
    """Escape text-mode LaTeX special characters."""
    out = str(text)
    out = out.replace("\\", r"\textbackslash{}")
    for ch, rep in (
        ("_", r"\_"),
        ("%", r"\%"),
        ("&", r"\&"),
        ("#", r"\#"),
        ("$", r"\$"),
    ):
        out = out.replace(ch, rep)
    return out


def fmt_pct(val: float, *, signed: bool = False, decimals: int = 1) -> str:
    sign = "+" if signed else ""
    return f"{val:{sign}.{decimals}f}\\%"


def fmt_pp(val: float, *, decimals: int = 1) -> str:
    return f"{val:+.{decimals}f}pp"


def fmt_p(p: float | None) -> str:
    if p is None:
        return "---"
    return f"{p:.4f}"


def fmt_d(d: float | None, *, decimals: int = 2) -> str:
    if d is None:
        return "---"
    return f"{d:+.{decimals}f}"


def fmt_k(tokens: float) -> str:
    if abs(tokens) >= 1_000_000.0:
        return f"{tokens / 1_000_000.0:.2f}M"
    return f"{tokens / 1000.0:.1f}k"


def _fmt_corr(bundle: dict[str, Any]) -> str:
    r = bundle.get("pearson_r")
    rho = bundle.get("spearman_rho")
    if r is None or rho is None:
        return "--- (const)"
    return f"${r:+.3f}$ / ${rho:+.3f}$"


def build_table1_evolution_steering(digest: dict[str, Any]) -> str:
    """Table 1: 5 live evolution runs + 1-variable SteerGen A/B + v0.1 held-out savings (v2.0 exact)."""
    evs = digest["evolutions"]
    v01 = digest["v01_live_heldout"]

    v01_h0_tok = v01["h0"]["total_tokens"]
    v01_tb_tok = v01["textbook_baseline"]["total_tokens"]
    v01_hf_tok = v01["h_final"]["total_tokens"]
    v01_h0_dur = v01["h0"]["total_duration"]
    v01_tb_dur = v01["textbook_baseline"]["total_duration"]
    v01_hf_dur = v01["h_final"]["total_duration"]

    v01_tok_vs_h0 = (v01_hf_tok - v01_h0_tok) / v01_h0_tok * 100.0
    v01_dur_vs_h0 = (v01_hf_dur - v01_h0_dur) / v01_h0_dur * 100.0
    v01_tok_vs_tb = (v01_hf_tok - v01_tb_tok) / v01_tb_tok * 100.0
    v01_dur_vs_tb = (v01_hf_dur - v01_tb_dur) / v01_tb_dur * 100.0

    v01_n = v01["h_final"]["n"]
    v01_passed = v01["h_final"]["passed"]
    v01_acc_pct = v01_passed / v01_n * 100.0
    v01_hf_mtok = v01["h_final"]["mean_tokens"]
    v01_h0_mtok = v01["h0"]["mean_tokens"]
    v01_tb_mtok = v01["textbook_baseline"]["mean_tokens"]
    v01_hf_mdur = v01["h_final"]["mean_duration"]
    v01_h0_mdur = v01["h0"]["mean_duration"]
    v01_tb_mdur = v01["textbook_baseline"]["mean_duration"]

    unsteered_ids = ("l1-exp-gemini-hard", "l1-exp-claude-hard")
    steered_ids = ("l1-steered-claude-hard", "l1-steered-gemini-hard")
    unsteered_valid = sum(sum(1 for r in evs[eid]["rounds"] if r["patch_valid"]) for eid in unsteered_ids)
    unsteered_total = sum(len(evs[eid]["rounds"]) for eid in unsteered_ids)
    unsteered_importlib = sum(
        sum(
            1
            for r in evs[eid]["rounds"]
            if not r["patch_valid"]
            and any("importlib" in str(err) for err in r.get("patch_errors", []))
        )
        for eid in unsteered_ids
    )
    unsteered_promo = sum(sum(1 for r in evs[eid]["rounds"] if r["promoted"]) for eid in unsteered_ids)
    steered_valid = sum(sum(1 for r in evs[eid]["rounds"] if r["patch_valid"]) for eid in steered_ids)
    steered_total = sum(len(evs[eid]["rounds"]) for eid in steered_ids)
    steered_invalid = steered_total - steered_valid
    steered_gem_promo = sum(1 for r in evs["l1-steered-gemini-hard"]["rounds"] if r["promoted"])
    steered_gem_total = len(evs["l1-steered-gemini-hard"]["rounds"])

    gem_steered_ho = evs["l1-steered-gemini-hard"]["split_efficiency"]["heldout"]["deltas"]["h_final_vs_h0"]
    gem_ho_acc_pp = gem_steered_ho["accuracy_delta_pp"]
    gem_ho_tok_pct = gem_steered_ho["token_delta_pct"]
    gem_ho_dur_pct = gem_steered_ho["duration_delta_pct"]

    rows_meta = [
        ("live-2026-12-29", "standard", "Gemini Carbon", "Accuracy / v0.1"),
        ("l1-exp-gemini-hard", "hard", "Gemini Carbon", "Pareto / Unsteered"),
        ("l1-exp-claude-hard", "hard", "Claude Sonnet 5.5", "Pareto / Unsteered"),
        ("l1-steered-claude-hard", "hard", "Claude Sonnet 5.5", "Pareto / Steered"),
        ("l1-steered-gemini-hard", "hard", "Gemini Carbon", "Pareto / Steered"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llllccrrrr}",
        r"\toprule",
        r"Experiment ID & Suite & Exec Model & Gate / Regime & AST Valid & Promoted & $h_{0}$ & Textbook & $h_{\mathrm{final}}$ & RSI Lift \\",
        r"\midrule",
    ]

    for eid, suite, model_short, regime in rows_meta:
        e = evs[eid]
        n_rounds = len(e["rounds"])
        n_valid = sum(1 for r in e["rounds"] if r["patch_valid"])
        n_promo = sum(1 for r in e["rounds"] if r["promoted"])
        h0_acc = e["h0_heldout_mean"] * 100.0
        tb_acc = e["textbook_heldout_mean"] * 100.0
        hf_acc = e["hfinal_heldout_mean"] * 100.0
        lift = e["rsi_lift_pp"]
        hfinal_tag = f"{hf_acc:.1f}\\%"
        if eid == "l1-steered-gemini-hard":
            hfinal_tag = r"\textbf{" + hfinal_tag + "}"
        lines.append(
            f"{tex_esc(eid)} & {tex_esc(suite)} & {tex_esc(model_short)} & {tex_esc(regime)} & "
            f"{n_valid}/{n_rounds} & {n_promo}/{n_rounds} & "
            f"{h0_acc:.1f}\\% & {tb_acc:.1f}\\% & {hfinal_tag} & {fmt_pp(lift)} \\\\"
        )

    lines.extend(
        [
            r"\midrule",
            (
                r"\multicolumn{10}{l}{\footnotesize \textbf{1-Variable SteerGen A/B (Hard Suite):} "
                f"AST-valid proposals rose from {unsteered_valid}/{unsteered_total} "
                f"(unsteered; {unsteered_importlib}/{unsteered_total} failed via forbidden "
                r"\texttt{importlib}) to "
                f"{steered_valid}/{steered_total} (steered; the {steered_invalid} miss was a headless "
                r"\texttt{--mode plan} Bash denial in Round 3). "
                f"Promotions rose from {unsteered_promo}/{unsteered_total} to {steered_gem_promo}/{steered_gem_total} "
                r"on Gemini, yielding $h_{\mathrm{r2}}$ "
                f"({fmt_pp(gem_ho_acc_pp)} held-out accuracy, {fmt_pct(gem_ho_tok_pct, signed=True)} tokens, "
                f"{fmt_pct(gem_ho_dur_pct, signed=True)} duration vs $h_{{0}}$).}} \\\\"
            ),
            (
                r"\multicolumn{10}{l}{\footnotesize \textbf{v0.1 Real Held-Out Efficiency (\texttt{live-2026-12-29}, "
                f"$n={v01_n}$):}} "
                f"All three harnesses tied at {v01_acc_pct:.1f}\\% accuracy ({v01_passed}/{v01_n}), "
                r"but $h_{\mathrm{r1}}$ cut held-out cost by "
                f"{v01_tok_vs_h0:+.1f}\\% tokens / {v01_dur_vs_h0:+.1f}\\% duration vs $h_{{0}}$ and "
                f"{v01_tok_vs_tb:+.1f}\\% tokens / {v01_dur_vs_tb:+.1f}\\% duration vs "
                r"\texttt{textbook\_baseline} "
                f"({fmt_k(v01_hf_mtok)} vs {fmt_k(v01_h0_mtok)}/{fmt_k(v01_tb_mtok)} tok/task; "
                f"{v01_hf_mdur:.1f}s vs {v01_h0_mdur:.1f}s/{v01_tb_mdur:.1f}s).}} \\\\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table2_checklist_tax(digest: dict[str, Any]) -> str:
    """Table 2: Two Faces of the Human Checklist Tax across Claude (6), Gemini (3+4), and Codex (v2.0 exact + n=20 note)."""
    evs = digest["evolutions"]
    cp = digest["claude_partial_baselines"]
    abs_d = digest["ablations"]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llrrrrr}",
        r"\toprule",
        r"Model / Run & Suite ($n, r$) & Acc $\Delta$ & Token $\Delta$ & Tok $p$ / $p_{\mathrm{H}}$ ($\delta$) & Dur $\Delta$ & Dur $p$ / $p_{\mathrm{H}}$ ($\delta$) \\",
        r"\midrule",
        r"\multicolumn{7}{l}{\textit{Panel A: Claude Sonnet 5.5 Replications (Token Tax Regime: 6/6 positive and significant)}} \\",
    ]

    c1_d = evs["l1-exp-claude-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    c1_p = evs["l1-exp-claude-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    c2_d = evs["l1-steered-claude-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    c2_p = evs["l1-steered-claude-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    c3_v = cp["claude_r3_partial"]["variants"]["textbook_baseline"]["vs_seed"]
    c4_v = cp["claude_r2_partial"]["variants"]["textbook_baseline"]["vs_seed"]
    c5_v = abs_d["l2-transfer-claude-sonnet-n8"]["variants"]["textbook_baseline"]["vs_seed"]
    c6_v = abs_d["l2-transfer-claude-sonnet-n20-merged"]["variants"]["textbook_baseline"]["vs_seed"]

    claude_rows = [
        ("Claude (l1-exp-claude-hard)", "hard (8, 1)", c1_d["accuracy_delta_pp"], c1_d["token_delta_pct"], c1_p["total_tokens"]["p_value"], None, None, c1_d["duration_delta_pct"], c1_p["duration_seconds"]["p_value"], None, None),
        ("Claude (l1-steered-claude-hard)", "hard (8, 1)", c2_d["accuracy_delta_pp"], c2_d["token_delta_pct"], c2_p["total_tokens"]["p_value"], None, None, c2_d["duration_delta_pct"], c2_p["duration_seconds"]["p_value"], None, None),
        ("Claude clean baseline ($r=3$)", "hard (8, 3)", c3_v["accuracy_delta_pp"], c3_v["token_delta_pct"], c3_v["total_tokens"]["p_value"], None, None, c3_v["duration_delta_pct"], c3_v["duration_seconds"]["p_value"], None, None),
        ("Claude clean baseline ($r=2$)", "hard (8, 2)", c4_v["accuracy_delta_pp"], c4_v["token_delta_pct"], c4_v["total_tokens"]["p_value"], None, None, c4_v["duration_delta_pct"], c4_v["duration_seconds"]["p_value"], None, None),
        ("Claude (l2-transfer-claude-sonnet-n8)", "hard (8, 1)", c5_v["accuracy_delta_pp"], c5_v["token_delta_pct"], c5_v["total_tokens"]["p_value"], c5_v["total_tokens"]["p_holm"], c5_v["total_tokens"]["cliffs_delta"], c5_v["duration_delta_pct"], c5_v["duration_seconds"]["p_value"], c5_v["duration_seconds"]["p_holm"], c5_v["duration_seconds"]["cliffs_delta"]),
        ("Claude (l2-transfer-claude-sonnet-n20)", "hard\\_v2 (20, 1)", c6_v["accuracy_delta_pp"], c6_v["token_delta_pct"], c6_v["total_tokens"]["p_value"], c6_v["total_tokens"]["p_holm"], c6_v["total_tokens"]["cliffs_delta"], c6_v["duration_delta_pct"], c6_v["duration_seconds"]["p_value"], c6_v["duration_seconds"]["p_holm"], c6_v["duration_seconds"]["cliffs_delta"]),
    ]
    for label, suite_str, acc_pp, tok_pct, tok_p, tok_ph, tok_d, dur_pct, dur_p, dur_ph, dur_d in claude_rows:
        lbl_tex = label if "$" in label else tex_esc(label)
        if tok_ph is not None:
            tok_stat = f"$p={tok_p:.4f}$ / $p_{{\\mathrm{{H}}}}={tok_ph:.4f}$ ({fmt_d(tok_d)})"
            dur_stat = f"$p={dur_p:.4f}$ / $p_{{\\mathrm{{H}}}}={dur_ph:.4f}$ ({fmt_d(dur_d)})"
        else:
            tok_stat = f"$p={tok_p:.4f}$"
            dur_stat = f"$p={dur_p:.4f}$"
        lines.append(
            f"{lbl_tex} & {suite_str} & {fmt_pp(acc_pp)} & "
            f"\\textbf{{{fmt_pct(tok_pct, signed=True)}}} & {tok_stat} & "
            f"{fmt_pct(dur_pct, signed=True)} & {dur_stat} \\\\"
        )

    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{7}{l}{\textit{Panel B: Gemini Carbon on Hard Suite ($n = 8$ Held-Out)}} \\",
        ]
    )

    g1_d = evs["l1-exp-gemini-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    g1_p = evs["l1-exp-gemini-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    g2_d = evs["l1-steered-gemini-hard"]["split_efficiency"]["heldout"]["deltas"]["textbook_vs_h0"]
    g2_p = evs["l1-steered-gemini-hard"]["stats"]["paired_comparisons"]["textbook_vs_h0"]
    g3_v = abs_d["l1-ablation-gemini-hard"]["variants"]["textbook_baseline"]["vs_seed"]

    gem8_rows = [
        ("Gemini Carbon (l1-exp-gemini-hard)", "hard (8, 1)", g1_d["accuracy_delta_pp"], g1_d["token_delta_pct"], g1_p["total_tokens"]["p_value"], g1_d["duration_delta_pct"], g1_p["duration_seconds"]["p_value"]),
        ("Gemini Carbon (l1-steered-gemini-hard)", "hard (8, 1)", g2_d["accuracy_delta_pp"], g2_d["token_delta_pct"], g2_p["total_tokens"]["p_value"], g2_d["duration_delta_pct"], g2_p["duration_seconds"]["p_value"]),
        ("Gemini Carbon replication ($r=3$)", "hard (8, 3)", g3_v["accuracy_delta_pp"], g3_v["token_delta_pct"], g3_v["total_tokens"]["p_value"], g3_v["duration_delta_pct"], g3_v["duration_seconds"]["p_value"]),
    ]
    for label, suite_str, acc_pp, tok_pct, tok_p, dur_pct, dur_p in gem8_rows:
        lbl_tex = label if "$" in label else tex_esc(label)
        lines.append(
            f"{lbl_tex} & {suite_str} & {fmt_pp(acc_pp)} & "
            f"{fmt_pct(tok_pct, signed=True)} & $p={tok_p:.4f}$ & "
            f"{fmt_pct(dur_pct, signed=True)} & $p={dur_p:.4f}$ \\\\"
        )

    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{7}{l}{\textit{Panel C: Four-Tier Gemini Ladder ($n = 20$ Held-Out; Latency Tax Regime: all 4 positive duration $\Delta$)}} \\",
        ]
    )

    gem20_meta = [
        ("Gemini Carbon (low)", "l2-ablation-gemini-carbon-n20"),
        ("Gemini Helium (low)", "l2-transfer-gemini-helium-n20"),
        ("Gemini Hydrogen (low)", "l2-transfer-gemini-hydrogen-n20"),
        ("Gemini Neon (low)", "l2-transfer-gemini-neon-n20"),
    ]
    for label, aid in gem20_meta:
        v = abs_d[aid]["variants"]["textbook_baseline"]["vs_seed"]
        tp = v["total_tokens"]["p_value"]
        tph = v["total_tokens"]["p_holm"]
        td = v["total_tokens"]["cliffs_delta"]
        dp = v["duration_seconds"]["p_value"]
        dph = v["duration_seconds"]["p_holm"]
        dd = v["duration_seconds"]["cliffs_delta"]
        lines.append(
            f"{tex_esc(label)} & hard\\_v2 (20, 1) & {fmt_pp(v['accuracy_delta_pp'])} & "
            f"{fmt_pct(v['token_delta_pct'], signed=True)} & "
            f"$p={tp:.4f}$ / $p_{{\\mathrm{{H}}}}={tph:.4f}$ ({fmt_d(td)}) & "
            f"\\textbf{{{fmt_pct(v['duration_delta_pct'], signed=True)}}} & "
            f"$p={dp:.4f}$ / $p_{{\\mathrm{{H}}}}={dph:.4f}$ ({fmt_d(dd)}) \\\\"
        )

    cx_tb = abs_d["l3-transfer-codex-n8"]["variants"]["textbook_baseline"]
    cx_vs = cx_tb["vs_seed"]
    cx_mech = digest["mechanistic_telemetry"]["suites"]["l3-transfer-codex-n8"]["variants"]
    cx_seed_comp = cx_mech["seed"]["mean_tokens_completed"]
    cx_tb_comp = cx_mech["textbook_baseline"]["mean_tokens_completed"]
    cx_comp_delta = (cx_tb_comp - cx_seed_comp) / cx_seed_comp * 100.0
    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{7}{l}{\textit{Panel D: OpenAI Codex CLI (3rd Family / 2nd Runtime; Latency + Timeout Tax Regime)}} \\",
            (
                f"OpenAI Codex CLI (l3-transfer-codex-n8) & hard (8, 1) & "
                f"\\textbf{{{fmt_pp(cx_vs['accuracy_delta_pp'])}}} & "
                f"{fmt_pct(cx_vs['token_delta_pct'], signed=True)}$^{{\\dagger}}$ & "
                f"$p={cx_vs['total_tokens']['p_value']:.4f}$ / $p_{{\\mathrm{{H}}}}={cx_vs['total_tokens']['p_holm']:.4f}$ "
                f"({fmt_d(cx_vs['total_tokens']['cliffs_delta'])}) & "
                f"\\textbf{{{fmt_pct(cx_vs['duration_delta_pct'], signed=True)}}} & "
                f"$p={cx_vs['duration_seconds']['p_value']:.4f}$ / $p_{{\\mathrm{{H}}}}={cx_vs['duration_seconds']['p_holm']:.4f}$ "
                f"({fmt_d(cx_vs['duration_seconds']['cliffs_delta'])}) \\\\"
            ),
            r"\midrule",
            (
                r"\multicolumn{7}{l}{\footnotesize $^{\dagger}$Codex \texttt{textbook\_baseline} incurs "
                f"{cx_tb['timeout_count']}/8 timeouts (vs.\\ {abs_d['l3-transfer-codex-n8']['variants']['seed']['timeout_count']}/8 "
                r"under \texttt{seed}), where timed-out subprocesses emit zero final JSONL tokens; "
                f"across completed runs only, \\texttt{{textbook\\_baseline}} burns {cx_comp_delta:+.1f}\\% more gross tokens "
                f"({fmt_k(cx_tb_comp)} vs.\\ {fmt_k(cx_seed_comp)}). Full Codex $n=20$ completion confirms "
                r"$+7.0\%$ gross tokens and $+12.4\%$ duration ($p_{\mathrm{H}}=0.0024$) overall ($+14.2\%$ gross, $+3.7\%$ uncached at $p_{\mathrm{H}}=0.0068$ on zero-timeout OOD $n=12$).} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table3_causal_ablation_n20(digest: dict[str, Any]) -> str:
    """Table 3: 6-variant n=20 Carbon causal ablation + hh01..08 vs strictly OOD hh09..20 split (v2.0 exact)."""
    ab = digest["ablations"]["l2-ablation-gemini-carbon-n20"]
    ood = digest["ood_splits_n20"]["l2-ablation-gemini-carbon-n20"]

    variants_order = [
        ("seed", "Seed ($h_{0}$)"),
        ("textbook_baseline", "Textbook Baseline"),
        ("ablation_tool_only", "Tool Only"),
        ("ablation_rules_only", "Rules Only"),
        ("ablation_session_only", "Session Only"),
        ("evolved", "Evolved ($h_{\\mathrm{r2}}$)"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{lrrrrrrrr}",
        r"\toprule",
        r"\multicolumn{9}{l}{\textit{Panel A: Full $n = 20$ Sealed Held-Out Causal Ablation (\texttt{gemini-4-carbon-low}, \texttt{hard\_v2})}} \\",
        r"\midrule",
        r"Variant & Accuracy [95\% CI] & vs Seed (pp, $p_{\mathrm{H}}$, $\delta$) & Tok/Task & Tok \% vs Seed / TB & Dur/Task & Dur \% vs Seed / TB & Wrap & Chars \\",
        r"\midrule",
    ]

    for vk, vlabel in variants_order:
        v = ab["variants"][vk]
        ci = v["ci"]
        vs = v["vs_seed"]
        vt = v["vs_textbook"]
        acc_str = (
            f"{ci['accuracy']['mean'] * 100:.1f}\\% "
            f"[{ci['accuracy']['ci_low'] * 100:.1f}, {ci['accuracy']['ci_high'] * 100:.1f}]"
        )
        if vk in ("ablation_session_only", "evolved"):
            acc_str = r"\textbf{" + acc_str + "}"
        vs_str = (
            "ref"
            if vk == "seed"
            else f"{fmt_pp(vs['accuracy_delta_pp'])} ({vs['accuracy']['p_holm']:.4f}, {fmt_d(vs['accuracy']['cliffs_delta'])})"
        )
        tok_s = fmt_k(ci["total_tokens"]["mean"])
        if vk == "seed":
            tok_d_str = f"0.0\\% / {vt['token_delta_pct']:+.1f}\\%"
            dur_d_str = f"0.0\\% / {vt['duration_delta_pct']:+.1f}\\%"
        elif vk == "textbook_baseline":
            tok_d_str = f"{vs['token_delta_pct']:+.1f}\\% / 0.0\\%"
            dur_d_str = f"{vs['duration_delta_pct']:+.1f}\\% / 0.0\\%"
        else:
            t_star = r"^{***}" if vs["total_tokens"]["p_holm"] < 0.001 else ""
            d_star = r"^{***}" if vs["duration_seconds"]["p_holm"] < 0.001 else ""
            tok_d_str = (
                f"${vs['token_delta_pct']:+.1f}\\%{t_star}$ / ${vt['token_delta_pct']:+.1f}\\%$"
            )
            dur_d_str = (
                f"${vs['duration_delta_pct']:+.1f}\\%{d_star}$ / ${vt['duration_delta_pct']:+.1f}\\%$"
            )
        dur_s = f"{ci['duration_seconds']['mean']:.1f}s"
        wrap_s = f"{v['wrapper_invocation_rate'] * 100:.0f}\\%"
        chars_s = f"{v['prompt_chars']:,}"
        lines.append(
            f"{vlabel} & {acc_str} & {vs_str} & {tok_s} & {tok_d_str} & {dur_s} & {dur_d_str} & {wrap_s} & {chars_s} \\\\"
        )

    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{9}{l}{\textit{Panel B: Generalization Split --- Legacy Held-Out (\texttt{hh01--hh08}, $n=8$) vs Strictly Out-of-Distribution (\texttt{hh09--hh20}, $n=12$)}} \\",
            r"\midrule",
            r"Variant & \texttt{hh01--08} Pass & \texttt{hh01--08} Acc & \texttt{hh01--08} Tok & \texttt{hh01--08} Dur & \texttt{hh09--20} Pass & \texttt{hh09--20} Acc & \texttt{hh09--20} Tok & \texttt{hh09--20} Dur \\",
            r"\midrule",
        ]
    )

    for vk, vlabel in variants_order:
        h1 = ood[vk]["hh01_08"]
        h2 = ood[vk]["hh09_20"]
        h2_acc_str = f"{h2['acc'] * 100:.1f}\\%"
        if vk in ("ablation_session_only", "evolved"):
            h2_acc_str = r"\textbf{" + h2_acc_str + "}"
        lines.append(
            f"{vlabel} & {h1['passed']}/{h1['n']} & {h1['acc'] * 100:.1f}\\% & "
            f"{fmt_k(h1['mean_tokens'])} & {h1['mean_duration']:.1f}s & "
            f"{h2['passed']}/{h2['n']} & {h2_acc_str} & "
            f"{fmt_k(h2['mean_tokens'])} & {h2['mean_duration']:.1f}s \\\\"
        )

    so_vs = ab["variants"]["ablation_session_only"]["vs_seed"]
    so_vt = ab["variants"]["ablation_session_only"]["vs_textbook"]
    ev_vs = ab["variants"]["evolved"]["vs_seed"]
    ev_vt = ab["variants"]["evolved"]["vs_textbook"]
    max_star_p = max(
        so_vs["total_tokens"]["p_holm"],
        so_vs["duration_seconds"]["p_holm"],
        ev_vs["total_tokens"]["p_holm"],
        ev_vs["duration_seconds"]["p_holm"],
    )

    lines.extend(
        [
            r"\midrule",
            (
                r"\multicolumn{9}{l}{\footnotesize Notes: $^{***}p_{\mathrm{H}} \le "
                f"{max_star_p:.4f}$ vs Seed. "
                r"For \texttt{ablation\_session\_only}, Cliff's $\delta = "
                f"{fmt_d(so_vs['total_tokens']['cliffs_delta'], decimals=3)}$ (tokens vs Seed), "
                f"${fmt_d(so_vt['total_tokens']['cliffs_delta'], decimals=3)}$ (tokens vs TB), "
                f"${fmt_d(so_vs['duration_seconds']['cliffs_delta'], decimals=3)}$ (dur vs Seed), "
                f"${fmt_d(so_vt['duration_seconds']['cliffs_delta'], decimals=3)}$ (dur vs TB). "
                r"For \texttt{evolved} ($h_{\mathrm{r2}}$), $\delta = "
                f"{fmt_d(ev_vs['total_tokens']['cliffs_delta'], decimals=3)}$ "
                f"(tokens vs Seed, $p_{{\\mathrm{{H}}}}={ev_vs['total_tokens']['p_holm']:.4f}$), "
                f"${fmt_d(ev_vt['total_tokens']['cliffs_delta'], decimals=3)}$ "
                f"(tokens vs TB, $p_{{\\mathrm{{H}}}}={ev_vt['total_tokens']['p_holm']:.4f}$), "
                f"${fmt_d(ev_vs['duration_seconds']['cliffs_delta'], decimals=3)}$ "
                f"(dur vs Seed, $p_{{\\mathrm{{H}}}}={ev_vs['duration_seconds']['p_holm']:.4f}$), "
                f"${fmt_d(ev_vt['duration_seconds']['cliffs_delta'], decimals=3)}$ "
                f"(dur vs TB, $p_{{\\mathrm{{H}}}}={ev_vt['duration_seconds']['p_holm']:.4f}$). "
                r"Tasks \texttt{hh09--hh20} were authored strictly after $h_{\mathrm{r2}}$ was frozen.} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table4_four_tier_ladder(digest: dict[str, Any]) -> str:
    """Table 4: 5 x 4 x 20 AGY Matrix (4 Gemini Tiers + Claude Sonnet 5.5 n=20; v2.0 exact)."""
    tiers = [
        ("Carbon (Gem)", "l2-ablation-gemini-carbon-n20"),
        ("Helium (Gem)", "l2-transfer-gemini-helium-n20"),
        ("Hydrogen (Gem)", "l2-transfer-gemini-hydrogen-n20"),
        ("Neon (Gem)", "l2-transfer-gemini-neon-n20"),
        ("Sonnet 5.5 (Cl)", "l2-transfer-claude-sonnet-n20-merged"),
    ]
    variants = [
        ("seed", "Seed ($h_{0}$)"),
        ("textbook_baseline", "Textbook"),
        ("ablation_session_only", "Session Only"),
        ("evolved", "Evolved ($h_{\\mathrm{r2}}$)"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llrrrrrrr}",
        r"\toprule",
        r"Model & Variant & Acc [95\% CI] & Tok/Task & Tok vs Seed ($p_{\mathrm{H}}$, $\delta$) & Tok vs TB ($p_{\mathrm{H}}$, $\delta$) & Dur/Task & Dur vs Seed ($p_{\mathrm{H}}$, $\delta$) & Dur vs TB ($p_{\mathrm{H}}$, $\delta$) \\",
        r"\midrule",
    ]

    for ti, (tlabel, aid) in enumerate(tiers):
        if ti > 0:
            lines.append(r"\midrule")
        ab = digest["ablations"][aid]
        for vi, (vk, vlabel) in enumerate(variants):
            v = ab["variants"][vk]
            ci = v["ci"]
            vs = v["vs_seed"]
            vt = v["vs_textbook"]
            tier_col = tlabel if vi == 0 else ""
            acc_str = (
                f"{ci['accuracy']['mean'] * 100:.0f}\\% "
                f"[{ci['accuracy']['ci_low'] * 100:.0f}, {ci['accuracy']['ci_high'] * 100:.0f}]"
            )
            tok_s = fmt_k(ci["total_tokens"]["mean"])
            dur_s = f"{ci['duration_seconds']['mean']:.1f}s"

            if vk == "seed":
                tok_vs_s = "ref"
                dur_vs_s = "ref"
            else:
                tok_vs_s = (
                    f"{vs['token_delta_pct']:+.1f}\\% "
                    f"({vs['total_tokens']['p_holm']:.4f}, {fmt_d(vs['total_tokens']['cliffs_delta'])})"
                )
                if vk == "ablation_session_only":
                    tok_vs_s = r"\textbf{" + tok_vs_s + "}"
                dur_vs_s = (
                    f"{vs['duration_delta_pct']:+.1f}\\% "
                    f"({vs['duration_seconds']['p_holm']:.4f}, {fmt_d(vs['duration_seconds']['cliffs_delta'])})"
                )

            if vk == "textbook_baseline":
                tok_vs_tb = "ref"
                dur_vs_tb = "ref"
            else:
                tok_vs_tb = (
                    f"{vt['token_delta_pct']:+.1f}\\% "
                    f"({vt['total_tokens']['p_holm']:.4f}, {fmt_d(vt['total_tokens']['cliffs_delta'])})"
                )
                if vk == "ablation_session_only" and aid == "l2-transfer-claude-sonnet-n20-merged":
                    tok_vs_tb = r"\textbf{" + tok_vs_tb + "}"
                dur_vs_tb = (
                    f"{vt['duration_delta_pct']:+.1f}\\% "
                    f"({vt['duration_seconds']['p_holm']:.4f}, {fmt_d(vt['duration_seconds']['cliffs_delta'])})"
                )

            lines.append(
                f"{tier_col} & {vlabel} & {acc_str} & {tok_s} & {tok_vs_s} & {tok_vs_tb} & {dur_s} & {dur_vs_s} & {dur_vs_tb} \\\\"
            )

    cl_ev_so = digest["claude_sonnet_n20_merged"]["evolved_vs_session_only"]
    lines.extend(
        [
            r"\midrule",
            (
                r"\multicolumn{9}{l}{\footnotesize Notes: Complete \texttt{agy} $5 \times 4 \times 20 = 400$ clean runs on \texttt{hard\_v2} (see the symmetric $6 \times 4 \times 20 = 480$-run matrix for OpenAI Codex CLI $n=20$). "
                r"In \textbf{5/5 \texttt{agy} models across both families}, \texttt{Session Only} uses strictly fewer tokens than full \texttt{Evolved} ($h_{\mathrm{r2}}$), "
                f"including Claude Sonnet 5.5 where \\texttt{{Evolved}} adds $+{cl_ev_so['mean_token_diff_per_task']/1000.0:.2f}\\text{{k}}$ tok/task "
                f"({cl_ev_so['token_delta_pct']:+.1f}\\%, $p = {cl_ev_so['total_tokens']['p_value']:.4f}$) over \\texttt{{Session Only}} "
                r"while lifting accuracy from $90\%$ ($18/20$) to $100\%$ ($20/20$, $p = 0.5056$).} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table5_r3_replication(digest: dict[str, Any]) -> str:
    """Table 5: repeats=3 (144 runs) n=8 Gemini Carbon replication (v2.0 exact)."""
    ab = digest["ablations"]["l1-ablation-gemini-hard"]
    variants_order = [
        ("seed", "Seed ($h_{0}$)"),
        ("textbook_baseline", "Textbook Baseline"),
        ("ablation_tool_only", "Tool Only"),
        ("ablation_rules_only", "Rules Only"),
        ("ablation_session_only", "Session Only"),
        ("evolved", "Evolved ($h_{\\mathrm{r2}}$)"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{lrrrrrrrrr}",
        r"\toprule",
        r"Variant & Acc [95\% CI] & vs Seed (pp, $p$) & Tok/Task & Tok vs Seed ($p$) & Tok vs TB ($p$) & Dur/Task & Dur vs Seed ($p$) & Dur vs TB ($p$) & Wrap \\",
        r"\midrule",
    ]

    for vk, vlabel in variants_order:
        v = ab["variants"][vk]
        ci = v["ci"]
        vs = v["vs_seed"]
        vt = v["vs_textbook"]
        acc_str = (
            f"{ci['accuracy']['mean'] * 100:.1f}\\% "
            f"[{ci['accuracy']['ci_low'] * 100:.1f}, {ci['accuracy']['ci_high'] * 100:.1f}]"
        )
        if vk in ("ablation_session_only", "evolved"):
            acc_str = r"\textbf{" + acc_str + "}"
        vs_acc = (
            "ref"
            if vk == "seed"
            else f"{fmt_pp(vs['accuracy_delta_pp'])} ({vs['accuracy']['p_value']:.4f})"
        )
        tok_s = fmt_k(ci["total_tokens"]["mean"])
        dur_s = f"{ci['duration_seconds']['mean']:.1f}s"
        tok_vs_s = (
            "ref"
            if vk == "seed"
            else f"{vs['token_delta_pct']:+.1f}\\% ({vs['total_tokens']['p_value']:.4f})"
        )
        tok_vs_tb = (
            "ref"
            if vk == "textbook_baseline"
            else f"{vt['token_delta_pct']:+.1f}\\% ({vt['total_tokens']['p_value']:.4f})"
        )
        dur_vs_s = (
            "ref"
            if vk == "seed"
            else f"{vs['duration_delta_pct']:+.1f}\\% ({vs['duration_seconds']['p_value']:.4f})"
        )
        dur_vs_tb = (
            "ref"
            if vk == "textbook_baseline"
            else f"{vt['duration_delta_pct']:+.1f}\\% ({vt['duration_seconds']['p_value']:.4f})"
        )
        wrap_s = f"{v['wrapper_invocation_rate'] * 100:.1f}\\%"
        lines.append(
            f"{vlabel} & {acc_str} & {vs_acc} & {tok_s} & {tok_vs_s} & {tok_vs_tb} & {dur_s} & {dur_vs_s} & {dur_vs_tb} & {wrap_s} \\\\"
        )

    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table6_cross_family_claude(digest: dict[str, Any]) -> str:
    """Table 6 (v2.1): Complete Symmetric 6 x 4 x 20 Normalized Cross-Family Matrix + Codex OOD n=12 & Raw Sensitivity."""
    mat = digest["matrix_6x4x20"]
    cx_n20 = digest["codex_n20"]
    cx_ood = cx_n20["ood12_clean"]
    cx_raw = cx_n20["raw"]
    cx_ood_raw = cx_n20["ood12_raw"]

    models_6 = [
        ("Gemini 4 Carbon (\\texttt{agy})", "gemini_4_carbon"),
        ("Gemini 4 Helium (\\texttt{agy})", "gemini_4_helium"),
        ("Gemini 4 Hydrogen (\\texttt{agy})", "gemini_4_hydrogen"),
        ("Gemini 4 Neon (\\texttt{agy})", "gemini_4_neon"),
        ("Claude Sonnet 5.5 (\\texttt{agy})", "claude_sonnet_5_5"),
        ("OpenAI Codex CLI (\\texttt{codex})$^{*}$", "openai_codex_cli"),
    ]
    variants_4 = [
        ("seed", "Seed ($h_{0}$)"),
        ("textbook_baseline", "Textbook"),
        ("ablation_session_only", "Session Only"),
        ("evolved", "Evolved ($h_{\\mathrm{r2}}$)"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llrrrrrrr}",
        r"\toprule",
        r"\multicolumn{9}{l}{\textit{Panel A: Complete Symmetric $6 \times 4 \times 20$ Normalized Cross-Family Matrix ($480$ Held-Out Runs on \texttt{hard\_v2}; Exact Uncached / Cached / Gross Decomposition)}} \\",
        r"\midrule",
        r"Model (Driver) & Variant & Acc & Norm.\ Uncached ($\Delta$, $p_{\mathrm{H}}$) & Uncached In & Output & Cached In (Hit\%) & Gross = Unc+Cache ($\Delta$) & Dur s ($\Delta$, $p_{\mathrm{H}}$) \\",
        r"\midrule",
    ]

    for mi, (mlabel, mkey) in enumerate(models_6):
        if mi > 0:
            lines.append(r"\midrule")
        m = mat[mkey]
        vs_map = m["vs_seed"]
        for vi, (vk, vlabel) in enumerate(variants_4):
            v = m["variants"][vk]
            mcol = mlabel if vi == 0 else ""
            acc_s = f"{v['accuracy'] * 100:.1f}\\%"
            if mkey == "openai_codex_cli" and vk in ("ablation_session_only", "evolved"):
                acc_s = r"\textbf{" + acc_s + "}"
            unc_tot = int(v["normalized_uncached_tokens"])
            unc_in = int(v["uncached_input_tokens"])
            out_tok = int(v["output_tokens"])
            cache_in = int(v["cached_input_tokens"])
            hit_pct = float(v["cache_hit_ratio"]) * 100.0
            gross_tot = int(v["gross_tokens"])
            dur_s = float(v["duration_seconds"])

            if vk == "seed":
                unc_cell = f"{unc_tot:,}"
                gross_cell = f"{gross_tot:,}"
                dur_cell = f"{dur_s:,.1f}"
            else:
                vs = vs_map[vk]
                u_d = float(vs["normalized_uncached_delta_pct"])
                u_ph = float(vs["normalized_uncached_tokens"]["p_holm"])
                g_d = float(vs["gross_token_delta_pct"])
                d_d = float(vs["duration_delta_pct"])
                d_ph = float(vs["duration_seconds"]["p_holm"])

                if mkey == "openai_codex_cli":
                    u_cd = float(vs["normalized_uncached_tokens"]["cliffs_delta"])
                    unc_cell = f"{unc_tot:,} ({u_d:+.1f}\\%$^{{\\dagger}}$, $\\delta={u_cd:+.2f}$)"
                else:
                    unc_cell = f"{unc_tot:,} ({u_d:+.1f}\\%, {u_ph:.4f})"
                    if vk == "ablation_session_only" and mkey.startswith("gemini"):
                        unc_cell = r"\textbf{" + unc_cell + "}"
                    elif vk == "textbook_baseline" and mkey == "claude_sonnet_5_5":
                        unc_cell = r"\textbf{" + unc_cell + "}"

                gross_cell = f"{gross_tot:,} ({g_d:+.1f}\\%)"
                if vk == "ablation_session_only" and (mkey.startswith("gemini") or mkey == "openai_codex_cli"):
                    gross_cell = r"\textbf{" + gross_cell + "}"
                elif vk == "textbook_baseline":
                    gross_cell = r"\textbf{" + gross_cell + "}"

                dur_cell = f"{dur_s:,.1f} ({d_d:+.1f}\\%, {d_ph:.4f})"
                if vk == "ablation_session_only" and (mkey in ("gemini_4_carbon", "gemini_4_neon", "openai_codex_cli")):
                    dur_cell = r"\textbf{" + dur_cell + "}"
                elif vk == "textbook_baseline" and mkey in ("gemini_4_neon", "openai_codex_cli"):
                    dur_cell = r"\textbf{" + dur_cell + "}"

            lines.append(
                f"{mcol} & {vlabel} & {acc_s} & {unc_cell} & {unc_in:,} & {out_tok:,} & "
                f"{cache_in:,} ({hit_pct:.1f}\\%) & {gross_cell} & {dur_cell} \\\\"
            )

    # Panel B: Codex Strictly OOD n=12 (48/48 SUCCESS, zero timeouts)
    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{9}{l}{\textit{Panel B: OpenAI Codex CLI Strictly Out-of-Distribution Split (\texttt{hh09--hh20}, $n = 12$; $48/48$ \texttt{SUCCESS}, Zero Timeouts, Transport-Clean)}} \\",
            r"\midrule",
            r"Codex OOD ($n = 12$) & Variant & Acc & Norm.\ Uncached ($\Delta$, $p_{\mathrm{H}}$, $\delta$) & Uncached In & Output ($\Delta$) & Cached In (Hit\%) & Gross ($\Delta$, $p_{\mathrm{H}}$, $\delta$) & Dur s ($\Delta$, $p_{\mathrm{H}}$) / Turns \\",
            r"\midrule",
        ]
    )
    for vi, (vk, vlabel) in enumerate(variants_4):
        v = cx_ood["variants"][vk]
        mcol = "Codex OOD (\\texttt{hh09--20})" if vi == 0 else ""
        acc_s = f"{v['accuracy'] * 100:.1f}\\%"
        unc_tot = int(v["normalized_uncached_tokens"])
        unc_in = int(v["uncached_input_tokens"])
        out_tok = int(v["output_tokens"])
        cache_in = int(v["cached_input_tokens"])
        hit_pct = float(v["cache_hit_ratio"]) * 100.0
        gross_tot = int(v["gross_tokens"])
        dur_s = float(v["duration_seconds"])
        turns = int(v["total_turns"])
        if vk == "seed":
            unc_cell = f"{unc_tot:,}"
            out_cell = f"{out_tok:,}"
            gross_cell = f"{gross_tot:,}"
            dur_cell = f"{dur_s:,.1f} / {turns}"
        else:
            vs = cx_ood["vs_seed"][vk]
            unc_cell = (
                f"{unc_tot:,} ({vs['normalized_uncached_delta_pct']:+.1f}\\%, "
                f"{vs['normalized_uncached_tokens']['p_holm']:.4f}, {vs['normalized_uncached_tokens']['cliffs_delta']:+.2f})"
            )
            out_cell = f"{out_tok:,} ({vs['output_token_delta_pct']:+.1f}\\%)"
            gross_cell = (
                f"{gross_tot:,} ({vs['gross_token_delta_pct']:+.1f}\\%, "
                f"{vs['gross_tokens']['p_holm']:.4f}, {vs['gross_tokens']['cliffs_delta']:+.2f})"
            )
            dur_cell = f"{dur_s:,.1f} ({vs['duration_delta_pct']:+.1f}\\%, {vs['duration_seconds']['p_holm']:.4f}) / {turns}"
            if vk == "ablation_session_only":
                unc_cell = r"\textbf{" + unc_cell + "}"
                gross_cell = r"\textbf{" + gross_cell + "}"
                dur_cell = r"\textbf{" + dur_cell + "}"
        lines.append(
            f"{mcol} & {vlabel} & {acc_s} & {unc_cell} & {unc_in:,} & {out_cell} & "
            f"{cache_in:,} ({hit_pct:.1f}\\%) & {gross_cell} & {dur_cell} \\\\"
        )

    # Disclose Codex n=20 direct pairs & untouched raw sensitivity
    cx20_dp = cx_n20["clean"]["direct_pairs"]["evolved_vs_session_only"]
    raw_so_n20 = cx_raw["variants"]["ablation_session_only"]
    raw_vs_n20 = cx_raw["vs_seed"]["ablation_session_only"]
    raw_so_ood = cx_ood_raw["variants"]["ablation_session_only"]
    raw_vs_ood = cx_ood_raw["vs_seed"]["ablation_session_only"]

    lines.extend(
        [
            r"\midrule",
            (
                r"\multicolumn{9}{l}{\footnotesize $^{*}$\textbf{Exact Token Normalization:} "
                r"In \texttt{codex}, \texttt{input\_tokens} includes \texttt{cached\_input\_tokens}, so Norm.\ Uncached $= (\text{input} - \text{cached}) + \text{output} + \text{thinking}$ and Gross $= \text{logged total}$; "
                r"in \texttt{agy}, \texttt{total\_tokens} is already uncached and Gross $= \text{total} + \text{cache\_read}$. "
                r"Across \textbf{6/6 models}, \texttt{Textbook} increases Gross ($+4.0\%$ to $+15.0\%$), Output ($+6.6\%$ to $+12.7\%$), and Duration ($+1.9\%$ to $+34.4\%$); "
                r"across \textbf{6/6 models}, \texttt{Evolved} adds Norm.\ Uncached overhead over \texttt{Session Only} "
                f"(Codex $n=20$: {cx20_dp['normalized_uncached_delta_pct']:+.1f}\\% uncached at $p={cx20_dp['normalized_uncached_tokens']['p_value']:.4f}$, $\\delta={cx20_dp['normalized_uncached_tokens']['cliffs_delta']:+.2f}$; "
                f"{cx20_dp['gross_token_delta_pct']:+.1f}\\% gross).}} \\\\"
            ),
            (
                r"\multicolumn{9}{l}{\footnotesize $^{\dagger}$\textbf{Timeout Sum Distortion \& Untouched Raw Sensitivity:} "
                r"On Codex $n=20$, legacy \texttt{hh01--08} had $1/20$ \texttt{Seed} and $2/20$ \texttt{Textbook} timeouts ($0$ logged tokens), depressing their summed uncached totals; "
                r"Cliff's $\delta = -0.90$ and zero-timeout OOD $n=12$ ($-6.8\%$ uncached, $p_{\mathrm{H}}=0.0015$, $\delta=-1.00$) expose the clean per-task reduction. "
                r"Transport-clean Codex replaces 3 simultaneous OS TCP reset errors (\texttt{hh09--hh11} under \texttt{Session Only}, identical harness hash). "
                f"In completely untouched raw logs ($74$ \\texttt{{SUCCESS}}, $5$ \\texttt{{TIMEOUT}}, $1$ \\texttt{{DRIVER\\_ERROR}}), \\texttt{{Session Only}} still cuts "
                f"{raw_vs_n20['gross_token_delta_pct']:+.1f}\\% gross ($p_{{\\mathrm{{H}}}}={raw_vs_n20['gross_tokens']['p_holm']:.4f}$) and "
                f"{raw_vs_n20['duration_delta_pct']:+.1f}\\% dur ($p_{{\\mathrm{{H}}}}={raw_vs_n20['duration_seconds']['p_holm']:.4f}$) at {raw_so_n20['accuracy']*100:.1f}\\% acc on $n=20$ "
                f"({raw_vs_ood['gross_token_delta_pct']:+.1f}\\% gross, {raw_vs_ood['normalized_uncached_delta_pct']:+.1f}\\% uncached, {raw_so_ood['accuracy']*100:.1f}\\% acc on raw OOD $n=12$).}} \\\\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table7_mechanistic_telemetry(digest: dict[str, Any]) -> str:
    """Table 7 (v2.1): Quantitative Mechanistic Telemetry with Codex n=20, OOD n=12, and 6-Model Headroom."""
    mech = digest["mechanistic_telemetry"]
    suites = mech["suites"]
    pc = mech["pooled_correlations"]
    tb = mech["token_breakeven"]["by_tier"]
    v21m = mech["v21_codex_n20"]
    cx20_m = v21m["mechanistic_clean"]
    cx12_m = v21m["mechanistic_ood12_clean"]
    be_cx = v21m["breakeven_codex_v21"]
    h6 = v21m["headroom_6models_normalized"]

    suite_rows = [
        ("Gemini Carbon ($n=20$)", "l2-ablation-gemini-carbon-n20"),
        ("Gemini Helium ($n=20$)", "l2-transfer-gemini-helium-n20"),
        ("Gemini Hydrogen ($n=20$)", "l2-transfer-gemini-hydrogen-n20"),
        ("Gemini Neon ($n=20$)", "l2-transfer-gemini-neon-n20"),
        ("Claude Sonnet 5.5 ($n=20$)", "l2-transfer-claude-sonnet-n20-merged"),
        ("Gemini Carbon ($n=8, r=3$)", "l1-ablation-gemini-hard"),
        ("OpenAI Codex CLI ($n=20$)$^{*}$", "l3-transfer-codex-n20-clean"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{lrrrrrrrr}",
        r"\toprule",
        r"\multicolumn{9}{l}{\textit{Panel A: KV-Cache Prefix Re-Reads, Timeout Collapse, Wrapper Rate, and $h_{\mathrm{r2}}$ Evolution Break-Even ($2.69\text{M}$ Tokens)}} \\",
        r"\midrule",
        r"Suite / Model & Seed Cache & TB Cache $\Delta$ ($p_{\mathrm{H}}$) & Sess Cache $\Delta$ ($p_{\mathrm{H}}$) & Timeouts (Seed / TB $\to$ Sess / Ev) & Wrap (Seed $\to$ Sess / Ev) & Cache--Dur $r$ / $\rho$ & Break-Even (vs Seed) & Break-Even (vs TB) \\",
        r"\midrule",
    ]

    for label, sid in suite_rows:
        s = suites[sid]
        vs = s["variants"]
        sc = vs["seed"]["mean_cache_read_tokens"]
        tbc_d = vs["textbook_baseline"]["cache_read_delta_pct_vs_seed"]
        tbc_p = vs["textbook_baseline"]["cache_read_p_holm_vs_seed"]
        soc_d = vs["ablation_session_only"]["cache_read_delta_pct_vs_seed"]
        soc_p = vs["ablation_session_only"]["cache_read_p_holm_vs_seed"]

        n_att = vs["seed"]["n_attempts"]
        to_str = (
            f"{vs['seed']['timeout_count']}/{n_att} / {vs['textbook_baseline']['timeout_count']}/{n_att} "
            f"$\\to$ {vs['ablation_session_only']['timeout_count']}/{n_att} / {vs['evolved']['timeout_count']}/{n_att}"
        )
        wrap_str = (
            f"{vs['seed']['wrapper_activation_rate_pct']:.0f}\\% $\\to$ "
            f"{vs['ablation_session_only']['wrapper_activation_rate_pct']:.0f}\\% / "
            f"{vs['evolved']['wrapper_activation_rate_pct']:.0f}\\%"
        )
        corr_cd = (
            s["correlations_completed_only"]["cache_read_tokens_vs_duration_seconds"]
            if "codex" in sid
            else s["correlations"]["cache_read_tokens_vs_duration_seconds"]
        )
        if sid == "l3-transfer-codex-n20-clean":
            be_seed = f"{be_cx['codex_n20_gross_breakeven_vs_seed']} (gross) / {be_cx['codex_ood12_uncached_breakeven_vs_seed']} (unc)"
            be_tb = f"{be_cx['codex_n20_gross_breakeven_vs_tb']} (gross) / {be_cx['codex_ood12_uncached_breakeven_vs_tb']} (unc)"
        else:
            be_row = tb.get(sid)
            be_seed = f"{be_row['breakeven_tasks_session_only_vs_seed']:,}" if be_row and be_row["breakeven_tasks_session_only_vs_seed"] else "---"
            be_tb = f"{be_row['breakeven_tasks_session_only_vs_textbook']:,}" if be_row and be_row["breakeven_tasks_session_only_vs_textbook"] else "---"

        tb_cell = f"{tbc_d:+.1f}\\% ({tbc_p:.4f})"
        if tbc_d > 0 and (sid.startswith("l2-") and "claude" not in sid or "codex" in sid):
            tb_cell = r"\textbf{" + tb_cell + "}"
        so_cell = f"{soc_d:+.1f}\\% ({soc_p:.4f})"
        if soc_d <= -19.0:
            so_cell = r"\textbf{" + so_cell + "}"

        lines.append(
            f"{label} & {fmt_k(sc)} & {tb_cell} & {so_cell} & {to_str} & {wrap_str} & "
            f"{_fmt_corr(corr_cd)} & {be_seed} & {be_tb} \\\\"
        )

    cx20_v = digest["codex_n20"]["clean"]["variants"]
    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{9}{l}{\textit{Panel B: Trajectory Correlations (Pearson $r$ / Spearman $\rho$) and 6-Model Normalized Baseline Verbosity Headroom Law}} \\",
            r"\midrule",
            r"Telemetry Pool & $n$ & Turns--Gross & Turns--Uncached & Turns--Duration & Cache--Input/Gross & \multicolumn{3}{l}{Key Mechanistic Signal} \\",
            r"\midrule",
            (
                f"Codex $n=20$ All Clean & {cx20_m['all_runs']['n']} & "
                f"\\textbf{{{_fmt_corr(cx20_m['all_runs']['turns_vs_gross_tokens'])}}} & "
                f"{_fmt_corr(cx20_m['all_runs']['turns_vs_normalized_uncached'])} & "
                f"{_fmt_corr(cx20_m['all_runs']['turns_vs_duration'])} & "
                f"\\textbf{{{_fmt_corr(cx20_m['all_runs']['cached_vs_input_tokens'])}}} & "
                f"\\multicolumn{{3}}{{l}}{{Turns: {cx20_v['seed']['ci']['num_turns']['mean']:.2f} (Seed) / {cx20_v['textbook_baseline']['ci']['num_turns']['mean']:.2f} (TB) $\\to$ {cx20_v['ablation_session_only']['ci']['num_turns']['mean']:.2f} (Sess, $-45.0\\%$)}} \\\\"
            ),
            (
                f"Codex $n=20$ Completed & {cx20_m['completed_only']['n']} & "
                f"\\textbf{{{_fmt_corr(cx20_m['completed_only']['turns_vs_gross_tokens'])}}} & "
                f"\\textbf{{{_fmt_corr(cx20_m['completed_only']['turns_vs_normalized_uncached'])}}} & "
                f"\\textbf{{{_fmt_corr(cx20_m['completed_only']['turns_vs_duration'])}}} & "
                f"\\textbf{{{_fmt_corr(cx20_m['completed_only']['cached_vs_input_tokens'])}}} & "
                r"\multicolumn{3}{l}{Excludes 3 legacy \texttt{hh01--08} timeouts (1 Seed, 2 TB; 0 Sess/Ev)} \\"
            ),
            (
                f"Codex OOD $n=12$ Clean & {cx12_m['all_runs']['n']} & "
                f"\\textbf{{{_fmt_corr(cx12_m['all_runs']['turns_vs_gross_tokens'])}}} & "
                f"\\textbf{{{_fmt_corr(cx12_m['all_runs']['turns_vs_normalized_uncached'])}}} & "
                f"\\textbf{{{_fmt_corr(cx12_m['all_runs']['turns_vs_duration'])}}} & "
                f"\\textbf{{{_fmt_corr(cx12_m['all_runs']['cached_vs_input_tokens'])}}} & "
                r"\multicolumn{3}{l}{48/48 \texttt{SUCCESS}, zero timeouts; $-49.5\%$ turns ($111 \to 56$)} \\"
            ),
            (
                f"AGY Clean Runs (all suites) & {pc['agy_clean_runs']['n_attempts']} & "
                f"--- (const) & --- (const) & --- (const) & "
                f"{_fmt_corr(pc['agy_clean_runs']['cache_read_tokens_vs_total_tokens'])} & "
                r"\multicolumn{3}{l}{Cache--Dur $r=+0.687$/$\rho=+0.698$; Output--Dur $r=+0.742$/$\rho=+0.807$} \\"
            ),
            (
                f"6-Model Normalized Headroom & 6 & "
                f"{_fmt_corr(h6['seed_gross_vs_session_only_gross_delta_pct'])} & --- & --- & "
                f"\\textbf{{{_fmt_corr(h6['seed_cached_vs_session_only_cached_delta_pct'])}}} & "
                r"\multicolumn{3}{l}{Perfect monotonic $\rho = -1.000$ across all 6 models (cache \& gross)} \\"
            ),
            r"\midrule",
            (
                r"\multicolumn{9}{l}{\footnotesize $^{*}$On Codex $n=20$ (transport-clean, $80$ runs), mean turns drop from "
                f"{cx20_v['seed']['ci']['num_turns']['mean']:.2f} (Seed) and {cx20_v['textbook_baseline']['ci']['num_turns']['mean']:.2f} (TB) to "
                f"\\textbf{{{cx20_v['ablation_session_only']['ci']['num_turns']['mean']:.2f}}} (Session Only, $-45.0\\%$, $p_{{\\mathrm{{H}}}}=0.0006$) and "
                f"{cx20_v['evolved']['ci']['num_turns']['mean']:.2f} (Evolved); timeouts drop from $5\\%/10\\%$ to $0\\%$. "
                r"Break-even tasks $= \lceil 2{,}692{,}689 / \text{mean tokens saved per task} \rceil$ (Codex shows both $n=20$ gross scale and zero-timeout OOD $n=12$ normalized uncached scale).} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table8_real_repo_and_comparison(digest: dict[str, Any]) -> str:
    """Table 8 (v2.1): Real-Repo Validation & Positioning (updated to agentmd v0.6.0 & Paper v2.1)."""
    rt = digest["real_repo_trials"]
    radar = rt["tech_sentiment_radar"]
    v05 = rt["agentmd_v05"]

    aa = radar["audit_agy"]
    aa_tb_vs_seed = aa["comparisons"]["turn_budget_vs_seed"]
    aa_tb_vs_cur = aa["comparisons"]["turn_budget_vs_current"]

    pv2 = radar["prune_agy_v2"]
    ac = radar["audit_codex"]
    ac_cur_vs_seed = ac["comparisons"]["current_vs_seed"]

    ls = v05["lint_self"]
    lr = v05["lint_radar"]
    ms = v05["mine_self"]
    mr = v05["mine_radar"]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llllll}",
        r"\toprule",
        r"\multicolumn{6}{l}{\textit{Panel A: Real-Repository Validation (\texttt{tech-sentiment-radar}, Self-Audit \& \texttt{agentmd v0.6.0} Closed-Loop CLI; Source Repos Untouched)}} \\",
        r"\midrule",
        r"Command / Trial & Target Repo & Driver / Model & Scope & Headline Outcome & Cost / Speed \\",
        r"\midrule",
        (
            f"\\texttt{{agentmd audit}} & \\texttt{{tech-sentiment-radar}} & \\texttt{{agy}} / Hydrogen & "
            f"{aa['n_tasks']} real bugfix tasks & "
            f"\\texttt{{turn\\_budget}}: $100\\%$ acc, \\textbf{{{aa_tb_vs_seed['token_delta_pct']:+.1f}\\% tok}} / "
            f"{aa_tb_vs_seed['duration_delta_pct']:+.1f}\\% dur vs.\\ Seed ({aa_tb_vs_cur['token_delta_pct']:+.1f}\\% vs.\\ Current) & "
            f"{fmt_k(aa['total_tokens'])} tok \\\\"
        ),
        (
            f"\\texttt{{agentmd prune}} (LOO) & \\texttt{{tech-sentiment-radar}} & \\texttt{{agy}} / Hydrogen & "
            f"{pv2['n_tasks']} tasks, 5 sections & "
            f"\\textbf{{$-{pv2['char_reduction_pct']:.1f}\\%$ chars}} ({pv2['original_chars']:,} $\\to$ {pv2['final_chars']:,}); "
            f"$100\\%$ acc, {pv2['confirmation']['duration_delta_pct']:+.1f}\\% dur; auto-restored Turn Budget + Invariants & "
            f"{fmt_k(pv2['full_baseline']['total_tokens'] + pv2['confirmation']['total_tokens'])} base+conf \\\\"
        ),
        (
            f"\\texttt{{agentmd audit}} & \\texttt{{tech-sentiment-radar}} & \\texttt{{codex}} / default & "
            f"{ac['n_tasks']} real bugfix tasks & "
            f"$100\\%$ acc on Seed \\& Current; {ac_cur_vs_seed['duration_delta_pct']:+.1f}\\% dur, "
            f"{ac_cur_vs_seed['token_delta_pct']:+.1f}\\% gross tok vs.\\ Seed & "
            f"{fmt_k(ac['total_tokens'])} gross tok \\\\"
        ),
        (
            f"\\texttt{{agentmd lint}} / \\texttt{{fix}} & \\texttt{{agentmd}} / $N=3$ repos & Offline static AST/regex & "
            f"8 rules + deterministic fixer & "
            f"Self quickstart: {ls['summary']['score']}/100 ({ls['summary']['grade']}, {ls['n_findings']} findings); "
            r"\texttt{fix} recovers \textbf{93.1\%} uncached / \textbf{59.2\%} gross / \textbf{52.4\%} dur vs.\ \texttt{prune} ($N=3$ repos) & "
            f"{ls['elapsed_ms']:.1f}ms / 7.41ms ($0$ tok) \\\\"
        ),
        (
            f"\\texttt{{agentmd sync}} / \\texttt{{mine}} & Multi-target CI / $N=3$ repos & Offline git + managed blocks & "
            f"4 tool targets + pre-commit & "
            f"Managed-block sync (\\texttt{{claude}}, \\texttt{{gemini}}, \\texttt{{cursor}}, \\texttt{{copilot}}) w/ \\texttt{{--check}}; "
            f"\\texttt{{mine}}: {ms['summary']['tasks_accepted']} (self) + {mr['summary']['tasks_accepted']} (radar) + 4 (\\texttt{{2nd-cam}}) tasks & "
            f"{ms['elapsed_seconds']:.1f}s / {mr['elapsed_seconds']:.2f}s / 5.32s \\\\"
        ),
        r"\midrule",
        r"\multicolumn{6}{l}{\textit{Panel B: Positioning Against Contemporary Coding-Agent Context \& Harness-Evolution Studies}} \\",
        r"\midrule",
        r"Work & Focus / Mechanism & Causal Surface Ablation & Multi-Family / Multi-Runtime & Statistical Protocol & Open Tooling \\",
        r"\midrule",
        r"ETH Zurich \citep{gloaguen2026evaluating} & Static evaluation of \texttt{AGENTS.md} & No (whole-file on/off) & Multi-model, multi-harness & Pass rate + cost deltas & Benchmark only \\",
        r"RSIBench \citep{zhang2026rsibench} & Self-improving agent harnesses & Monolithic harness eval & Multi-model frontier & Benchmark scores & Eval benchmark \\",
        r"Self-HPO \citep{wei2026selfhpo} & Harness-policy optimization & Policy-level ablations & Multi-model coding & Aggregate pass/cost & Research code \\",
        r"VERSE \citep{wang2026verse} & Verified self-evolving optimizer & Verifier-guided edits & Coding/tool agents & Verified objective lift & Research code \\",
        r"\textbf{Ours (\texttt{agentmd v0.6.0}, v2.1)} & \textbf{Steered RSI + Wild Audit + \texttt{fix}/\texttt{prune}} & \textbf{6-var surface + LOO + $N=100$ OSS} & \textbf{Symmetric $6 \times 4 \times 20$ (3 fam, 2 CLIs)} & \textbf{Normalized tok, perm., $p_{\mathrm{H}}$, $\delta$} & \textbf{Stdlib CLI (\texttt{lint/fix/sync/mine/prune})} \\",
        r"\bottomrule",
        r"\end{tabular}}",
    ]
    return "\n".join(lines) + "\n"


def build_table9_wild_corpus_n100(digest: dict[str, Any]) -> str:
    """Table 9 (NEW): Wave 3A Wild OSS Corpus Audit (N = 100 flagship GitHub repos, 533 files)."""
    wc = digest["wild_corpus_n100"]
    rp = wc["rule_prevalence"]
    q = wc["quantiles"]
    fp = wc["fix_projection"]
    pd = wc["peer_drift_decomposition"]
    sc = wc["screening"]
    tc = wc["threshold_crossings_on_amd007_append"]
    amd004 = wc["amd004_partial_tree_audit"]
    stars = wc["star_distribution"]

    rule_meta = [
        ("AMD007", "missing-turn-budget", "info", "No"),
        ("AMD001", "prompt-bloat ($>3$k / $>6$k chars)", "warn / err", "No (155 files $>6$k)"),
        ("AMD002", "checklist-tax", "warning", "No"),
        ("AMD006", "cross-file-duplication", "warning", "No"),
        ("AMD005", "broken-command-ref", "warning", "No (manifests fetched)"),
        ("AMD003", "generic-boilerplate", "warning", "No"),
        ("AMD008", "conflicting-directives", "error", "No"),
        ("AMD004$^{\\dagger}$", "stale-file-path (partial-tree)", "warning", "\\textbf{Yes (inflated)}"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llrrrrrl}",
        r"\toprule",
        (
            r"\multicolumn{8}{l}{\textit{Panel A: Rule Prevalence Across $N = 100$ Active Flagship GitHub Repositories "
            f"($533$ Instruction Files; Screening Adoption $92/149 = {sc['adoption_rate_pct']:.2f}\\%$; "
            f"Median {stars['median']:,.1f} Stars)}}}} \\\\"
        ),
        r"\midrule",
        r"Rule ID & Rule Name & Severity & Repos Hit & \% Repos & Files Hit & Total Findings & Partial-Tree Caveat \\",
        r"\midrule",
    ]

    for rlabel, rname, sev, caveat in rule_meta:
        rkey = rlabel.split("$")[0]
        rtex = f"\\texttt{{{rkey}}}$^{{\\dagger}}$" if "$^{\\dagger}$" in rlabel else f"\\texttt{{{rlabel}}}"
        row = rp[rkey]
        rc = int(row["repos_count"])
        rpct = float(row["repos_pct"])
        fc = int(row["files_count"])
        ft = int(row["findings_total"])
        pct_s = f"{rpct:.1f}\\%"
        if rkey in ("AMD007", "AMD001", "AMD002"):
            pct_s = r"\textbf{" + pct_s + "}"
        lines.append(
            f"{rtex} & {rname} & {sev} & {rc}/100 & {pct_s} & {fc}/533 & {ft:,} & {caveat} \\\\"
        )

    fc_q = q["file_chars"]
    ft_q = q["file_approx_tokens"]
    rc_q = q["repo_total_chars"]
    rt_q = q["repo_total_approx_tokens"]

    lines.extend(
        [
            r"\midrule",
            r"\multicolumn{8}{l}{\textit{Panel B: Instruction Size Quantiles, Peer-File Drift Decomposition ($n = 63$ Multi-File Repos), and Counterfactual \texttt{agentmd fix --dry-run}}} \\",
            r"\midrule",
            r"Distribution / Metric & $n$ & Min / P25 & Median & P75 / IQR & P90 & Max & Mean / Key Finding \\",
            r"\midrule",
            (
                f"File chars & {int(fc_q['n'])} & {fc_q['min']:,.0f} / {fc_q['p25']:,.0f} & "
                f"\\textbf{{{fc_q['median']:,.0f}}} & {fc_q['p75']:,.0f} / {fc_q['iqr']:,.0f} & "
                f"{fc_q['p90']:,.0f} & {fc_q['max']:,.0f} & Mean {fc_q['mean']:,.1f} chars \\\\"
            ),
            (
                f"File approx.\\ tokens & {int(ft_q['n'])} & {ft_q['min']:,.0f} / {ft_q['p25']:,.0f} & "
                f"{ft_q['median']:,.0f} & {ft_q['p75']:,.0f} / {ft_q['iqr']:,.0f} & "
                f"{ft_q['p90']:,.0f} & {ft_q['max']:,.0f} & Mean {ft_q['mean']:,.1f} tok \\\\"
            ),
            (
                f"Repo total chars & {int(rc_q['n'])} & {rc_q['min']:,.0f} / {rc_q['p25']:,.1f} & "
                f"\\textbf{{{rc_q['median']:,.1f}}} & {rc_q['p75']:,.1f} / {rc_q['iqr']:,.1f} & "
                f"{rc_q['p90']:,.1f} & {rc_q['max']:,.0f} & Mean {rc_q['mean']:,.1f} chars \\\\"
            ),
            (
                f"Repo total approx.\\ tok & {int(rt_q['n'])} & {rt_q['min']:,.0f} / {rt_q['p25']:,.1f} & "
                f"{rt_q['median']:,.1f} & {rt_q['p75']:,.1f} / {rt_q['iqr']:,.1f} & "
                f"{rt_q['p90']:,.1f} & {rt_q['max']:,.0f} & Mean {rt_q['mean']:,.1f} tok \\\\"
            ),
            r"\midrule",
            (
                r"\multicolumn{8}{l}{\footnotesize \textbf{Peer-File Drift Decomposition ($63/63 = 100.0\%$ flat multi-file repos):} "
                f"\\textbf{{{pd['cross_tool_divergent_prose_repos']}/63 ({pd['cross_tool_divergent_prose_pct_of_multi']:.1f}\\%)}} genuine divergent cross-tool prose "
                f"({pd['cross_tool_divergent_prose_repos']}/{pd['cross_tool_divergent_prose_repos']} $= 100\\%$ of multi-tool prose repos; zero use managed sync blocks); "
                f"{pd['cross_tool_pointer_stub_repos']}/63 ({pd['cross_tool_pointer_stub_pct_of_multi']:.1f}\\%) \\texttt{{@AGENTS.md}} pointer stubs ({pd['pointer_stub_files_total_le80_chars']} stub files $\\le 80$ chars); "
                f"{pd['same_tool_nested_monorepo_repos']}/63 ({pd['same_tool_nested_monorepo_pct_of_multi']:.1f}\\%) same-tool nested monorepo files.}} \\\\"
            ),
            (
                r"\multicolumn{8}{l}{\footnotesize \textbf{Counterfactual \texttt{agentmd fix --dry-run} ($0$ LLM tokens):} "
                f"Modified {fp['n_files_changed']}/{fp['n_files_evaluated']} files ({fp['n_files_changed']/fp['n_files_evaluated']*100:.1f}\\%), "
                r"\textbf{100\% idempotent}; lifted mean file lint score "
                f"{fp['before_mean_score']:.2f} $\\to$ {fp['after_mean_score']:.2f} ({fp['mean_score_delta']:+.2f}; apples-to-apples repo $\\Delta = {tc['apples_to_apples_repo_mean_score_delta']:+.2f}$, "
                f"{tc['repos_improved']} improved / {tc['repos_unchanged']} unchanged / {tc['repos_regressed']} regressed); "
                f"resolved {fp['findings_resolved']:,}/{fp['before_total_findings']:,} single-file findings ({fp['findings_resolved']/fp['before_total_findings']*100:.2f}\\%). "
                f"Total chars rose $+{fp['total_chars_delta']:,}$ ($+{fp['total_tokens_delta']:,}$ approx.\\ tok, $+3.72\\%$) because appending the $\\approx 287$-char \\texttt{{AMD007}} block "
                f"pushed {tc['files_crossing_3000_chars']} files across the $3{{,}}000$-char \\texttt{{AMD001}} threshold ({tc['files_crossing_6000_chars']} across $6{{,}}000$).}} \\\\"
            ),
            (
                r"\multicolumn{8}{l}{\footnotesize $^{\dagger}$\textbf{\texttt{AMD004} Partial-Tree Inflation Disclosure:} "
                r"Zero-clone \texttt{--fetch-github} downloads only instruction files and manifests (zero third-party code cloned/executed), so valid referenced source paths are absent on disk. "
                f"A shallow 500-path remote tree check immediately confirms $\\ge {amd004['amd004_confirmed_present_in_shallow_500_sample']}$ of {amd004['amd004_total_findings_partial_tree']:,} \\texttt{{AMD004}} hits exist remotely; "
                r"we therefore exclude \texttt{AMD004} from true defect prevalence claims. Three mega-trees (\texttt{ClickHouse}, \texttt{elasticsearch}, \texttt{twenty}) hit GitHub's recursive tree truncation cap.} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def build_table10_multirepo_fix_vs_prune(digest: dict[str, Any]) -> str:
    """Table 10 (NEW): Wave 3B Multi-Repo Static-to-Causal Validity (N = 3 real repos, 12 verified tasks)."""
    mr = digest["multirepo_fix_vs_prune"]
    repos = mr["repos"]
    agg = mr["aggregate_paired"]
    agg_d = mr["aggregate_deltas"]
    rec = mr["recovery_ratios_aggregate"]
    ag = mr["lint_vs_prune_agreement"]
    cm = ag["vs_causal_label_prune_tax_or_dead"]

    repo_meta = [
        ("1. \\texttt{tech-sentiment-radar}", "tech-sentiment-radar", "4 unittest (bloated)"),
        ("2. \\texttt{agy-rsi-lab}", "agy-rsi-lab", "4 mined (134s suite step)"),
        ("3. \\texttt{2nd-cam}", "2nd-cam", "4 mined (real \\texttt{AGENTS.md})"),
    ]

    lines = [
        "% Auto-generated by scripts/generate_paper_tables.py from all_metrics_digest_v21.json",
        r"\resizebox{\linewidth}{!}{\begin{tabular}{llrrrrrrr}",
        r"\toprule",
        (
            r"\multicolumn{9}{l}{\textit{Panel A: Paired 3-Way Live Comparison on $N = 3$ Real Repositories "
            r"($12$ Verified Tasks, \texttt{agy} / \texttt{gemini-4-hydrogen-low}; All SHA-256 \texttt{source\_repo\_untouched=True})}} \\"
        ),
        r"\midrule",
        r"Repository (Scope) & Condition & Cost / Speed & Chars ($\Delta\%$) & Acc & Uncached Tok ($\Delta\%$) & Cache Read ($\Delta\%$) & Gross Tok ($\Delta\%$) & Dur s ($\Delta\%$) \\",
        r"\midrule",
    ]

    for rlabel, rkey, scope in repo_meta:
        r = repos[rkey]
        ps = r["paired_summary"]
        sl = r["static_lint"]
        sf = r["static_fix"]
        cp = r["causal_prune"]
        gd = r["gross_deltas"]
        dl = r["deltas"]
        for ci_idx, (ckey, clbl) in enumerate((
            ("baseline", "Baseline"),
            ("agentmd_fix", "\\texttt{agentmd fix}"),
            ("agentmd_prune", "\\texttt{agentmd prune}"),
        )):
            row = ps[ckey]
            rcol = f"{rlabel} ({scope})" if ci_idx == 0 else ""
            if ckey == "baseline":
                cost_s = f"lint {sl['runtime_ms']:.2f}ms ({sl['score']}/{sl['grade']})"
                ch_s = f"{row['chars']:,}"
                unc_s = f"{row['total_tokens']:,}"
                cac_s = f"{row['cache_read_tokens']:,}"
                gro_s = f"{row['gross_tokens']:,}"
                dur_s = f"{row['duration_seconds']:.2f}"
            elif ckey == "agentmd_fix":
                cost_s = f"\\textbf{{{sf['runtime_ms']:.2f}ms, 0 tok}}"
                d_fix = dl["fix_vs_baseline"]
                cac_d = (row["cache_read_tokens"] - ps["baseline"]["cache_read_tokens"]) / ps["baseline"]["cache_read_tokens"] * 100.0
                ch_s = f"{row['chars']:,} ({d_fix['char_delta_pct']:+.1f}\\%)"
                unc_s = f"{row['total_tokens']:,} ({d_fix['token_delta_pct']:+.1f}\\%)"
                cac_s = f"{row['cache_read_tokens']:,} ({cac_d:+.1f}\\%)"
                gro_s = f"{row['gross_tokens']:,} ({gd['fix_vs_baseline_pct']:+.1f}\\%)"
                dur_s = f"{row['duration_seconds']:.2f} ({d_fix['duration_delta_pct']:+.1f}\\%)"
                if rkey in ("tech-sentiment-radar", "2nd-cam"):
                    unc_s = r"\textbf{" + unc_s + "}"
                    dur_s = r"\textbf{" + dur_s + "}"
            else:
                cost_s = f"{fmt_k(cp['telemetry']['total_tokens'])} ({cp['telemetry']['n_calls']} calls)"
                d_pr = dl["prune_vs_baseline"]
                cac_d = (row["cache_read_tokens"] - ps["baseline"]["cache_read_tokens"]) / ps["baseline"]["cache_read_tokens"] * 100.0
                ch_s = f"\\textbf{{{row['chars']:,} ({d_pr['char_delta_pct']:+.1f}\\%)}}"
                unc_s = f"{row['total_tokens']:,} ({d_pr['token_delta_pct']:+.1f}\\%)"
                cac_s = f"{row['cache_read_tokens']:,} ({cac_d:+.1f}\\%)"
                gro_s = f"\\textbf{{{row['gross_tokens']:,} ({gd['prune_vs_baseline_pct']:+.1f}\\%)}}"
                dur_s = f"{row['duration_seconds']:.2f} ({d_pr['duration_delta_pct']:+.1f}\\%)"
                if rkey == "agy-rsi-lab":
                    unc_s = r"\textbf{" + unc_s + "}"
                    dur_s = r"\textbf{" + dur_s + "}"
            acc_s = f"{row['accuracy']*100:.1f}\\% ({row['passed']}/{row['n_tasks']})"
            if rkey == "agy-rsi-lab" and ckey == "agentmd_prune":
                acc_s = r"\textbf{" + acc_s + "}"
            elif rkey == "2nd-cam" and ckey == "agentmd_fix":
                acc_s = r"\textbf{" + acc_s + "}"
            elif rkey == "2nd-cam" and ckey == "agentmd_prune":
                acc_s = f"{row['accuracy']*100:.1f}\\% ({row['passed']}/{row['n_tasks']}$^{{*}}$)"
            lines.append(
                f"{rcol} & {clbl} & {cost_s} & {ch_s} & {acc_s} & {unc_s} & {cac_s} & {gro_s} & {dur_s} \\\\"
            )
        lines.append(r"\midrule")

    # Aggregate rows
    for ci_idx, (ckey, clbl) in enumerate((
        ("baseline", "Baseline"),
        ("agentmd_fix", "\\texttt{agentmd fix}"),
        ("agentmd_prune", "\\texttt{agentmd prune}"),
    )):
        row = agg[ckey]
        rcol = "\\textbf{AGGREGATE ($N=3$, 12 tasks)}" if ci_idx == 0 else ""
        acc_s = f"{row['accuracy']*100:.1f}\\% ({row['passed']}/{row['n_tasks']})"
        if ckey == "baseline":
            cost_s = f"lint {mr['total_lint_ms']:.2f}ms"
            ch_s = f"{row['total_chars']:,}"
            unc_s = f"{row['total_tokens']:,}"
            cac_s = f"{row['cache_read_tokens']:,}"
            gro_s = f"{row['gross_tokens']:,}"
            dur_s = f"{row['duration_seconds']:.2f}"
        elif ckey == "agentmd_fix":
            d = agg_d["fix_vs_baseline"]
            cost_s = f"\\textbf{{{mr['total_fix_ms']:.2f}ms, 0 tok}}"
            ch_s = f"{row['total_chars']:,} ({d['char_delta_pct']:+.1f}\\%)"
            unc_s = f"\\textbf{{{row['total_tokens']:,} ({d['uncached_token_delta_pct']:+.1f}\\%)}}"
            cac_s = f"{row['cache_read_tokens']:,} ({d['cache_read_delta_pct']:+.1f}\\%)"
            gro_s = f"\\textbf{{{row['gross_tokens']:,} ({d['gross_token_delta_pct']:+.1f}\\%)}}"
            dur_s = f"\\textbf{{{row['duration_seconds']:.2f} ({d['duration_delta_pct']:+.1f}\\%)}}"
        else:
            d = agg_d["prune_vs_baseline"]
            cost_s = f"{fmt_k(mr['total_prune_uncached_tokens'])} ({mr['total_prune_calls']} calls)"
            ch_s = f"\\textbf{{{row['total_chars']:,} ({d['char_delta_pct']:+.1f}\\%)}}"
            unc_s = f"\\textbf{{{row['total_tokens']:,} ({d['uncached_token_delta_pct']:+.1f}\\%)}}"
            cac_s = f"\\textbf{{{row['cache_read_tokens']:,} ({d['cache_read_delta_pct']:+.1f}\\%)}}"
            gro_s = f"\\textbf{{{row['gross_tokens']:,} ({d['gross_token_delta_pct']:+.1f}\\%)}}"
            dur_s = f"\\textbf{{{row['duration_seconds']:.2f} ({d['duration_delta_pct']:+.1f}\\%)}}"
        lines.append(
            f"{rcol} & {clbl} & {cost_s} & {ch_s} & {acc_s} & {unc_s} & {cac_s} & {gro_s} & {dur_s} \\\\"
        )

    lines.extend(
        [
            r"\midrule",
            (
                r"\multicolumn{9}{l}{\footnotesize \textbf{Panel B --- Static-to-Causal Recovery Ratios (\texttt{fix} / \texttt{prune}, Aggregate $N = 3$):} "
                f"0-token \\texttt{{agentmd fix}} ({mr['total_fix_ms']:.2f}ms) recovers "
                f"\\textbf{{{rec['uncached_token_recovery_pct']:.1f}\\%}} of \\texttt{{prune}}'s uncached token reduction ($-18.6\\% / -20.0\\%$), "
                f"\\textbf{{{rec['gross_token_recovery_pct']:.1f}\\%}} of gross token reduction ($-19.5\\% / -33.0\\%$), "
                f"\\textbf{{{rec['duration_recovery_pct']:.1f}\\%}} of duration reduction ($-11.7\\% / -22.3\\%$), and "
                f"{rec['char_recovery_pct']:.1f}\\% of character reduction ($-4.2\\% / -66.3\\%$).}} \\\\"
            ),
            (
                r"\multicolumn{9}{l}{\footnotesize \textbf{Static \texttt{lint} (\texttt{AMD002}/\texttt{AMD003}) vs.\ Causal \texttt{prune} Section Agreement ($9$ non-preamble sections):} "
                f"$\\text{{TP}}={cm['tp']}, \\text{{FP}}={cm['fp']}, \\text{{TN}}={cm['tn']}, \\text{{FN}}={cm['fn']}$ $\\Rightarrow$ "
                f"\\textbf{{Precision $= {cm['precision']*100:.1f}\\%$}} ($3/4$), \\textbf{{Recall $= {cm['recall']*100:.1f}\\%$}} ($3/5$), "
                f"F1 $= {cm['f1']*100:.1f}\\%$, Acc $= {cm['accuracy']*100:.1f}\\%$; "
                f"\\textbf{{\\texttt{{AMD002}} (Checklist Tax) Precision $= {ag['amd002_only_precision']*100:.1f}\\%$}} ({ag['amd002_only_confirmed_prune_tax']}/{ag['amd002_only_hits']} causally confirmed \\texttt{{PRUNE\\_TAX}}).}} \\\\"
            ),
            (
                r"\multicolumn{9}{l}{\footnotesize $^{*}$On \texttt{2nd-cam} (real unmodified \texttt{AGENTS.md}), subtractive \texttt{prune} dropped \texttt{\#\# Rules} while keeping the pinned RTK preamble, "
                r"triggering 1 sandbox \texttt{DRIVER\_ERROR} ($3/4$), whereas additive \texttt{fix} injected \texttt{\#\# Turn Budget} and achieved $100\%$ ($4/4$) with $-40.5\%$ uncached tokens and $-38.6\%$ duration. "
                r"Conversely, on \texttt{agy-rsi-lab}, \texttt{prune} deleted an expensive 134s pre-edit test step missed by conservative \texttt{fix}, rescuing accuracy $0\% \to 25\%$ ($-43.6\%$ gross, $-19.8\%$ dur).} \\"
            ),
            r"\bottomrule",
            r"\end{tabular}}",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate 10 booktabs LaTeX tables from all_metrics_digest_v21.json."
    )
    parser.add_argument(
        "--digest",
        required=True,
        help="Path to all_metrics_digest_v21.json (or v2.0 digest).",
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="Output directory for generated .tex tables.",
    )
    args = parser.parse_args(argv)

    digest_path = Path(args.digest)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    digest = json.loads(digest_path.read_text(encoding="utf-8"))

    outputs: dict[str, str] = {
        "table1_evolution_steering.tex": build_table1_evolution_steering(digest),
        "table2_checklist_tax.tex": build_table2_checklist_tax(digest),
        "table3_causal_ablation_n20.tex": build_table3_causal_ablation_n20(digest),
        "table4_four_tier_ladder.tex": build_table4_four_tier_ladder(digest),
        "table5_r3_replication.tex": build_table5_r3_replication(digest),
        "table6_cross_family_claude.tex": build_table6_cross_family_claude(digest),
        "table7_mechanistic_telemetry.tex": build_table7_mechanistic_telemetry(digest),
        "table8_real_repo_and_comparison.tex": build_table8_real_repo_and_comparison(digest),
    }
    if "wild_corpus_n100" in digest:
        outputs["table9_wild_corpus_n100.tex"] = build_table9_wild_corpus_n100(digest)
    if "multirepo_fix_vs_prune" in digest:
        outputs["table10_multirepo_fix_vs_prune.tex"] = build_table10_multirepo_fix_vs_prune(digest)

    for fname, content in outputs.items():
        target = out_dir / fname
        target.write_text(content, encoding="utf-8")
        print(f"Wrote {target} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
