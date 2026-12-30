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

final class AppDelegate: FlutterAppDelegate {
  override func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
    true
  }

  override func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool {
    true
  }

  func createMenu() {
    let bar = NSMenu()
    let app = NSMenu(title: "MaaFgo Console")
    let appItem = NSMenuItem()
    appItem.submenu = app
    bar.addItem(appItem)
    app.addItem(withTitle: "关于 MaaFgo Console", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
    app.addItem(.separator())
    app.addItem(withTitle: "隐藏 MaaFgo Console", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    app.addItem(withTitle: "退出 MaaFgo Console", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    // Let Flutter handle text editing and the workshop's Command shortcuts.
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
