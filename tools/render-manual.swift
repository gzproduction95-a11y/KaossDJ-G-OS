import AppKit
import CoreText

struct Manual: Decodable {
    struct Page: Decodable {
        let language: String
        let title: String
        let intro: String
        let sections: [[String]]
    }
    let title: String
    let pages: [Page]
}

let args = CommandLine.arguments
guard args.count == 3 else {
    fatalError("Usage: swift render-manual.swift input.json output.pdf")
}
let manual = try JSONDecoder().decode(Manual.self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
let output = URL(fileURLWithPath: args[2])
var bounds = CGRect(x: 0, y: 0, width: 595.28, height: 841.89)
let attributes = [kCGPDFContextTitle: manual.title + " · User Guide", kCGPDFContextAuthor: "KaossDJ-G OS"]
guard let context = CGContext(output as CFURL, mediaBox: &bounds, attributes as CFDictionary) else {
    fatalError("Could not create PDF")
}
let ink = NSColor(srgbRed: 0.09, green: 0.11, blue: 0.15, alpha: 1)
let quiet = NSColor(srgbRed: 0.25, green: 0.30, blue: 0.36, alpha: 1)
let accent = NSColor(srgbRed: 0.12, green: 0.29, blue: 0.59, alpha: 1)
let margin: CGFloat = 52
let width = bounds.width - 2 * margin
var y: CGFloat = 0

func block(_ text: String, size: CGFloat, bold: Bool = false, color: NSColor = ink, spacing: CGFloat = 4) {
    let fontName = bold ? "HiraginoSansGB-W6" : "HiraginoSansGB-W3"
    let font = NSFont(name: fontName, size: size) ?? NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .regular)
    let style = NSMutableParagraphStyle()
    style.lineSpacing = spacing
    let attributed = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: color, .paragraphStyle: style])
    let framesetter = CTFramesetterCreateWithAttributedString(attributed as CFAttributedString)
    let range = CFRange(location: 0, length: 0)
    let measured = CTFramesetterSuggestFrameSizeWithConstraints(framesetter, range, nil, CGSize(width: width, height: 900), nil)
    let height = ceil(measured.height) + 2
    y -= height
    let path = CGPath(rect: CGRect(x: margin, y: y, width: width, height: height), transform: nil)
    let frame = CTFramesetterCreateFrame(framesetter, range, path, nil)
    precondition(CTFrameGetVisibleStringRange(frame).length == attributed.length, text)
    CTFrameDraw(frame, context)
}

func rule(_ at: CGFloat) {
    context.setStrokeColor(NSColor(white: 0.84, alpha: 1).cgColor)
    context.setLineWidth(0.6)
    context.move(to: CGPoint(x: margin, y: at))
    context.addLine(to: CGPoint(x: bounds.width - margin, y: at))
    context.strokePath()
}

for (index, page) in manual.pages.enumerated() {
    context.beginPDFPage(nil)
    context.textMatrix = .identity
    y = 790
    block(manual.title.uppercased(), size: 12, bold: true, color: accent)
    y -= 11
    block(page.title, size: 30, bold: true)
    y -= 10
    block(page.intro, size: 12, color: quiet)
    y -= 18
    rule(y)
    y -= 17
    for section in page.sections {
        block(section[0], size: 13, bold: true)
        y -= 4
        block(section[1], size: 11.5)
        y -= 14
    }
    precondition(y > 66, "Content overlaps footer")
    rule(60)
    y = 48
    let label = page.language == "EN" ? "User Guide" : "使用说明"
    block("KaossDJ-G OS     \(label)     \(index + 1) / \(manual.pages.count)", size: 9, color: quiet)
    context.endPDFPage()
}
context.closePDF()
