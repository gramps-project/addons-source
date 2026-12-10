// ---------------------------------------------------------------------------
// Gramps TypstDoc default template
//
// Uses the fonts, sizes, indents and borders of the report's Gramps styles,
// with Typst's typography: natural line spacing, collapsing paragraph
// margins, justified body text and light table rules. It expects the
// variables gramps-paper, gramps-rtl, gramps-creator, gramps-toc-title,
// gramps-index-title, gramps-paragraph-styles, gramps-table-styles and
// gramps-cell-styles to be defined before it.
// ---------------------------------------------------------------------------

// Typst warns about each font in a list that is not installed, so the lists
// are short. Libertinus Serif and DejaVu Sans Mono are built into Typst;
// Arial comes with macOS and Windows, Liberation Sans and DejaVu Sans with
// most Linux systems. Typst finds fonts for other scripts by itself.
#let gramps-fonts = (
  serif: ("Libertinus Serif",),
  sans: ("Arial", "Liberation Sans", "DejaVu Sans"),
  mono: ("DejaVu Sans Mono",),
)

#let gramps-no-borders = (top: false, bottom: false, left: false, right: false)

#let gramps-default-paragraph = (
  font: (face: "serif", size: 12, bold: false, italic: false, underline: false, color: (0, 0, 0)),
  align: "left",
  left-margin: 0,
  right-margin: 0,
  first-indent: 0,
  top-margin: 0,
  bottom-margin: 0,
  padding: 0,
  borders: gramps-no-borders,
  background: none,
  level: 0,
)

#let gramps-default-table = (width: 100, columns: (100,))

#let gramps-default-cell = (padding: 0, borders: gramps-no-borders)

#let gramps-alignments = (left: left, right: right, center: center, justify: left)

#let gramps-stroke(borders) = {
  let line = 0.5pt + luma(150)
  (
    top: if borders.top { line } else { none },
    bottom: if borders.bottom { line } else { none },
    left: if borders.left { line } else { none },
    right: if borders.right { line } else { none },
  )
}

#let gramps-text-args(font) = (
  font: gramps-fonts.at(font.face),
  size: font.size * 1pt,
  weight: if font.bold { "bold" } else { "regular" },
  style: if font.italic { "italic" } else { "normal" },
  fill: rgb(..font.color),
)

// A paragraph in a Gramps paragraph style. The leader (e.g. a generation
// number) is placed in the hanging indent when the first indent is negative.
#let gramps-par(name, body, leader: none, align: auto) = {
  let s = gramps-paragraph-styles.at(name, default: gramps-default-paragraph)
  let alignment = if align == auto { s.align } else { align }
  let left-margin = s.left-margin * 1cm
  let first-indent = s.first-indent * 1cm
  let pad-left = calc.max(left-margin + calc.min(first-indent, 0cm), 0cm)
  let hanging = left-margin - pad-left
  // like a tab stop: a leader wider than the hanging indent pushes the text on
  let lead = if leader == none {
    none
  } else {
    context {
      if (measure(leader).width + 0.3em).to-absolute() <= hanging {
        box(width: hanging, leader)
      } else {
        [#leader#h(0.5em)]
      }
    }
  }
  let content = if s.font.underline { underline(body) } else { body }
  set text(..gramps-text-args(s.font))
  // left-aligned paragraphs follow the document (justified) or cell setting
  let par-args = (
    leading: 0.65em,
    first-line-indent: (amount: calc.max(first-indent, 0cm), all: true),
    hanging-indent: hanging,
  )
  if alignment != "left" {
    par-args.insert("justify", alignment == "justify")
  }
  // Margins of adjacent paragraphs add up, so they are insets rather than
  // block spacing (which Typst collapses). Paragraphs without margins, as
  // in most Gramps styles, are still separated by half a line.
  let min-margin = 0.25 * s.font.size * 1pt
  block(
    above: 0pt,
    below: 0pt,
    inset: (
      top: calc.max(s.top-margin * 1cm, min-margin),
      bottom: calc.max(s.bottom-margin * 1cm, min-margin),
    ),
    width: 100%,
    sticky: s.level > 0,
    pad(
      left: pad-left,
      right: s.right-margin * 1cm,
      block(
        width: 100%,
        inset: s.padding * 1cm,
        fill: if s.background == none { none } else { rgb(..s.background) },
        stroke: gramps-stroke(s.borders),
        std.align(
          gramps-alignments.at(alignment, default: left),
          par(..par-args, [#lead#content]),
        ),
      ),
    ),
  )
}

// A table in a Gramps table style. Column widths are percentages of the
// table width, which is a percentage of the usable page width.
#let gramps-table(name, ..cells) = {
  let s = gramps-table-styles.at(name, default: gramps-default-table)
  block(
    width: s.width * 1%,
    above: 0.5em,
    below: 0.5em,
    table(
      columns: s.columns.map(c => c * 1fr),
      stroke: none,
      inset: 0pt,
      ..cells,
    ),
  )
}

#let gramps-cell(name, body, span: 1) = {
  let s = gramps-cell-styles.at(name, default: gramps-default-cell)
  table.cell(
    colspan: span,
    inset: (x: s.padding * 1cm, y: s.padding * 1cm + 0.1cm),
    stroke: gramps-stroke(s.borders),
    {
      set par(justify: false)
      body
    },
  )
}

// An image scaled to fit a box of width x height centimeters, keeping its
// aspect ratio. crop is (x1, y1, x2, y2) in percent of the image size.
#let gramps-media(
  path,
  width,
  height,
  align: "left",
  crop: (0, 0, 100, 100),
  caption: none,
  inline: false,
) = context {
  let natural = measure(image(path))
  let (x1, y1, x2, y2) = crop
  let crop-width = natural.width * (x2 - x1) / 100
  let crop-height = natural.height * (y2 - y1) / 100
  let scale = calc.min(width * 1cm / crop-width, height * 1cm / crop-height)
  let picture = box(
    width: crop-width * scale,
    height: crop-height * scale,
    clip: true,
    place(
      top + left,
      dx: -natural.width * scale * x1 / 100,
      dy: -natural.height * scale * y1 / 100,
      image(path, width: natural.width * scale),
    ),
  )
  let figure = if caption == none {
    picture
  } else {
    block(width: crop-width * scale, breakable: false, {
      picture
      caption
    })
  }
  if inline {
    box(figure)
  } else {
    std.align(gramps-alignments.at(align, default: left), figure)
  }
}

#let gramps-page-number(location) = {
  numbering("1", ..counter(page).at(location))
}

#let gramps-toc() = context {
  let marks = query(<gramps-toc>)
  if marks.len() > 0 {
    if gramps-toc-title != none {
      gramps-par("TOC-Title", gramps-toc-title)
    }
    for mark in marks {
      let level = calc.min(calc.max(mark.value.level, 1), 3)
      let location = mark.location()
      gramps-par("TOC-Heading" + str(level), link(location)[
        #mark.value.key#box(width: 1fr, repeat[.~])#gramps-page-number(location)
      ])
    }
  }
}

#let gramps-index() = context {
  let pages = (:)
  for mark in query(<gramps-index>) {
    let number = gramps-page-number(mark.location())
    let known = pages.at(mark.value, default: ())
    if number not in known {
      pages.insert(mark.value, known + (number,))
    }
  }
  if pages.len() > 0 {
    if gramps-index-title != none {
      gramps-par("IDX-Title", gramps-index-title)
    }
    for key in pages.keys().sorted() {
      gramps-par("IDX-Entry")[#key#box(width: 1fr, repeat[.~])#pages.at(key).join(", ")]
    }
  }
}

// A link to a target in this document. Shows the text without a link if the
// report did not write the target.
#let gramps-local-link(target, body) = context {
  let found = query(label(target))
  if found.len() > 0 { link(found.first().location(), body) } else { body }
}

#set document(author: gramps-creator)
#set page(
  width: gramps-paper.width * 1cm,
  height: gramps-paper.height * 1cm,
  margin: (
    left: gramps-paper.left * 1cm,
    right: gramps-paper.right * 1cm,
    top: gramps-paper.top * 1cm,
    bottom: gramps-paper.bottom * 1cm,
  ),
  footer: if gramps-paper.bottom >= 1 {
    context std.align(center, text(
      font: gramps-fonts.sans,
      size: 8pt,
      fill: luma(100),
      counter(page).display(),
    ))
  },
)
#set text(
  font: gramps-fonts.serif,
  size: 12pt,
  dir: if gramps-rtl { rtl } else { ltr },
  hyphenate: false,
)
#set par(justify: true)
