// Reefy wallpaper host: shows a web page behind the desktop icons on the primary display.
// Build and run through ./reefy.sh, or:  swiftc -O wallpaper.swift -o .build/reefy-wallpaper
import Cocoa
import WebKit

let pageURL = URL(string: CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "http://127.0.0.1:8765/")!

final class Host: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!

    func applicationDidFinishLaunching(_ note: Notification) {
        let frame = NSScreen.screens[0].frame
        window = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopWindow)))
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        window.ignoresMouseEvents = true
        window.isOpaque = true
        window.hasShadow = false
        window.backgroundColor = .black
        web = WKWebView(frame: NSRect(origin: .zero, size: frame.size), configuration: WKWebViewConfiguration())
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        window.contentView = web
        window.setFrame(frame, display: true)
        window.orderFront(nil)
        web.load(URLRequest(url: pageURL))
        NotificationCenter.default.addObserver(self, selector: #selector(screensChanged),
                                               name: NSApplication.didChangeScreenParametersNotification, object: nil)
    }

    @objc func screensChanged() {
        window.setFrame(NSScreen.screens[0].frame, display: true)
    }

    // The helper may not be up yet (or may restart): keep trying instead of showing a blank desktop.
    func retry() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self.web.load(URLRequest(url: pageURL)) }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { retry() }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { retry() }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { retry() }
}

let app = NSApplication.shared
let host = Host()
app.delegate = host
app.setActivationPolicy(.accessory)
app.run()
