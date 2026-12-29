"""Multi-model publication-ready paper tables aggregator."""

from __future__ import annotations

import csv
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
        "rsi_duration_delta_pct": _d_pct("h_final_vs_h0", "duration_delta_pct"),
        "total_tokens": int(data.get("total_tokens") or 0),
    }


def _fmt_pct_ci(mean: float, lo: float, hi: float) -> str:
    return f"{mean * 100:.1f}% [{lo * 100:.1f}%, {hi * 100:.1f}%]"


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
                "| Variant | Accuracy (95% CI) | vs Seed (pp, p) | Token % vs Seed (p) | Token % vs Textbook (p) | Dur % vs Seed (p) | Dur % vs Textbook (p) |"
            )
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
            variants = ab.get("variants") or {}
            for v_key in ABLATION_ORDER:
                if v_key not in variants:
                    continue
                v = variants[v_key]
                acc_ci = v["ci"]["accuracy"]
                vs_s = v["vs_seed"]
                vs_t = v["vs_textbook"]
                lines.append(
                    f"| `{v_key}` | {_fmt_pct_ci(acc_ci['mean'], acc_ci['ci_low'], acc_ci['ci_high'])} | "
                    f"{vs_s['accuracy_delta_pp']:+.1f}pp (p={vs_s['accuracy']['p_value']:.4f}) | "
                    f"{vs_s['token_delta_pct']:+.1f}% (p={vs_s['total_tokens']['p_value']:.4f}) | "
                    f"{vs_t['token_delta_pct']:+.1f}% (p={vs_t['total_tokens']['p_value']:.4f}) | "
                    f"{vs_s['duration_delta_pct']:+.1f}% (p={vs_s['duration_seconds']['p_value']:.4f}) | "
                    f"{vs_t['duration_delta_pct']:+.1f}% (p={vs_t['duration_seconds']['p_value']:.4f}) |"
                )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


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
    return payload
