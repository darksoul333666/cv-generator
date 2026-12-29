import Foundation
import PDFKit
let out = CommandLine.arguments[1]
var rows: [[String: Any]] = []
for path in CommandLine.arguments.dropFirst(2) {
    let url = URL(fileURLWithPath: path)
    let attrs = try? FileManager.default.attributesOfItem(atPath: path)
    let created = (attrs?[.creationDate] as? Date) ?? Date()
    var text = ""
    var pages = 0
    if let doc = PDFDocument(url: url) { pages = doc.pageCount; text = doc.string ?? "" }
    rows.append(["path": path, "created": ISO8601DateFormatter().string(from: created), "pages": pages, "text": text])
}
let data = try! JSONSerialization.data(withJSONObject: rows, options: [])
try! data.write(to: URL(fileURLWithPath: out))
print(rows.count)
