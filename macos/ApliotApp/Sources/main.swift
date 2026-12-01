import AppKit
import Foundation

if let flagIdx = CommandLine.arguments.firstIndex(of: "--render-notch-preview"),
   flagIdx + 1 < CommandLine.arguments.count {
    let outPath = CommandLine.arguments[flagIdx + 1]
    let ok = NotchPetController.renderPreviewPNG(to: outPath)
    exit(ok ? 0 : 1)
}

if CommandLine.arguments.contains("--self-check") {
    let sup = BackendSupervisor()
    let guardRes = PathGuard.runSelfCheck(projectRoot: sup.projectRoot, artifactsRoot: sup.artifactsRoot)
    let healthy = sup.checkHealth(timeout: 1.5)
    let notchRes = NotchPetController.runSelfCheck()
    let bundleValid = Bundle.main.bundleIdentifier == "ai.veeco.desktop"
    let payload: [String: Any] = [
        "ok": guardRes.ok,
        "bundle_id": Bundle.main.bundleIdentifier ?? "",
        "bundle_valid": bundleValid,
        "project_root": sup.projectRoot.path,
        "artifacts_root": sup.artifactsRoot.path,
        "python_bin": sup.resolvedPythonPath,
        "backend_healthy": healthy,
        "notch_pet": notchRes,
        "path_guard": guardRes.details,
    ]
    if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted, .sortedKeys]),
       let str = String(data: data, encoding: .utf8) {
        print(str)
    }
    exit(guardRes.ok ? 0 : 1)
}

@MainActor
func startDesktopApp() {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.run()
}

MainActor.assumeIsolated {
    startDesktopApp()
}
