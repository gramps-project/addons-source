# Expanded Ancestor Tree

Expanded Ancestor Tree is a graphical report that draws the direct ancestors of one person, and can also show the brothers and sisters, aunts and uncles, cousins, spouses and descendants around them. It helps you see each branch of the family next to the direct line, instead of only the parents and grandparents.

![Expanded Ancestor Tree example](screenshots/1.png)

The report is a heavily modified version of the Ancestor Tree report that comes with Gramps. It was written by Bartok Szabolcs (bszabi05 on the Gramps Discourse forum).

## Features

- Siblings of the center person and siblings of every direct ancestor can be shown, each in their own box next to the person they belong to.
- Cousins and other collateral descendants (the children and grandchildren of the siblings of ancestors) can be added, with their spouses.
- Children and later descendants of the center person can be added.
- Connecting lines use "circuit board" routing: each family gets its own vertical trunk line, moved aside so that it does not run through boxes or on top of other lines.
- Where two lines cross, the horizontal line jumps over the vertical line with a small bridge, so you can follow each line.
- Each family can have its own line color, chosen so that families next to each other do not share a color.
- Boxes have a flat look with the name in bold. The center person has a thick border, and spouses have a light gray background.
- Optional index numbers above the boxes.
- The text in SVG output stays as real text, so it can be searched and edited in a vector drawing program.

## How to use it

1. Install the addon with the Addon Manager in Gramps, from the official Gramps addons list.
2. Open the report from the menu: **Reports > Graphical Reports > Ancestor Tree Expanded**.
3. On the **Tree Options** tab, choose the Center Person and turn on the branches you want to see.
4. Choose an output format and click **OK**.

SVG output is recommended for large trees, because you can zoom in and out freely in a web browser or drawing program. SVG output is always made as one large page without scaling.

## Options

### Tree Options

- **Center Person**: the person whose ancestors are shown.
- **Include descendants of the center person**: adds the children, grandchildren and further descendants of the center person.
- **Include siblings of the center person**: adds the brothers and sisters of the center person.
- **Include siblings of ancestors**: adds the brothers and sisters of every direct ancestor (aunts, uncles, great-aunts, great-uncles and so on). This is on by default.
- **Include cousins (collateral descendants)**: adds the descendants of those siblings of ancestors, with their spouses.
- **Generations**: how many generations of ancestors to show. The center person counts as the first generation.
- **Descendant Generations**: how many generations below a person to follow when adding descendants or cousins.
- **Show Index** and **Start Index**: print a running number above each box, starting at the number you choose. Spouses do not get a number.

### Report Options

- **Report Title**: show or hide a title above the chart.
- **Include a border**, **Include Page Numbers** and **Include Blank Pages**: page settings for printed output.
- **Scale tree to fit**: shrink the tree to the page width, or to the whole page.
- **Resize Page to Fit Tree size**: make the page as large as the tree. This overrides the settings on the Paper Options tab.

### Report Options (2)

The standard Gramps options for name format, living people, private data, translation and date format.

### Display

- **Use random colors for family lines**: draw each family with a different color.
- **Father Display Format** and **Mother Display Format**: the text lines shown in the boxes. These use the same substitution keywords as the Ancestor Tree report, for example `$n` for the name, `$b` for the birth date and `$d` for the death date.
- **Center person uses which format**: choose which of the two display formats is used.

### Advanced

- **Replace Display Format**: a list of text replacements, one per line, written as `Replace this/With this` (for example `United States of America/U.S.A.`).
- **Include a note** and **Note Location**: add a free text note to the chart. `$T` in the note becomes the date of today.
- **inter-box scale factor**: make the space between boxes larger or smaller.

## Limits

- To keep reports from growing out of control, the tree stops at about 400 people. If this happens, Gramps shows a "Tree Truncated" warning. Use fewer generations or turn off some of the include options to see every branch.
- A person is drawn only once, even when they appear in more than one place in the family (for example after cousin marriages).
- Spouses are shown for families that have children.

## Feedback

Questions, bug reports and ideas are welcome in the Gramps Discourse forum topic for this addon: [Expanded Ancestor Tree: Smart routing, siblings, and cousins](https://gramps.discourse.group/t/9891).

