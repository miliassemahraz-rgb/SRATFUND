// Mise en forme Word du rapport (H-25). Entrée : rapport.json produit par write.py ; sortie : .docx.
// Usage : node build_docx.js rapport.json sortie.docx
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType, AlignmentType,
  HeadingLevel, ImageRun, LevelFormat, BorderStyle, Footer, PageNumber, PageBreak,
} = require("docx");

const [, , input, output] = process.argv;
const spec = JSON.parse(fs.readFileSync(input, "utf8"));

const INK = "1B2333", MUTED = "5A6275", RULE = "D5D9E2", ACCENT = "1F3A93", SOFT = "E3E8F6";
const BODY = "Calibri", HEAD = "Cambria";
const PAGE_W = 11906, MARGIN = 1300, CONTENT = PAGE_W - 2 * MARGIN; // A4, marges ~2,3 cm

const p = (text, opts = {}) => new Paragraph({
  spacing: { after: 120, line: 300 }, ...opts.para,
  children: [new TextRun({ text, font: BODY, size: opts.size || 22, color: opts.color || INK, bold: opts.bold,
                           italics: opts.italics })],
});

function table(b) {
  const n = b.colonnes.length;
  const small = b.petit;
  // première colonne plus large (libellés), les autres égales
  const first = Math.round(CONTENT * (n > 4 ? 0.34 : n === 4 ? 0.42 : 0.5));
  const rest = Math.floor((CONTENT - first) / (n - 1));
  const widths = [first, ...Array(n - 1).fill(rest)];
  widths[n - 1] += CONTENT - widths.reduce((a, c) => a + c, 0);
  const sz = small ? 15 : 18;
  const border = { style: BorderStyle.SINGLE, size: 4, color: RULE };
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const cell = (text, i, header) => new TableCell({
    width: { size: widths[i], type: WidthType.DXA },
    shading: header ? { type: ShadingType.CLEAR, color: "auto", fill: SOFT } : undefined,
    borders: { top: none, left: none, right: none, bottom: border },
    margins: { top: 50, bottom: 50, left: 80, right: 80 },
    children: [new Paragraph({
      alignment: i > 0 && !header && /^[-\d \s,]+( )?(%|M€|Md€|€)?$/.test(text) ? AlignmentType.RIGHT
        : AlignmentType.LEFT,
      children: [new TextRun({ text: String(text), font: BODY, size: sz, bold: header, color: header ? ACCENT : INK })],
    })],
  });
  return [
    new Paragraph({ keepNext: true, spacing: { before: 200, after: 80 },
                    children: [new TextRun({ text: b.titre, font: BODY, size: 20, bold: true, color: INK })] }),
    new Table({
      width: { size: CONTENT, type: WidthType.DXA }, columnWidths: widths,
      rows: [new TableRow({ tableHeader: true, children: b.colonnes.map((c, i) => cell(c, i, true)) }),
             ...b.lignes.map((r) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, i, false)) }))],
    }),
    p(`Source : ${b.source}`, { size: 16, color: MUTED, para: { spacing: { before: 60, after: 200 } } }),
  ];
}

const children = [
  new Paragraph({ spacing: { before: 2400, after: 200 },
                  children: [new TextRun({ text: spec.titre, font: HEAD, size: 52, bold: true, color: INK })] }),
  new Paragraph({ spacing: { after: 400 },
                  children: [new TextRun({ text: spec.sous_titre, font: BODY, size: 28, color: MUTED })] }),
  new Paragraph({ border: { top: { style: BorderStyle.SINGLE, size: 12, color: INK, space: 8 } },
                  spacing: { after: 120 },
                  children: [new TextRun({ text: `Version du ${spec.date}`, font: BODY, size: 22, color: INK })] }),
  p(spec.faits_ref, { size: 18, color: MUTED }),
  p(spec.mention || ("Chaque chiffre de ce rapport est calculé à partir des résultats validés et renvoie à sa table "
    + "source (annexe). Le commentaire a été rédigé avec l'aide d'un modèle de langue, sans qu'il puisse écrire de "
    + "chiffre lui-même."), { size: 18, color: MUTED }),
  new Paragraph({ children: [new PageBreak()] }),
  // sommaire statique : un champ TOC reste vide à la conversion PDF (LibreOffice ne le recalcule pas)
  new Paragraph({ spacing: { after: 160 },
                  children: [new TextRun({ text: "Sommaire", font: HEAD, size: 34, bold: true, color: INK })] }),
  ...spec.blocs.filter((b) => b.type === "h1").map((b, i) => new Paragraph({
    spacing: { after: 60 }, indent: { left: 0 },
    children: [new TextRun({ text: `${i + 1}.  ${b.texte}`, font: BODY, size: 22, color: INK })] })),
  new Paragraph({ spacing: { after: 360 }, border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE, space: 8 } },
                  children: [] }),
];

for (const b of spec.blocs) {
  if (b.type === "h1") children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(b.texte)] }));
  else if (b.type === "h2") children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(b.texte)] }));
  else if (b.type === "p") children.push(p(b.texte));
  else if (b.type === "puces") for (const it of b.items) children.push(new Paragraph({
    numbering: { reference: "puces", level: 0 }, spacing: { after: 100, line: 300 },
    children: [new TextRun({ text: it, font: BODY, size: 22, color: INK })] }));
  else if (b.type === "table") children.push(...table(b));
  else if (b.type === "image") {
    const w = b.largeur, h = b.hauteur;
    children.push(new Paragraph({ keepNext: true, spacing: { before: 200, after: 60 },
      children: [new ImageRun({ type: "png", data: fs.readFileSync(b.chemin), transformation: { width: w, height: h },
                                altText: { title: b.legende, description: b.legende, name: path.basename(b.chemin) } })] }));
    children.push(p(b.legende, { size: 18, italics: true, color: INK, para: { keepNext: true, spacing: { after: 40 } } }));
    children.push(p(`Source : ${b.source}`, { size: 16, color: MUTED, para: { spacing: { after: 240 } } }));
  } else if (b.type === "saut") children.push(new Paragraph({ children: [new PageBreak()] }));
}

const doc = new Document({
  creator: "eu-strat", title: spec.titre, description: spec.sous_titre, 
  styles: {
    default: { document: { run: { font: BODY, size: 22, color: INK } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: HEAD, size: 34, bold: true, color: INK },
        paragraph: { spacing: { before: 480, after: 180 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: HEAD, size: 26, bold: true, color: INK },
        paragraph: { spacing: { before: 300, after: 120 }, keepNext: true, outlineLevel: 1 } },
    ],
  },
  numbering: { config: [{ reference: "puces", levels: [{ level: 0, format: LevelFormat.BULLET, text: "–",
    alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 360, hanging: 260 } } } }] }] },
  sections: [{
    properties: { page: { size: { width: PAGE_W, height: 16838 },
                          margin: { top: 1300, bottom: 1300, left: MARGIN, right: MARGIN } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [
      new TextRun({ text: "eu-strat · ", font: BODY, size: 16, color: MUTED }),
      new TextRun({ children: [PageNumber.CURRENT], font: BODY, size: 16, color: MUTED })] })] }) },
    children,
  }],
});

Packer.toBuffer(doc).then((buf) => fs.writeFileSync(output, buf));
