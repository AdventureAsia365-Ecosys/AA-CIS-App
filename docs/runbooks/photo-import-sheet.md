# Tour photos: folder names and the photo import sheet

For the content staff. Where: CIS admin › Content › Photos › **Import sheet**.

## 1. Name each tour folder after the tour SKU

Photos still come from the Google Drive folders of each country, as before. What changes is the folder name.

- Rename each tour folder so that it **starts with the tour SKU**: `BT-09`, or `BT-09 Best of Bhutan`.
- The SKU must be followed by a space, a dash or the end of the name. `BT-09 Best of Bhutan` and `BT-09-Best of Bhutan`
  match `BT-09`; `BT-091` does not.
- The match is exact: a folder that starts with a tour SKU belongs to that tour, nothing is guessed.
- A SKU that two active tours share is never matched. The report lists it as "shared SKU": correct the SKU in the
  source sheet first.
- Then run the photo sync (Content › Photos › Sync) or wait for the daily sync (04:00 Vietnam time).

While the old folders are renamed, a folder that still carries the trip name can match its tour by name (the setting
"Photo sync: match a folder by tour name when it has no SKU" in Platform › Settings, on by default). Switch it off when
the report shows no folder matched by name.

### The rename report

The Import sheet tab shows, per country:

| Column | Meaning |
|---|---|
| Tours with a SKU | active tours that have a SKU, out of all active tours |
| By SKU | folders matched by the tour SKU (done) |
| By name only | folders matched by the trip name (still to rename) |
| By hand | folders a person assigned to a tour on the Folders tab |
| Not matched | folders that match no tour |
| Shared SKU | folders whose SKU two tours share (never matched) |

Below it, "Folders to rename" lists each folder still to rename, with the SKU to give it when the tour has one. A tour
without a SKU needs its SKU added in the source sheet (the tour data upload) before its folder can be named after it.

## 2. The photo import sheet

The sheet says what each synced photo is for. It never uploads photos: the photo must already be in Drive and synced.

1. Choose a country at the top of the Photos page and click **Download template**. The file lists every synced photo of
   that country (country, tour SKU, file name, author from the file's own data, and anything imported before).
2. Fill **Photo type** for the photos you want to use. Leave it empty for the others: a row without a Photo type is
   skipped.
3. Choose the file and click **Check (saves nothing)**. The check lists every row with an error or a warning and
   changes nothing.
4. Fix the errors in the file and check again. **Import** is offered once there is no error. Importing the same file
   again changes nothing.

### Columns

| Column | Required | Values |
|---|---|---|
| Country | yes | the country as in CIS (filled in) |
| Photo type | to use the row | Country cover (one per country), Tour cover (one per tour), In article |
| Tour SKU | for Tour cover and In article | the tour SKU; empty for a Country cover |
| File name | yes | the file name in Drive with its extension (jpg, jpeg, png, webp, heic, tif, tiff) |
| Order | no | 1 to 999, In article only (1 shows first) |
| Place | no | the place the photo shows, up to 200 characters |
| Caption | no | up to 300 characters |
| Source | no | where the photo comes from (AA shoot, a supplier, a stock site), up to 200 characters |
| Author | no | the photographer, up to 200 characters |
| Licence | no | AA owned, Reuse allowed, No reuse |
| Valid until | no | the date the licence ends: YYYY-MM-DD or DD/MM/YYYY |
| Identifiable person | no | Yes when a person can be recognised, else No |

The columns ending in "(for reading)" help you find the photo; the import ignores them.

### Rules the check applies

- The photo must be synced and stored, and for a tour row it must be in the folder of that tour (named after the SKU).
- A cover is at least 1,600 pixels wide and an in-article photo at least 1,000 (defaults; the administrator changes them
  in Platform › Settings, "Photo import sheet: narrowest …").
- One file holds at most 1,000 photo rows (default; "Photo import sheet: rows per file").
- One tour cover per tour and one country cover per country. A new cover replaces the previous one.
- A licence that ended before today is a warning: such a photo will be hidden.

### What the business owner decided about use (applied in a later release)

- A photo with a recognisable person is not handed to agencies by default.
- A photo whose licence forbids reuse stays off the agency channels.
- An expired photo is hidden.

The sheet records these facts now; the catalogue starts applying them, and showing the tour cover first, in a later
release.
