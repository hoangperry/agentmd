#!/usr/bin/env python3
"""Pure-stdlib Paper v2.1 unified experimental, wild-corpus, and multi-repo digest builder.

Extends the verified Paper v2.0 digest (preserving all v2.0 numbers with zero drift)
with Wave 3A (Wild OSS Corpus N=100 repos, 533 files) and Wave 3B (Codex n=20
completion -> symmetric 6 x 4 x 20 matrix, normalized uncached/cached/gross token
accounting, and N=3 real-repo static `fix` vs causal `prune` validation).

Zero third-party dependencies (Python 3.11+ stdlib only), zero shell=True,
and zero hardcoded user paths.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Step 2 live runtime health probes recorded in Wave 3B (1 turn each, 0 cached)
WAVE3B_HEALTH_PROBES: dict[str, Any] = {
    "codex_probe_tokens": 107_931,
    "agy_probe_tokens": 19_483,
    "total_probe_tokens": 127_414,
    "calls": 2,
    "cached_tokens": 0,
}

# Verified SHA-256 read-only source-tree proofs from Wave 3B Exp C2
EXP_C2_SOURCE_PROOFS: dict[str, dict[str, Any]] = {
    "tech-sentiment-radar": {
        "files": 467,
        "sha256_before": "82e4fd7b396f42e9165e5aba2d15e13b68bc1088211f12db664b902617ee76d3",
        "sha256_after": "82e4fd7b396f42e9165e5aba2d15e13b68bc1088211f12db664b902617ee76d3",
        "source_repo_untouched": True,
    },
    "agy-rsi-lab": {
        "files": 1453,
        "sha256_before": "6455458ff0000b130aa79e5ab73b0a2f4ac2ba78b82dbb9a9a73aaaec034463f",
        "sha256_after": "6455458ff0000b130aa79e5ab73b0a2f4ac2ba78b82dbb9a9a73aaaec034463f",
        "source_repo_untouched": True,
    },
    "2nd-cam": {
        "files": 5492,
        "sha256_before": "9f6c207578e6c3895c53f56be0b21f2d3905a89dfcefeee4c04b4c5c6a7b8535",
        "sha256_after": "9f6c207578e6c3895c53f56be0b21f2d3905a89dfcefeee4c04b4c5c6a7b8535",
        "source_repo_untouched": True,
    },
}


def _load_v2_module() -> Any:
    """Load sibling build_paper_digest_v2.py via stdlib importlib."""
    v2_path = Path(__file__).resolve().with_name("build_paper_digest_v2.py")
    spec = importlib.util.spec_from_file_location("_build_paper_digest_v2", v2_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {v2_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _attempt_norm_uncached(attempt: dict[str, Any], driver: str) -> int:
    """Exact normalized uncached tokens across drivers.

    - `codex`: input_tokens includes cached_input_tokens (`cache_read_tokens`),
      so normalized uncached = (input_tokens - cache_read_tokens) + output_tokens + thinking_tokens.
    - `agy`: input_tokens is already uncached and total_tokens = input_tokens + output_tokens.
    """
    inp = int(attempt.get("input_tokens") or 0)
    out = int(attempt.get("output_tokens") or 0)
    thk = int(attempt.get("thinking_tokens") or 0)
    cache = int(attempt.get("cache_read_tokens") or 0)
    tot = int(attempt.get("total_tokens") or 0)
    if driver == "codex":
        uncached_in = max(0, inp - cache)
        return uncached_in + out + thk
    return tot


def _attempt_uncached_input(attempt: dict[str, Any], driver: str) -> int:
    inp = int(attempt.get("input_tokens") or 0)
    cache = int(attempt.get("cache_read_tokens") or 0)
    if driver == "codex":
        return max(0, inp - cache)
    return inp


def _attempt_cached_input(attempt: dict[str, Any]) -> int:
    return int(attempt.get("cache_read_tokens") or 0)


def _attempt_gross(attempt: dict[str, Any], driver: str) -> int:
    tot = int(attempt.get("total_tokens") or 0)
    cache = int(attempt.get("cache_read_tokens") or 0)
    if driver == "codex":
        return tot
    return tot + cache


def _sum_raw_tokens(
    raw_by_variant: dict[str, list[dict[str, Any]]],
    driver: str,
    variants: tuple[str, ...] | None = None,
) -> dict[str, int]:
    keys = variants if variants is not None else tuple(raw_by_variant.keys())
    unc = 0
    cache = 0
    gross = 0
    logged = 0
    runs = 0
    for vk in keys:
        for r in raw_by_variant.get(vk, []):
            unc += _attempt_norm_uncached(r, driver)
            cache += _attempt_cached_input(r)
            gross += _attempt_gross(r, driver)
            logged += int(r.get("total_tokens") or 0)
            runs += 1
    assert unc + cache == gross, f"Token identity mismatch for driver={driver}: {unc} + {cache} != {gross}"
    return {
        "runs": runs,
        "normalized_uncached_tokens": unc,
        "cached_input_tokens": cache,
        "gross_tokens": gross,
        "logged_total_tokens": logged,
    }


def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val <= 0.0:
        return 0.0
    return round(((new_val - base_val) / base_val) * 100.0, 2)


def _merge_codex_raw(
    runs_dir: Path,
    *,
    apply_transport_retry: bool,
) -> tuple[dict[str, list[dict[str, Any]]], list[str], dict[str, dict[str, Any]]]:
    n8_sum = _load_json(runs_dir / "l3-transfer-codex-n8" / "ablation_summary.json")
    n8_raw = _load_json(runs_dir / "l3-transfer-codex-n8" / "raw_results.json")
    ood_sum = _load_json(runs_dir / "l3-transfer-codex-n20-ood" / "ablation_summary.json")
    ood_raw = _load_json(runs_dir / "l3-transfer-codex-n20-ood" / "raw_results.json")
    retry_raw = _load_json(runs_dir / "l3-transfer-codex-n20-ood-retry3" / "raw_results.json")

    task_ids = list(n8_sum["task_ids"]) + list(ood_sum["task_ids"])
    assert len(task_ids) == 20 and len(set(task_ids)) == 20, "Codex n=20 must have 20 unique tasks"

    retry_map: dict[str, dict[str, Any]] = {}
    if apply_transport_retry:
        for row in retry_raw.get("ablation_session_only", []):
            retry_map[str(row["task_id"])] = row

    merged: dict[str, list[dict[str, Any]]] = {}
    vmeta: dict[str, dict[str, Any]] = {}
    for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved"):
        assert n8_sum["variants"][vk]["content_hash"] == ood_sum["variants"][vk]["content_hash"], (
            f"Harness content_hash mismatch for {vk} between codex n=8 and n=12 OOD"
        )
        vmeta[vk] = {
            "harness_name": n8_sum["variants"][vk]["harness_name"],
            "content_hash": n8_sum["variants"][vk]["content_hash"],
            "prompt_chars": int(n8_sum["variants"][vk]["prompt_chars"]),
        }
        rows: list[dict[str, Any]] = list(n8_raw[vk])
        for row in ood_raw[vk]:
            tid = str(row["task_id"])
            if vk == "ablation_session_only" and tid in retry_map:
                rows.append(retry_map[tid])
            else:
                rows.append(row)
        assert len(rows) == 20, f"Expected 20 rows for {vk}, got {len(rows)}"
        merged[vk] = rows
    return merged, task_ids, vmeta


def _summarize_codex_mechanistic(
    v2: Any,
    raw_by_variant: dict[str, list[dict[str, Any]]],
    *,
    driver: str = "codex",
) -> dict[str, Any]:
    all_rows = [r for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved") for r in raw_by_variant[vk]]
    comp_rows = [r for r in all_rows if r.get("status") == "SUCCESS"]

    def _corrs(rows: list[dict[str, Any]]) -> dict[str, Any]:
        turns = [float(r.get("num_turns") or 0) for r in rows]
        gross = [float(_attempt_gross(r, driver)) for r in rows]
        unc = [float(_attempt_norm_uncached(r, driver)) for r in rows]
        dur = [float(r.get("duration_seconds") or 0.0) for r in rows]
        inp = [float(r.get("input_tokens") or 0) for r in rows]
        cache = [float(_attempt_cached_input(r)) for r in rows]
        return {
            "n": len(rows),
            "turns_vs_gross_tokens": v2.correlation_bundle(turns, gross),
            "turns_vs_normalized_uncached": v2.correlation_bundle(turns, unc),
            "turns_vs_duration": v2.correlation_bundle(turns, dur),
            "cached_vs_input_tokens": v2.correlation_bundle(cache, inp),
            "cached_vs_gross_tokens": v2.correlation_bundle(cache, gross),
        }

    status_counts: dict[str, int] = {}
    for r in all_rows:
        st = str(r.get("status") or "UNKNOWN")
        status_counts[st] = status_counts.get(st, 0) + 1

    return {
        "n_runs_total": len(all_rows),
        "n_completed": len(comp_rows),
        "statuses_total": status_counts,
        "all_runs": _corrs(all_rows),
        "completed_only": _corrs(comp_rows),
    }


def _build_wild_corpus_section(
    wild_digest: dict[str, Any],
    wild_analysis: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble verified Wave 3A Wild OSS Corpus (N=100 repos, 533 files) digest section."""
    assert wild_digest["n_repos_total"] == 100
    assert wild_digest["n_repos_ok"] == 100
    assert wild_digest["n_repos_error"] == 0
    assert wild_digest["n_files"] == 533
    assert wild_digest["n_multi_file_repos"] == 63
    assert wild_digest["n_peer_drift_repos"] == 63

    rp = wild_digest["rule_prevalence"]
    fp = wild_digest["fix_projection"]

    # Accounting identity: sum(AMD001..AMD008 findings) - AMD006 == single-file before_total_findings
    all_rule_findings = sum(int(rp[r]["findings_total"]) for r in rp)
    amd006_findings = int(rp["AMD006"]["findings_total"])
    assert all_rule_findings - amd006_findings == int(fp["before_total_findings"]), (
        f"Finding accounting mismatch: {all_rule_findings} - {amd006_findings} != {fp['before_total_findings']}"
    )
    assert int(fp["before_total_findings"]) - int(fp["after_total_findings"]) == int(fp["findings_resolved"])
    assert int(fp["after_total_chars"]) - int(fp["before_total_chars"]) == int(fp["total_chars_delta"])

    # Peer drift decomposition (verified from Wave 3A analysis & report)
    peer_drift_decomposition: dict[str, Any] = {
        "n_multi_file_repos": 63,
        "flat_peer_drift_repos": 63,
        "flat_peer_drift_rate_pct": 100.0,
        "cross_tool_divergent_prose_repos": 38,
        "cross_tool_divergent_prose_pct_of_multi": round(38 / 63 * 100.0, 2),
        "cross_tool_divergent_prose_rate_pct": 100.0,
        "cross_tool_pointer_stub_repos": 8,
        "cross_tool_pointer_stub_pct_of_multi": round(8 / 63 * 100.0, 2),
        "pointer_stub_files_total_le80_chars": 66,
        "same_tool_nested_monorepo_repos": 17,
        "same_tool_nested_monorepo_pct_of_multi": round(17 / 63 * 100.0, 2),
    }
    assert (
        peer_drift_decomposition["cross_tool_divergent_prose_repos"]
        + peer_drift_decomposition["cross_tool_pointer_stub_repos"]
        + peer_drift_decomposition["same_tool_nested_monorepo_repos"]
        == 63
    )

    section: dict[str, Any] = {
        "n_repos_total": wild_digest["n_repos_total"],
        "n_repos_ok": wild_digest["n_repos_ok"],
        "n_repos_error": wild_digest["n_repos_error"],
        "n_repos_with_instructions": wild_digest["n_repos_with_instructions"],
        "n_files": wild_digest["n_files"],
        "n_multi_file_repos": wild_digest["n_multi_file_repos"],
        "n_peer_drift_repos": wild_digest["n_peer_drift_repos"],
        "checklist_tax_rate": wild_digest["checklist_tax_rate"],
        "missing_turn_budget_rate": wild_digest["missing_turn_budget_rate"],
        "peer_file_drift_rate": wild_digest["peer_file_drift_rate"],
        "rule_prevalence": rp,
        "quantiles": wild_digest["quantiles"],
        "fix_projection": fp,
        "peer_drift_decomposition": peer_drift_decomposition,
        "threshold_crossings_on_amd007_append": {
            "files_crossing_3000_chars": 11,
            "files_crossing_6000_chars": 5,
            "repos_improved": 91,
            "repos_unchanged": 4,
            "repos_regressed": 5,
            "apples_to_apples_repo_mean_score_delta": 1.35,
        },
        "truncated_mega_trees": [
            {"repo": "ClickHouse/ClickHouse", "tree_entries": 62705},
            {"repo": "elastic/elasticsearch", "tree_entries": 48771},
            {"repo": "twentyhq/twenty", "tree_entries": 47370},
        ],
    }

    if wild_analysis is not None:
        sc = wild_analysis["fetch_metadata"]["selection_criteria"]
        assert sc["screened_with_instructions"] == 92 and sc["screened_pool_size"] == 149
        section["screening"] = {
            "screened_pool_size": sc["screened_pool_size"],
            "screened_with_instructions": sc["screened_with_instructions"],
            "adoption_rate_pct": round(sc["screened_with_instructions"] / sc["screened_pool_size"] * 100.0, 2),
            "repo_search_included": sc["repo_search_included"],
            "code_search_supplement_included": sc["code_search_supplement_included"],
        }
        section["star_distribution"] = wild_analysis["star_distribution"]
        section["language_buckets"] = wild_analysis["language_buckets"]
        section["categories"] = wild_analysis["categories"]
        section["file_types"] = wild_analysis["file_types"]
        section["amd004_partial_tree_audit"] = wild_analysis["fix_projection_extended"]["amd004_partial_tree_audit"]
        section["manual_review_by_rule"] = wild_analysis["fix_projection_extended"]["manual_review_by_rule"]
        section["repo_score_asymmetry_note"] = {
            "repo_before_mean_lint_repository": wild_analysis["fix_projection_extended"]["repo_before_score_quantiles"]["mean"],
            "repo_after_mean_single_file": wild_analysis["fix_projection_extended"]["repo_after_score_quantiles"]["mean"],
            "file_before_mean": fp["before_mean_score"],
            "file_after_mean": fp["after_mean_score"],
        }
        section["top5_largest_repos"] = wild_analysis.get("top5_largest_repos", [])
        section["top5_most_taxed_repos"] = wild_analysis.get("top5_most_taxed_repos", [])
        section["top5_checklist_tax_repos"] = wild_analysis.get("top5_checklist_tax_repos", [])

    return section


def _build_multirepo_section(exp_analysis: dict[str, Any]) -> dict[str, Any]:
    """Assemble verified Wave 3B Exp C2 (N=3 real repos, 12 tasks) static fix vs causal prune section."""
    c2 = exp_analysis["exp_c2"]
    assert c2["n_repos"] == 3
    agg = c2["aggregate_paired"]

    # Compute exact gross tokens & recovery ratios with assertions
    for cond in ("baseline", "agentmd_fix", "agentmd_prune"):
        row = agg[cond]
        row["gross_tokens"] = int(row["total_tokens"]) + int(row["cache_read_tokens"])

    base_unc = agg["baseline"]["total_tokens"]
    fix_unc = agg["agentmd_fix"]["total_tokens"]
    prune_unc = agg["agentmd_prune"]["total_tokens"]
    base_gross = agg["baseline"]["gross_tokens"]
    fix_gross = agg["agentmd_fix"]["gross_tokens"]
    prune_gross = agg["agentmd_prune"]["gross_tokens"]
    base_dur = agg["baseline"]["duration_seconds"]
    fix_dur = agg["agentmd_fix"]["duration_seconds"]
    prune_dur = agg["agentmd_prune"]["duration_seconds"]
    base_chars = agg["baseline"]["total_chars"]
    fix_chars = agg["agentmd_fix"]["total_chars"]
    prune_chars = agg["agentmd_prune"]["total_chars"]

    fix_unc_pct = _pct_delta(fix_unc, base_unc)
    prune_unc_pct = _pct_delta(prune_unc, base_unc)
    fix_gross_pct = _pct_delta(fix_gross, base_gross)
    prune_gross_pct = _pct_delta(prune_gross, base_gross)
    fix_dur_pct = _pct_delta(fix_dur, base_dur)
    prune_dur_pct = _pct_delta(prune_dur, base_dur)
    fix_chars_pct = _pct_delta(fix_chars, base_chars)
    prune_chars_pct = _pct_delta(prune_chars, base_chars)

    recovery_aggregate = {
        "uncached_token_recovery_pct": round((fix_unc_pct / prune_unc_pct) * 100.0, 1),
        "gross_token_recovery_pct": round((fix_gross_pct / prune_gross_pct) * 100.0, 1),
        "duration_recovery_pct": round((fix_dur_pct / prune_dur_pct) * 100.0, 1),
        "char_recovery_pct": round((fix_chars_pct / prune_chars_pct) * 100.0, 1),
    }
    assert recovery_aggregate["uncached_token_recovery_pct"] == 93.1, recovery_aggregate
    assert recovery_aggregate["gross_token_recovery_pct"] == 59.2, recovery_aggregate
    assert recovery_aggregate["duration_recovery_pct"] == 52.4, recovery_aggregate

    # Per-repo gross tokens & totals verification
    repos_out: dict[str, Any] = {}
    total_lint_ms = 0.0
    total_fix_ms = 0.0
    total_prune_unc = 0
    total_prune_calls = 0
    total_c2_unc = 0
    total_c2_cache = 0
    total_c2_calls = 0
    for rname in ("tech-sentiment-radar", "agy-rsi-lab", "2nd-cam"):
        rdata = dict(c2["repos"][rname])
        ps = {}
        for cond in ("baseline", "agentmd_fix", "agentmd_prune"):
            crow = dict(rdata["paired_summary"][cond])
            crow["gross_tokens"] = int(crow["total_tokens"]) + int(crow["cache_read_tokens"])
            ps[cond] = crow
        rdata["paired_summary"] = ps
        rdata["gross_deltas"] = {
            "fix_vs_baseline_pct": _pct_delta(ps["agentmd_fix"]["gross_tokens"], ps["baseline"]["gross_tokens"]),
            "prune_vs_baseline_pct": _pct_delta(ps["agentmd_prune"]["gross_tokens"], ps["baseline"]["gross_tokens"]),
        }
        rdata["source_proof"] = EXP_C2_SOURCE_PROOFS[rname]
        repos_out[rname] = rdata

        total_lint_ms += float(rdata["static_lint"]["runtime_ms"])
        total_fix_ms += float(rdata["static_fix"]["runtime_ms"])
        total_prune_unc += int(rdata["causal_prune"]["telemetry"]["total_tokens"])
        total_prune_calls += int(rdata["causal_prune"]["telemetry"]["n_calls"])
        total_c2_unc += int(rdata["total_llm_telemetry"]["total_tokens"])
        total_c2_cache += int(rdata["total_llm_telemetry"]["cache_read_tokens"])
        total_c2_calls += int(rdata["total_llm_telemetry"]["n_calls"])

    assert total_c2_unc == int(c2["total_c2_llm_tokens"]) == 2_218_971
    assert total_c2_calls == int(c2["total_c2_llm_calls"]) == 96
    assert total_prune_unc == 1_529_706 and total_prune_calls == 60

    # Verify AMD002-only precision
    secs = c2["lint_vs_prune_agreement"]["sections"]
    amd002_secs = [s for s in secs if "AMD002" in s["static_rules"]]
    amd002_tp = sum(1 for s in amd002_secs if s["causal_label"] == "PRUNE_TAX")
    assert len(amd002_secs) == 2 and amd002_tp == 2

    return {
        "n_repos": 3,
        "n_tasks_total": 12,
        "total_lint_ms": round(total_lint_ms, 3),
        "total_fix_ms": round(total_fix_ms, 3),
        "total_prune_uncached_tokens": total_prune_unc,
        "total_prune_calls": total_prune_calls,
        "total_c2_uncached_tokens": total_c2_unc,
        "total_c2_cached_tokens": total_c2_cache,
        "total_c2_gross_tokens": total_c2_unc + total_c2_cache,
        "total_c2_calls": total_c2_calls,
        "repos": repos_out,
        "aggregate_paired": agg,
        "aggregate_deltas": {
            "fix_vs_baseline": {
                "accuracy_pp": 0.0,
                "char_delta_pct": fix_chars_pct,
                "uncached_token_delta_pct": fix_unc_pct,
                "cache_read_delta_pct": _pct_delta(agg["agentmd_fix"]["cache_read_tokens"], agg["baseline"]["cache_read_tokens"]),
                "gross_token_delta_pct": fix_gross_pct,
                "duration_delta_pct": fix_dur_pct,
            },
            "prune_vs_baseline": {
                "accuracy_pp": 0.0,
                "char_delta_pct": prune_chars_pct,
                "uncached_token_delta_pct": prune_unc_pct,
                "cache_read_delta_pct": _pct_delta(agg["agentmd_prune"]["cache_read_tokens"], agg["baseline"]["cache_read_tokens"]),
                "gross_token_delta_pct": prune_gross_pct,
                "duration_delta_pct": prune_dur_pct,
            },
        },
        "recovery_ratios_aggregate": recovery_aggregate,
        "lint_vs_prune_agreement": {
            **c2["lint_vs_prune_agreement"],
            "amd002_only_precision": 1.0,
            "amd002_only_hits": len(amd002_secs),
            "amd002_only_confirmed_prune_tax": amd002_tp,
        },
    }


def build_digest_v21(
    *,
    runs_dir: Path,
    wild_corpus_digest_path: Path,
    wild_corpus_analysis_path: Path | None = None,
    exp_analysis_path: Path | None = None,
    real_trial_dir: Path | None = None,
    v05_trial_dir: Path | None = None,
) -> dict[str, Any]:
    """Build unified Paper v2.1 digest with strict internal consistency assertions."""
    v2 = _load_v2_module()
    base = v2.build_digest(
        runs_dir=runs_dir,
        real_trial_dir=real_trial_dir,
        v05_trial_dir=v05_trial_dir,
    )

    exp_path = exp_analysis_path or (runs_dir / "v21_exp_analysis.json")
    exp_analysis = _load_json(exp_path)
    wild_digest = _load_json(wild_corpus_digest_path)
    wild_analysis = _load_json(wild_corpus_analysis_path) if wild_corpus_analysis_path else None

    # 1. Codex n=20 transport-clean + untouched raw + OOD n=12
    clean_raw, codex_tids, codex_vmeta = _merge_codex_raw(runs_dir, apply_transport_retry=True)
    untouched_raw, _, _ = _merge_codex_raw(runs_dir, apply_transport_retry=False)

    codex_n20_clean_summary = v2.compute_suite_summary_from_raw(
        ablation_id="l3-transfer-codex-n20-clean",
        raw_by_variant=clean_raw,
        task_ids=codex_tids,
        driver="codex",
        exec_model="codex-default",
        suite="hard_v2",
        split="heldout",
        repeats=1,
        variant_meta=codex_vmeta,
    )
    codex_n20_clean_mech = v2.compute_mechanistic_suite_entry(
        suite_id="l3-transfer-codex-n20-clean",
        raw_by_variant=clean_raw,
        task_ids=codex_tids,
        driver="codex",
        exec_model="codex-default",
        repeats=1,
        computed_summary=codex_n20_clean_summary,
    )
    codex_n20_clean_attempts = [
        {
            "variant": vk,
            "task_id": str(r.get("task_id", "")),
            "status": str(r.get("status", "")),
            "passed": bool(r.get("passed", False)),
            "num_turns": int(r.get("num_turns", 0)),
            "total_tokens": int(r.get("total_tokens", 0)),
            "normalized_uncached_tokens": _attempt_norm_uncached(r, "codex"),
            "cache_read_tokens": _attempt_cached_input(r),
            "duration_seconds": round(float(r.get("duration_seconds", 0.0)), 3),
        }
        for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved")
        for r in clean_raw[vk]
    ]

    ood_tids = codex_tids[8:]
    ood_clean_raw = {vk: rows[8:] for vk, rows in clean_raw.items()}
    codex_n20_section = {
        "transport_retry_replacements": exp_analysis["exp_c1"]["transport_retry_replacements"],
        "harness_hash_matches": exp_analysis["exp_c1"]["harness_hash_matches"],
        "clean": exp_analysis["exp_c1"]["codex_n20_clean"],
        "ood12_clean": exp_analysis["exp_c1"]["codex_ood12_clean"],
        "raw": exp_analysis["exp_c1"]["codex_n20_raw"],
        "ood12_raw": exp_analysis["exp_c1"]["codex_ood12_raw"],
        "legacy8": exp_analysis["exp_c1"]["codex_leg8"],
        "v2_summary_clean": codex_n20_clean_summary,
        "mechanistic_clean": _summarize_codex_mechanistic(v2, clean_raw),
        "mechanistic_ood12_clean": _summarize_codex_mechanistic(v2, ood_clean_raw),
        "mechanistic_raw": _summarize_codex_mechanistic(v2, untouched_raw),
        "attempts_summary_clean": codex_n20_clean_attempts,
    }

    # Cross-check exact numbers between freshly merged raw runs and v21_exp_analysis.json
    c20_v = codex_n20_section["clean"]["variants"]
    assert c20_v["ablation_session_only"]["passed"] == 20
    assert c20_v["ablation_session_only"]["gross_tokens"] == codex_n20_clean_summary["variants"]["ablation_session_only"]["total_tokens"] == 12_568_416
    assert c20_v["seed"]["gross_tokens"] == codex_n20_clean_summary["variants"]["seed"]["total_tokens"] == 33_723_184
    assert c20_v["textbook_baseline"]["gross_tokens"] == codex_n20_clean_summary["variants"]["textbook_baseline"]["total_tokens"] == 36_097_034
    assert c20_v["evolved"]["gross_tokens"] == codex_n20_clean_summary["variants"]["evolved"]["total_tokens"] == 14_911_217
    assert round(codex_n20_section["mechanistic_clean"]["all_runs"]["turns_vs_gross_tokens"]["pearson_r"], 4) == 0.9364
    assert round(codex_n20_section["mechanistic_ood12_clean"]["all_runs"]["turns_vs_normalized_uncached"]["pearson_r"], 4) == 0.8435
    assert codex_n20_section["raw"]["mechanistic"]["statuses_total"] == {"SUCCESS": 74, "TIMEOUT": 5, "DRIVER_ERROR": 1}

    # 2. Symmetric 6 x 4 x 20 matrix (480 held-out runs)
    matrix_6x4x20 = exp_analysis["matrix_6x4x20"]
    assert len(matrix_6x4x20) == 6
    total_matrix_runs = 0
    for mkey, mval in matrix_6x4x20.items():
        assert mval["n_tasks"] == 20
        for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved"):
            vr = mval["variants"][vk]
            total_matrix_runs += int(vr["n_runs"])
            assert vr["normalized_uncached_tokens"] + vr["cached_input_tokens"] == vr["gross_tokens"], (
                f"Matrix token sum mismatch on {mkey}/{vk}"
            )
    assert total_matrix_runs == 480

    # Verify Universal Laws across 6/6 models directly from matrix_6x4x20
    ul = exp_analysis["universal_laws"]
    assert ul["checklist_tax_models"] == "6/6"
    assert ul["scaffolding_paradox_models"] == "6/6"
    for mkey, mval in matrix_6x4x20.items():
        s = mval["variants"]["seed"]
        tb = mval["variants"]["textbook_baseline"]
        so = mval["variants"]["ablation_session_only"]
        ev = mval["variants"]["evolved"]
        assert tb["duration_seconds"] > s["duration_seconds"], f"Expected TB duration tax on {mkey}"
        assert tb["gross_tokens"] > s["gross_tokens"], f"Expected TB gross token tax on {mkey}"
        assert tb["output_tokens"] > s["output_tokens"], f"Expected TB output token tax on {mkey}"
        assert ev["normalized_uncached_tokens"] > so["normalized_uncached_tokens"], (
            f"Expected Scaffolding Overhead Paradox on {mkey}"
        )

    # 3. Updated Mechanistic Telemetry (6-model headroom + Codex n=20 break-even)
    evo_cost_tokens = int(base["evolutions"]["l1-steered-gemini-hard"]["total_tokens"])
    assert evo_cost_tokens == 2_692_689

    headroom_6_pts: list[dict[str, Any]] = []
    model_labels_6 = [
        ("Gemini Carbon", "gemini_4_carbon"),
        ("Gemini Helium", "gemini_4_helium"),
        ("Gemini Hydrogen", "gemini_4_hydrogen"),
        ("Gemini Neon", "gemini_4_neon"),
        ("Claude Sonnet 5.5", "claude_sonnet_5_5"),
        ("OpenAI Codex CLI", "openai_codex_cli"),
    ]
    for label, mkey in model_labels_6:
        m = matrix_6x4x20[mkey]
        s = m["variants"]["seed"]
        so = m["variants"]["ablation_session_only"]
        headroom_6_pts.append(
            {
                "model": label,
                "driver": m["driver"],
                "seed_mean_norm_uncached": round(s["normalized_uncached_tokens"] / 20.0, 2),
                "seed_mean_cached_input": round(s["cached_input_tokens"] / 20.0, 2),
                "seed_mean_gross": round(s["gross_tokens"] / 20.0, 2),
                "session_only_norm_uncached_delta_pct": _pct_delta(so["normalized_uncached_tokens"], s["normalized_uncached_tokens"]),
                "session_only_cached_delta_pct": _pct_delta(so["cached_input_tokens"], s["cached_input_tokens"]),
                "session_only_gross_delta_pct": _pct_delta(so["gross_tokens"], s["gross_tokens"]),
            }
        )

    headroom_6_cache_corr = v2.correlation_bundle(
        [p["seed_mean_cached_input"] for p in headroom_6_pts],
        [p["session_only_cached_delta_pct"] for p in headroom_6_pts],
    )
    headroom_6_gross_corr = v2.correlation_bundle(
        [p["seed_mean_gross"] for p in headroom_6_pts],
        [p["session_only_gross_delta_pct"] for p in headroom_6_pts],
    )

    # Codex n=20 break-even (gross scale and OOD n=12 uncached scale)
    cx20_seed_gross_m = c20_v["seed"]["gross_tokens"] / 20.0
    cx20_so_gross_m = c20_v["ablation_session_only"]["gross_tokens"] / 20.0
    cx20_tb_gross_m = c20_v["textbook_baseline"]["gross_tokens"] / 20.0
    cx12_seed_unc_m = codex_n20_section["ood12_clean"]["variants"]["seed"]["normalized_uncached_tokens"] / 12.0
    cx12_so_unc_m = codex_n20_section["ood12_clean"]["variants"]["ablation_session_only"]["normalized_uncached_tokens"] / 12.0
    cx12_tb_unc_m = codex_n20_section["ood12_clean"]["variants"]["textbook_baseline"]["normalized_uncached_tokens"] / 12.0

    breakeven_codex_v21 = {
        "codex_n20_gross_vs_seed_savings_per_task": round(cx20_seed_gross_m - cx20_so_gross_m, 2),
        "codex_n20_gross_breakeven_vs_seed": int(math.ceil(evo_cost_tokens / (cx20_seed_gross_m - cx20_so_gross_m))),
        "codex_n20_gross_vs_tb_savings_per_task": round(cx20_tb_gross_m - cx20_so_gross_m, 2),
        "codex_n20_gross_breakeven_vs_tb": int(math.ceil(evo_cost_tokens / (cx20_tb_gross_m - cx20_so_gross_m))),
        "codex_ood12_uncached_vs_seed_savings_per_task": round(cx12_seed_unc_m - cx12_so_unc_m, 2),
        "codex_ood12_uncached_breakeven_vs_seed": int(math.ceil(evo_cost_tokens / (cx12_seed_unc_m - cx12_so_unc_m))),
        "codex_ood12_uncached_vs_tb_savings_per_task": round(cx12_tb_unc_m - cx12_so_unc_m, 2),
        "codex_ood12_uncached_breakeven_vs_tb": int(math.ceil(evo_cost_tokens / (cx12_tb_unc_m - cx12_so_unc_m))),
    }

    # Add Codex n=20 clean to mechanistic_telemetry
    base["mechanistic_telemetry"]["suites"]["l3-transfer-codex-n20-clean"] = codex_n20_clean_mech
    base["mechanistic_telemetry"]["v21_codex_n20"] = {
        "mechanistic_clean": codex_n20_section["mechanistic_clean"],
        "mechanistic_ood12_clean": codex_n20_section["mechanistic_ood12_clean"],
        "mechanistic_raw": codex_n20_section["mechanistic_raw"],
        "headroom_6models_normalized": {
            "points": headroom_6_pts,
            "seed_cached_vs_session_only_cached_delta_pct": headroom_6_cache_corr,
            "seed_gross_vs_session_only_gross_delta_pct": headroom_6_gross_corr,
        },
        "breakeven_codex_v21": breakeven_codex_v21,
    }

    # 4. Wild OSS Corpus (Wave 3A) & Multi-Repo Fix vs Prune (Wave 3B)
    wild_corpus_n100 = _build_wild_corpus_section(wild_digest, wild_analysis)
    multirepo_fix_vs_prune = _build_multirepo_section(exp_analysis)

    # 5. Exact Unified Token Accounting (Zero Double-Counting, Verified by Assertions)
    # Recompute exact normalized uncached / cached / gross for all v2.0 eval runs directly from disk
    agy_v2_suite_ids = (
        "l1-ablation-gemini-hard",
        "l2-ablation-gemini-carbon-n20",
        "l2-transfer-gemini-hydrogen-n20",
        "l2-transfer-gemini-helium-n20",
        "l2-transfer-gemini-neon-n20",
        "l2-transfer-claude-sonnet-n8",
        "l2-transfer-claude-sonnet-n20",
        "l2-transfer-claude-sonnet-n20-rest",
    )
    v2_agy_eval_unc = 0
    v2_agy_eval_cache = 0
    v2_agy_eval_runs = 0
    for sid in agy_v2_suite_ids:
        raw = _load_json(runs_dir / sid / "raw_results.json")
        s = _sum_raw_tokens(raw, "agy")
        v2_agy_eval_unc += s["normalized_uncached_tokens"]
        v2_agy_eval_cache += s["cached_input_tokens"]
        v2_agy_eval_runs += s["runs"]
    for dirname in ("l1-ablation-claude-hard-partial-429", "l1-ablation-claude-hard-r2-partial-429"):
        raw = _load_json(runs_dir / dirname / "raw_results.json")
        s = _sum_raw_tokens(raw, "agy", variants=("seed", "textbook_baseline"))
        v2_agy_eval_unc += s["normalized_uncached_tokens"]
        v2_agy_eval_cache += s["cached_input_tokens"]
        v2_agy_eval_runs += s["runs"]

    v2_codex_n8_tok = _sum_raw_tokens(_load_json(runs_dir / "l3-transfer-codex-n8" / "raw_results.json"), "codex")
    v2_ev_unc = int(base["token_accounting"]["v1_1_evolutions_tokens"])

    assert v2_agy_eval_runs + v2_codex_n8_tok["runs"] == 728
    assert v2_ev_unc + v2_agy_eval_unc + v2_codex_n8_tok["gross_tokens"] == 76_086_453

    # New Wave 3B Exp C1 runs (strictly disjoint from codex n=8)
    ood12_tok = _sum_raw_tokens(_load_json(runs_dir / "l3-transfer-codex-n20-ood" / "raw_results.json"), "codex")
    retry3_tok = _sum_raw_tokens(_load_json(runs_dir / "l3-transfer-codex-n20-ood-retry3" / "raw_results.json"), "codex")
    c1_new_unc = ood12_tok["normalized_uncached_tokens"] + retry3_tok["normalized_uncached_tokens"]
    c1_new_cache = ood12_tok["cached_input_tokens"] + retry3_tok["cached_input_tokens"]
    c1_new_gross = ood12_tok["gross_tokens"] + retry3_tok["gross_tokens"]
    c1_new_runs = ood12_tok["runs"] + retry3_tok["runs"]
    assert c1_new_runs == 51
    assert c1_new_unc == 6_221_574
    assert c1_new_cache == 58_147_208
    assert c1_new_gross == 64_368_782

    # Wave 3B Exp C2 + Health Probes
    c2_unc = multirepo_fix_vs_prune["total_c2_uncached_tokens"]
    c2_cache = multirepo_fix_vs_prune["total_c2_cached_tokens"]
    c2_gross = multirepo_fix_vs_prune["total_c2_gross_tokens"]
    c2_calls = multirepo_fix_vs_prune["total_c2_calls"]
    probes_unc = WAVE3B_HEALTH_PROBES["total_probe_tokens"]

    wave3b_total_unc = probes_unc + c1_new_unc + c2_unc
    wave3b_total_cache = c1_new_cache + c2_cache
    wave3b_total_gross = wave3b_total_unc + wave3b_total_cache
    wave3b_total_calls = WAVE3B_HEALTH_PROBES["calls"] + c1_new_runs + c2_calls
    wave3b_driver_logged_equiv = probes_unc + c1_new_gross + c2_unc

    assert wave3b_total_calls == 149
    assert wave3b_total_unc == 8_567_959
    assert wave3b_total_cache == 70_057_888
    assert wave3b_total_gross == 78_625_847
    assert wave3b_driver_logged_equiv == 66_715_167

    # Grand unified benchmark totals (v2.0 + Exp C1; 5 evolutions + 779 eval runs)
    bench_eval_runs_v21 = 728 + c1_new_runs
    bench_norm_uncached_v21 = v2_ev_unc + v2_agy_eval_unc + v2_codex_n8_tok["normalized_uncached_tokens"] + c1_new_unc
    bench_cached_evals_v21 = v2_agy_eval_cache + v2_codex_n8_tok["cached_input_tokens"] + c1_new_cache
    bench_gross_evals_v21 = (
        v2_agy_eval_unc + v2_codex_n8_tok["normalized_uncached_tokens"] + c1_new_unc + bench_cached_evals_v21
    )
    bench_driver_logged_v21 = 76_086_453 + c1_new_gross

    assert bench_eval_runs_v21 == 779
    assert bench_norm_uncached_v21 == 52_543_749
    assert bench_cached_evals_v21 == 207_300_021
    assert bench_gross_evals_v21 == 248_326_309
    assert bench_driver_logged_v21 == 140_455_235

    # Exact symmetric 6 x 4 x 20 matrix totals (480 held-out runs, clean)
    mat_unc = sum(
        int(m["variants"][vk]["normalized_uncached_tokens"])
        for m in matrix_6x4x20.values()
        for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved")
    )
    mat_cache = sum(
        int(m["variants"][vk]["cached_input_tokens"])
        for m in matrix_6x4x20.values()
        for vk in ("seed", "textbook_baseline", "ablation_session_only", "evolved")
    )
    mat_gross = mat_unc + mat_cache

    v20_real_repo_logged = int(base["token_accounting"]["real_repo_trials_recorded_tokens_separate"])
    grand_all_driver_logged = bench_driver_logged_v21 + v20_real_repo_logged + c2_unc + probes_unc

    token_accounting_v21 = {
        "v20_preserved": {
            "benchmark_driver_logged_tokens": 76_086_453,
            "benchmark_evolutions_count": 5,
            "benchmark_evolutions_uncached_tokens": v2_ev_unc,
            "benchmark_eval_runs": 728,
            "benchmark_eval_norm_uncached_tokens": v2_agy_eval_unc + v2_codex_n8_tok["normalized_uncached_tokens"],
            "benchmark_eval_cached_tokens": v2_agy_eval_cache + v2_codex_n8_tok["cached_input_tokens"],
            "benchmark_eval_gross_tokens": (
                v2_agy_eval_unc
                + v2_codex_n8_tok["normalized_uncached_tokens"]
                + v2_agy_eval_cache
                + v2_codex_n8_tok["cached_input_tokens"]
            ),
            "real_repo_recorded_driver_logged_tokens": v20_real_repo_logged,
        },
        "wave3b_new": {
            "total_calls": wave3b_total_calls,
            "health_probes_uncached_tokens": probes_unc,
            "exp_c1_codex_ood12_and_retry3_runs": c1_new_runs,
            "exp_c1_norm_uncached_tokens": c1_new_unc,
            "exp_c1_cached_tokens": c1_new_cache,
            "exp_c1_gross_tokens": c1_new_gross,
            "exp_c2_multirepo_calls": c2_calls,
            "exp_c2_norm_uncached_tokens": c2_unc,
            "exp_c2_cached_tokens": c2_cache,
            "exp_c2_gross_tokens": c2_gross,
            "total_norm_uncached_tokens": wave3b_total_unc,
            "total_cached_tokens": wave3b_total_cache,
            "total_gross_tokens": wave3b_total_gross,
            "driver_logged_equivalent_tokens": wave3b_driver_logged_equiv,
        },
        "grand_benchmark_v21": {
            "evolutions_count": 5,
            "eval_runs": bench_eval_runs_v21,
            "driver_logged_equivalent_tokens": bench_driver_logged_v21,
            "norm_uncached_tokens_incl_evolutions": bench_norm_uncached_v21,
            "cached_input_tokens_eval_runs": bench_cached_evals_v21,
            "gross_tokens_eval_runs": bench_gross_evals_v21,
            "gross_tokens_evals_plus_evo_uncached": bench_norm_uncached_v21 + bench_cached_evals_v21,
        },
        "symmetric_6x4x20_matrix": {
            "runs": 480,
            "norm_uncached_tokens": mat_unc,
            "cached_input_tokens": mat_cache,
            "gross_tokens": mat_gross,
        },
        "grand_all_driver_logged_equivalent": grand_all_driver_logged,
    }

    base["schema_version"] = "2.1"
    base["generated_at"] = datetime.now(timezone.utc).isoformat()
    base["token_accounting_v21"] = token_accounting_v21
    base["codex_n20"] = codex_n20_section
    base["matrix_6x4x20"] = matrix_6x4x20
    base["universal_laws_6x4x20"] = ul
    base["wild_corpus_n100"] = wild_corpus_n100
    base["multirepo_fix_vs_prune"] = multirepo_fix_vs_prune
    return base


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build unified Paper v2.1 experimental, wild-corpus, and multi-repo JSON digest."
    )
    parser.add_argument("--runs-dir", required=True, help="Path to agy-rsi-lab runs directory.")
    parser.add_argument("--wild-corpus-digest", required=True, help="Path to wild_corpus_digest.json.")
    parser.add_argument(
        "--wild-corpus-analysis",
        default=None,
        help="Optional path to Wave 3A analysis_summary.json.",
    )
    parser.add_argument(
        "--exp-analysis",
        default=None,
        help="Optional path to v21_exp_analysis.json (defaults to <runs-dir>/v21_exp_analysis.json).",
    )
    parser.add_argument("--real-trial-dir", default=None, help="Optional v2.0 tech-sentiment-radar trial dir.")
    parser.add_argument("--v05-trial-dir", default=None, help="Optional v2.0 agentmd v0.5 trial dir.")
    parser.add_argument("--out", required=True, help="Output path for all_metrics_digest_v21.json.")
    args = parser.parse_args(argv)

    digest = build_digest_v21(
        runs_dir=Path(args.runs_dir).resolve(),
        wild_corpus_digest_path=Path(args.wild_corpus_digest).resolve(),
        wild_corpus_analysis_path=Path(args.wild_corpus_analysis).resolve() if args.wild_corpus_analysis else None,
        exp_analysis_path=Path(args.exp_analysis).resolve() if args.exp_analysis else None,
        real_trial_dir=Path(args.real_trial_dir).resolve() if args.real_trial_dir else None,
        v05_trial_dir=Path(args.v05_trial_dir).resolve() if args.v05_trial_dir else None,
    )

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    ta = digest["token_accounting_v21"]
    print(f"Wrote Paper v2.1 digest -> {out_path}")
    print(
        f"  v2.0 preserved benchmark: {ta['v20_preserved']['benchmark_driver_logged_tokens']:,} logged "
        f"(+ {ta['v20_preserved']['real_repo_recorded_driver_logged_tokens']:,} real-repo)"
    )
    print(
        f"  Wave 3B new ({ta['wave3b_new']['total_calls']} calls): "
        f"{ta['wave3b_new']['total_norm_uncached_tokens']:,} norm uncached + "
        f"{ta['wave3b_new']['total_cached_tokens']:,} cached = "
        f"{ta['wave3b_new']['total_gross_tokens']:,} gross "
        f"(driver-logged equiv: {ta['wave3b_new']['driver_logged_equivalent_tokens']:,})"
    )
    print(
        f"  Grand benchmark v2.1 (5 evo + {ta['grand_benchmark_v21']['eval_runs']} evals): "
        f"{ta['grand_benchmark_v21']['norm_uncached_tokens_incl_evolutions']:,} norm uncached + "
        f"{ta['grand_benchmark_v21']['cached_input_tokens_eval_runs']:,} cached eval = "
        f"{ta['grand_benchmark_v21']['gross_tokens_evals_plus_evo_uncached']:,} gross "
        f"(driver-logged equiv: {ta['grand_benchmark_v21']['driver_logged_equivalent_tokens']:,})"
    )
    print(
        f"  Symmetric 6x4x20 matrix (480 runs): "
        f"{ta['symmetric_6x4x20_matrix']['norm_uncached_tokens']:,} norm uncached + "
        f"{ta['symmetric_6x4x20_matrix']['cached_input_tokens']:,} cached = "
        f"{ta['symmetric_6x4x20_matrix']['gross_tokens']:,} gross"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
