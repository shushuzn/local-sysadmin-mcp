#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deliverable packaging helper for ANSYS Workbench projects."""

from __future__ import annotations

import os
import zipfile
from typing import Annotated

from pydantic import Field


def package_fea_deliverables(
    source_dir: Annotated[str, Field(description="Absolute directory containing the Workbench project (.wbpj + _files), geometry and results.")],
    output_zip: Annotated[str, Field(description="Absolute path of the .zip file to create.")],
    include: Annotated[list[str] | None, Field(description="Optional explicit list of relative file/directory paths to include; by default every file under source_dir is included.")] = None,
) -> str:
    """Package Workbench source files (project, project_files, geometry, results) into one .zip and verify its integrity.

    Existing .zip files inside source_dir, temporary .lock/.tmp files and the
    output archive itself are skipped automatically.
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
    if include:
        for rel in include:
            full = os.path.join(src, rel)
            if not os.path.exists(full):
                raise FileNotFoundError(f"Included item not found: {full}")
            if os.path.isfile(full):
                files.append((full, os.path.relpath(full, src)))
            else:
                for root, _, names in os.walk(full):
                    for name in sorted(names):
                        fp = os.path.join(root, name)
                        files.append((fp, os.path.relpath(fp, src)))
    else:
        for root, dirs, names in os.walk(src):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for name in sorted(names):
                fp = os.path.join(root, name)
                if os.path.abspath(fp) == out:
                    continue
                if name.lower().endswith((".zip", ".lock", ".tmp")):
                    continue
                files.append((fp, os.path.relpath(fp, src)))

    if not files:
        raise ValueError(f"No files to package under: {src}")

    temp = out + ".tmp_zip"
    total_bytes = 0
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp, arcname in files:
            total_bytes += os.path.getsize(fp)
            zf.write(fp, arcname.replace("\\", "/"))

    with zipfile.ZipFile(temp, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            os.remove(temp)
            raise RuntimeError(f"Zip integrity check failed at member: {bad}")
        member_count = len(zf.infolist())
    os.replace(temp, out)

    return "\n".join([
        f"Archive created: {out}",
        f"Files packaged: {member_count}",
        f"Uncompressed total: {total_bytes} bytes",
        f"Archive size: {os.path.getsize(out)} bytes",
        "Zip integrity check: OK",
        "Top-level entries: " + ", ".join(sorted({rel.split(os.sep)[0] for _, rel in files})),
    ])
