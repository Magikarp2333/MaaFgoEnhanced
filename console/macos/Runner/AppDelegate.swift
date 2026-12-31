import Cocoa
import FlutterMacOS

// The regular Xcode project and the Command Line Tools build share this entry point.
@main
struct ConsoleApplication {
  @MainActor static func main() {
    let application = NSApplication.shared
    let delegate = AppDelegate()
    application.delegate = delegate
    application.setActivationPolicy(.regular)
    delegate.createMenu()
    let visible = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
    let window = MainFlutterWindow(
      contentRect: NSRect(x: 0, y: 0, width: min(1240, visible.width - 40),
                          height: min(830, visible.height - 64)),
      styleMask: [.titled, .closable, .miniaturizable, .resizable],
      backing: .buffered, defer: false)
    delegate.mainFlutterWindow = window
    window.delegate = window
    window.isReleasedWhenClosed = false
    window.title = "MaaFgo Enhanced"
    window.contentMinSize = NSSize(width: 640, height: 480)
    window.configureFlutter()
    window.center()
    window.makeKeyAndOrderFront(nil)
    application.activate(ignoringOtherApps: true)
    withExtendedLifetime((delegate, window)) { application.run() }
  }
}

final class AppDelegate: FlutterAppDelegate, NSMenuItemValidation {
  private var flutterEditor: MainFlutterWindow? {
    guard let window = NSApp.keyWindow as? MainFlutterWindow,
          window.firstResponder is NSTextView else { return nil }
    return window
  }

  func validateMenuItem(_ item: NSMenuItem) -> Bool {
    if item.action == #selector(showUserData(_:)) {
      return FileManager.default.fileExists(atPath: dataDirectory.path)
    }
    guard let command = item.representedObject as? String else { return true }
    if NSApp.keyWindow is MainFlutterWindow { return flutterEditor != nil }
    return NSApp.target(forAction: NSSelectorFromString(command)) != nil
  }

  private var dataDirectory: URL {
    FileManager.default.homeDirectoryForCurrentUser
      .appendingPathComponent("Library/Application Support/MaaFgo Enhanced", isDirectory: true)
  }

  @objc private func checkForUpdates(_ sender: NSMenuItem) {
    (mainFlutterWindow as? MainFlutterWindow)?.editing?.invokeMethod("checkForUpdates", arguments: nil)
  }

  @objc private func showUserData(_ sender: NSMenuItem) {
    NSWorkspace.shared.open(dataDirectory)
  }

  @objc private func editText(_ item: NSMenuItem) {
    guard let command = item.representedObject as? String else { return }
    if let window = flutterEditor {
      // The macOS field editor mirrors Flutter's text for accessibility.
      // Editing that mirror directly leaves the value submitted by Dart stale.
      window.editing?.invokeMethod(command, arguments: nil)
    } else if !(NSApp.keyWindow is MainFlutterWindow) {
      NSApp.sendAction(NSSelectorFromString(command), to: nil, from: item)
    }
  }

  override func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
    true
  }

  override func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool {
    true
  }

  func createMenu() {
    let bar = NSMenu()
    let name = Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String ?? "MaaFgo Console"
    let app = NSMenu(title: name)
    let appItem = NSMenuItem()
    appItem.submenu = app
    bar.addItem(appItem)
    app.addItem(withTitle: "关于 \(name)", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
    if Bundle.main.url(forResource: "MaaFgo", withExtension: nil) != nil {
      app.addItem(withTitle: "检查更新…", action: #selector(checkForUpdates(_:)), keyEquivalent: "").target = self
      app.addItem(withTitle: "在访达中打开用户数据文件夹", action: #selector(showUserData(_:)), keyEquivalent: "").target = self
    }
    app.addItem(.separator())
    app.addItem(withTitle: "隐藏 \(name)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    app.addItem(withTitle: "退出 \(name)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    let edit = NSMenu(title: "编辑")
    let editItem = NSMenuItem()
    editItem.submenu = edit
    bar.addItem(editItem)
    for (title, action, key) in [
      ("剪切", #selector(NSText.cut(_:)), "x"), ("复制", #selector(NSText.copy(_:)), "c"),
      ("粘贴", #selector(NSText.paste(_:)), "v"), ("全选", #selector(NSText.selectAll(_:)), "a")
    ] {
      let item = edit.addItem(withTitle: title, action: #selector(editText(_:)), keyEquivalent: key)
      item.representedObject = NSStringFromSelector(action)
      item.target = self
    }

    let windows = NSMenu(title: "窗口")
    let windowItem = NSMenuItem()
    windowItem.submenu = windows
    bar.addItem(windowItem)
    windows.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    windows.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    windows.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
    NSApp.mainMenu = bar
    NSApp.windowsMenu = windows
    applicationMenu = app
  }
}
