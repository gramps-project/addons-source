# Crisp Web Site

CrispWeb is a report for Gramps 6.0 that turns a family tree into a static website you can read locally, publish to a web host, or keep as an archive. Plain language throughout and an intuitive user interface.

## Live demos

- [Public demo](https://robkam.github.io/CrispWeb/public/): multilingual public demo in English and German with privacy enabled.
- [Coverage demo](https://robkam.github.io/CrispWeb/coverage/): full coverage and private demo in English only.

Both demos use fictitious people, places, and dates, and share the same random public-domain Wikimedia Commons media files under their original filenames, which do not necessarily match the entries they illustrate.

## Directories and pages

Depending on your data and report options, CrispWeb generates up to sixteen directories and overview sections (plus optional **Home**, **Introduction**, **Extra**, **Download**, and **Contact** pages):

- **Directories**
  - **Individuals**: People listed alphabetically by surname (paginated by initial letter), linking to each person's profile page.
  - **Surnames**: Cards grouped by surname with counts, linking to everyone who shares that surname.
  - **Families**: Couples listed alphabetically by either partner's surname (paginated by initial letter), linking to each family page.
  - **DNA**: One page per tagged kit sharer, ranking that person's matches from closest to most distant.
  - **Tags**: Records grouped by Gramps tag.
  - **Events**: Events grouped by type, linking to individual event pages.
  - **Places**: Places grouped by country, region, and historical era, linking to each location's timeline and details.
  - **Sources**: Sources grouped by tag (or alphabetically if untagged), linking to individual source pages.
  - **Repositories**: Archives and libraries holding the cited sources.
  - **Address Book**: Recorded postal addresses and telephone numbers.
- **Media**
  - **Media**: Photographs and documents with detail pages and an integrated media viewer.
  - **Thumbnails**: Chronological gallery of image and document previews.
- **Maps**
  - **Place and family maps** draw on OpenStreetMap, OpenTopoMap, Stadia Maps, Google Maps, or a custom tile URL, with an optional historical layer and a Modern/Historical switch.
  - **Heatmaps**: Interactive map views showing where events, surnames, and tags cluster (person and family pages also display place maps when coordinates exist).
- **Meta and utility**
  - **Calendar**: Birthdays, wedding anniversaries, and events organised by month and day.
  - **Statistics**: Summary counts for people, families, events, places, sources, and media.
  - **Updates**: Recently changed records, browsable by record type or date.

## Installation and generating a site

1. Close Gramps.
2. Download [CrispWeb.addon.tgz](https://github.com/robkam/CrispWeb/releases/latest/download/CrispWeb.addon.tgz) and extract the archive into the Gramps user plug-in directory. The archive holds a top-level `CrispWeb` folder with the nine payload files and the compiled translation catalogues, so extracting into the directory below produces the `CrispWeb` folder there. The plug-in directory is:
   - Windows: `%APPDATA%\gramps\gramps60\plugins\`
   - Linux: `~/.local/share/gramps/gramps60/plugins/`
   - macOS: `~/Library/Application Support/gramps/gramps60/plugins/`
3. Start Gramps, open the family tree that you want to publish, and choose **Reports > Web Pages > Crisp Web Site**.
4. Set the destination folder, then choose the pages and the details that you want on the **Crisp Appearance**, **Crisp Trees and Records**, and **Crisp DNA and Tags** tabs.
5. Generate the site, then open `index.html` in the destination folder.

To publish the site, upload the whole destination folder to your web host. The site needs no server of its own.

## Report options

### Report Options

- **Filter** (default: **Shows the entire database**): States the scope of the site. The five built-in choices read **Shows the entire database**, **Shows descendants of X**, **Shows descendants of X and their spouses**, **Shows ancestors of X**, and **Shows people sharing an ancestor with X**, where X is the Filter Person, and custom person filters follow them.
- **Filter Person**: The centre person that the built-in filters are built around. The picker lists everyone in the tree, and a search box narrows the list.
- **Add a footer line stating the site's scope** (default: off): Adds one line at the end of every page footer. **Footer line wording** on the **Site Identity** tab selects **Shows ...** (restates the Filter choice, built-in person filters link the Filter Person's name, custom filters state their own name), **Created for ...** (the entire database filter links the Filter Person, built-in person filters link the filter name to the Filter Person's page, custom filters state their own name without a link), or **Custom text** (the words in **Custom footer text**, falling back to **Shows ...** when empty). The line is left off when a person filter's Filter Person is not part of the site.

### Crisp Appearance

- **Color theme** (default: **Slate**): Selects one of the 22 Tailwind colour palettes for light, dark, and print views (displayed as **Colour theme** in British English).
- **Portrait size** (default: **Standard (240px)**): Caps desktop portrait width at **240px**, **Medium (300px)**, or **Large (360px)** without enlarging smaller images.
- **Portrait attribute** (default: **Portrait**): Names the attribute used to pick a record's lead image (see **Portraits** below).
- **Use first gallery image when no portrait is marked** (default: off): Falls back to the first public image in a record's gallery when no portrait marker is present.
- **Show media gallery open** (default: off): Opens the media gallery card by default on record pages instead of leaving it collapsed.
- **Base media path override** (default: empty): An optional folder used instead of **Edit > Preferences > Family Tree > Base media path** for a single report run. Relative media paths resolve against this folder without changing database preferences; leave it empty to use the Family Tree preference.
- **Ask search engines not to index this site** (default: off): Adds a `robots` meta tag asking search engines to exclude the site.
- **Open external links in new tab** (default: off): Opens `http://` and `https://` links in a new browser tab.

### Crisp Trees and Records

- **Ancestor tree on person pages** (default: on), **Ancestor tree generations** (default: **4**, range **2** to **12**), and **Show ancestor tree open** (default: off): Controls the collapsible text ancestor tree on person pages.
- **Descendant tree on person pages** (default: on), **Descendant tree generations (0 for all)** (default: **0**, range **0** to **99**), and **Show descendant tree open** (default: off): Controls the collapsible text descendant tree on person pages.
- **Group sources by tag** (default: on): Groups the Sources directory by Gramps tag with a companion **By title** directory.
- **Show source references open** (default: off): Opens the bibliography card on record pages instead of leaving it collapsed.

### Crisp DNA and Tags

- **Include tag directory** (default: on): Generates the Tags directory and links record tags to it when **Tags** is enabled on the **Display** tab; untick to show tags as plain text.
- **Hide tags**: Comma-separated tag names to omit from record pages and the Tags directory.
- **Remap event types**: Comma-separated `old=new` replacements for displayed event labels (for example `LVG=Living, CENS=Census`).
- **Hide event types**: Comma-separated event types to omit from event rosters and directories.
- **Include DNA directory** (default: off), **Show DNA matches open** (default: off), **Minimum DNA match cM threshold** (default: **40**), **Minimum DNA longest segment (cM)** (default: **15**), **Show every DNA comparison** (default: off), and **Hide DNA match tags** (default: off): Controls the DNA directory and match cards (see **DNA** below).

### Site Identity

- **Website title** (default: **My Family Tree**): The name stated in the page header, the browser tab, and the page titles.
- **Site banner image** and **Banner description (alt text)**: Optional wide header banner and its accessible description.
- **Site badge image**, **Badge description (alt text)**, and **Show border around site badge** (default: on): Optional square header crest or logo, its accessible description, and its 1px hairline border.
- **Footer line wording** (default: **Shows ...**): States the wording of the optional footer line: **Shows ...** restates the Filter choice, **Created for ...** leads with Created for, and **Custom text** states the words in **Custom footer text**.
- **Custom footer text** (available when **Footer line wording** is **Custom text**; default: empty): The footer line as written, without a link; empty falls back to **Shows ...**.

### Contact

- **Include contact page** (default: off): Generates the Contact page and its navigation entry from the details below. Without any contact detail, no Contact page is created.
- **Use Gramps Researcher details** (default: off): Uses the name, address, and email recorded in **Edit > Preferences > Researcher**. The seven matching fields below are then greyed out and show the Researcher values. Untick it to state the fields from the dialog alone.
- **Contact name**: Name or organisation shown on the Contact page and in the footer copyright notice. Leave it empty to omit the name and the copyright notice.
- **Email**: Email address shown on the Contact page. A standard address becomes a mailto link; any other text is shown as written, so a public site can state an obfuscated address such as `info at example dot com`.
- **Telephone**: Telephone number shown on the Contact page.
- **Website**: Website address or text shown on the Contact page. Separate multiple entries with commas or semicolons; `http://` and `https://` entries become links.
- **Social media**: Social media links or handles shown on the Contact page, for example Mastodon, GitHub, or BlueSky. Separate multiple entries with commas or semicolons.
- **Address**, **City**, **State / Province**, **Postal / ZIP code**, and **Country**: Postal details shown on the Contact page. Each empty field is omitted.
- **Contact note**: Optional Gramps Note displayed on the Contact page.
- **Contact image**: Optional Gramps Media image displayed on the Contact page.

## Publishing a public site

1. In Gramps, choose **Reports > Web Pages > Crisp Web Site**.
2. On the **Report Options** tab, untick **Include data marked private**.
3. On the same tab, set **Years from death to consider living** so that a recent death is treated with the same care as a living person; a value of 5 to 10 suits most families.
4. On the same tab, set **Living People** to the treatment you want. The five choices are:
   - **Included, and all data**: keeps living people and all their details, for a private family site.
   - **Full names, but data removed**: keeps the full name and hides dates, places, media, and notes.
   - **Given names replaced, and data removed**: shows `Living <Surname>` (translated in other languages, such as `Lebend <Surname>` in German) and hides all details.
   - **Complete names replaced, and data removed**: shows plain `Living` (translated, such as `Lebend` in German) and hides all details; recommended for most public sites that keep family connections intact.
   - **Not included**: removes living people completely.
5. On the **Crisp Appearance** tab, tick **Ask search engines not to index this site** if you want to keep the site out of search results, and on the **Crisp DNA and Tags** tab optionally use **Hide tags** or **Hide event types** to omit working labels or housekeeping events.
6. On the **Crisp DNA and Tags** tab, tick **Include DNA directory** if you want the dedicated DNA directory tab for your deceased relatives (living and private relatives remain protected by steps 2 and 4).
7. Generate the site and upload the folder.

CrispWeb overrides Gramps's own *Edit > Preferences > Text* placeholder, so a site never shows `[Living] [Living]`, and every connected living relative stays visible in descendant trees without branches collapsing.

A person with no birth or death date counts as living, so the setting in step 4 applies to them. When you know an undated person is dead, add a **Death** event with an estimated date such as `before 2026`; that is enough.

To keep one DNA tested person's results off the site while their page stays, tag that person `No DNA publication`. Their page then states no DNA, and the tag appears neither beside the name nor in the Tags directory.

A living person who shared a kit states no kit on a restricted site unless the record carries a `DNA Pseudonym` attribute, so add that attribute only with permission and read **DNA** below before a public site is generated.

## Sharing one side of the family

Tag the people you want on the site, including the partners of those people and any disconnected DNA matches that belong to that side. In the People view select the rows to tag, then use the Tag button or the menu to apply the tag in bulk. Create a custom person filter in Gramps with the rule **People with the <tag>**, where <tag> is the tag you applied. In the report dialog open **Filter** on the **Report Options** tab and pick that custom filter from the dropdown. The site then states that side of the family, and the Filter choice supplies its own footer line.

## Entering data cleanly in Gramps

The pages show the records exactly as you enter them, so a little care in Gramps gives a far better site.

### Names

- Keep the name that the person used as the main name, whether that is a birth name or an affirmed name.
- Add a dated alternate name for a later title, suffix, or localised form, such as a `Dr.` prefix, a `Sr.` suffix, or an emigration name written in the language of the new country. The Summary card states the primary name first and each alternate name with its date beneath it.
- Mark a prior birth name Private when the person affirmed a different name, and add a Private note that states the transition. The report leaves a private alternate name and its note off the site while **Include data marked private** stays off, so the page avoids stating a name that the person no longer used.

### Places

- Enter only what you know. Use Gramps's **Enclosed By** tab for the parish, town, county, and country; leave unknown levels out.
- Record each name as the source states it. You can keep the historical name as the main name and add the modern name as a dated alternative, or use the modern name as the main name and keep the historical name as a dated alternative. State the change in a place note either way. Add a name for each website language you need. CrispWeb cannot invent a modern name from an older one.
- Choose the correct place type, such as Country, County, City, Parish, or Building. CrispWeb uses it for organization without displaying it as a separate fact.
- Keep different places separate, even when they share a name. Add any enclosing information that makes the distinction clear, including every parish or jurisdiction that applies.
- A place page lists the events recorded directly at that place. An event at an enclosed building, farm, or address appears on that child page and is reached from **Places in [Village]** rather than repeated in the village ledger.
- A Place record with no linked event or person appears only when **Include unused place pages** is checked under the report's **Include** category, below **Include place pages**.
- Put research doubts in a place note. CrispWeb does not guess missing details; unresolved place labels appear in `place-warnings.txt`.

### Trees

- State each union's relationship type in Gramps (Married, Unmarried, Civil Union, or a custom label such as Partner). The descendant tree labels the union and dates it from the earliest marriage event, and a custom label prints as you wrote it. For a biological-only or non-relationship union, set the custom relationship to `None`: embedded cards name the partner `Other parent:`, the family page states a `None` badge, and trees use the `none.` prefix. Family and Family N headings on person pages open the standalone family page when family pages are included.
- Link each child only to the union whose birth, adopted, or foster child they are, and set the child's relation for each parent (Birth, Adopted, Foster, or Stepchild). A union lists its birth, adopted, and foster children, and stepchildren from another union are not duplicated into a later union. Adopted or Foster appears beside the child's name. A child's Parents card shows birth, adoptive, or foster parents; Stepfamily, Stepfather, and Stepmother appear only when the child is explicitly attached with the Stepchild relationship.
- A person whose selected parental family is adoptive or foster shows a second card, Biological Ancestors, when a distinct birth family exists. The ancestor and descendant trees label the adoption or foster relation and fall back to a baptism or a burial when a birth or death event is absent.
- The trees read unions in marriage order and children in birth order. A person or a family that appears twice, such as the two partners of a cousin marriage, states (see above) rather than repeating the branch.

### Sources

CrispWeb groups the Sources directory by Gramps tag when **Group sources by tag** is checked under **Crisp Trees and Records** (it is on by default). Untagged sources gather under **Untagged**, and a tree with no source tags gets an alphabetical directory instead.

#### Tagging rules

Follow these five rules whenever you add or edit a source. The tag names below are a sample convention for England, Wales, and the Isle of Man; adapt them to your own regions and record types.

1. **One tag per source.** Never put two tags on the same source. Every source belongs in one primary category, so it appears once on the Sources page.
2. **Tag by what the document is, not where you found it.** Do not create tags for websites (such as FindMyPast) or county collections (such as Lancashire or Cheshire). Where a record is kept belongs in the Repository or the Source Title, not in the tag.
3. **Keep certificates, indexes, and church registers separate.**
   - Use **Certificate** when you hold the full civil certificate, with its parents, occupations, witnesses, and addresses.
   - Use **Index** when you hold a civil registration index reference alone, with its quarter, volume, and page. The two stay apart, so you can see at a glance which certificates you still need to order.
   - Use **Baptism**, **Parish Marriage**, and **Burial** for entries of a church or chapel register.
4. **Keep census tags by year and jurisdiction.** Use `[Year] Census E&W` for England and Wales, `[Year] Census IoM` for the Isle of Man, and `1939 Register` for the 1939 National Register. Never put both E&W and IoM on the same census source.
5. **Use singular, plain names for everything else.** Keep one clear tag per evidence type:
   - **Vital and church:** `Birth Certificate`, `Birth Index`, `Baptism`, `Marriage Certificate`, `Marriage Index`, `Parish Marriage`, `Death Certificate`, `Death Index`, `Burial`
   - **Death and estate:** `Memorial` (headstones), `Obituary` (newspaper and funeral notices), `Probate and wills`
   - **Military and maritime:** `Army Service`, `Merchant Navy`
   - **Personal, civic, and visual:** `Identity papers`, `Maps`, `Oral testimony`, `Photograph`, `Telephone directory`

### DNA

**Tag only the kit sharers.** A person states a DNA page when the record carries the tag `DNA`, which means that the test results or the exported match list of that person were shared with you. One person's kits and companies combine on that person's one page. A relative who is only a match of a kit states no tag and no DNA page of its own; their ordinary person and family pages state the kits that match them.

**Getting matches from testing sites.** FamilyTreeDNA offers a free CSV download. MyHeritage, AncestryDNA, and 23andMe do not. To add matches from those sites:

- **Small lists:** copy the matches you want to publish into Gramps by hand using the note format below.
- **Large lists:** keep them in a spreadsheet first, or (after checking the site's terms of service and privacy settings) export them with a third-party browser extension such as Genealogy Assistant. Filter the list to the matches that matter, then use a spreadsheet or AI assistant to format the 2-line notes for Gramps.

Do not import thousands of raw matches into Gramps, and back up your tree before running any script or bulk import. In endogamous populations (such as Ashkenazi Jewish, Romani, Acadian, island, or certain Middle Eastern and South Asian communities), total cM stacks up across many tiny segments and predicted cousin labels are unreliable. Filter by **longest shared segment** (for example, 15 to 30+ cM) rather than relying on total cM or predicted relationship labels alone, and keep only matches you have reviewed.

- Double-click the person whose DNA was tested, open the **Associations** tab, and click **+**.
- Choose the person they match, and replace the suggested word in **Association** with `DNA`, or with the shared amount, such as `89.4 cM`.
- Open the **Notes** tab in the same window, click **+**, and state the figures on the first line, the company on the second, and your own notes from the third.

The first line is enough on its own. Any of these works:

```
229 cM, 12 segments
```

```
229, 12
```

```
Chromosome,Start Location,End Location,Centimorgans,SNPs
6,6358001,18115715,19.6,7424
7,150135758,154205894,10.9,2816
```

- A line with units: the first `cM` figure is the shared total, a figure after the word `longest` is the longest segment, and `N segments` is the number of segments. Later figures in the note are ignored.
- A line without units: the first number is the shared cM and the second is the number of segments.
- A pasted match list: one line per segment, or one row of a spreadsheet beneath its header.

The second line states the company and nothing else, and the directory names it beside the figures. If you do not know which company tested the kit, leave the second line empty or write `Unknown`. A label that a picker writes in place of a company states `Unknown` and is discarded: `Not Set Yet`, a chip number alone, a bare number, an upload site, or an imported label that names no company. Any other line is kept and prints as part of the note.

```
229 cM, 12 segments
AncestryDNA

Shared with the cousin in Montréal; the paper link is still unfound.
```

| Company | Also accepted |
| - | - |
| AncestryDNA | `Ancestry`, `ancestry.com`, `AncestryDNA V3` |
| 23andMe | `23andme`, `23 and me`, `23&Me`, `23etmoi`, `23andMe V3`, `V4`, `V5` |
| FamilyTreeDNA | `familytreedna`, `FTDNA`, `Oxford (FTDNA)` |
| MyHeritage | `My Heritage`, `MyHeritage V1`, `V2` |
| Living DNA | `livingdna` |
| Nebula, tellmeGen, Genera, Genotek, Mein Erbe, NatGeo, Perkin Elmer, Sequencing.com, ToTheLetter DNA, FullDNA, BH2BU | the name as written |

- A chip generation such as `V4` or `V4Chip` is accepted after a company and never on its own, so `MyHeritage V2` states MyHeritage and a bare `V2` states `Unknown`.
- A kit that the upload site labelled as migrated states its company in the last letter: `Migration - F2 - A` is AncestryDNA, `Migration - V4 - M` is 23andMe, `Migration - F2 - F` or `- T` is FamilyTreeDNA, and `Migration - F2 - H` is MyHeritage. A `P` label is a phased kit and a `Z` label is miscellaneous, so both state `Unknown`.
- The upload site where kits meet is not the company that tested the kit, so `GEDmatch` states `Unknown`.

Everything below the second line is the note. In a report that includes private records it appears on the DNA Matches card under the note's label, such as `Note: Association Note`, exactly as you wrote it, addresses included. A report without private records states no note.

A match prints only at or above the two limits in the report options: 40 cM total and 15 cM longest segment by default. A person who matches through several services prints once, with their closest figure and the services named; tick **Show every DNA comparison** for one row per service.

**Notes stay private, sources do not.** A note on a DNA match never appears on a published site. A source you cite is listed in the Sources directory under its title, so name a source as though its title were public.

Two tags belong to the DNA pages, and you create them in Gramps before you give them out. `Unplaced DNA match` states a relative whom DNA confirms while the documentary connection is unfound; the page states one line under the name in place of the tag. `No DNA publication` withholds one tested person's results from the site while their page stays; the tag appears neither beside the name nor in the Tags directory.

**Living kit sharers and `DNA Pseudonym`.** A living person who shared a kit should state the label that may be published. Add an attribute to that person, set its type to `DNA Pseudonym`, and give it a value such as `Kit A`, with the person's permission. On a site that restricts living people, that kit then publishes under the label as plain unlinked text, and the record of the person states no DNA card that leads to the label. A living tagged person without the attribute states no kit on that site while the page of the record stays as the living settings state it. Keep the real name and any raw identifying kit number out of public notes and out of the pseudonym itself.

**Provenance notes and `DNA Note`.** Add an attribute to each tested person and set its type to `DNA Note`. State which service tested the kit and whether GEDmatch or other results were added manually, for example `Tested with 23andMe; additional matches added manually from GEDmatch.` The note states beneath the banner of the kit card on the person page and above the roster on the kit page of the directory. The Other details card of the person states no line of it. Mark the attribute Private to withhold it from a site that leaves Include data marked private off.

One kit page can list a single testing company while another combines multiple companies and GEDmatch comparisons. Each match row states the service of its own comparison. A kit whose matches come from one test therefore lists that company alone. A kit whose matches were gathered across tests lists each service and the manually added GEDmatch comparisons. A row states the original testing service where the record names it, or `Unknown` when the record names only GEDmatch, because GEDmatch is a comparison site rather than a testing company.

**Keep the tree entry focused.** Enter the tested person and their parents, then continue the ancestry of the tested or matching parent with only that parent's set of grandparents. Keep the wider family of an untested spouse in notes rather than creating extra tree branches or duplicate descendant trees, so the pedigree of the site states the lines that DNA actually traces.

**Displayed evidence, never speculation.** CrispWeb states the figures and notes you recorded and never estimates a relationship from a centimorgan figure. Ordinary correspondence between two people, such as a `Family correspondence` association with its own note and citation, stays an ordinary association in the Associations card and states no DNA evidence.

A person whose records point to a family but do not prove the link is a different matter: keep that in a tag of your own, such as `Unknown Connection`, and the site states it beside the name like any other tag.

### Images

- CrispWeb never resizes an image. Save it at the size that you want the page to show.
- Portraits display at up to 240 pixels wide by default. The **Portrait size** setting under Crisp Appearance increases this to `Medium (300px)` or `Large (360px)` without stretching smaller files.
- Save portrait files at 480 to 720 pixels wide so they stay sharp on high-resolution screens. On phones and printed pages, portraits stay compact at 180 pixels wide.
- Gramps prefers a relative media path, so state the folder that holds your photographs under **Edit > Preferences > Family Tree**, in the **Base media path** field, and keep the media paths of your records relative to that folder. A relative path survives a move to another folder, another computer, or a restored backup, and CrispWeb resolves every file through that setting. The **Base media path override** under Crisp Appearance overrides that preference for a single report run without changing database preferences.
- Large files online waste storage space and slow the browser, so crop and compress a scan before you import it into Gramps.
- The **Site banner image** and **Site badge image** settings under Site Identity place a header banner and a header badge on every page.
- Every page loads the header images, so smaller file sizes are better. A wide horizontal banner works best around 1600 pixels wide by 140 to 160 pixels tall (an aspect ratio of roughly 10:1 or 11:1). Because computer screens vary in width, the browser crops the top and bottom edges to fit: leave about 15% to 20% breathing space above and below your main subject so nothing important is cut off.
- A square badge works best at 192 by 192 pixels (a transparent PNG, WebP, or SVG is allowed).
- **Show border around site badge** under Site Identity is enabled by default, so the badge carries the same 1px hairline border and rounded corners as a record portrait. Untick it when the badge has a transparent background, so the transparent areas stay unframed.
- The banner and badge descriptions are optional: leave them empty when the images are decorative chrome or repeat the site title. Supplying an empty description generates alt="", the web standard that tells screen readers the image is decorative chrome and to skip it completely, so listeners are not interrupted on every page.
- A transparent PNG, WebP, GIF, or SVG omits the 1px hairline border on every record surface, which covers a portrait, a gallery thumbnail, a media directory preview, a thumbnail page card, and a media detail image. Add a `Border` attribute with the Value `yes` (or `Portrait border: yes`) to a record or its media reference when a transparent artwork needs the frame after all.

### Portraits

To choose the portrait of a person, family, place, event, or source:

1. Open the record and go to the Gallery tab.
2. Double-click the chosen portrait or lead image.
3. Open Reference Information, then Attributes.
4. Add an attribute with the Type `Portrait` and the Value `yes` or left blank.

The marker chooses the image, so the order of the gallery never decides it. To use another attribute name, change **Portrait attribute** under Crisp Appearance. An existing tree whose records carry no marker can tick **Use first gallery image when no portrait is marked** under Crisp Appearance to fall back to the first public image in each gallery. To mark many records at once, run `tools/mark_portraits.py` on an exported `.gramps` file.

- An oval or transparent portrait omits its 1px rectangular border by default, so the artwork stays unframed. A companion Border: yes (or Portrait border: yes) attribute restores the frame, and setting the Portrait attribute value to no-border (or frameless), or adding a Border: no (or Portrait border: no) attribute, states the frameless form explicitly.
- When a portrait is one face in a group photo, set a selection rectangle on that media reference in Gramps and the record portrait crops to that region, at the region's own proportions and without a separate image file being created. On the Media page of the full group photo, hovering or tabbing onto the picture reveals the tagged face boxes and clickable links to each person.

## Maps

### Primary map services

1. Open the report and choose the **Place Map Options** tab.
2. Set **Map service** to one of the services below.

- **OpenStreetMap (modern, free)**: the default modern map, with no account.
- **OpenTopoMap (topographic contours, free)**: a topographic modern map, with no account.
- **Stadia Maps (Stamen and Alidade styles)**: choose a **Stadia map style** (`Toner`, `Terrain`, `Watercolor`, or `Alidade Smooth`) and paste your key in **Stadia Maps API key**.
- **Google Maps (API key required)**: paste your key in **Google maps API key**.
- **Custom Map URL (XYZ tiles)**: paste a tile template that states `{z}`, `{x}`, and `{y}`, with an optional **Custom map attribution** and **Custom map API key**.

Notes:

- The map options stay available only while a map feature is on. Turn on **Include Place map on Place Pages**, **Include Family Map Pages with all places shown on the map**, or **Include heatmap pages** to reach them.
- A site opened from a local folder shows no map background. A desktop browser sends no `Referer` header for a `file://` page, and the tile services refuse the request without one. Serve the folder over HTTP to preview the maps, then open `http://localhost:8000/`. An uploaded site shows the tiles normally.

```
cd "<path-to-generated-site>"
python -m http.server 8000
```

### Historical map layers

1. Under **Place Map Options**, set **Historical map layer** to a preset Ordnance Survey layer or to **Custom Historical Map URL (XYZ tiles)**.
2. Paste your MapTiler key in **Historical map API key** for a preset layer, or paste a tile template in **Custom historical map URL** with an optional **Custom historical attribution**.
3. Set **Default map view** to `Modern map first` or `Historical map first`.

Notes:

- The preset layers are the UK Ordnance Survey 6-inch (1888-1913), the 1-inch (1919-1947), the 1-inch (1885-1900), and the London 5-foot (1893-1896) maps through MapTiler.
- A historical layer states a `Modern` and a `Historical` switch above each map canvas, so a reader moves between the two maps of a place.
- A historical layer is not available with Google Maps, which uses its own viewer.

### External historical map links

1. Under **Place Map Options**, tick **Show National Library of Scotland links (UK & Ireland)**, **Show Susudata historical links (pre-war Germany & Ostpreussen)**, or **Show OpenHistoricalMap links (worldwide)**.
2. Open a place page and choose the archive beside its coordinates.

Notes:

- The National Library of Scotland link appears only for a place in the United Kingdom and Ireland, and the Susudata link appears only for a place in pre-war Germany and East Prussia.

### API key safety

1. Open your Stadia Maps or MapTiler dashboard.
2. Restrict the key to the domain of your website before you upload the site.

Notes:

- A site is static, so anyone can read a key in the generated page. A domain restriction limits a copied key to your own site.

### Entering coordinates

1. In Gramps, open the place and enter its latitude and longitude, or paste the coordinate pair from Google Maps.
2. Use four decimal places for about 11 m of accuracy and five for about 1 m.
3. To place a record without coordinates, tick **Fall back to enclosing place coordinates when missing** so the map uses the nearest enclosing place that states them.

Notes:

- A coordinate stated from an enclosing place reads as approximate beside the coordinate and on the family map.

## Warnings

- **An undated primary place name overrides the historical names.** An undated name applies to every era, so every event shows it. Date the primary name from the year that the name came into use, and date each alternative name with its own range.
- **One tag per source.** A source that carries two tags is listed twice in a tag-grouped directory, and a reader can no longer tell which category holds it.

## Issues, licence and credits

- Source code and updates: https://github.com/robkam/CrispWeb
- Latest release: https://github.com/robkam/CrispWeb/releases/latest
- Report a bug or ask a question at https://github.com/robkam/CrispWeb/issues
- CrispWeb is licensed under GPL-2.0-or-later.
- CrispWeb is maintained by Rob Kam. It is an alternative presentation layer for the NarrativeWeb architecture that Serge Noiraud and contributors created for the Gramps project.
- The technical implementation was developed with AI assistance, with the architecture, the design constraints, and the verification of the output directed by the maintainer.
