# Feature: edit (placeholder)

Nothing is registered here yet, on purpose.

## Rules for when this feature is built

1. **Never modify an original.** Edits write a NEW file (for example into an output folder the person
   chooses, using `core/outputs.py`) and leave the original untouched.
2. **Safe by default.** Anything that writes needs `dry_run=True` by default and `confirm=True` to run,
   like `albums_create_local`.
3. **Tool names** use the `edit_` prefix: `edit_<action>_<object>`, for example `edit_rotate_photo`.
4. Follow `docs/ADDING_A_FEATURE.md`: `tools.py`, `service.py`, `models.py`, tests, and one line in
   `features/__init__.py` (the name `edit` is already listed).

## Ideas

- `edit_rotate_photo`, `edit_crop_photo` (write a copy)
- `edit_fix_dates` (write the date into a copy's EXIF)
- `edit_convert_format` (HEIC to JPEG copies)