# Getting your Google Photos onto your computer (Google Takeout)

Google Photos has no way to scan your online library directly, so you ask Google for an export, called
Takeout, and run the toolkit on the unzipped folder. The export is a copy; **nothing is deleted from Google Photos**.
(Photos you already have in a normal folder need none of this: just scan that folder.)

## 1. Request the export

1. Sign in at <https://takeout.google.com>.
2. Click **Deselect all**, then tick only **Google Photos**.
3. Optional: under "All photo albums included" untick albums you do not want.
4. **Next step**, then choose:
   - **Delivery:** "Send download link via email" is the simplest.
   - **Frequency:** "Export once".
   - **File type:** `.zip`.
   - **Size:** 50 GB gives the fewest parts (each part then needs space to unpack).
5. **Create export**. It takes minutes to several days; Google emails you when it is ready.

The links work for about 7 days, and each archive can be downloaded up to 5 times, so download
promptly. Check your disk first: you need room for the zip files **and** the unzipped photos.

## 2. Unzip all parts into ONE folder

Large exports arrive as several files (`takeout-...-001.zip`, `-002.zip`, ...). Unzip every part into the
same folder so each photo sits next to its `.json` file:

```bash
mkdir -p ~/takeout && cd ~/takeout
for z in ~/Downloads/takeout-*.zip; do unzip -o "$z"; done        # macOS / Linux
```

On Windows or macOS you can also right-click each zip and extract it into the same folder; when asked
about folders that already exist, choose **Merge**. You end up with `Takeout/Google Photos/` containing
folders such as `Photos from 2023` and your album folders.

## 3. Scan it

```bash
uv run photos-toolkit-client scan ~/takeout
```

The scan output should show `(read as: takeout)`. Then run `uv run photos-toolkit-client find`. Album copies
(the same photo stored again inside an album folder) are hidden from the groups, because Google Photos shows
them as one photo, and `find` tells you how many it hid. `find --include-album-copies` lists them.

## Things to know

- Dates come from the `.json` files, so they match what Google Photos showed. Without them, the photo's own data is used.
- Edited photos appear as a second file (`name-edited.jpg`). Expect them to show up as a similar group.
- Videos and `.json` files are skipped. Live Photo videos are not read.
- Keep the export folder around. The toolkit reads from it every time you rescan; a rescan of an unchanged folder is quick.
- The toolkit finds and organises copies on your computer. It does not change your Google Photos library.
  Removing duplicates online is a manual step in the Google Photos app, after you have reviewed a report.