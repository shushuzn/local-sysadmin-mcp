#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deliverable packaging and submission checks for ANSYS Workbench projects."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from typing import Annotated

from pydantic import Field

# Files that must never be delivered: Workbench session locks / journals,
# Office lock files and in-progress temp files.
_JUNK_BASENAMES = {".lock", "journal2.wbjn", "journal2_crashed.wbjn"}
_JUNK_SUFFIXES = (".tmp", ".tmp_zip", ".tmp_highlight", ".lock")
_STUDENT_RE = re.compile(r"^(?P<sid>\d{12})-(?P<name>[^-]+)-实验(?P<exp>\d+)")
_ID_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")


def _is_junk(name: str) -> bool:
    base = os.path.basename(name).lower()
    return (
        base in _JUNK_BASENAMES
        or base.startswith("~$")
        or base.endswith(_JUNK_SUFFIXES)
        or base.startswith(".~lock")
    )


def _is_skipped_dir(name: str) -> bool:
    """Workbench backup/scratch directories that must stay out of deliverables."""
    return name.endswith(".backup") or name == "_ProjectScratch"


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _external_refs_in_text(text: str) -> list[str]:
    from fea_audit import external_reference_issues

    return external_reference_issues(text)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def package_fea_deliverables(
    source_dir: Annotated[str, Field(description="Absolute directory containing the Workbench project (.wbpj + _files), geometry and results.")],
    output_zip: Annotated[str, Field(description="Absolute path of the .zip file to create.")],
    include: Annotated[list[str] | None, Field(description="Optional explicit list of relative file/directory paths to include; by default every file under source_dir is included.")] = None,
) -> str:
    """Package Workbench source files into one .zip, skipping lock/session junk, then verify CRC and bytes.

    Automatically skipped (and reported): existing .zip archives, .lock files,
    session_files/journal2.wbjn, ~$ Office locks and *.tmp files. After writing,
    every archive member is re-read and its SHA-256 compared with the source
    file so the archive is proven byte-identical to the delivered folder.
    """
    src = os.path.abspath(source_dir)
    if not os.path.isdir(src):
        raise FileNotFoundError(f"Source directory not found: {src}")
    out = os.path.abspath(output_zip)
    if os.path.isdir(out):
        raise ValueError("output_zip must be a file path, not a directory")
    out_dir = os.path.dirname(out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    files: list[tuple[str, str]] = []
    skipped: list[str] = []
    skipped_dirs: list[str] = []
    if include:
        for rel in include:
            full = os.path.join(src, rel)
            if not os.path.exists(full):
                raise FileNotFoundError(f"Included item not found: {full}")
            if os.path.isfile(full):
                if _is_junk(full):
                    skipped.append(rel.replace("\\", "/"))
                else:
                    files.append((full, os.path.relpath(full, src)))
            else:
                for root, dirs, names in os.walk(full):
                    keep = []
                    for d in dirs:
                        if d in (".git", "__pycache__"):
                            continue
                        if _is_skipped_dir(d):
                            skipped_dirs.append(os.path.relpath(os.path.join(root, d), src).replace("\\", "/"))
                            continue
                        keep.append(d)
                    dirs[:] = keep
                    for name in sorted(names):
                        fp = os.path.join(root, name)
                        relp = os.path.relpath(fp, src).replace("\\", "/")
                        if _is_junk(fp) or os.path.abspath(fp) == out:
                            skipped.append(relp)
                        else:
                            files.append((fp, relp))
    else:
        for root, dirs, names in os.walk(src):
            keep = []
            for d in dirs:
                if d in (".git", "__pycache__"):
                    continue
                if _is_skipped_dir(d):
                    skipped_dirs.append(os.path.relpath(os.path.join(root, d), src).replace("\\", "/"))
                    continue
                keep.append(d)
            dirs[:] = keep
            for name in sorted(names):
                fp = os.path.join(root, name)
                relp = os.path.relpath(fp, src).replace("\\", "/")
                if os.path.abspath(fp) == out:
                    continue
                if name.lower().endswith(".zip") or _is_junk(fp):
                    skipped.append(relp)
                    continue
                files.append((fp, relp))

    if not files:
        raise ValueError(f"No files to package under: {src}")

    temp = out + ".tmp_zip"
    total_bytes = 0
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp, arcname in files:
            total_bytes += os.path.getsize(fp)
            zf.write(fp, arcname)

    # CRC + byte-for-byte verification of every member
    with zipfile.ZipFile(temp, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            os.remove(temp)
            raise RuntimeError(f"Zip integrity check failed at member: {bad}")
        members = {i.filename: i for i in zf.infolist()}
        mismatched = []
        expected = {arcname.replace("\\", "/") for _, arcname in files}
        if len(expected) != len(files):
            mismatched.append("duplicate archive member names among selected files")
        for fp, arcname in files:
            arc = arcname.replace("\\", "/")
            if arc not in members:
                mismatched.append(f"missing member {arc}")
                continue
            digest = hashlib.sha256(zf.read(arc)).hexdigest()
            if digest != _sha256_file(fp):
                mismatched.append(f"content mismatch {arc}")
        extras = sorted(set(members) - expected)
        if extras:
            mismatched.append("unexpected extra member(s): " + ", ".join(extras[:5]))
        if mismatched:
            os.remove(temp)
            raise RuntimeError("Archive verification failed: " + "; ".join(mismatched[:10]))
        member_count = len(members)
    os.replace(temp, out)

    lines = [
        f"Archive created: {out}",
        f"Files packaged: {member_count}",
        f"Uncompressed total: {total_bytes} bytes",
        f"Archive size: {os.path.getsize(out)} bytes",
        "Zip integrity check: OK",
        "Member SHA-256 vs source: all match",
        "Top-level entries: " + ", ".join(sorted({rel.split(os.sep)[0].split("/")[0] for _, rel in files})),
    ]
    if skipped:
        lines.append("Skipped junk/archives: " + ", ".join(skipped))
    if skipped_dirs:
        lines.append("Skipped backup/scratch directories: " + ", ".join(skipped_dirs))
    if any(re.search(r"\.lock$|journal2(_crashed)?\.wbjn$", s) for s in skipped):
        lines.append("Note: stale .lock / journal2.wbjn / journal2_crashed.wbjn were excluded from the archive.")
    return "\n".join(lines)


def _decode_wbpj(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").lstrip("\ufeff")


def _check_wbpj(
    wbpj_name: str,
    wbpj_text: str,
    entry_exists,
    top_sid: str | None,
    critical: list[str],
    warnings: list[str],
) -> dict[str, object]:
    info: dict[str, object] = {}
    display = re.findall(r'"DisplayText"\s*:\s*"([^"]+)"', wbpj_text)
    project_display = next((d for d in display if d.lower().endswith(".wbpj")), None)
    info["display"] = project_display
    if project_display and project_display != wbpj_name:
        critical.append(
            f"wbpj internal DisplayText '{project_display}' differs from file name '{wbpj_name}' "
            "(stale internal project name after rename; update DisplayText or re-save the project under its final name)"
        )
    # Portable paths: flag embedded absolute paths only when they point at deliverable files
    abs_paths = sorted({
        m for m in re.findall(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/][^",\r\n<>]+', wbpj_text)
        if re.search(r"\.(wbpj|scdoc|agdb|mechdb|docx|xlsx|rst)\b", m, re.I)
    })
    if abs_paths:
        warnings.append(f"wbpj embeds absolute file path(s): {abs_paths[:3]}")

    # Relative file references $(ProjectName)_files\...
    refs = sorted(set(re.findall(r'\$\(ProjectName\)_files(?:\\[^",\s]+)+', wbpj_text)))
    stem = os.path.splitext(wbpj_name)[0]
    missing = []
    for ref in refs:
        rel = ref.replace("$(ProjectName)", stem).replace("\\", "/")
        if not entry_exists(rel):
            missing.append(rel)
    info["refs"] = len(refs)
    info["missing_refs"] = missing
    if missing:
        critical.append(
            "wbpj references files missing from the submission: " + ", ".join(missing[:6])
        )

    # Foreign student id residue (e.g. project renamed without re-saving)
    ids_in_text = set(_ID_RE.findall(wbpj_text))
    foreign_ids = sorted(i for i in ids_in_text if top_sid and i != top_sid)
    if foreign_ids:
        warnings.append(
            f"wbpj still contains other student ID(s) {foreign_ids}; project may belong to another student"
        )
    return info


def check_fea_submission(
    path: Annotated[str, Field(description="Absolute path of a submission folder or .zip archive to audit before delivery.")],
    require_report: Annotated[bool, Field(description="Require a .docx experiment report inside the submission.")] = True,
    experiment_no: Annotated[int | None, Field(description="Expected experiment number N in the naming rule '学号-姓名-实验N' (e.g. 2). Omit to accept any N.")] = None,
    figure_manifest: Annotated[str | None, Field(description="Optional figures_manifest.json to validate: every view figure must be a real window screen capture; exported view images are rejected.")] = None,
    required_figures: Annotated[list[str] | None, Field(description="Required figure keys when validating a manifest (e.g. ['geom','total','dir','stress']); default all recorded keys.")] = None,
    required_geometry_pattern: Annotated[str | None, Field(description="Optional filename glob (e.g. '*-几何结构.scdoc') that a geometry .scdoc inside the submission must match; when given, no match is critical.")] = None,
) -> str:
    """Audit a submission folder or .zip: naming, required deliverables, stale .lock /
    journal2.wbjn junk, wbpj file references, foreign student-ID residue and figure
    provenance (screen captures only; exported view images fail the audit).

    The expected experiment number is configurable via experiment_no instead of
    being hard-coded to 2. Reports Critical issues (must fix) and Warnings
    (format/completeness), then a PASS / ISSUES FOUND conclusion. Read-only.
    """
    if experiment_no is not None and int(experiment_no) < 1:
        raise ValueError("experiment_no must be a positive integer")
    exp_no = int(experiment_no) if experiment_no is not None else None
    p = os.path.abspath(path)
    if not os.path.exists(p):
        raise FileNotFoundError(f"Submission not found: {p}")

    critical: list[str] = []
    warnings: list[str] = []
    lines: list[str] = []

    entries: dict[str, bytes | None] = {}  # arcname -> bytes for small text files, None otherwise
    entry_sizes: dict[str, int] = {}

    if os.path.isdir(p):
        kind = "folder"
        top = os.path.basename(p.rstrip("\\/"))
        for root, dirs, names in os.walk(p):
            dirs[:] = [d for d in dirs if d not in (".git",)]
            for name in names:
                fp = os.path.join(root, name)
                rel = os.path.relpath(fp, p).replace("\\", "/")
                entries[rel] = None
                entry_sizes[rel] = os.path.getsize(fp)
        def read_entry(rel: str) -> bytes:
            return open(os.path.join(p, rel), "rb").read()
    elif zipfile.is_zipfile(p):
        kind = "zip"
        with zipfile.ZipFile(p) as zf:
            bad = zf.testzip()
            if bad is not None:
                critical.append(f"zip CRC error at member: {bad}")
            names = [i.filename for i in zf.infolist() if not i.is_dir()]
            top_set = {n.replace("\\", "/").split("/")[0] for n in names}
            if len(top_set) == 1 and all("/" in n.replace("\\", "/") for n in names):
                top = next(iter(top_set))
                prefix = top + "/"
            else:
                top = None
                prefix = ""
                warnings.append(
                    "zip has no single top-level submission folder (files sit at archive root or several roots)"
                )
            for n in names:
                norm = n.replace("\\", "/")
                rel = norm[len(prefix):] if prefix and norm.startswith(prefix) else norm
                entries[rel] = None
                info = zf.getinfo(n)
                entry_sizes[rel] = info.file_size
                low = os.path.basename(rel).lower()
                if rel.lower().endswith(".wbpj") or (
                    info.file_size <= 5 * 1024 * 1024
                    and (low.endswith((".wbpj", ".wbdp", ".engd")) or low == "engineeringdata.xml")
                ):
                    entries[rel] = zf.read(n)
            def read_entry(rel: str) -> bytes:
                data = entries.get(rel)
                if data is None:
                    raise KeyError(rel)
                return data
        lines.append(f"Archive: {p} ({len(entries)} files, {os.path.getsize(p)} bytes, CRC OK)")
    else:
        raise ValueError(f"Not a folder or zip archive: {p}")

    if kind == "folder":
        lines.append(f"Folder: {p} ({len(entries)} files)")

    # ---- top-level folder naming ----
    top_match = _STUDENT_RE.match(top) if top else None
    top_sid = top_match.group("sid") if top_match else None
    exp_expected = exp_no if exp_no is not None else 2
    if not top:
        critical.append("top-level folder name missing (cannot verify naming)")
    elif not top_match:
        critical.append(
            f"top-level name '{top}' does not follow '学号-姓名-实验{exp_expected}' "
            "(e.g. 000000000000-示例姓名-实验2)"
        )
    elif exp_no is not None and int(top_match.group("exp")) != exp_no:
        critical.append(
            f"top-level name '{top}' is experiment {top_match.group('exp')}, expected 实验{exp_no}"
        )
        top_match = None
    lines.append(f"Top-level name: {top!r} -> {'OK' if top_match else 'NON-CONFORMING'}")

    # ---- junk entries ----
    stale_dirs = sorted({
        part for rel in entries for part in rel.split("/")
        if part.endswith(".backup") or part == "_ProjectScratch"
    })
    if stale_dirs:
        critical.append(
            "stale Workbench backup/scratch directory present: " + ", ".join(stale_dirs[:3])
            + " (invalid backup directory; move it out of the project folder before delivery - "
              "solving may also prompt to replace file.rst)"
        )

    junk = sorted(rel for rel in entries if _is_junk(rel))
    if junk:
        lock_like = [j for j in junk if j.lower().endswith(".lock")]
        journal_like = [j for j in junk if j.lower().endswith(("journal2.wbjn", "journal2_crashed.wbjn"))]
        if lock_like:
            critical.append(
                "stale Workbench lock file(s) present: " + ", ".join(lock_like[:3])
                + " (close Workbench first, then remove the leftover lock and repackage; "
                  "never delete .lock while the project is open)"
            )
        if journal_like:
            critical.append(
                "session journal present: " + ", ".join(journal_like[:3])
                + " (stale session state / crash recovery prompt; remove before delivery)"
            )
        rest = [j for j in junk if j not in lock_like and j not in journal_like]
        if rest:
            warnings.append("temp/lock junk present: " + ", ".join(rest[:5]))

    # ---- external file / material source references (project must be self-contained) ----
    ref_files = sorted(
        rel for rel in entries
        if os.path.basename(rel).lower().endswith((".wbpj", ".wbdp", ".engd"))
        or os.path.basename(rel).lower() == "engineeringdata.xml"
    )
    for rel in ref_files:
        if entry_sizes.get(rel, 0) > 5 * 1024 * 1024:
            continue
        try:
            data = entries.get(rel)
            if data is None:
                data = read_entry(rel)
        except Exception:
            continue
        for ref in _external_refs_in_text(_decode_text(data)):
            critical.append(f"external file/material reference in {rel}: {ref}")

    # ---- deliverables ----
    wbpjs = sorted(rel for rel in entries if rel.lower().endswith(".wbpj"))
    docxs = sorted(rel for rel in entries if rel.lower().endswith(".docx") and not os.path.basename(rel).startswith("~$"))
    scdocs = sorted(rel for rel in entries if rel.lower().endswith(".scdoc"))
    zips = sorted(rel for rel in entries if rel.lower().endswith(".zip"))

    if len(wbpjs) != 1:
        critical.append(f"expected exactly one .wbpj project, found {len(wbpjs)}: {wbpjs}")
    if not docxs and require_report:
        critical.append("no .docx experiment report found in the submission")
    if required_geometry_pattern:
        import fnmatch
        matched = [
            s for s in scdocs
            if fnmatch.fnmatch(os.path.basename(s), required_geometry_pattern) or fnmatch.fnmatch(s, required_geometry_pattern)
        ]
        if not matched:
            critical.append(
                f"required geometry file matching '{required_geometry_pattern}' is missing "
                "(save the geometry separately with the required name)"
            )
    elif not scdocs:
        warnings.append("no external geometry .scdoc found")

    if wbpjs:
        wname = os.path.basename(wbpjs[0])
        wdir = os.path.dirname(wbpjs[0])
        stem = os.path.splitext(wname)[0]
        if top_match:
            base_ok = top is not None and (wname.startswith(top + "-") or wname.startswith(top))
            if not base_ok:
                warnings.append(
                    f"project file name '{wname}' does not start with the submission prefix '{top}'"
                )
            elif not re.match(r"^\d{12}-[^-]+-实验\d+-", wname):
                warnings.append(
                    f"project file name '{wname}' should use hyphens: "
                    f"'学号-姓名-实验{exp_expected}-有限元模拟.wbpj'"
                )
        files_dir = (wdir + "/" if wdir else "") + stem + "_files"
        has_files = any(rel.startswith(files_dir + "/") for rel in entries)
        if not has_files:
            critical.append(f"project '{wname}' has no matching '{stem}_files/' directory")
        else:
            n_files = sum(1 for rel in entries if rel.startswith(files_dir + "/"))
            lines.append(f"Project: {wbpjs[0]} -> companion _files entries: {n_files}")
        try:
            wtext = _decode_wbpj(read_entry(wbpjs[0]))
            info = _check_wbpj(wname, wtext, lambda rel: rel in entries, top_sid, critical, warnings)
            lines.append(
                f"Project internal display name: {info.get('display')!r}; "
                f"relative file references: {info.get('refs')} (missing: {len(info.get('missing_refs') or [])})"
            )
        except Exception as exc:  # pragma: no cover - defensive
            critical.append(f"cannot parse project file {wname}: {exc}")

        # foreign student IDs inside companion _files paths
        if top_sid:
            for rel in entries:
                if rel.startswith(files_dir + "/"):
                    ids = set(_ID_RE.findall(os.path.basename(rel)))
                    if ids and top_sid not in ids:
                        warnings.append(f"file under _files carries another student's ID: {rel}")
                        break

    for d in docxs:
        bn = os.path.basename(d)
        if top_match and top is not None and not bn.startswith(top):
            warnings.append(f"report file name '{bn}' does not start with the submission prefix '{top}'")
        lines.append(f"Report: {d} ({entry_sizes[d]} bytes)")
    if scdocs:
        lines.append("Geometry scdoc: " + ", ".join(scdocs[:3]))
    if zips:
        lines.append("Nested zip archives present: " + ", ".join(zips[:3]))

    # ---- result rst size / presence ----
    rsts = sorted(rel for rel in entries if os.path.basename(rel).lower() == "file.rst")
    if not rsts and docxs:
        warnings.append(
            "no file.rst result file found: opening the project will show no contours until it is re-solved "
            "(if omitted from the zip only to reduce size, keep it in the delivered folder)"
        )
    for rel in rsts:
        mb = entry_sizes[rel] / 1048576.0
        if mb >= 100.0:
            warnings.append(
                f"{rel} is {mb:.1f} MB (one result set is saved per converged substep); "
                "do not re-run the solve to shrink it: keep it out of the zip or lower the saved result sets"
            )

    # ---- figure provenance gate ----
    fm = figure_manifest
    if fm is None and kind == "folder":
        candidate = os.path.join(p, "figures_manifest.json")
        if os.path.isfile(candidate):
            fm = candidate
    if fm:
        from figure_gate import audit_figure_manifest, format_audit

        okf, ferrs, fstats = audit_figure_manifest(fm, required_keys=required_figures)
        lines.append(format_audit(okf, ferrs, fstats, fm))
        if not okf:
            critical.extend(f"figure gate: {e}" for e in ferrs)

    total = sum(entry_sizes.values())
    lines.append(f"Total files: {len(entries)}, uncompressed {total} bytes")

    if critical:
        lines.append(f"Critical issues ({len(critical)}):")
        lines += [f" - {c}" for c in critical]
    if warnings:
        lines.append(f"Warnings ({len(warnings)}):")
        lines += [f" - {w}" for w in warnings]
    lines.append("Conclusion: " + ("ISSUES FOUND - fix critical issues before delivery" if critical else "PASS"))
    return "\n".join(lines)
