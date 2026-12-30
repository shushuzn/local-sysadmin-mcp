#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Figure provenance gate: real window screen captures only, exported view images rejected.

Why this module exists (Experiment 2 / Experiment 3 failure modes):
  * A report figure that shows a software view (geometry, contour, probe ...) must be a
    real screen capture of the application window (CopyFromScreen / PrintWindow). Images
    exported from the software (for example ExtAPI.Graphics.ExportImage) are prohibited.
  * A capture set must cover every required key (geometry included); leaving the geometry
    figure as an old exported image is a violation.
  * Screen captures must be full-window sized and byte-wise unique: when the display time
    was not switched, all result captures are identical images.
  * Only explicitly allowed plot keys (e.g. the force-displacement curve drawn from data)
    may be generated plots instead of screen captures.

Workflow:
  1. build_capture_script(shots, out_dir) -> capture_screens.py (run inside the isolated
     computer-use session of ANSYS Mechanical; it never calls ExportImage and always does
     DisplayTime -> EvaluateAllResults -> Activate -> pump -> CopyFromScreen).
  2. finalize_figures(raw_dir, out_dir, specs, crop_height) crops window captures and
     writes figures_manifest.json with sha256 / width / height / method / view.
  3. audit_figure_manifest(...) verifies the manifest; report builders and the submission
     audit call require_valid_figures(...) so non-conforming figures never enter a report.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Annotated, Any

from PIL import Image
from pydantic import Field

# method strings (normalised: lowercase, non-alphanumeric removed)
SCREEN_CAPTURE_METHODS = frozenset({
    "screencapture", "screenshot", "copyfromscreen", "printwindow",
    "osscreenshot", "win32screenshot",
})
PLOT_METHODS = frozenset({"plot", "chart", "dataplot", "matplotlib", "excel", "excelchart"})
DEFAULT_PLOT_KEYS = frozenset({
    "curve", "load_disp", "load_disp_curve", "load_displacement_curve",
    "force_disp_curve", "force_displacement_curve",
})
# Substrings (normalised) that betray an exported software view image.
FORBIDDEN_MARKERS = (
    "exportimage", "export_image", "extapigraphics", "graphicsexport",
    "viewexport", "view_export", "imageexport", "exportedview",
    "导出图", "视图导出", "图形导出",
)
DEFAULT_MIN_WIDTH = 1000
DEFAULT_MIN_HEIGHT = 400


class FigureGateError(ValueError):
    """Raised when the figure manifest does not satisfy the screen-capture policy."""


def _norm(value: object) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value).lower())


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_manifest(manifest_path: str) -> dict[str, Any]:
    mp = os.path.abspath(manifest_path)
    if not os.path.isfile(mp):
        raise FigureGateError(f"figure manifest not found: {mp}")
    try:
        with open(mp, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        raise FigureGateError(f"figure manifest is not valid JSON: {mp}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("figures"), list):
        raise FigureGateError(f"figure manifest must be an object with a 'figures' list: {mp}")
    return data


def _entry_path(base_dir: str, raw: dict[str, Any]) -> str | None:
    fname = raw.get("file") or raw.get("path")
    if not fname:
        return None
    fname = str(fname)
    if os.path.isabs(fname):
        return os.path.abspath(fname)
    return os.path.abspath(os.path.join(base_dir, fname))


def audit_figure_manifest(
    manifest_path: str,
    fig_dir: str | None = None,
    required_keys: list[str] | tuple[str, ...] | None = None,
    plot_keys: list[str] | tuple[str, ...] | set[str] | None = None,
    min_width: int = DEFAULT_MIN_WIDTH,
    min_height: int = DEFAULT_MIN_HEIGHT,
) -> tuple[bool, list[str], dict[str, object]]:
    """Validate a figures manifest against the screen-capture-only policy.

    Returns (ok, errors, stats). Read-only: never modifies images or manifest.
    """
    errors: list[str] = []
    stats: dict[str, Any] = {"figures": 0, "screen_captures": 0, "plots": 0}
    mp = os.path.abspath(manifest_path)
    try:
        data = _load_manifest(mp)
    except FigureGateError as exc:
        return False, [str(exc)], stats
    base = os.path.abspath(fig_dir) if fig_dir else os.path.dirname(mp)
    pkeys = {str(k).lower() for k in (plot_keys if plot_keys is not None else DEFAULT_PLOT_KEYS)}

    figures = data["figures"]
    stats["figures"] = len(figures)
    seen_keys: set[str] = set()
    seen_sha: dict[str, str] = {}
    present_keys: set[str] = set()

    for idx, raw in enumerate(figures):
        if not isinstance(raw, dict):
            errors.append(f"entry #{idx}: must be an object")
            continue
        key = str(raw.get("key", "")).strip()
        if not key:
            errors.append(f"entry #{idx}: missing 'key'")
            continue
        if key in seen_keys:
            errors.append(f"key '{key}': duplicated in manifest")
            continue
        seen_keys.add(key)

        fpath = _entry_path(base, raw)
        if not fpath:
            errors.append(f"key '{key}': missing 'file'")
            continue
        if not os.path.isfile(fpath):
            errors.append(f"key '{key}': file not found: {fpath}")
            continue

        method_raw = str(raw.get("method", "")).strip()
        n_method = _norm(method_raw)
        blob = " ".join(str(raw.get(k, "")) for k in (
            "method", "method_detail", "source", "tool", "note", "origin", "view", "comment",
        ))
        n_blob = _norm(blob)
        bad = next((m for m in FORBIDDEN_MARKERS if m in n_blob), None)
        if bad:
            errors.append(
                f"key '{key}': exported view image is prohibited (found '{bad}' in "
                f"method/source); every software view figure must be a real window screen capture"
            )

        try:
            with Image.open(fpath) as im:
                im.load()
                fmt = (im.format or "").upper()
                w, h = im.size
        except Exception as exc:
            errors.append(f"key '{key}': cannot read image {fpath}: {exc}")
            continue
        if fmt not in ("PNG", "JPEG", "BMP"):
            errors.append(f"key '{key}': unsupported image format {fmt!r} (use PNG from a screen capture)")

        is_plot = key.lower() in pkeys
        if is_plot:
            if n_method not in PLOT_METHODS and n_method not in SCREEN_CAPTURE_METHODS:
                errors.append(
                    f"key '{key}': plot method {method_raw!r} is not recognised "
                    f"(allowed: {sorted(PLOT_METHODS)} or a screen capture)"
                )
            if w < 400 or h < 300:
                errors.append(f"key '{key}': plot {w}x{h} is smaller than 400x300")
            stats["plots"] = int(stats["plots"]) + 1
        else:
            if n_method not in SCREEN_CAPTURE_METHODS:
                errors.append(
                    f"key '{key}': must be a real screen capture "
                    f"(method screen_capture / CopyFromScreen / PrintWindow); got method={method_raw!r}"
                )
            if w < min_width or h < min_height:
                errors.append(
                    f"key '{key}': screenshot {w}x{h} is smaller than {min_width}x{min_height}; "
                    "capture the whole application window, not a cropped/exported view"
                )
            stats["screen_captures"] = int(stats["screen_captures"]) + 1
            digest = _sha256_file(fpath)
            if digest in seen_sha:
                errors.append(
                    f"keys '{seen_sha[digest]}' and '{key}' have identical image bytes; "
                    "the screenshot was not refreshed (display time not switched?) or is duplicated"
                )
            else:
                seen_sha[digest] = key

        actual_sha = _sha256_file(fpath)
        rec_sha = str(raw.get("sha256", "")).strip().lower()
        if not rec_sha:
            errors.append(f"key '{key}': manifest is missing sha256")
        elif rec_sha != actual_sha:
            errors.append(f"key '{key}': sha256 mismatch (manifest stale or file replaced after manifest was written)")
        for dim_name, actual in (("width", w), ("height", h)):
            rec = raw.get(dim_name)
            if rec is None:
                errors.append(f"key '{key}': manifest is missing {dim_name}")
            elif int(str(rec)) != actual:
                errors.append(f"key '{key}': manifest {dim_name}={rec} != actual {actual} (stale manifest)")
        present_keys.add(key)

    for k in (required_keys or []):
        if k not in present_keys:
            errors.append(f"required figure '{k}' missing from manifest")

    return (not errors), errors, stats


def format_audit(ok: bool, errors: list[str], stats: dict[str, object], manifest_path: str) -> str:
    lines = [
        "Figure provenance audit: " + ("PASS" if ok else "FAIL"),
        f"Manifest: {os.path.abspath(manifest_path)}",
        f"Figures: {stats.get('figures', 0)} (screen captures: {stats.get('screen_captures', 0)}, "
        f"plots: {stats.get('plots', 0)})",
    ]
    if errors:
        lines.append(f"Violations ({len(errors)}):")
        lines += [f" - {e}" for e in errors]
    return "\n".join(lines)


def _resolve_manifest(manifest_path: str | None, image_dir: str) -> str:
    if manifest_path:
        return os.path.abspath(manifest_path)
    return os.path.join(os.path.abspath(image_dir), "figures_manifest.json")


def require_valid_figures(
    manifest_path: str | None,
    required_keys: list[str] | tuple[str, ...] | None = None,
    expected_paths: dict[str, str] | None = None,
    plot_keys: list[str] | tuple[str, ...] | None = None,
    image_dir: str | dict[str, str] | None = None,
) -> dict[str, object]:
    """Audit the manifest and check that expected image paths are the recorded files.

    `image_dir` (or the directory of `expected_paths['geom']`/first path) is used to
    auto-discover `figures_manifest.json` when `manifest_path` is None.
    Raises FigureGateError with every violation. Returns audit stats.
    """
    base_dir = image_dir if isinstance(image_dir, str) else None
    if base_dir is None and expected_paths:
        first = next((p for p in expected_paths.values() if p), None)
        if first:
            base_dir = os.path.dirname(os.path.abspath(first))
    base_dir = base_dir or os.getcwd()
    mp = _resolve_manifest(manifest_path, base_dir)
    ok, errors, stats = audit_figure_manifest(mp, fig_dir=os.path.dirname(mp), required_keys=required_keys, plot_keys=plot_keys)
    if expected_paths:
        try:
            data = _load_manifest(mp)
        except FigureGateError:
            data = {"figures": []}
        recorded: dict[str, str] = {}
        for raw in data.get("figures", []):
            if isinstance(raw, dict) and raw.get("key"):
                p = _entry_path(os.path.dirname(mp), raw)
                if p:
                    recorded[str(raw["key"])] = os.path.normcase(p)
        for key, path in expected_paths.items():
            if not path:
                continue
            rec = recorded.get(key)
            exp = os.path.normcase(os.path.abspath(path))
            if rec is None:
                if not any(f"required figure '{key}'" in e for e in errors):
                    errors.append(f"required figure '{key}' missing from manifest")
            elif rec != exp:
                errors.append(
                    f"key '{key}': image {os.path.abspath(path)} is not the file recorded in the manifest "
                    f"({rec}); finalize the captures and use the manifest images"
                )
    if errors:
        raise FigureGateError("Figure gate failed: " + "; ".join(errors))
    return stats


def _unicode_literal(s: str) -> str:
    out = ['u"']
    for ch in s:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif 32 <= code < 127:
            out.append(ch)
        elif code <= 0xFFFF:
            out.append("\\u%04x" % code)
        else:
            out.append("\\U%08x" % code)
    out.append('"')
    return "".join(out)


def build_capture_script(
    shots: list[dict[str, Any]],
    out_dir: str,
    settle_s: float = 4.0,
) -> str:
    """Generate the Mechanical Python script that captures window screenshots.

    Screen-capture ONLY: the script uses System.Drawing CopyFromScreen on the
    Mechanical window and never calls ExtAPI.Graphics.ExportImage. For each result
    shot it sets DisplayTime, then evaluates results, then activates the object, then
    settles the UI and only then takes the screenshot (any other order leaves the
    graphics window on a stale time step).
    """
    if not shots:
        raise ValueError("shots must not be empty")
    if settle_s < 0:
        raise ValueError("settle_s must be non-negative")
    seen: set[str] = set()
    calls: list[str] = []
    for idx, shot in enumerate(shots, start=1):
        if not isinstance(shot, dict):
            raise ValueError(f"shot #{idx}: must be an object")
        key = str(shot.get("key", "")).strip()
        if not key:
            raise ValueError(f"shot #{idx}: missing 'key'")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ValueError(f"shot #{idx}: key must contain only ASCII letters, digits, '_' or '-'")
        if key in seen:
            raise ValueError(f"shot #{idx}: duplicate key '{key}'")
        seen.add(key)
        kind = str(shot.get("kind", "")).strip().lower()
        if kind not in ("geometry", "result"):
            raise ValueError(f"shot #{idx} ({key}): kind must be 'geometry' or 'result'")
        raw = str(shot.get("raw") or f"raw_{key}.png")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", raw) or not raw.lower().endswith(".png"):
            raise ValueError(f"shot #{idx} ({key}): raw file name must be ASCII letters/digits/._- ending with .png")
        if kind == "geometry":
            calls.append(f'capture_geometry("{raw}")')
            continue
        result_name = str(shot.get("result_name", "")).strip()
        if not result_name:
            raise ValueError(f"shot #{idx} ({key}): result shots need 'result_name' (e.g. 等效应力)")
        if shot.get("time_s") is None:
            raise ValueError(f"shot #{idx} ({key}): result shots need 'time_s' (display time in seconds)")
        try:
            t_val = float(shot["time_s"])
        except Exception as exc:
            raise ValueError(f"shot #{idx} ({key}): time_s must be numeric") from exc
        calls.append(f"capture_result({_unicode_literal(result_name)}, {t_val!r}, {_unicode_literal(raw)})")

    out_posix = out_dir.replace("\\", "/")
    body = "\n".join("    " + c for c in calls)
    return f'''# encoding: utf-8
# Auto-generated by local-sysadmin figure_gate.build_capture_script.
# Screen-capture ONLY: no view export API calls of any kind.
# Run this file inside the isolated computer-use session of ANSYS Mechanical,
# never on the user's interactive desktop.
import os
import time
import traceback

import clr
clr.AddReference("System.Drawing")
clr.AddReference("System.Windows.Forms")
from System.Drawing import Bitmap, Graphics, CopyPixelOperation
from System.Drawing.Imaging import ImageFormat
from System.Windows.Forms import Application, Screen

OUT = r"{out_posix}"
SETTLE = {float(settle_s)!r}
LOG = os.path.join(OUT, "capture.log")


def log(s):
    f = open(LOG, "a")
    f.write(str(s) + "\\n")
    f.close()


def pump(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        try:
            Application.DoEvents()
        except Exception:
            pass
        time.sleep(0.15)


def snap(name):
    b = Screen.PrimaryScreen.Bounds
    bmp = Bitmap(b.Width, b.Height)
    g = Graphics.FromImage(bmp)
    g.CopyFromScreen(b.X, b.Y, 0, 0, bmp.Size, CopyPixelOperation.SourceCopy)
    g.Dispose()
    path = os.path.join(OUT, name)
    bmp.Save(path, ImageFormat.Png)
    bmp.Dispose()
    log("SHOT " + name + " " + str(os.path.getsize(path)))
    return path


def find_result(sol, name):
    for c in sol.Children:
        try:
            if c.Name == name:
                return c
        except Exception:
            pass
    return None


def capture_geometry(name):
    ExtAPI.DataModel.Project.Model.Geometry.Activate()
    pump(SETTLE)
    snap(name)


def capture_result(obj_name, t_s, out_name):
    model = ExtAPI.DataModel.Project.Model
    sol = model.Analyses[0].Solution
    obj = find_result(sol, obj_name)
    if obj is None:
        raise Exception("result object not found: " + obj_name)
    obj.DisplayTime = Quantity(t_s, "s")
    sol.EvaluateAllResults()
    obj.Activate()
    pump(SETTLE)
    snap(out_name)


log("START")
try:
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
{body}
    log("ALLDONE")
except Exception as e:
    log("FATAL " + repr(e)[:400])
'''


def finalize_figures(
    raw_dir: str,
    out_dir: str,
    specs: list[dict[str, Any]],
    crop_height: int | None = None,
    manifest_name: str = "figures_manifest.json",
    crop_box: tuple[int, int, int, int] | list[int] | None = None,
) -> str:
    """Crop raw window captures and write figures_manifest.json.

    Each spec: {key, raw, method='screen_capture', view?, time_s?, file?}.
    `crop_box` = [left, top, right, bottom] crops every capture to the pure graphics
    viewport (no title bar, menu, ribbon, model tree, docked graph/table panels, taskbar).
    `crop_height` keeps rows [0, crop_height) as a simpler fallback; None keeps all rows.
    The manifest records method / view / time_s / width / height / sha256 for every
    figure; the audit later refuses duplicates, exports and missing keys.
    """
    box: tuple[int, int, int, int] | None = None
    if crop_box is not None:
        if len(crop_box) != 4:
            raise ValueError("crop_box must be [left, top, right, bottom]")
        l, t, r, b = (int(v) for v in crop_box)
        if l < 0 or t < 0 or r <= l or b <= t:
            raise ValueError(f"invalid crop_box {list(crop_box)}: need 0 <= left < right and 0 <= top < bottom")
        box = (l, t, r, b)
    if not specs:
        raise ValueError("specs must not be empty")
    raw_dir = os.path.abspath(raw_dir)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    entries: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise ValueError(f"spec #{idx}: must be an object")
        key = str(spec.get("key", "")).strip()
        if not key:
            raise ValueError(f"spec #{idx}: missing 'key'")
        if key in seen_keys:
            raise ValueError(f"spec #{idx}: duplicate key '{key}'")
        seen_keys.add(key)
        raw_name = str(spec.get("raw", "")).strip()
        if not raw_name:
            raise ValueError(f"spec #{idx} ({key}): missing 'raw'")
        src = raw_name if os.path.isabs(raw_name) else os.path.join(raw_dir, raw_name)
        if not os.path.isfile(src):
            raise FileNotFoundError(f"spec #{idx} ({key}): raw capture not found: {src}")
        out_name = str(spec.get("file") or f"{key}.png")
        if not out_name.lower().endswith(".png"):
            out_name += ".png"
        dst = os.path.join(out_dir, out_name)

        with Image.open(src) as im:
            img = im.convert("RGB")
        if box is not None:
            if box[2] > img.width or box[3] > img.height:
                raise ValueError(
                    f"crop_box {list(box)} exceeds raw capture size {img.width}x{img.height}"
                )
            img = img.crop(box)
        elif crop_height is not None:
            ch = int(crop_height)
            if ch <= 0 or ch > img.height:
                raise ValueError(f"crop_height {crop_height} is outside image height {img.height}")
            img = img.crop((0, 0, img.width, ch))
        img.save(dst, format="PNG")
        w, h = img.size
        entry: dict[str, Any] = {
            "key": key,
            "file": out_name,
            "method": str(spec.get("method") or "screen_capture"),
            "view": str(spec.get("view") or key),
            "width": w,
            "height": h,
            "sha256": _sha256_file(dst),
            "raw": os.path.basename(src),
        }
        if box is not None:
            entry["crop_box"] = list(box)
        elif crop_height is not None:
            entry["crop_height"] = int(crop_height)
        if spec.get("time_s") is not None:
            entry["time_s"] = float(spec["time_s"])
        entries.append(entry)

    manifest_path = os.path.join(out_dir, manifest_name)
    payload = {
        "schema": 1,
        "generated_by": "local-sysadmin figure_gate.finalize_figures",
        "figures": entries,
    }
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return manifest_path


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

def fea_capture_script(
    out_dir: Annotated[str, Field(description="Absolute output directory for the raw window captures (<dir>/raw_<key>.png).")],
    shots: Annotated[list[dict[str, object]], Field(description="Ordered shot specs. Geometry: {'key':'geom','kind':'geometry'}. Result: {'key':'stress_001','kind':'result','result_name':'等效应力','time_s':0.01}. Optional 'raw' overrides raw_<key>.png.")],
    settle_s: Annotated[float, Field(description="Seconds to pump the UI and settle the graphics window before each screen capture.")] = 4.0,
) -> str:
    """Write a Mechanical Python script that takes REAL window screen captures only.

    The script uses System.Drawing CopyFromScreen inside the Mechanical process (no
    ExtAPI.Graphics.ExportImage). Result shots always run DisplayTime ->
    EvaluateAllResults -> Activate -> pump -> snap. Run the generated script inside the
    isolated computer-use session, never on the user's desktop.
    """
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    script = build_capture_script(shots, out_dir, settle_s)
    path = os.path.join(out_dir, "capture_screens.py")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)
    return "\n".join([
        f"Capture script written: {path}",
        f"Shots: {len(shots)} (raw PNGs go to {out_dir})",
        "Run it inside the isolated computer-use session of Mechanical; it never calls ExportImage.",
        "",
        script,
    ])


def fea_finalize_figures(
    raw_dir: Annotated[str, Field(description="Directory holding the raw full-window screen captures (raw_*.png).")],
    out_dir: Annotated[str, Field(description="Directory for finalized report figures and figures_manifest.json.")],
    specs: Annotated[list[dict[str, object]], Field(description="Per-figure specs: {'key':'geom','raw':'raw_geom.png','method':'screen_capture','view':'geometry'} or result with 'time_s'; plot curves use 'method':'plot'.")],
    crop_height: Annotated[int | None, Field(description="Optional crop height in pixels from the top (e.g. 807) to remove the taskbar from full-screen captures.")] = None,
    crop_box: Annotated[list[int] | None, Field(description="Optional viewport-only crop rectangle [left, top, right, bottom] in pixels to remove title bar, menu, ribbon, model tree, docked graph/table panels, status bar and taskbar. Preferred over crop_height; e.g. [196,170,1280,620] for result views and [196,170,1280,785] for the geometry view of a 1280x854 window.")] = None,
) -> str:
    """Crop raw window captures to the graphics viewport and audit the result.

    Use crop_box to strip all surrounding menus/toolbars/panels so only the graphics
    viewport remains. Screen captures must be >=1000x600 pixels, byte-wise unique and
    never exported view images; only plot keys (curve) may use method 'plot'.
    """
    mp = finalize_figures(
        raw_dir, out_dir, specs, crop_height=crop_height,
        crop_box=list(crop_box) if crop_box is not None else None,
    )
    ok, errors, stats = audit_figure_manifest(mp)
    return format_audit(ok, errors, stats, mp) + f"\nManifest written: {mp}\nFigures written to: {os.path.abspath(out_dir)}"


def fea_audit_figures(
    manifest_path: Annotated[str, Field(description="Absolute path of figures_manifest.json.")],
    required_keys: Annotated[list[str] | None, Field(description="Keys that must be present (include 'geom' and every view figure).")] = None,
    plot_keys: Annotated[list[str] | None, Field(description="Keys allowed to be generated plots instead of screen captures (default: curve/load_disp variants).")] = None,
) -> str:
    """Audit a figures manifest: every view figure must be a real screen capture.

    Rejects exported view images (ExportImage), missing keys (e.g. geometry left as an
    exported image), stale sha256/width/height records, undersized viewport captures and identical
    screenshot bytes (display time not refreshed).
    """
    ok, errors, stats = audit_figure_manifest(manifest_path, required_keys=required_keys, plot_keys=plot_keys)
    return format_audit(ok, errors, stats, manifest_path)
