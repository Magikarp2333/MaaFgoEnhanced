import Cocoa
import FlutterMacOS
import ImageIO
import UniformTypeIdentifiers

final class MainFlutterWindow: NSWindow, NSWindowDelegate, NSDraggingDestination {
  private(set) var editing: FlutterMethodChannel?
  private var drops: FlutterMethodChannel?
  private var acceptingFiles = false
  private static let filters = [
    "capture": ["json", "txt", "gz", "gzip"], "image": ["png", "jpg", "jpeg", "webp"],
    "png": ["png"], "json": ["json"], "zip": ["zip"],
  ]

  func configureFlutter() {
    let controller = FlutterViewController()
    let initial = frame
    contentViewController = controller
    setFrame(initial, display: true)
    RegisterGeneratedPlugins(registry: controller)
    let messenger = controller.engine.binaryMessenger
    editing = FlutterMethodChannel(name: "maafgo/edit", binaryMessenger: messenger)
    let workshop = FlutterMethodChannel(name: "maafgo/workshop", binaryMessenger: messenger)
    workshop.setMethodCallHandler { [weak self] call, reply in
      switch call.method {
      case "pickFile":
        self?.pickFile(call.arguments, reply: reply)
      case "copyImage", "pasteImage":
        Self.handleClipboard(call, reply: reply)
      default:
        reply(FlutterMethodNotImplemented)
      }
    }
    let channel = FlutterMethodChannel(name: "maafgo/box-drop", binaryMessenger: messenger)
    drops = channel
    channel.setMethodCallHandler { [weak self] call, reply in
      switch call.method {
      case "listen":
        self?.acceptingFiles = true
        self?.registerForDraggedTypes([.fileURL])
      case "stop":
        self?.acceptingFiles = false
        self?.unregisterDraggedTypes()
      default:
        reply(FlutterMethodNotImplemented)
        return
      }
      reply(nil)
    }
  }

  private func pickFile(_ args: Any?, reply: @escaping FlutterResult) {
    guard let params = args as? [String: Any], let kind = params["kind"] as? String,
          let extensions = Self.filters[kind], attachedSheet == nil else {
      reply(FlutterError(code: "dialog", message: "无法打开文件选择器。", details: nil))
      return
    }
    let panel: NSSavePanel
    if let name = params["save"] as? String {
      panel = NSSavePanel()
      panel.nameFieldStringValue = (name as NSString).lastPathComponent
    } else {
      let open = NSOpenPanel()
      open.canChooseDirectories = false
      open.allowsMultipleSelection = false
      panel = open
    }
    panel.allowedContentTypes = extensions.compactMap { UTType(filenameExtension: $0) }
    panel.beginSheetModal(for: self) { response in
      reply(response == .OK ? panel.url?.path : nil)
    }
  }

  // Keep the window visible while Flutter asks about running tasks or unsaved work.
  func windowShouldClose(_ sender: NSWindow) -> Bool {
    NSApp.terminate(sender)
    return false
  }

  func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
    acceptingFiles && sender.draggingSourceOperationMask.contains(.copy) ? .copy : []
  }

  func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
    guard acceptingFiles else { return false }
    let paths = sender.draggingPasteboard.readObjects(
      forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]
    let path = paths?.count == 1 ? paths?.first?.path : nil
    drops?.invokeMethod("file", arguments: path ?? "")
    return true
  }

  // Decode only single-frame images, and check size before allocating a bitmap.
  static func checkedPNG(_ data: Data, exported: Bool) -> Data? {
    let limit = 16 * 1024 * 1024
    guard !data.isEmpty, data.count <= limit,
          let source = CGImageSourceCreateWithData(data as CFData, nil),
          CGImageSourceGetCount(source) == 1,
          let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
          let width = props[kCGImagePropertyPixelWidth] as? Int,
          let height = props[kCGImagePropertyPixelHeight] as? Int,
          width > 0, height > 0, width <= 20_000_000 / height,
          let type = CGImageSourceGetType(source) as String?,
          !exported || (type == UTType.png.identifier && width == 1200),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
    if type == UTType.png.identifier { return data }
    guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]),
          png.count <= limit else { return nil }
    return png
  }

  private static func handleClipboard(_ call: FlutterMethodCall, reply: FlutterResult) {
    let board = NSPasteboard.general
    let copying = call.method == "copyImage"
    let input: Data?
    if copying {
      input = (call.arguments as? FlutterStandardTypedData)?.data
    } else {
      input = board.data(forType: .png) ?? board.data(forType: .tiff)
    }
    guard let input, let png = checkedPNG(input, exported: copying) else {
      reply(FlutterError(code: "image", message: "请使用不超过 16 MB、2000 万像素的静态图片。", details: nil))
      return
    }
    if copying {
      board.clearContents()
      guard board.setData(png, forType: .png) else {
        reply(FlutterError(code: "clipboard", message: "写入剪贴板失败。", details: nil))
        return
      }
      reply(nil)
    } else {
      reply(FlutterStandardTypedData(bytes: png))
    }
  }
}
