"""
scripts/sync_gha_cache.py — Parity Audit & Artifact Sync Between GitHub Actions and Local Cache.

GitHub Actions `actions/cache` is internal to GitHub runners and cannot be pulled directly,
so this script mirrors the exact artifact layout uploaded by `.github/workflows/daily_pipeline.yml`
via `gh run download` into matching local paths.

Usage:
  python scripts/sync_gha_cache.py --status
  python scripts/sync_gha_cache.py --dry-run
  python scripts/sync_gha_cache.py --run-id <RUN_ID>
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ArtifactSyncSpec:
    artifact_name: str
    local_targets: Tuple[Tuple[str, str], ...]  # (relative_artifact_file_or_dir, local_rel_path)
    required_for_parity: bool = True
    note: str = ""


GHA_ARTIFACT_SPECS: Tuple[ArtifactSyncSpec, ...] = (
    ArtifactSyncSpec(
        artifact_name="db-SP500",
        local_targets=(("market_indicators.db", "market_indicators.db"),),
        note="Primary market indicators SQLite DB snapshot from SP500 job.",
    ),
    ArtifactSyncSpec(
        artifact_name="nextgen-base20-scores",
        local_targets=(
            ("nextgen_base20_scores.parquet", "data/shadow/nextgen_base20_scores.parquet"),
            ("nextgen_base20_meta.json", "data/shadow/nextgen_base20_meta.json"),
        ),
        note="Daily causal CatBoostRanker(base20) scores.",
    ),
    ArtifactSyncSpec(
        artifact_name="nextgen-shadow-allocation",
        local_targets=(
            ("benchmarks/nextgen_shadow_latest.json", "benchmarks/nextgen_shadow_latest.json"),
            ("data/shadow/nextgen_shadow.db", "data/shadow/nextgen_shadow.db"),
            ("data/shadow/nextgen_engine_scores.parquet", "data/shadow/nextgen_engine_scores.parquet"),
        ),
        note="6-book parallel Next-Gen SHADOW_ONLY ledger & engine scores.",
    ),
    ArtifactSyncSpec(
        artifact_name="novel-shadow-allocation",
        local_targets=(
            ("benchmarks/allocation_ablation/novel_plus_shadow_latest.json", "benchmarks/allocation_ablation/novel_plus_shadow_latest.json"),
            ("data/shadow/novel_allocation_shadow.db", "data/shadow/novel_allocation_shadow.db"),
        ),
        note="G5 forward 60-day NOVEL_ASSET_CLASS_PLUS shadow DB.",
    ),
    ArtifactSyncSpec(
        artifact_name="dart-insider-pit",
        local_targets=(("krx_insider_filings.parquet", "data/cache/dart_pit/krx_insider_filings.parquet"),),
        required_for_parity=False,
        note="Accumulated OpenDART elestock.json insider filings.",
    ),
    ArtifactSyncSpec(
        artifact_name="sec-form4-pit",
        local_targets=(
            ("data/cache/sec_pit/us_insider_filings.parquet", "data/cache/sec_pit/us_insider_filings.parquet"),
            ("benchmarks/p5_sec_form4_report.json", "benchmarks/p5_sec_form4_report.json"),
        ),
        required_for_parity=False,
        note="Accumulated SEC Form 4 insider filings.",
    ),
    ArtifactSyncSpec(
        artifact_name="filing-sentiment-pit",
        local_targets=(
            ("data/cache/filing_pit/filing_sentiment_cache.db", "data/cache/filing_pit/filing_sentiment_cache.db"),
            ("benchmarks/p5_filing_sentiment_report.json", "benchmarks/p5_filing_sentiment_report.json"),
        ),
        required_for_parity=False,
        note="Isolated filing NLP sentiment SQLite cache.",
    ),
    ArtifactSyncSpec(
        artifact_name="krx-investor-flow",
        local_targets=(
            ("data/cache/krx_flow/krx_investor_flows.parquet", "data/cache/krx_flow/krx_investor_flows.parquet"),
            ("benchmarks/krx_flow_collect_report.json", "benchmarks/krx_flow_collect_report.json"),
        ),
        required_for_parity=False,
        note="Accumulated pykrx foreign/institutional flow parquet.",
    ),
)

LOCAL_ONLY_RESEARCH_CACHES: Tuple[str, ...] = (
    "data/cache/nextgen_exp1_oos.parquet",
    "data/cache/historical_30yr/sp500_panel.parquet",
    "data/cache/historical_30yr/macro_extended_series.parquet",
    "data/cache/historical_30yr/krw_cd91_fred.parquet",
    "data/cache/historical_30yr/kospi_panel.parquet",
    "stock_prices.db",
)


def audit_local_cache_parity(repo_root: Path = ROOT) -> Dict[str, object]:
    """Inspect local files corresponding to GHA artifacts and research-only caches."""
    gha_items: List[Dict[str, object]] = []
    missing_required: List[str] = []
    missing_optional: List[str] = []

    for spec in GHA_ARTIFACT_SPECS:
        for _, local_rel in spec.local_targets:
            fp = repo_root / local_rel
            exists = fp.exists()
            size = int(fp.stat().st_size) if exists else 0
            mtime = (
                datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                if exists
                else None
            )
            gha_items.append({
                "artifact": spec.artifact_name,
                "local_path": local_rel,
                "exists": exists,
                "size_bytes": size,
                "mtime_utc": mtime,
                "required": spec.required_for_parity,
            })
            if not exists or size == 0:
                if spec.required_for_parity:
                    missing_required.append(local_rel)
                else:
                    missing_optional.append(local_rel)

    local_research: List[Dict[str, object]] = []
    for rel in LOCAL_ONLY_RESEARCH_CACHES:
        fp = repo_root / rel
        exists = fp.exists()
        size = int(fp.stat().st_size) if exists else 0
        local_research.append({
            "local_path": rel,
            "exists": exists,
            "size_bytes": size,
            "warning": "EMPTY_OR_STUB_DB" if (rel.endswith(".db") and exists and size < 65_536) else None,
        })

    return {
        "gh_cli_available": shutil.which("gh") is not None,
        "gha_artifacts": gha_items,
        "missing_required_for_gha_parity": missing_required,
        "missing_optional_for_gha_parity": missing_optional,
        "local_research_caches": local_research,
        "parity_ready": len(missing_required) == 0,
    }


def _resolve_latest_run_id(workflow: str = "daily_pipeline.yml") -> Optional[str]:
    proc = subprocess.run(
        ["gh", "run", "list", "--workflow", workflow, "--status", "success", "--limit", "1", "--json", "databaseId"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        rows = json.loads(proc.stdout)
        if rows and isinstance(rows, list) and rows[0].get("databaseId"):
            return str(rows[0]["databaseId"])
    except Exception:
        return None
    return None


def _copy_artifact_file(dl_dir: Path, rel_src: str, dest: Path) -> bool:
    candidate = dl_dir / rel_src
    if not candidate.exists():
        # actions/upload-artifact flattens single-root common prefixes
        alt = dl_dir / Path(rel_src).name
        if alt.exists():
            candidate = alt
        else:
            matches = list(dl_dir.rglob(Path(rel_src).name))
            if not matches:
                return False
            candidate = matches[0]
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(candidate, dest)
    return True


def sync_gha_artifacts(
    *,
    run_id: Optional[str] = None,
    workflow: str = "daily_pipeline.yml",
    repo_root: Path = ROOT,
    dry_run: bool = False,
) -> Dict[str, object]:
    if shutil.which("gh") is None:
        return {
            "status": "UNAVAILABLE_NO_GH_CLI",
            "downloaded": [],
            "skipped": [s.artifact_name for s in GHA_ARTIFACT_SPECS],
            "note": "Install GitHub CLI (`gh`) and run `gh auth login`, then re-run this script.",
        }
    eff_run_id = run_id or _resolve_latest_run_id(workflow)
    if not eff_run_id:
        return {
            "status": "UNAVAILABLE_NO_SUCCESSFUL_RUN",
            "downloaded": [],
            "skipped": [s.artifact_name for s in GHA_ARTIFACT_SPECS],
        }
    if dry_run:
        return {
            "status": "DRY_RUN",
            "run_id": eff_run_id,
            "artifacts_planned": [s.artifact_name for s in GHA_ARTIFACT_SPECS],
        }

    downloaded: List[str] = []
    skipped: List[str] = []
    with tempfile.TemporaryDirectory(prefix="gha_sync_") as tmp:
        tmp_path = Path(tmp)
        for spec in GHA_ARTIFACT_SPECS:
            art_dir = tmp_path / spec.artifact_name
            art_dir.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                ["gh", "run", "download", eff_run_id, "-n", spec.artifact_name, "-D", str(art_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                skipped.append(spec.artifact_name)
                continue
            copied_any = False
            for src_rel, dst_rel in spec.local_targets:
                if _copy_artifact_file(art_dir, src_rel, repo_root / dst_rel):
                    copied_any = True
            if copied_any:
                downloaded.append(spec.artifact_name)
            else:
                skipped.append(spec.artifact_name)
    return {
        "status": "OK" if downloaded else "EMPTY_DOWNLOAD",
        "run_id": eff_run_id,
        "downloaded": downloaded,
        "skipped": skipped,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit & sync GitHub Actions artifacts to local cache layout")
    parser.add_argument("--status", action="store_true", help="Print local vs GHA parity audit JSON only")
    parser.add_argument("--dry-run", action="store_true", help="Show planned downloads without writing files")
    parser.add_argument("--run-id", default=None, help="Specific GHA workflow run ID (defaults to latest success)")
    parser.add_argument("--workflow", default="daily_pipeline.yml")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(audit_local_cache_parity(ROOT), indent=2, ensure_ascii=False))
        return 0
    res = sync_gha_artifacts(run_id=args.run_id, workflow=args.workflow, repo_root=ROOT, dry_run=args.dry_run)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
