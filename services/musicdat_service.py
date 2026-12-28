"""Pure-Python MUSICDAT folder scanner and batch exporter for Casio CT-X keyboards."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from constants.constants import CTX_700_800
from services.ac7_service import (
    Ac7Report,
    abbreviate_rhythm_name,
    adapt_variations_for_2var,
    edit_ac7_metadata,
    inspect_ac7,
    load_ac7,
    remap_ac7_tones,
    sanitize_fat_filename,
    save_ac7,
)
from services.ctx_tables import MAX_AC7_BYTES, get_model_spec
from services.rbk_service import RbkBankModel, load_rbk

STY_EXTENSIONS = {".sty", ".prs", ".bcs", ".pcs"}


@dataclass
class MusicdatEntry:
    path: str
    filename: str
    kind: str               # "AC7", "RBK", or "STY"
    size_bytes: int
    element_count: int = 0
    tempo_bpm: int = 0
    internal_name: str = ""
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None
    ac7_report: Optional[Ac7Report] = None
    rbk_model: Optional[RbkBankModel] = None
    sty_info: Optional[dict] = None


@dataclass
class MusicdatScanReport:
    folder: str
    target_model: str
    entries: List[MusicdatEntry] = field(default_factory=list)
    ac7_count: int = 0
    rbk_count: int = 0
    sty_count: int = 0
    warnings: List[str] = field(default_factory=list)


@dataclass
class BatchExportReport:
    dest_folder: str
    exported_files: List[str] = field(default_factory=list)
    remapped_tones_count: int = 0
    errors: List[str] = field(default_factory=list)


def scan_musicdat_folder(
    folder_path: str | Path,
    target_model: str = CTX_700_800,
    include_subfolders: bool = False,
    include_sty: bool = False,
) -> MusicdatScanReport:
    folder = Path(folder_path)
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")

    spec = get_model_spec(target_model)
    report = MusicdatScanReport(folder=str(folder), target_model=target_model)

    iterator = folder.rglob("*") if include_subfolders else folder.iterdir()
    paths = sorted(
        (x for x in iterator if x.is_file()),
        key=lambda x: str(x.relative_to(folder)).lower(),
    )

    for p in paths:
        rel_name = str(p.relative_to(folder)) if include_subfolders else p.name
        ext = p.suffix.lower()
        if ext == ".ac7":
            report.ac7_count += 1
            try:
                rep = inspect_ac7(p, target_model=target_model)
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="AC7",
                    size_bytes=rep.size_bytes,
                    element_count=rep.element_count,
                    tempo_bpm=rep.tempo_bpm,
                    internal_name=rep.internal_name,
                    warnings=list(rep.warnings),
                    ac7_report=rep,
                ))
            except Exception as exc:
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="AC7",
                    size_bytes=p.stat().st_size,
                    error=str(exc),
                    warnings=[f"Failed to parse AC7: {exc}"],
                ))
        elif ext == ".rbk":
            report.rbk_count += 1
            try:
                rbk = load_rbk(p)
                rbk_warnings = []
                if rbk.bank_size != spec["rbk_bank_size"]:
                    rbk_warnings.append(
                        f"Bank size {rbk.bank_size} ({rbk.keyboard}) differs from {target_model} ({spec['rbk_bank_size']})."
                    )
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="RBK",
                    size_bytes=p.stat().st_size,
                    internal_name=rbk.keyboard,
                    warnings=rbk_warnings,
                    rbk_model=rbk,
                ))
            except Exception as exc:
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="RBK",
                    size_bytes=p.stat().st_size,
                    error=str(exc),
                    warnings=[f"Failed to parse RBK: {exc}"],
                ))
        elif include_sty and ext in STY_EXTENSIONS:
            report.sty_count += 1
            try:
                from services import sty_converter_service
                info = sty_converter_service.inspect_yamaha_style(p)
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="STY",
                    size_bytes=p.stat().st_size,
                    element_count=len(info["sections"]),
                    tempo_bpm=round(info["tempo_bpm"]),
                    internal_name=abbreviate_rhythm_name(p.stem, max_len=spec["display_name_len"]),
                    warnings=list(info["warnings"]),
                    sty_info=info,
                ))
            except Exception as exc:
                report.entries.append(MusicdatEntry(
                    path=str(p),
                    filename=rel_name,
                    kind="STY",
                    size_bytes=p.stat().st_size,
                    error=str(exc),
                    warnings=[f"Failed to parse STY: {exc}"],
                ))

    limit = spec["user_rhythms"]
    if report.ac7_count > limit:
        report.warnings.append(
            f"Folder has {report.ac7_count} AC7 files; {target_model} holds up to {limit} User Rhythms in internal memory at once."
        )
    return report


def export_musicdat_batch(
    selected_ac7_paths: Sequence[str | Path],
    dest_folder: str | Path,
    target_model: str = CTX_700_800,
    remap_tones: bool = True,
    clean_names: bool = True,
    variation_pair: str = "v1_v2",
    overrides: Optional[Dict[str, list]] = None,
) -> BatchExportReport:
    dest = Path(dest_folder)
    dest.mkdir(parents=True, exist_ok=True)
    spec = get_model_spec(target_model)
    report = BatchExportReport(dest_folder=str(dest))

    for src in selected_ac7_paths:
        src_path = Path(src)
        try:
            a, filename, _raw = load_ac7(src_path)
            if variation_pair != "v1_v2" and len(a.elements) >= 12:
                a = adapt_variations_for_2var(a, pair=variation_pair)
            if remap_tones:
                changes = remap_ac7_tones(a, target_model=target_model, overrides=overrides)
                report.remapped_tones_count += len(changes)
            if clean_names:
                out_name = sanitize_fat_filename(filename)
                if len(a.name) > spec["display_name_len"]:
                    edit_ac7_metadata(a, name=a.name, max_name_len=spec["display_name_len"])
            else:
                out_name = filename
            out_path = dest / out_name
            # Guard against silent overwrite of source file
            if out_path.resolve() == src_path.resolve():
                report.errors.append(f"Skipped '{filename}': destination matches source file.")
                continue
            save_ac7(a, out_path)
            # Re-verify written output
            check = inspect_ac7(out_path, target_model=target_model)
            if check.size_bytes > MAX_AC7_BYTES:
                report.errors.append(f"'{out_name}' exceeds 64 KB ({check.size_bytes} bytes).")
            report.exported_files.append(str(out_path))
        except Exception as exc:
            report.errors.append(f"{src_path.name}: {exc}")

    return report
