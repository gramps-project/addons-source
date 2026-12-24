# Irish Townlands

Select a place in the **Places** view to see which Irish townlands share its
name. The **Irish Townlands** Gramplet lets you compare the matches with a
census return, parish register or land record. It leaves the names,
coordinates and enclosing places in your family tree unchanged.

## Getting started

1. If you already have the Gramplet, go straight to **Places**. Otherwise,
   open **Edit → Addon Manager** and install **Irish Townlands** if it's
   available for your version of Gramps.
2. In **Places**, choose **View → Bottombar** or **View → Sidebar** if the
   bar is hidden. The Bottombar has more room for the results.
3. Click the down arrow at the right of the bar and choose
   **Add a gramplet → Irish Townlands**.
4. Click **Townlands.ie downloads**. On the [downloads page][downloads],
   find the **Townlands** row and choose **download no-geom CSV**.
   Save the file somewhere you can keep it.
5. Use the file picker next to the download link to select
   `townlands-no-geom.csv.zip`. You can use the ZIP directly or select the
   extracted `townlands-no-geom.csv`.

## Looking up a place

Select a townland in **Places**. The first lookup builds an index in memory.
After that, selecting another place updates the results using the same index.

Click a column heading to sort. Compare the county, civil parish, barony and
electoral division with your source. The latitude and longitude help you
locate the townland on a map. Double-click a row to open its Townlands.ie page.

### Which Ballymore?

Suppose a census return gives the townland as **Ballymore** and the county
as **Galway**. Select **Ballymore** in Gramps and sort by **County**.
Two Galway matches even share the same barony, Dunkellin.

| Townland                   | Civil parish  | Electoral division |
| -------------------------- | ------------- | ------------------ |
| [Ballymore][killeenavarra] | Killeenavarra | Killeenavarra      |
| [Ballymore][killora]       | Killora       | Craughwell         |

If the return names **Craughwell** as the electoral division, follow up the
**Killora** match. Check the date and other details in the original record
before editing your tree. A church parish can have different boundaries
from a civil parish.

## How names match

The Gramplet compares the selected place's primary and alternative names
with the Irish, English and alternative names in the download. It matches
complete names, ignoring differences in case, fadas, repeated spaces and
straight or curly apostrophes. For example, `An Baile Mor` matches
`An Baile Mór`.

## Troubleshooting

- **No matches.** Check that the selected place is a townland. A parish or
  street may have no match. Use the townland name on its own. For example,
  `Ballymore, Galway` won't match `Ballymore`. Gramps can store the county as
  an enclosing place. If a source gives another spelling, check the
  alternative names too.
- **A column is blank.** The download has no value for that field.
  Check the original record for the missing detail.
- **Gramps cannot read the file.** Check that you chose the **no-geom CSV**
  for **Townlands**. Files for counties, civil parishes and electoral
  divisions contain different data.
- **The file moved or you downloaded a newer copy.** The Gramplet remembers
  the file path. Select the file again to rebuild the index, even if the
  filename is unchanged.

## Data source

The data file is a separate download. Lookups work offline once you have
the file. Opening a townland page or getting an updated file requires an
internet connection.

Data from [Townlands.ie](https://www.townlands.ie/),
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
available under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).

[downloads]: https://www.townlands.ie/en/page/download/
[killeenavarra]: https://www.townlands.ie/galway/dunkellin/killeenavarra/killeenavarra/ballymore/
[killora]: https://www.townlands.ie/galway/dunkellin/killora/craughwell/ballymore/
