import Cocoa
import Testing
@testable import MaaFgoConsole

@MainActor
struct RunnerTests {
  @Test func clipboardImageValidation() throws {
    // Use an in-memory bitmap so this test never reads or replaces the user's pasteboard.
    let bitmap = try #require(NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: 1200, pixelsHigh: 4, bitsPerSample: 8,
      samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
      bytesPerRow: 0, bitsPerPixel: 0))
    let png = try #require(bitmap.representation(using: .png, properties: [:]))
    let tiff = try #require(bitmap.tiffRepresentation)
    #expect(MainFlutterWindow.checkedPNG(png, exported: true) == png)
    #expect(MainFlutterWindow.checkedPNG(tiff, exported: true) == nil)
    let converted = try #require(MainFlutterWindow.checkedPNG(tiff, exported: false))
    #expect(converted.starts(with: [137, 80, 78, 71]))
    #expect(MainFlutterWindow.checkedPNG(Data(), exported: false) == nil)
    #expect(MainFlutterWindow.checkedPNG(Data("text".utf8), exported: false) == nil)
  }
}
