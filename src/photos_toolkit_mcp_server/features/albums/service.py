"""Plan and build local album folders from the latest match results."""
from __future__ import annotations

import os
import threading
from collections import Counter
from pathlib import Path

from ...core.context import AppContext
from ...core.outputs import OutputDirError, ensure_outside_library, resolve_output_dir
from ...core.platform import format_bytes, free_disk_bytes, safe_filename
from ..match import store as match_store
from ..match.models import MatchGroup
from .linking import already_placed, place_file
from .models import AlbumMemberPlan, AlbumPlan, CreateResult, SuggestResult

ALBUM_LOCK = threading.Lock()
MAX_FAILURES = 20


class AlbumError(Exception):
    """A problem the person can fix (the message is shown to them as is)."""


def _load_groups(ctx: AppContext, group_ids: list[int] | None, match_type: str) -> tuple[int, list[MatchGroup], list[str]]:
    notes: list[str] = []
    with ctx.db.session() as conn:
        run = match_store.latest_run(conn)
        if run is None:
            raise AlbumError("There are no match results to build albums from. Run match_find_groups first.")
        if group_ids:
            groups, missing = [], []
            for gid in dict.fromkeys(group_ids):
                g = match_store.fetch_group(conn, gid)
                if g is None:
                    missing.append(gid)
                elif g.album_copy:
                    notes.append(f"Group {gid} is a Takeout album copy (one photo stored twice), so it was skipped.")
                else:
                    groups.append(g)
            if missing:
                raise AlbumError(
                    f"Group id(s) {missing} not found. Ids belong to the latest match_find_groups run; "
                    "use match_list_groups to see current ids."
                )
        else:
            groups, offset = [], 0
            kind = None if match_type == "any" else match_type
            while True:
                page = match_store.fetch_groups(conn, run["id"], offset, 500, False, kind)
                groups += page
                if len(page) < 500:
                    break
                offset += 500
        if match_store.is_stale(conn, run):
            notes.append("The library changed after these results were made. Run match_find_groups again to refresh.")
        if group_ids and match_type != "any":
            groups = [g for g in groups if g.match_type == match_type]
    return run["id"], groups, notes


def album_name(group: MatchGroup) -> str:
    kind = "Exact" if group.match_type == "exact" else "Similar"
    keeper = next(m for m in group.members if m.is_keeper)
    return safe_filename(f"{kind} {group.group_id:04d} - {Path(keeper.file_name).stem}", max_length=100)


def _target_names(album_dir: Path, group: MatchGroup) -> list[tuple[str, str]]:
    """(target name, status) per member. Names are unique inside the album and never overwrite a different file."""
    used: set[str] = set()
    result = []
    for m in group.members:
        source = Path(m.path)
        base = safe_filename(m.file_name)
        stem, suffix = Path(base).stem, Path(base).suffix
        name, n = base, 2
        while True:
            target = album_dir / name
            if name.casefold() in used:
                pass
            elif not os.path.lexists(target) or already_placed(source, target):
                break
            name = f"{stem} ({n}){suffix}"
            n += 1
        used.add(name.casefold())
        if not source.is_file():
            status = "missing_source"
        elif os.path.lexists(album_dir / name):
            status = "exists"
        else:
            status = "new"
        result.append((name, status))
    return result


def build_plan(group: MatchGroup, output_dir: Path) -> AlbumPlan:
    name = album_name(group)
    folder = output_dir / name
    names = _target_names(folder, group)
    members = [
        AlbumMemberPlan(photo_id=m.photo_id, source_path=m.path, target_name=t, is_keeper=m.is_keeper,
                        size=m.size, status=s)
        for m, (t, s) in zip(group.members, names)
    ]
    return AlbumPlan(
        group_id=group.group_id, album_name=name, folder=str(folder), match_type=group.match_type,
        score=group.score, photo_count=len(members), total_bytes=sum(m.size for m in group.members), members=members,
    )


def _output_dir(ctx: AppContext, requested: str | None) -> tuple[Path, bool]:
    try:
        folder, chosen = resolve_output_dir(requested, ctx.settings.albums_dir)
        with ctx.db.session() as conn:
            ensure_outside_library(conn, folder)
    except OutputDirError as exc:
        raise AlbumError(str(exc)) from exc
    return folder, chosen


def suggest(ctx: AppContext, output_dir: str | None = None, match_type: str = "any",
            min_members: int = 2, max_albums: int = 50) -> SuggestResult:
    folder, chosen = _output_dir(ctx, output_dir)
    run_id, groups, notes = _load_groups(ctx, None, match_type)
    groups = [g for g in groups if g.member_count >= min_members]
    plans = [build_plan(g, folder) for g in groups[:max_albums]]
    if not groups:
        notes.append("No groups to turn into albums. Try a higher max_distance in match_find_groups.")
    if len(groups) > max_albums:
        notes.append(f"Showing {max_albums} of {len(groups)} albums. Raise max_albums to see more.")
    notes.append("Nothing was created. Use albums_create_local (dry_run first) to build these folders.")
    return SuggestResult(run_id=run_id, output_dir=str(folder), output_dir_chosen_by_caller=chosen,
                         albums_total=len(groups), albums_returned=len(plans), albums=plans, notes=notes)


def create_local(
    ctx: AppContext, output_dir: str | None = None, group_ids: list[int] | None = None,
    match_type: str = "any", dry_run: bool = True, confirm: bool = False,
    link_mode: str = "auto", max_albums_shown: int = 50,
) -> CreateResult:
    if not dry_run and not confirm:
        raise AlbumError(
            "Creating albums needs both dry_run=false AND confirm=true. Run with dry_run=true first to see "
            "exactly what would be created, then repeat with dry_run=false and confirm=true."
        )
    folder, chosen = _output_dir(ctx, output_dir)
    _, groups, notes = _load_groups(ctx, group_ids, match_type)
    plans = [build_plan(g, folder) for g in groups]
    result = CreateResult(dry_run=dry_run, output_dir=str(folder), output_dir_chosen_by_caller=chosen,
                          link_mode=link_mode, albums_planned=len(plans), notes=notes)

    if dry_run:
        result.files_already_there = sum(m.status == "exists" for p in plans for m in p.members)
        result.files_missing = sum(m.status == "missing_source" for p in plans for m in p.members)
        result.files_created = 0
        result.notes.append(
            f"Nothing was created. Would make {len(plans)} album folder(s) in {folder} with "
            f"{sum(m.status == 'new' for p in plans for m in p.members)} new file(s). To create them, repeat "
            "with dry_run=false and confirm=true."
        )
    else:
        _execute(result, plans, folder, link_mode)
    shown = plans[:max_albums_shown]
    result.albums, result.albums_returned = shown, len(shown)
    if len(plans) > len(shown):
        result.notes.append(f"Showing {len(shown)} of {len(plans)} albums.")
    return result


def _execute(result: CreateResult, plans: list[AlbumPlan], folder: Path, link_mode: str) -> None:
    if not ALBUM_LOCK.acquire(blocking=False):
        raise AlbumError("Albums are already being created. Wait for that to finish.")
    try:
        todo_bytes = sum(m.size for p in plans for m in p.members if m.status == "new")
        if link_mode == "copy" and todo_bytes and free_disk_bytes(folder) < todo_bytes * 1.05:
            raise AlbumError(
                f"Not enough free disk space for copies: need about {format_bytes(todo_bytes)}, "
                f"{format_bytes(free_disk_bytes(folder))} free. Use link_mode='auto' or choose another drive."
            )
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AlbumError(f"Could not create the output folder {folder}: {exc}") from exc
        methods: Counter[str] = Counter()
        for plan in plans:
            made_any = False
            album_dir = Path(plan.folder)
            for m in plan.members:
                if m.status == "missing_source":
                    result.files_missing += 1
                    continue
                if m.status == "exists":
                    result.files_already_there += 1
                    continue
                try:
                    album_dir.mkdir(parents=True, exist_ok=True)
                    methods[place_file(Path(m.source_path), album_dir / m.target_name, link_mode)] += 1
                    made_any = True
                except OSError as exc:
                    result.files_failed += 1
                    if len(result.failures) < MAX_FAILURES:
                        result.failures.append(f"{m.source_path}: {exc}")
            result.albums_created += made_any
        result.created_by_method = dict(methods)
        result.files_created = sum(methods.values())
    finally:
        ALBUM_LOCK.release()

    notes = result.notes
    notes.append(f"Created {result.files_created} file(s) in {result.albums_created} album folder(s) under "
                 f"{folder}. The original photos were not touched.")
    if methods.get("symlink"):
        notes.append("Symbolic links point at the originals: if you move or delete an original, its link breaks.")
    if methods.get("hardlink"):
        notes.append("Hard links share their data with the original: editing one changes both. Deleting one is safe.")
    if methods.get("copy"):
        notes.append("Copies use extra disk space and are independent of the originals.")
    if link_mode == "auto" and methods.get("copy") and not methods.get("symlink"):
        notes.append("Links were not possible here (for example Windows without Developer Mode), so files were copied.")