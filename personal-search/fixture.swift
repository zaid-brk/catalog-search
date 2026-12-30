import Foundation
import CoreGraphics
import CoreText

let topics = [
    "The CPU scheduler chooses which ready process runs next.",
    "A page fault traps into the kernel when a virtual page is absent.",
    "Directory entries map filenames to inode numbers.",
    "Round robin scheduling limits the time each process can run.",
    "A mutex prevents concurrent writes to shared state.",
    "Paging splits virtual memory into fixed size pages.",
    "File permissions control who may read or write a file.",
    "A context switch saves registers before resuming another thread.",
    "A pipe transfers bytes between two processes.",
    "The working set contains recently accessed memory pages.",
    "A disk scheduler can reduce seek time by ordering requests.",
    "Deadlock can occur when threads acquire locks in reverse order.",
    "The file descriptor table records open resources.",
    "A semaphore maintains a counter of available resources.",
    "Memory allocation can leave small gaps between objects.",
    "An interrupt signals completion of a device request.",
    "A journal records filesystem updates for crash recovery.",
    "A process can wait for its child to exit.",
    "The buffer cache keeps frequently read disk blocks in memory.",
    "A symbolic link stores a path to another file.",
    "A system call enters the kernel on behalf of a program.",
    "Copy on write delays copying until a process modifies a page.",
    "A disk partition divides storage into separate volumes.",
    "The kernel checks user pointers before copying data.",
    "Deleting a directory entry reduces the link count.",
    "A shell redirects standard output to a file.",
    "How can a filesystem address large files?\nAn indirect block contains pointers to other disk blocks,\nallowing the filesystem to address larger files.",
    "A checksum helps detect corruption in stored data."
]
let args = CommandLine.arguments
let kind = args.count > 2 ? args[2] : "text"
let output = URL(fileURLWithPath: args[1])
guard !FileManager.default.fileExists(atPath: output.path) else { exit(1) }
var box = CGRect(x: 0, y: 0, width: 612, height: 792)
let options: [String: Any] = kind == "protected" ? [kCGPDFContextOwnerPassword as String: "owner", kCGPDFContextUserPassword as String: "test"] : [:]
let pdf = CGContext(output as CFURL, mediaBox: &box, options as CFDictionary)!
let font = CTFontCreateWithName("Helvetica" as CFString, 16, nil)
let assignment = ["Read the submission guidelines.",
                  "The operating systems assignment is due November 18 at 11:59 PM."]
let sample: [String]
switch kind {
case "assignment": sample = assignment
case "spring": sample = topics.reversed()
case "mixed": sample = ["Vector quantization compresses embeddings into codebooks.", "Scanned receipt total 89.99"]
case "scan", "blank": sample = [""]
default: sample = topics
}
for (i, topic) in sample.enumerated() {
    pdf.beginPDFPage(nil)
    if kind == "mixed" && i == 1 {
        let raster = CGContext(data: nil, width: 1224, height: 1584, bitsPerComponent: 8,
                               bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                               bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        raster.scaleBy(x: 2, y: 2)
        raster.setFillColor(gray: 1, alpha: 1)
        raster.fill(box)
        raster.setFillColor(gray: 0, alpha: 1)
        raster.textPosition = CGPoint(x: 50, y: 660)
        let line = NSAttributedString(string: topic, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font
        ])
        CTLineDraw(CTLineCreateWithAttributedString(line), raster)
        pdf.draw(raster.makeImage()!, in: box)
    } else if kind == "scan" {
        pdf.fill(CGRect(x: 70, y: 680, width: 220, height: 20))
    } else if kind != "blank" {
        let lines = ["Operating systems   /   Page \(i + 1)", ""] + topic.components(separatedBy: "\n")
        for (row, text) in lines.enumerated() {
            let line = NSAttributedString(string: text, attributes: [
                NSAttributedString.Key(kCTFontAttributeName as String): font
            ])
            pdf.textPosition = CGPoint(x: 50, y: 720 - 26 * row)
            CTLineDraw(CTLineCreateWithAttributedString(line), pdf)
        }
    }
    pdf.endPDFPage()
}
pdf.closePDF()
