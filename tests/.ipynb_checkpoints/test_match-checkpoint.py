"""Tests for the match feature: engine, saved results, preview, savings, and the MCP tools."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import random
import shutil
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from photos_toolkit_mcp_server.core.config import get_settings
from photos_toolkit_mcp_server.core.context import AppContext
from photos_toolkit_mcp_server.core.db import MIGRATIONS, Database
from photos_toolkit_mcp_server.core.logging import shutdown_logging
from photos_toolkit_mcp_server.features.library.scanner import run_scan
from photos_toolkit_mcp_server.features.match import engine, service
from photos_toolkit_mcp_server.features.match.engine import (
    Candidate, HashIndex, RawGroup, choose_keeper, collapse_album_copies, group_exact,
    group_similar, rank_key,
)
from photos_toolkit_mcp_server.features.match.service import MatchError
from photos_toolkit_mcp_server.server import create_server

FIXED_TIME = 1_600_000_000  # every copied photo gets this modified time, so dates tie


# =====================================================================
# Engine: keeper selection
# =====================================================================

def cand(i: int, *, path: str | None = None, size: int = 1000, w: int = 100, h: int = 100,
         taken: str | None = "2020-01-01T00:00:00+00:00", sha: str | None = None,
         phash: int = 0, dhash: int = 0) -> Candidate:
    return Candidate(photo_id=i, path=path or f"/p/{i}.jpg", size=size, width=w, height=h,
                     taken_at=taken, sha256=sha or f"sha{i}", phash=phash, dhash=dhash)


def test_keeper_prefers_resolution_then_size_then_earliest_date_then_path():
    big_small_file = cand(1, w=200, h=200, size=10)
    small_big_file = cand(2, w=100, h=100, size=99999)
    assert choose_keeper([small_big_file, big_small_file]) is big_small_file       # resolution first

    larger = cand(3, size=500)
    smaller = cand(4, size=400)
    assert choose_keeper([smaller, larger]) is larger                               # then file size

    older = cand(5, taken="2019-05-05T00:00:00+00:00")
    newer = cand(6, taken="2021-05-05T00:00:00+00:00")
    undated = cand(7, taken=None)
    assert choose_keeper([newer, undated, older]) is older                          # then earliest date
    assert choose_keeper([undated, newer]) is newer                                 # undated ranks last

    a, b = cand(8, path="/a.jpg"), cand(9, path="/b.jpg")
    assert choose_keeper([b, a]) is a                                               # finally the path


def test_raw_group_numbers():
    k, m = cand(1, size=900), cand(2, size=100)
    group = RawGroup(members=[k, m], distances=[0, 6])
    assert (group.reclaimable_files, group.reclaimable_bytes, group.max_distance) == (1, 100, 6)
    assert group.score == round(1 - 6 / 64, 4) and group.match_type == "similar"
    same = RawGroup(members=[cand(1, sha="x"), cand(2, sha="x")], distances=[0, 0])
    assert same.match_type == "exact" and same.score == 1.0


# =====================================================================
# Engine: exact groups and Takeout album copies
# =====================================================================

def test_group_exact_groups_identical_files_only():
    items = sorted([cand(1, sha="a"), cand(2, sha="a"), cand(3, sha="b"), cand(4, sha="c"), cand(5, sha="c")],
                   key=rank_key)
    groups = group_exact(items)
    assert sorted(sorted(m.photo_id for m in g.members) for g in groups) == [[1, 2], [4, 5]]
    assert all(g.match_type == "exact" and g.distances == [0, 0] for g in groups)


def test_album_copies_need_same_bytes_same_name_different_folders():
    year = cand(1, path="/t/Photos from 2021/IMG_1.jpg", sha="s1")
    album = cand(2, path="/t/Trip/IMG_1.jpg", sha="s1")
    renamed = cand(3, path="/t/Trip/IMG_1 copy.jpg", sha="s1")       # same bytes, other name: a real duplicate
    other = cand(4, path="/t/Trip/IMG_1.jpg.bak.jpg", sha="s2")
    same_name_other_bytes = cand(5, path="/t/Other/IMG_1.jpg", sha="s3")
    reps, sets = collapse_album_copies([year, album, renamed, other, same_name_other_bytes])
    assert [sorted(m.photo_id for m in s) for s in sets] == [[1, 2]]
    assert sorted(c.photo_id for c in reps) == [1, 3, 4, 5]


def test_album_copy_names_compare_case_and_unicode_insensitively():
    a = cand(1, path="/x/Café.JPG", sha="s")
    b = cand(2, path="/y/cafe\u0301.jpg", sha="s")  # decomposed é, lower case
    _, sets = collapse_album_copies([a, b])
    assert len(sets) == 1


# =====================================================================
# Engine: similar groups and the fast neighbour search
# =====================================================================

def random_candidates(n: int, near: float, seed: int) -> list[Candidate]:
    rng = random.Random(seed)
    items: list[Candidate] = []
    for i in range(n):
        if items and rng.random() < near:
            h = rng.choice(items).phash
            for bit in rng.sample(range(64), rng.randrange(0, 12)):
                h ^= 1 << bit
        else:
            h = rng.getrandbits(64)
        d = rng.getrandbits(64)
        items.append(cand(i, size=rng.randrange(1000, 9000), phash=h, dhash=d))
    return sorted(items, key=rank_key)


def brute_force(items: list[Candidate], d: int, use=lambda c: c.phash) -> list[list[int]]:
    free, out = [True] * len(items), []
    for i, c in enumerate(items):
        if not free[i]:
            continue
        members = [j for j in range(len(items)) if free[j] and (use(items[j]) ^ use(c)).bit_count() <= d]
        for j in members:
            free[j] = False
        if len(members) > 1:
            out.append([items[j].photo_id for j in members])
    return out


@pytest.mark.parametrize("d", [0, 1, 3, 8, 16, 32])
def test_fast_search_gives_the_same_groups_as_brute_force(d):
    items = random_candidates(700, near=0.4, seed=d + 1)
    fast = [[m.photo_id for m in g.members] for g in group_similar(items, d)]
    assert fast == brute_force(items, d)


def test_dhash_and_both_methods_match_brute_force():
    items = random_candidates(500, near=0.4, seed=5)
    for k, c in enumerate(items):          # make dhash related to phash for some photos
        if k % 3 == 0:
            items[k] = Candidate(**{**c.__dict__, "dhash": c.phash ^ 0b11})
    dh = [[m.photo_id for m in g.members] for g in group_similar(items, 6, "dhash")]
    assert dh == brute_force(items, 6, use=lambda c: c.dhash)
    both = group_similar(items, 6, "both")
    for g in both:                          # every member is close in BOTH hashes
        for m, dist in zip(g.members, g.distances):
            assert (m.phash ^ g.keeper.phash).bit_count() <= 6 and (m.dhash ^ g.keeper.dhash).bit_count() <= 6
            assert dist == max((m.phash ^ g.keeper.phash).bit_count(), (m.dhash ^ g.keeper.dhash).bit_count())


@pytest.mark.parametrize("d", [0, 4, 8])
def test_group_invariants(d):
    items = random_candidates(600, near=0.5, seed=42)
    groups = group_similar(items, d)
    seen: set[int] = set()
    for g in groups:
        ids = [m.photo_id for m in g.members]
        assert not seen & set(ids)                      # a photo is in at most one group
        seen |= set(ids)
        assert g.keeper is min(g.members, key=rank_key)  # the keeper is the best photo of its group
        assert g.distances[0] == 0 and max(g.distances) <= d
        for m, dist in zip(g.members, g.distances):
            assert (m.phash ^ g.keeper.phash).bit_count() == dist


def test_no_chaining_through_a_middle_photo():
    """A~B and B~C but A is far from C: leader clustering must not pull C into A's group."""
    a = cand(1, size=3000, phash=0)
    b = cand(2, size=2000, phash=(1 << 8) - 1)            # 8 bits from A
    c = cand(3, size=1000, phash=((1 << 8) - 1) | (((1 << 8) - 1) << 8))  # 8 bits from B, 16 from A
    groups = group_similar(sorted([a, b, c], key=rank_key), 8)
    assert [[m.photo_id for m in g.members] for g in groups] == [[1, 2]]


def test_hash_index_input_checks():
    with pytest.raises(ValueError):
        HashIndex(engine.np.array([1], dtype="uint64"), 33)
    with pytest.raises(ValueError, match="Unknown method"):
        group_similar([cand(1), cand(2)], 8, "clip")
    assert group_similar([], 8) == [] and group_similar([cand(1)], 8) == []


# =====================================================================
# Real photos through the whole pipeline
# =====================================================================

@pytest.fixture
def ctx():
    settings = get_settings()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.initialize()
    return AppContext(settings=settings, db=db, logger=logging.getLogger("photos_toolkit.test"))


def build_library(tmp_path: Path, sample_images: dict[str, Path], names: list[str],
                  subfolder: str = "photos") -> Path:
    folder = tmp_path / subfolder
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        src = sample_images[name]
        dst = folder / src.name
        shutil.copyfile(src, dst)
        os.utime(dst, (FIXED_TIME, FIXED_TIME))
    return folder


def names_in(group) -> set[str]:
    return {m.file_name for m in group.members}


ALIKE = ["original", "exact_copy", "resized", "recompressed", "cropped", "rotated_exif", "as_png", "as_webp"]


def alike_names(sample_images) -> list[str]:
    return ALIKE + (["as_heic"] if "as_heic" in sample_images else [])


def test_exact_mode_groups_only_identical_files(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, alike_names(sample_images) + ["unrelated"])
    run_scan(ctx, str(folder))
    result = service.find_groups(ctx, mode="exact")
    assert (result.mode_used, result.fallback_used, result.groups_total) == ("exact", False, 1)
    (group,) = result.groups
    assert names_in(group) == {"original.jpg", "exact_copy.jpg"}
    assert group.match_type == "exact" and group.score == 1.0
    assert group.keeper_photo_id == group.members[0].photo_id and group.members[0].is_keeper
    assert group.members[0].file_name == "exact_copy.jpg"       # everything ties, so the path decides
    assert group.reclaimable_files == 1
    assert group.reclaimable_bytes == sample_images["original"].stat().st_size


def test_similar_mode_finds_edited_copies_but_not_other_photos(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, alike_names(sample_images) + ["unrelated", "rotated_pixels"])
    run_scan(ctx, str(folder))
    result = service.find_groups(ctx, mode="similar", max_distance=8)
    assert result.groups_total == 1 and result.similar_groups == 1
    (group,) = result.groups
    expected = {sample_images[n].name for n in alike_names(sample_images)}
    assert names_in(group) == expected                           # unrelated and pixel-rotated stay out
    assert group.match_type == "similar" and group.max_distance <= 8
    assert all(m.distance_to_keeper <= 8 for m in group.members)
    best = min(group.members, key=lambda m: (-(m.width * m.height), -m.size, m.path))
    assert group.members[0].photo_id == best.photo_id            # keeper = best resolution, then size
    assert result.reclaimable_files == len(expected) - 1


def test_the_hash_method_changes_what_counts_as_close(ctx, tmp_path, sample_images):
    """The crop is 8 bits away in pHash but only 3 in dHash (see the distance table in stage 3)."""
    folder = build_library(tmp_path, sample_images, ["original", "cropped"])
    run_scan(ctx, str(folder))
    for method, joined in (("phash", False), ("dhash", True), ("both", False)):
        result = service.find_groups(ctx, mode="similar", max_distance=5, method=method)
        assert (result.groups_total == 1) is joined, method
    assert service.find_groups(ctx, mode="similar", max_distance=8, method="both").groups_total == 1


def test_max_distance_zero_only_joins_identical_looking_photos(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "resized", "cropped"])
    run_scan(ctx, str(folder))
    result = service.find_groups(ctx, mode="similar", max_distance=0)
    (group,) = result.groups
    assert names_in(group) == {"original.jpg", "resized.jpg"}


def test_auto_mode_uses_exact_results_when_they_exist(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "exact_copy", "resized"])
    run_scan(ctx, str(folder))
    result = service.find_groups(ctx, mode="auto")
    assert (result.mode_used, result.fallback_used) == ("exact", False)
    assert "similar-photo search was not run" in result.message
    assert result.groups_total == 1


def test_auto_mode_falls_back_to_similar_when_nothing_is_exact(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "resized", "recompressed", "unrelated"])
    run_scan(ctx, str(folder))
    result = service.find_groups(ctx, mode="auto")
    assert (result.mode_requested, result.mode_used, result.fallback_used) == ("auto", "similar", True)
    assert "No exact duplicates were found" in result.message
    (group,) = result.groups
    assert names_in(group) == {"original.jpg", "resized.jpg", "recompressed.jpg"}


def test_takeout_album_copies_are_hidden_by_default_and_never_counted(ctx, tmp_path, sample_images):
    root = tmp_path / "takeout"
    for folder in ("Photos from 2021", "Trip"):
        (root / folder).mkdir(parents=True)
        shutil.copyfile(sample_images["original"], root / folder / "IMG_1.jpg")
    (root / "Other").mkdir()
    shutil.copyfile(sample_images["resized"], root / "Other" / "IMG_2.jpg")
    run_scan(ctx, str(root))

    hidden = service.find_groups(ctx, mode="exact")
    assert hidden.groups_total == 0 and hidden.album_copy_groups_found == 1
    assert any("album copies" in n for n in hidden.notes)

    # auto: the only "exact" groups are album copies, so it correctly continues with a similar search,
    # and the two album copies count as ONE photo there
    auto = service.find_groups(ctx, mode="auto")
    assert auto.fallback_used and auto.groups_total == 1
    assert len(auto.groups[0].members) == 2 and not auto.groups[0].album_copy

    shown = service.find_groups(ctx, mode="exact", include_album_copies=True)
    (group,) = shown.groups
    assert group.album_copy and group.member_count == 2 and group.match_type == "exact"
    assert shown.reclaimable_files == 0 and shown.reclaimable_bytes == 0     # not counted as savings
    assert service.estimate_savings(ctx).files_removable == 0


def test_same_bytes_with_different_names_is_a_real_duplicate(ctx, tmp_path, sample_images):
    root = tmp_path / "photos"
    root.mkdir()
    shutil.copyfile(sample_images["original"], root / "a.jpg")
    shutil.copyfile(sample_images["original"], root / "a copy.jpg")
    run_scan(ctx, str(root))
    result = service.find_groups(ctx, mode="exact")
    assert result.groups_total == 1 and result.album_copy_groups_found == 0


def test_empty_library_and_unreadable_option(ctx):
    result = service.find_groups(ctx)
    assert result.groups_total == 0 and "empty" in result.message
    with pytest.raises(MatchError, match="clip"):
        service.find_groups(ctx, method="clip")


def test_only_one_search_at_a_time(ctx):
    assert service.MATCH_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(MatchError, match="still running"):
            service.find_groups(ctx)
    finally:
        service.MATCH_LOCK.release()


# ---------- saved results: listing, ids, staleness ----------

def make_many_groups(ctx, tmp_path, sample_images) -> Path:
    """Three separate exact groups of different sizes."""
    folder = tmp_path / "photos"
    folder.mkdir()
    for n, image in enumerate(["original", "unrelated", "rotated_pixels"]):
        for copy in range(n + 2):                         # 2, 3 and 4 identical files
            dst = folder / f"{image}_{copy}.jpg"
            shutil.copyfile(sample_images[image], dst)
            os.utime(dst, (FIXED_TIME, FIXED_TIME))
    run_scan(ctx, str(folder))
    return folder


def test_groups_are_listed_biggest_savings_first_and_can_be_paged(ctx, tmp_path, sample_images):
    make_many_groups(ctx, tmp_path, sample_images)
    result = service.find_groups(ctx, mode="exact", max_groups=2)
    assert result.groups_total == 3 and result.groups_returned == 2
    sizes = [g.reclaimable_bytes for g in result.groups]
    assert sizes == sorted(sizes, reverse=True)
    ids = [g.group_id for g in result.groups]
    assert ids == sorted(ids)

    first = service.list_groups(ctx, offset=0, limit=2)
    rest = service.list_groups(ctx, offset=2, limit=2)
    assert [g.group_id for g in first.groups] == ids
    assert (rest.groups_total, rest.groups_returned) == (3, 1)
    assert service.list_groups(ctx, match_type="similar").groups_total == 0
    assert service.list_groups(ctx, match_type="exact").groups_total == 3


def test_a_new_run_replaces_the_old_results(ctx, tmp_path, sample_images):
    make_many_groups(ctx, tmp_path, sample_images)
    first = service.find_groups(ctx, mode="exact")
    old_id = first.groups[0].group_id
    second = service.find_groups(ctx, mode="exact")
    assert second.run_id != first.run_id
    assert second.groups[0].group_id != old_id
    with pytest.raises(MatchError, match="not found"):
        service.get_group(ctx, old_id)


def test_listing_without_results_explains_what_to_do(ctx):
    result = service.list_groups(ctx)
    assert result.groups_total == 0 and "match_find_groups" in result.notes[0]


def test_results_are_flagged_when_the_library_changed_afterwards(ctx, tmp_path, sample_images):
    make_many_groups(ctx, tmp_path, sample_images)
    service.find_groups(ctx, mode="exact")
    assert service.list_groups(ctx).notes == []
    with ctx.db.session() as conn:
        conn.execute("UPDATE photos SET scanned_at = '2999-01-01T00:00:00+00:00' WHERE id = 1")
    assert any("changed" in n for n in service.list_groups(ctx).notes)
    assert any("changed" in n for n in service.estimate_savings(ctx).notes)


def test_a_group_disappears_when_a_member_leaves_the_index(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "exact_copy"])
    run_scan(ctx, str(folder))
    assert service.find_groups(ctx, mode="exact").groups_total == 1
    (folder / "exact_copy.jpg").unlink()
    run_scan(ctx, str(folder))                            # complete scan: the entry leaves the index
    assert service.list_groups(ctx).groups_total == 0
    assert service.estimate_savings(ctx).files_removable == 0


# ---------- preview ----------

def decode(data_uri: str) -> Image.Image:
    assert data_uri.startswith("data:image/jpeg;base64,")
    return Image.open(io.BytesIO(base64.b64decode(data_uri.split(",", 1)[1])))


def test_preview_has_real_thumbnails_for_every_member(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "resized", "recompressed"])
    run_scan(ctx, str(folder))
    group = service.find_groups(ctx, mode="similar").groups[0]
    preview = service.preview_group(ctx, group.group_id, thumbnail_size=96)
    assert preview.members_previewed == 3 and preview.keeper_photo_id == group.keeper_photo_id
    for m in preview.members:
        assert m.thumbnail_error is None
        assert max(decode(m.thumbnail).size) == 96
    assert preview.members[0].is_keeper


def test_preview_survives_missing_files_and_limits_members(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "exact_copy", "resized"])
    run_scan(ctx, str(folder))
    group = service.find_groups(ctx, mode="similar").groups[0]
    (folder / "resized.jpg").unlink()                       # moved away after the scan
    preview = service.preview_group(ctx, group.group_id)
    by_name = {m.file_name: m for m in preview.members}
    assert by_name["resized.jpg"].thumbnail is None and "not found" in by_name["resized.jpg"].thumbnail_error
    assert by_name["original.jpg"].thumbnail is not None
    short = service.preview_group(ctx, group.group_id, max_members=2)
    assert short.members_previewed == 2 and any("Showing 2 of 3" in n for n in short.notes)


def test_preview_of_an_unknown_group_is_a_clear_error(ctx):
    with pytest.raises(MatchError, match="Group 999 was not found"):
        service.preview_group(ctx, 999)


# ---------- savings ----------

def test_savings_add_up_from_the_groups(ctx, tmp_path, sample_images):
    make_many_groups(ctx, tmp_path, sample_images)
    result = service.find_groups(ctx, mode="exact")
    estimate = service.estimate_savings(ctx)
    assert estimate.files_removable == sum(g.reclaimable_files for g in result.groups) == 1 + 2 + 3
    assert estimate.bytes_reclaimable == sum(g.reclaimable_bytes for g in result.groups)
    expected = sum(sample_images[n].stat().st_size * c for n, c in
                   (("original", 1), ("unrelated", 2), ("rotated_pixels", 3)))
    assert estimate.bytes_reclaimable == expected
    assert (estimate.exact.groups, estimate.exact.files, estimate.similar.groups) == (3, 6, 0)
    assert estimate.gigabytes_reclaimable == round(expected / 1024**3, 3)
    assert estimate.readable and any("nothing is deleted" in n.lower() for n in estimate.notes)


def test_savings_need_results_first(ctx):
    with pytest.raises(MatchError, match="match_find_groups"):
        service.estimate_savings(ctx)


def test_the_match_feature_never_touches_photo_files(ctx, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "exact_copy", "resized"])
    run_scan(ctx, str(folder))
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}
    group = service.find_groups(ctx, mode="similar").groups[0]
    service.preview_group(ctx, group.group_id)
    service.estimate_savings(ctx)
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()} == before


# =====================================================================
# Database upgrade
# =====================================================================

def test_upgrading_a_version_1_database_keeps_the_photos(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
    conn.execute(
        "INSERT INTO photos (path, size, mtime_ns, sha256, phash, dhash, width, height, format, scanned_at) "
        "VALUES ('/p/a.jpg', 1, 1, 's', '0000000000000000', '0000000000000000', 4, 4, 'JPEG', 'now')")
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.schema_version() == 1
    assert db.initialize() == len(MIGRATIONS) >= 2
    with db.session() as c:
        assert c.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 1
        tables = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"match_runs", "match_groups", "match_members"} <= tables


# =====================================================================
# Through the MCP server
# =====================================================================

@pytest.fixture
def server():
    mcp = create_server()
    yield mcp
    shutdown_logging()


def call(server, tool: str, **arguments) -> dict:
    return asyncio.run(server.call_tool(tool, arguments)).structured_content


def test_tools_resource_template_and_prompt_are_registered(server):
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"match_find_groups", "match_list_groups", "match_preview_group", "match_estimate_savings"} <= names
    templates = {str(t.uri_template) for t in asyncio.run(server.list_resource_templates())}
    assert "photo://match/group/{group_id}" in templates
    assert "match_review_groups" in {p.name for p in asyncio.run(server.list_prompts())}
    prompt = asyncio.run(server.get_prompt("match_review_groups", {"match_type": "exact"}))
    text = prompt.messages[0].content.text
    assert "match_find_groups" in text and "exact" in text and "cannot delete" in text


def test_full_flow_through_the_tools(server, tmp_path, sample_images):
    folder = build_library(tmp_path, sample_images, ["original", "exact_copy", "resized", "unrelated"])
    call(server, "library_scan_folder", path=str(folder))
    found = call(server, "match_find_groups")
    assert found["mode_used"] == "exact" and found["groups_total"] == 1
    gid = found["groups"][0]["group_id"]
    preview = call(server, "match_preview_group", group_id=gid)
    assert all(m["thumbnail"].startswith("data:image/jpeg;base64,") for m in preview["members"])
    assert call(server, "match_list_groups")["groups_total"] == 1
    assert call(server, "match_estimate_savings")["files_removable"] == 1
    resource = asyncio.run(server.read_resource(f"photo://match/group/{gid}"))
    assert json.loads(resource[0].content)["group_id"] == gid


@pytest.mark.parametrize("arguments, fragment", [
    ({"max_distance": 99}, "max_distance"),
    ({"max_distance": -1}, "max_distance"),
    ({"mode": "bogus"}, "mode"),
    ({"method": "bogus"}, "method"),
    ({"method": "clip"}, "clip"),
    ({"max_groups": 0}, "max_groups"),
])
def test_bad_arguments_are_rejected_with_a_helpful_message(server, arguments, fragment):
    with pytest.raises(Exception) as caught:
        asyncio.run(server.call_tool("match_find_groups", arguments))
    assert fragment in str(caught.value)


def test_unknown_group_and_missing_results_reach_the_caller(server):
    with pytest.raises(Exception, match="match_find_groups"):
        asyncio.run(server.call_tool("match_estimate_savings", {}))
    with pytest.raises(Exception, match="not found"):
        asyncio.run(server.call_tool("match_preview_group", {"group_id": 12345}))
    # Errors raised by resources are hidden by the SDK, so the resource returns {"error": ...} instead.
    for uri, fragment in (("photo://match/group/abc", "not a group id"), ("photo://match/group/12345", "not found")):
        reply = json.loads(asyncio.run(server.read_resource(uri))[0].content)
        assert fragment in reply["error"]