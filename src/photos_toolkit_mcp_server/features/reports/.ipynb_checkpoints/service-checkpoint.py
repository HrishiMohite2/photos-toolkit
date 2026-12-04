"""Build report data from the latest match results and write it to a file."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from ...core.context import AppContext
from ...core.imaging import ImageReadError, data_uri, ensure_thumbnail
from ...core.outputs import OutputDirError, resolve_output_dir
from ...core.platform import format_bytes
from ..match import store as match_store
from . import render, store
from .models import ExportResult

FORMATS = ("csv", "json", "html")


class ReportError(Exception):
    """A problem the person can fix (the message is shown to them as is)."""


def _unique_path(folder: Path, stem: str, ext: str) -> Path:
    path = folder / f"{stem}.{ext}"
    n = 2
    while path.exists():
        path = folder / f"{stem}-{n}.{ext}"
        n += 1
    return path


def _collect(ctx: AppContext, include_album: bool, with_thumbs: bool, thumb_size: int, max_groups: int,
             now: datetime) -> render.ReportData:
    with ctx.db.session() as conn:
        run = match_store.latest_run(conn)
        if run is None:
            raise ReportError("There are no match results to report on. Run match_find_groups first.")
        counts = match_store.count_groups(conn, run["id"], include_album)
        groups, offset = [], 0
        while len(groups) < max_groups:
            page = match_store.fetch_groups(conn, run["id"], offset, min(200, max_groups - len(groups)), include_album)
            groups += page
            if not page:
                break
            offset += len(page)
        parts = match_store.savings_by_type(conn, run["id"])
        stale = match_store.is_stale(conn, run)
        photos = conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
        shas = {}
        if with_thumbs:
            ids = [m.photo_id for g in groups for m in g.members]
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                for r in conn.execute(f"SELECT id, path, sha256 FROM photos WHERE id IN ({','.join('?' * len(chunk))})", chunk):
                    shas[r["id"]] = (r["path"], r["sha256"])
    thumbs: dict[int, str] = {}
    for pid, (path, sha) in shas.items():
        try:
            thumbs[pid] = data_uri(ensure_thumbnail(Path(path), sha, ctx.settings.thumbs_dir, size=thumb_size).read_bytes())
        except (ImageReadError, OSError, ValueError):
            pass  # that photo shows "no preview"
    exact, similar = parts.get("exact", {}), parts.get("similar", {})
    return render.ReportData(
        created_at=now, run=dict(run), stale=stale, library_photos=photos, groups=groups, groups_total=counts["n"],
        files_removable=counts["files"], bytes_reclaimable=counts["bytes"], exact_files=exact.get("files", 0),
        similar_files=similar.get("files", 0), include_album_copies=include_album, thumbs=thumbs,
    )


def export(ctx: AppContext, fmt: str = "html", output_dir: str | None = None, include_album_copies: bool = False,
           include_thumbnails: bool = True, thumbnail_size: int = 140, max_groups: int = 500) -> ExportResult:
    if fmt not in FORMATS:
        raise ReportError(f"Unknown format '{fmt}'. Choose csv, json or html.")
    try:
        folder, chosen = resolve_output_dir(output_dir, ctx.settings.reports_dir)
    except OutputDirError as exc:
        raise ReportError(str(exc)) from exc
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with_thumbs = include_thumbnails and fmt == "html"
    data = _collect(ctx, include_album_copies, with_thumbs, thumbnail_size, max_groups, now)
    text = {"csv": render.render_csv, "json": render.render_json, "html": render.render_html}[fmt](data)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = _unique_path(folder, "photos-toolkit-report-" + now.strftime("%Y%m%d-%H%M%S"), fmt)
        partial = path.with_name(path.name + ".part")
        partial.write_text(text, encoding="utf-8-sig" if fmt == "csv" else "utf-8", newline="")
        os.replace(partial, path)
    except OSError as exc:
        raise ReportError(f"Could not write the report into {folder}: {exc}") from exc
    size = path.stat().st_size
    with ctx.db.session() as conn:
        store.record(conn, created_at=now.isoformat(), fmt=fmt, path=str(path), run_id=data.run["id"],
                     groups=len(data.groups), files_removable=data.files_removable,
                     bytes_reclaimable=data.bytes_reclaimable, file_bytes=size)

    notes = ["The report is a file on this computer. Nothing was deleted or changed."]
    if fmt == "html":
        notes.append("Open the file in a web browser. It is self-contained and can be e-mailed or moved.")
    if fmt == "csv":
        notes.append("The CSV opens in Excel, Numbers and Google Sheets, one row per photo.")
    if len(data.groups) < data.groups_total:
        notes.append(f"Only the first {len(data.groups)} of {data.groups_total} groups are included. Raise max_groups for all.")
    if data.stale:
        notes.append("The library changed after these results were made. Run match_find_groups again for a fresh report.")
    if include_thumbnails and fmt != "html":
        notes.append("Thumbnails are only included in HTML reports.")
    return ExportResult(
        format=fmt, path=str(path), output_dir=str(folder), output_dir_chosen_by_caller=chosen, created_at=now,
        run_id=data.run["id"], groups_exported=len(data.groups), groups_total=data.groups_total,
        files_removable=data.files_removable, bytes_reclaimable=data.bytes_reclaimable,
        readable=format_bytes(data.bytes_reclaimable), file_bytes=size, thumbnails_included=with_thumbs, notes=notes,
    )


def latest_report(ctx: AppContext, inline_limit: int = 200_000) -> dict:
    """Facts about the most recent report, plus its text for small CSV/JSON files."""
    with ctx.db.session() as conn:
        row = store.latest(conn)
    if row is None:
        return {"exists": False, "message": "No report has been exported yet. Use reports_export."}
    path = Path(row["path"])
    info = {"exists": path.is_file(), "path": row["path"], "format": row["format"], "created_at": row["created_at"],
            "groups": row["groups"], "files_removable": row["files_removable"],
            "bytes_reclaimable": row["bytes_reclaimable"], "file_bytes": row["file_bytes"]}
    if not info["exists"]:
        info["message"] = "The report file was moved or deleted. Export a new one with reports_export."
    elif row["format"] == "html":
        info["message"] = "This is an HTML report with pictures. Open the file in a web browser."
    elif row["file_bytes"] <= inline_limit:
        info["content"] = path.read_text(encoding="utf-8-sig")
    else:
        info["message"] = "The report is large, so its text is not included. Open the file."
    return info