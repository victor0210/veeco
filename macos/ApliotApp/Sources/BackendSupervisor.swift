import Foundation

final class BackendSupervisor: @unchecked Sendable {
    let projectRoot: URL
    let artifactsRoot: URL
    let baseURL = URL(string: "http://127.0.0.1:8765")!

    private let lock = NSLock()
    private var childProcess: Process?
    private(set) var ownedProcess = false
    private(set) var lastError: String = ""
    private(set) var resolvedPythonPath: String = ""

    var serviceLogURL: URL {
        projectRoot.appendingPathComponent(".runtime/service.log").standardizedFileURL
    }

    init() {
        self.projectRoot = BackendSupervisor.resolveProjectRoot()
        let envArt = ProcessInfo.processInfo.environment["APLIOT_ARTIFACTS_DIR"]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !envArt.isEmpty {
            self.artifactsRoot = URL(fileURLWithPath: (envArt as NSString).expandingTildeInPath).standardizedFileURL
        } else {
            self.artifactsRoot = self.projectRoot.appendingPathComponent(".runtime/artifacts").standardizedFileURL
        }
        self.resolvedPythonPath = BackendSupervisor.resolvePythonBinary(projectRoot: self.projectRoot) ?? ""
    }

    static func resolveProjectRoot() -> URL {
        let fm = FileManager.default
        if let envHome = ProcessInfo.processInfo.environment["APLIOT_HOME"], !envHome.isEmpty {
            let candidate = URL(fileURLWithPath: (envHome as NSString).expandingTildeInPath).standardizedFileURL
            if fm.fileExists(atPath: candidate.appendingPathComponent("app.py").path) {
                return candidate
            }
        }
        let probes: [URL] = [
            URL(fileURLWithPath: fm.currentDirectoryPath),
            Bundle.main.bundleURL,
        ]
        for start in probes {
            var cur = start.standardizedFileURL
            for _ in 0..<8 {
                if fm.fileExists(atPath: cur.appendingPathComponent("app.py").path),
                   fm.fileExists(atPath: cur.appendingPathComponent("workbench/server.py").path) {
                    return cur
                }
                let parent = cur.deletingLastPathComponent()
                if parent.path == cur.path { break }
                cur = parent
            }
        }
        return fm.homeDirectoryForCurrentUser.appendingPathComponent("Documents/ChatGPT/apliot").standardizedFileURL
    }

    static func enrichedPath(existing: String?) -> String {
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser.path
        var dirs: [String] = [
            "\(home)/.local/bin",
            "\(home)/.npm-global/bin",
            "\(home)/.volta/bin",
            "\(home)/.bun/bin",
            "\(home)/.cargo/bin",
            "/Library/Frameworks/Python.framework/Versions/3.14/bin",
            "/Library/Frameworks/Python.framework/Versions/3.13/bin",
            "/Library/Frameworks/Python.framework/Versions/3.12/bin",
            "/Library/Frameworks/Python.framework/Versions/3.11/bin",
            "/Library/Frameworks/Python.framework/Versions/Current/bin",
            "/opt/homebrew/bin",
            "/opt/homebrew/sbin",
            "/usr/local/bin",
        ]
        let nvmDir = "\(home)/.nvm/versions/node"
        if let entries = try? fm.contentsOfDirectory(atPath: nvmDir) {
            for ver in entries.sorted().reversed() {
                let candidate = "\(nvmDir)/\(ver)/bin"
                if fm.fileExists(atPath: candidate) {
                    dirs.append(candidate)
                    break
                }
            }
        }
        let currentParts = (existing ?? "/usr/bin:/bin:/usr/sbin:/sbin")
            .split(separator: ":")
            .map(String.init)
        var out: [String] = []
        var seen = Set<String>()
        for d in dirs + currentParts + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"] {
            guard !d.isEmpty, !seen.contains(d) else { continue }
            if fm.fileExists(atPath: d) {
                seen.insert(d)
                out.append(d)
            }
        }
        return out.joined(separator: ":")
    }

    static func isPython311OrNewer(_ binaryPath: String) -> Bool {
        let fm = FileManager.default
        guard fm.isExecutableFile(atPath: binaryPath) else { return false }
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: binaryPath)
        proc.arguments = ["-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"]
        proc.standardOutput = Pipe()
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            return proc.terminationStatus == 0
        } catch {
            return false
        }
    }

    static func resolvePythonBinary(projectRoot: URL) -> String? {
        let fm = FileManager.default
        var candidates: [String] = []
        if let envPy = ProcessInfo.processInfo.environment["APLIOT_PYTHON"]?.trimmingCharacters(in: .whitespacesAndNewlines),
           !envPy.isEmpty {
            candidates.append((envPy as NSString).expandingTildeInPath)
        }
        candidates.append(contentsOf: [
            projectRoot.appendingPathComponent(".venv/bin/python3").path,
            projectRoot.appendingPathComponent("venv/bin/python3").path,
            "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
            "/opt/homebrew/bin/python3.14",
            "/opt/homebrew/bin/python3.13",
            "/opt/homebrew/bin/python3.12",
            "/opt/homebrew/bin/python3.11",
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3.14",
            "/usr/local/bin/python3.13",
            "/usr/local/bin/python3.12",
            "/usr/local/bin/python3.11",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ])
        let pathStr = enrichedPath(existing: ProcessInfo.processInfo.environment["PATH"])
        for dir in pathStr.split(separator: ":") {
            candidates.append("\(dir)/python3")
        }

        var seen = Set<String>()
        var fallbackExecutable: String? = nil
        for raw in candidates {
            let resolved = URL(fileURLWithPath: raw).standardizedFileURL.path
            guard !seen.contains(resolved) else { continue }
            seen.insert(resolved)
            guard fm.isExecutableFile(atPath: resolved) else { continue }
            if fallbackExecutable == nil {
                fallbackExecutable = resolved
            }
            if isPython311OrNewer(resolved) {
                return resolved
            }
        }
        return fallbackExecutable
    }

    func tailServiceLog(maxLines: Int = 8) -> String {
        guard let data = try? Data(contentsOf: serviceLogURL),
              let text = String(data: data, encoding: .utf8) else {
            return ""
        }
        let lines = text
            .split(whereSeparator: \.isNewline)
            .map { String($0).trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return lines.suffix(maxLines).joined(separator: "\n")
    }

    func checkHealth(timeout: TimeInterval = 1.5) -> Bool {
        let healthURL = baseURL.appendingPathComponent("health")
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = timeout
        cfg.timeoutIntervalForResource = timeout
        cfg.connectionProxyDictionary = [:]
        let session = URLSession(configuration: cfg)
        let sem = DispatchSemaphore(value: 0)
        var healthy = false
        let task = session.dataTask(with: healthURL) { data, response, _ in
            if let http = response as? HTTPURLResponse,
               http.statusCode == 200,
               let data,
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               (obj["ok"] as? Bool) == true {
                healthy = true
            }
            sem.signal()
        }
        task.resume()
        _ = sem.wait(timeout: .now() + timeout + 0.5)
        session.finishTasksAndInvalidate()
        return healthy
    }

    func ensureBackendRunning(completion: @escaping @Sendable (Bool, Bool) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            if self.checkHealth(timeout: 1.0) {
                self.lock.lock()
                self.lastError = ""
                self.lock.unlock()
                completion(true, false)
                return
            }

            let runtimeDir = self.projectRoot.appendingPathComponent(".runtime")
            try? FileManager.default.createDirectory(at: runtimeDir, withIntermediateDirectories: true)
            let logURL = self.serviceLogURL
            if !FileManager.default.fileExists(atPath: logURL.path) {
                FileManager.default.createFile(atPath: logURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
            }

            guard let pythonBin = BackendSupervisor.resolvePythonBinary(projectRoot: self.projectRoot) else {
                self.lock.lock()
                self.lastError = "未在本机检测到 Python 3.11+（请安装 Python 3.11 及以上版本或设置 APLIOT_PYTHON）"
                self.lock.unlock()
                completion(false, false)
                return
            }
            self.lock.lock()
            self.resolvedPythonPath = pythonBin
            self.lastError = ""
            self.lock.unlock()

            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: pythonBin)
            proc.arguments = ["-u", "app.py", "serve"]
            proc.currentDirectoryURL = self.projectRoot
            var env = ProcessInfo.processInfo.environment
            env["PYTHONUNBUFFERED"] = "1"
            env["PATH"] = BackendSupervisor.enrichedPath(existing: env["PATH"])
            proc.environment = env

            if let logHandle = try? FileHandle(forWritingTo: logURL) {
                logHandle.seekToEndOfFile()
                proc.standardOutput = logHandle
                proc.standardError = logHandle
            }

            do {
                try proc.run()
                self.lock.lock()
                self.childProcess = proc
                self.ownedProcess = true
                self.lock.unlock()
            } catch {
                self.lock.lock()
                self.lastError = "拉起本地服务失败（\(pythonBin)）：\(error.localizedDescription)"
                self.lock.unlock()
                completion(false, false)
                return
            }

            for _ in 0..<32 {
                if self.checkHealth(timeout: 0.5) {
                    completion(true, true)
                    return
                }
                if !proc.isRunning {
                    let tail = self.tailServiceLog(maxLines: 6)
                    self.lock.lock()
                    self.lastError = tail.isEmpty
                        ? "本地服务进程提前退出（退出码 \(proc.terminationStatus)，Python: \(pythonBin)）"
                        : tail
                    self.lock.unlock()
                    completion(false, true)
                    return
                }
                Thread.sleep(forTimeInterval: 0.25)
            }
            let ok = self.checkHealth(timeout: 1.0)
            if !ok {
                let tail = self.tailServiceLog(maxLines: 6)
                self.lock.lock()
                self.lastError = tail.isEmpty ? "本地服务启动超时（端口 8765 未响应）" : tail
                self.lock.unlock()
            }
            completion(ok, true)
        }
    }

    func stopIfOwned() {
        lock.lock()
        let proc = childProcess
        let owned = ownedProcess
        childProcess = nil
        ownedProcess = false
        lock.unlock()
        guard owned, let proc, proc.isRunning else { return }
        proc.terminate()
    }
}
