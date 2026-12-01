import Foundation

enum PathDecision: Equatable {
    case open(URL)
    case revealOnly(URL)
    case rejected(String)
}

struct PathGuard {
    static let deniedPrefixes = [
        "/System",
        "/usr",
        "/bin",
        "/sbin",
        "/etc",
        "/private/etc",
        "/Library/Keychains",
    ]

    static let nonExecutableExts: Set<String> = [
        "app", "command", "sh", "zsh", "bash", "pkg", "dmg", "mpkg",
        "scpt", "applescript", "workflow", "action", "tool", "bin", "out",
    ]

    static func allowedRoots(projectRoot: URL, artifactsRoot: URL) -> [URL] {
        let roots = [
            artifactsRoot.standardizedFileURL.resolvingSymlinksInPath(),
            projectRoot.appendingPathComponent(".runtime/uploads").standardizedFileURL.resolvingSymlinksInPath(),
            projectRoot.standardizedFileURL.resolvingSymlinksInPath(),
            FileManager.default.homeDirectoryForCurrentUser.standardizedFileURL.resolvingSymlinksInPath(),
        ]
        var unique: [URL] = []
        for r in roots where !unique.contains(where: { $0.path == r.path }) {
            unique.append(r)
        }
        return unique
    }

    static func validateResolved(
        _ rawPath: String,
        projectRoot: URL,
        artifactsRoot: URL,
        forOpen: Bool
    ) -> PathDecision {
        let trimmed = rawPath.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.hasPrefix("/") else {
            return .rejected("仅支持绝对本地路径")
        }
        let resolved = URL(fileURLWithPath: trimmed).standardizedFileURL.resolvingSymlinksInPath()
        let path = resolved.path

        for denied in deniedPrefixes {
            if path == denied || path.hasPrefix(denied + "/") {
                return .rejected("禁止访问系统保护目录")
            }
        }

        let roots = allowedRoots(projectRoot: projectRoot, artifactsRoot: artifactsRoot)
        let insideAllowed = roots.contains { root in
            path == root.path || path.hasPrefix(root.path + "/")
        }
        guard insideAllowed else {
            return .rejected("路径超出工作台授权范围")
        }

        guard FileManager.default.fileExists(atPath: path) else {
            return .rejected("文件或目录不存在")
        }

        if forOpen {
            let ext = resolved.pathExtension.lowercased()
            if nonExecutableExts.contains(ext) {
                return .revealOnly(resolved)
            }
            var isDir: ObjCBool = false
            FileManager.default.fileExists(atPath: path, isDirectory: &isDir)
            if !isDir.boolValue && ext.isEmpty && FileManager.default.isExecutableFile(atPath: path) {
                return .revealOnly(resolved)
            }
        }
        return .open(resolved)
    }

    static func runSelfCheck(projectRoot: URL, artifactsRoot: URL) -> (ok: Bool, details: [String: Bool]) {
        var results: [String: Bool] = [:]
        if case .rejected = validateResolved("/etc/passwd", projectRoot: projectRoot, artifactsRoot: artifactsRoot, forOpen: false) {
            results["rejects_etc"] = true
        } else {
            results["rejects_etc"] = false
        }
        if case .rejected = validateResolved("relative/file.csv", projectRoot: projectRoot, artifactsRoot: artifactsRoot, forOpen: true) {
            results["rejects_relative"] = true
        } else {
            results["rejects_relative"] = false
        }
        let scriptPath = projectRoot.appendingPathComponent("打开电脑工作台.command").path
        if case .revealOnly = validateResolved(scriptPath, projectRoot: projectRoot, artifactsRoot: artifactsRoot, forOpen: true) {
            results["blocks_command_exec"] = true
        } else {
            results["blocks_command_exec"] = false
        }
        let readmePath = projectRoot.appendingPathComponent("AGENTS.md").path
        if case .open = validateResolved(readmePath, projectRoot: projectRoot, artifactsRoot: artifactsRoot, forOpen: true) {
            results["allows_doc_open"] = true
        } else {
            results["allows_doc_open"] = false
        }
        let allOk = !results.values.contains(false)
        return (allOk, results)
    }
}
