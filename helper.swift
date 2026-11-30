// Reefy helper: serves system-wide input *counts* (never key identities) to the wallpaper page.
// Usage: swift helper.swift [port]   (default 8765, binds 127.0.0.1 only)
import Foundation
import CoreGraphics

let port: UInt16 = CommandLine.arguments.count > 1 ? (UInt16(CommandLine.arguments[1]) ?? 8765) : 8765
let baseDir = URL(fileURLWithPath: #filePath).standardizedFileURL.deletingLastPathComponent()

let contentTypes: [String: String] = [
    "html": "text/html; charset=utf-8",
    "json": "application/json",
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "png": "image/png",
    "svg": "image/svg+xml",
]

func stateJSON() -> Data {
    let src = CGEventSourceStateID.combinedSessionState
    let keys = CGEventSource.counterForEventType(src, eventType: .keyDown)
    let clicks = CGEventSource.counterForEventType(src, eventType: .leftMouseDown)
    let moves = CGEventSource.counterForEventType(src, eventType: .mouseMoved)
    let idle = CGEventSource.secondsSinceLastEventType(src, eventType: CGEventType(rawValue: ~0)!)
    let bounds = CGDisplayBounds(CGMainDisplayID())
    let loc = CGEvent(source: nil)?.location ?? .zero  // global coords, origin top-left
    var mx = 0.5, my = 0.5
    if bounds.width > 0 && bounds.height > 0 {
        mx = min(1, max(0, Double((loc.x - bounds.minX) / bounds.width)))
        my = min(1, max(0, Double((loc.y - bounds.minY) / bounds.height)))
    }
    let t = Int64(Date().timeIntervalSince1970 * 1000)
    let s = String(format: "{\"keys\":%u,\"clicks\":%u,\"moves\":%u,\"mx\":%.4f,\"my\":%.4f,\"idle\":%.3f,\"t\":%lld}",
                   keys, clicks, moves, mx, my, idle, t)
    return Data(s.utf8)
}

func sendAll(_ fd: Int32, _ data: Data) {
    data.withUnsafeBytes { (buf: UnsafeRawBufferPointer) in
        var off = 0
        while off < buf.count {
            let n = send(fd, buf.baseAddress! + off, buf.count - off, 0)
            if n <= 0 { if n < 0 && errno == EINTR { continue }; return }
            off += n
        }
    }
}

func respond(_ fd: Int32, _ status: String, _ type: String, _ body: Data, head: Bool = false) {
    let h = "HTTP/1.1 \(status)\r\nContent-Type: \(type)\r\nContent-Length: \(body.count)\r\n"
        + "Access-Control-Allow-Origin: *\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
    var out = Data(h.utf8)
    if !head { out.append(body) }
    sendAll(fd, out)
}

func runHybrid(_ body: Data) -> (ok: Bool, out: Data) {
    func err(_ msg: String) -> (ok: Bool, out: Data) {
        let d = (try? JSONSerialization.data(withJSONObject: ["error": msg])) ?? Data("{\"error\":\"unknown\"}".utf8)
        return (false, d)
    }
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("fathom-hybrid-\(UUID().uuidString).json")
    do { try body.write(to: tmp) } catch { return err("cannot write temp file: \(error.localizedDescription)") }
    defer { try? FileManager.default.removeItem(at: tmp) }
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    proc.arguments = ["python3", baseDir.appendingPathComponent("generate_creature.py").path, "--hybrid", tmp.path, "--json"]
    proc.currentDirectoryURL = baseDir
    let outPipe = Pipe(), errPipe = Pipe()
    proc.standardOutput = outPipe
    proc.standardError = errPipe
    proc.standardInput = FileHandle.nullDevice
    let done = DispatchSemaphore(value: 0)
    proc.terminationHandler = { _ in done.signal() }
    do { try proc.run() } catch { return err("cannot start generator: \(error.localizedDescription)") }
    var outData = Data(), errData = Data()
    let readers = DispatchGroup()
    DispatchQueue.global().async(group: readers) { outData = outPipe.fileHandleForReading.readDataToEndOfFile() }
    DispatchQueue.global().async(group: readers) { errData = errPipe.fileHandleForReading.readDataToEndOfFile() }
    if done.wait(timeout: .now() + 90) == .timedOut {
        proc.terminate()
        if done.wait(timeout: .now() + 2) == .timedOut { kill(proc.processIdentifier, SIGKILL); done.wait() }
        _ = readers.wait(timeout: .now() + 2)
        return err("generator timed out after 90 seconds")
    }
    readers.wait()
    let lastLine = { (d: Data) -> String in
        String(decoding: d, as: UTF8.self).components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }.last(where: { !$0.isEmpty }) ?? ""
    }
    if proc.terminationStatus == 0 {
        let line = lastLine(outData)
        if line.isEmpty { return err("generator printed no spec") }
        return (true, Data(line.utf8))
    }
    let msg = lastLine(errData)
    return err(msg.isEmpty ? "generator exited with status \(proc.terminationStatus)" : msg)
}

func handle(_ fd: Int32) {
    var req = Data()
    var buf = [UInt8](repeating: 0, count: 4096)
    while req.count < 16384 && req.range(of: Data("\r\n\r\n".utf8)) == nil {
        let n = recv(fd, &buf, buf.count, 0)
        if n <= 0 { if n < 0 && errno == EINTR { continue }; break }
        req.append(buf, count: n)
    }
    guard let line = String(decoding: req, as: UTF8.self).components(separatedBy: "\r\n").first else { return }
    let parts = line.split(separator: " ")
    guard parts.count >= 2 else { return }
    let method = String(parts[0])
    let text = "text/plain; charset=utf-8"
    if method == "OPTIONS" {
        sendAll(fd, Data(("HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\n"
            + "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-Control-Allow-Headers: *\r\n"
            + "Content-Length: 0\r\nConnection: close\r\n\r\n").utf8))
        return
    }
    if method == "POST" {
        var target = String(parts[1])
        if let q = target.firstIndex(where: { $0 == "?" || $0 == "#" }) { target = String(target[..<q]) }
        guard target == "/hybrid" else { respond(fd, "404 Not Found", text, Data("not found\n".utf8)); return }
        let json = "application/json"
        guard let sep = req.range(of: Data("\r\n\r\n".utf8)) else {
            respond(fd, "400 Bad Request", json, Data("{\"error\":\"incomplete request headers\"}".utf8)); return
        }
        var length = -1
        for h in String(decoding: req[..<sep.lowerBound], as: UTF8.self).components(separatedBy: "\r\n").dropFirst() {
            guard let c = h.firstIndex(of: ":") else { continue }
            if h[..<c].trimmingCharacters(in: .whitespaces).lowercased() == "content-length" {
                length = Int(h[h.index(after: c)...].trimmingCharacters(in: .whitespaces)) ?? -1
            }
        }
        guard length >= 0 else {
            respond(fd, "411 Length Required", json, Data("{\"error\":\"Content-Length required\"}".utf8)); return
        }
        guard length <= 65536 else {
            respond(fd, "413 Payload Too Large", json, Data("{\"error\":\"body larger than 64 KB\"}".utf8)); return
        }
        var body = Data(req[sep.upperBound...])
        while body.count < length {
            let n = recv(fd, &buf, buf.count, 0)
            if n <= 0 { if n < 0 && errno == EINTR { continue }; break }
            body.append(buf, count: n)
        }
        guard body.count >= length else {
            respond(fd, "400 Bad Request", json, Data("{\"error\":\"request body shorter than Content-Length\"}".utf8)); return
        }
        let result = runHybrid(body.prefix(length))
        respond(fd, result.ok ? "200 OK" : "500 Internal Server Error", json, result.out)
        return
    }
    guard method == "GET" || method == "HEAD" else {
        respond(fd, "405 Method Not Allowed", text, Data("method not allowed\n".utf8)); return
    }
    let head = method == "HEAD"
    var path = String(parts[1])
    if let q = path.firstIndex(where: { $0 == "?" || $0 == "#" }) { path = String(path[..<q]) }
    if path == "/state" {
        respond(fd, "200 OK", "application/json", stateJSON(), head: head); return
    }
    let notFound = { respond(fd, "404 Not Found", text, Data("not found\n".utf8), head: head) }
    guard path.hasPrefix("/") else { notFound(); return }
    var name = String(path.dropFirst())
    if name.isEmpty { name = "index.html" }
    if name.contains("/") || name.contains("\\") || name.contains("..") || name.hasPrefix(".") || name.contains("\0") {
        notFound(); return
    }
    let url = baseDir.appendingPathComponent(name)
    var isDir: ObjCBool = false
    guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir), !isDir.boolValue,
          let body = try? Data(contentsOf: url) else { notFound(); return }
    let type = contentTypes[url.pathExtension.lowercased()] ?? "application/octet-stream"
    respond(fd, "200 OK", type, body, head: head)
}

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write(Data("helper: \(msg): \(String(cString: strerror(errno)))\n".utf8))
    exit(1)
}

signal(SIGPIPE, SIG_IGN)
let listenFD = socket(AF_INET, SOCK_STREAM, 0)
if listenFD < 0 { fail("socket") }
var one: Int32 = 1
setsockopt(listenFD, SOL_SOCKET, SO_REUSEADDR, &one, socklen_t(MemoryLayout<Int32>.size))
var addr = sockaddr_in()
addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
addr.sin_family = sa_family_t(AF_INET)
addr.sin_port = port.bigEndian
addr.sin_addr.s_addr = inet_addr("127.0.0.1")
let bound = withUnsafePointer(to: &addr) {
    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listenFD, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
}
if bound != 0 { fail("bind 127.0.0.1:\(port)") }
if listen(listenFD, 64) != 0 { fail("listen") }
print("Reefy helper listening on http://127.0.0.1:\(port)/  (state: /state, serving \(baseDir.path))")
fflush(stdout)

while true {
    let fd = accept(listenFD, nil, nil)
    if fd < 0 { if errno == EINTR { continue }; usleep(10_000); continue }
    var tv = timeval(tv_sec: 2, tv_usec: 0)
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
    handle(fd)
    close(fd)
}
