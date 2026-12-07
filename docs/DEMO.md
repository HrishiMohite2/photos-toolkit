# End-to-end demo, and a checklist for your real photos

## Part 1: The demo (about 2 minutes, made-up pictures)

It creates 11 pictures with **no byte-identical copies**: one picture in four versions (original, small,
heavily compressed, slightly cropped), another in two versions (PNG and a "messaging app" JPEG) and five unrelated ones.
So the exact search finds nothing, and the automatic mode has to fall back to the similar search.

```bash
cd ~/projects/photos-toolkit
export PHOTOS_TOOLKIT_DATA_DIR=~/photos-toolkit-demo/data      # keeps the demo apart from your real index
# Windows PowerShell: $env:PHOTOS_TOOLKIT_DATA_DIR = "$HOME\photos-toolkit-demo\data"

uv run python scripts/make_demo_photos.py ~/photos-toolkit-demo/photos
uv run photos-toolkit-client scan ~/photos-toolkit-demo/photos
uv run photos-toolkit-client find
uv run photos-toolkit-client report --output-dir ~/photos-toolkit-demo/reports
uv run photos-toolkit-client create-albums --output-dir ~/photos-toolkit-demo/albums
```

Expected:

- **scan:** `Found 11 photo(s): 11 read, 0 already known, 0 failed` and a note that it was read as a plain folder.
- **find:** `No exact duplicates were found, so I continued with a similar-photo search (phash, max_distance 8)`,
  then `2 group(s): 0 exact, 2 similar`. Group 1 has 4 photos (`beach-original.jpg` marked KEEP), group 2 has 2
  (`hills-original.png` marked KEEP). The numbers after each name are the distance: 0 is identical-looking,
  larger means less alike (the cropped version shows 4).
- **report:** a path ending in `.html`. Open it in a browser to see the groups with thumbnails.
- **create-albums:** `PLAN (nothing created yet)`, two folders and 6 new files, and no folders appear.
  Add `--yes` to create them, then look inside `~/photos-toolkit-demo/albums`; the photos in them are links or copies of the originals.

On Windows PowerShell, write full paths such as `$HOME\photos-toolkit-demo\photos` instead of `~/...`.

Same thing in the browser: `uv run photos-toolkit-web`, type the demo photos folder, press Scan, then Find.

Same thing through Claude (after `docs/CLAUDE_SETUP.md`): "Scan ~/photos-toolkit-demo/photos and find look-alike photos."

Clean up: delete the `~/photos-toolkit-demo` folder and unset the variable (`unset PHOTOS_TOOLKIT_DATA_DIR`).

## Part 2: Checklist before using your real photos

1. **Back up first.** The toolkit only reads your photos, but a backup is the best protection against everything else.
2. **Start small.** Scan one folder of a few hundred photos before the whole library. Check the groups look right.
3. **Unset the demo variable** (`unset PHOTOS_TOOLKIT_DATA_DIR`) so the real index goes in the standard location. Run `uv run photos-toolkit-client setup` to see where.
4. **Check disk space.** Thumbnails are small (a few KB each, made when you preview or write a report). Copying photos into albums needs the size of those photos.
5. **Choose an output folder outside your photo folders** for albums and reports. Folders inside a scanned folder are refused.
6. **Scan a large library in a terminal, not in a chat.** 50,000 photos can take an hour. A stopped scan resumes where it left off, and a rescan skips unchanged files.
7. **Read the first report** before creating anything. Sort the biggest groups first, and check that the KEEP choice is the one you would keep.
8. **If groups are too loose** (different photos grouped), lower the distance: `find --max-distance 5`. **If look-alikes are missed**, raise it to 10 to 12. Group numbers change with every `find`.
9. **Do a dry run for albums first**, read the plan, then repeat with `--yes`.
10. **Deleting is up to you.** The toolkit has no delete tool. Use the report to decide what to remove, and do it in your photo app or file manager.
11. **Takeout?** Follow `docs/TAKEOUT.md`, including unzipping all parts into one folder.
12. **Photos rotated by changing pixels** and videos are not matched in this version.