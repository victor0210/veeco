import Foundation
import UIKit

enum VeecoAPIError: LocalizedError, Sendable {
    case notConnected
    case unauthorized
    case invalidURL
    case serverError(status: Int, message: String)
    case decodingFailed(String)

    var errorDescription: String? {
        switch self {
        case .notConnected:
            return "尚未连接到 Mac 工作台"
        case .unauthorized:
            return "设备会话已失效，请重新输入配对码或扫码绑定"
        case .invalidURL:
            return "无效的终端地址"
        case .serverError(_, let message):
            return message.isEmpty ? "请求失败，请稍后重试" : message
        case .decodingFailed(let detail):
            return "数据解析失败：\(detail)"
        }
    }
}

struct StateFetchResult: Sendable {
    var notModified: Bool
    var etag: String?
    var state: WorkbenchState?
}

struct TaskSSEEvent: Sendable {
    var event: String
    var data: [String: String]
}

struct AgentChatResponse: Sendable {
    var threadID: String?
    var thread: AgentThreadDetail?
    var state: WorkbenchState?
}

private final class PinBox: @unchecked Sendable {
    private let lock = NSLock()
    private var value: String = ""

    func update(_ newValue: String) {
        lock.lock()
        value = newValue
        lock.unlock()
    }

    func get() -> String {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

final class VeecoAPIClient: @unchecked Sendable {
    private let baseURLProvider: @MainActor @Sendable () -> URL?
    private let pinProvider: @MainActor @Sendable () -> String
    private let tokenProvider: @MainActor @Sendable () -> String?
    private let onTokenCaptured: @Sendable (String) -> Void
    private let onUnauthorized: @Sendable () -> Void
    private let pinBox = PinBox()
    private let apiSession: URLSession
    private let streamSession: URLSession

    init(
        baseURLProvider: @escaping @MainActor @Sendable () -> URL?,
        pinProvider: @escaping @MainActor @Sendable () -> String,
        tokenProvider: @escaping @MainActor @Sendable () -> String?,
        onTokenCaptured: @escaping @Sendable (String) -> Void,
        onUnauthorized: @escaping @Sendable () -> Void
    ) {
        self.baseURLProvider = baseURLProvider
        self.pinProvider = pinProvider
        self.tokenProvider = tokenProvider
        self.onTokenCaptured = onTokenCaptured
        self.onUnauthorized = onUnauthorized

        let box = self.pinBox
        let apiConfig = URLSessionConfiguration.ephemeral
        apiConfig.timeoutIntervalForRequest = 30
        apiConfig.timeoutIntervalForResource = 150
        apiConfig.httpMaximumConnectionsPerHost = 6
        apiConfig.httpShouldSetCookies = false
        apiConfig.httpCookieAcceptPolicy = .never
        apiConfig.waitsForConnectivity = false
        let apiDelegate = PinnedProbeDelegate(pinProvider: { box.get() })
        self.apiSession = URLSession(configuration: apiConfig, delegate: apiDelegate, delegateQueue: nil)

        let streamConfig = URLSessionConfiguration.ephemeral
        streamConfig.timeoutIntervalForRequest = 300
        streamConfig.timeoutIntervalForResource = 3600
        streamConfig.httpMaximumConnectionsPerHost = 4
        streamConfig.httpShouldSetCookies = false
        streamConfig.httpCookieAcceptPolicy = .never
        streamConfig.waitsForConnectivity = false
        let streamDelegate = PinnedProbeDelegate(pinProvider: { box.get() })
        self.streamSession = URLSession(configuration: streamConfig, delegate: streamDelegate, delegateQueue: nil)
    }

    deinit {
        apiSession.finishTasksAndInvalidate()
        streamSession.finishTasksAndInvalidate()
    }

    private func buildRequest(
        path: String,
        method: String = "GET",
        body: [String: Any]? = nil,
        extraHeaders: [String: String] = [:],
        timeout: TimeInterval = 30
    ) async throws -> URLRequest {
        guard let base = await baseURLProvider() else {
            throw VeecoAPIError.notConnected
        }
        let pin = await pinProvider()
        pinBox.update(pin)
        var baseStr = base.absoluteString
        while baseStr.hasSuffix("/") { baseStr.removeLast() }
        let normalizedPath = path.hasPrefix("/") ? path : "/\(path)"
        guard let url = URL(string: baseStr + normalizedPath) else {
            throw VeecoAPIError.invalidURL
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout)
        req.httpMethod = method
        req.setValue("Veeco-iOS/1.0 (iPhone; Native SwiftUI)", forHTTPHeaderField: "User-Agent")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token = await tokenProvider(), !token.isEmpty {
            req.setValue("apliot=\(token)", forHTTPHeaderField: "Cookie")
        }
        for (k, v) in extraHeaders {
            req.setValue(v, forHTTPHeaderField: k)
        }
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return req
    }

    private func extractSessionCookie(from response: HTTPURLResponse) -> String? {
        for (k, v) in response.allHeaderFields {
            guard String(describing: k).lowercased() == "set-cookie" else { continue }
            let raw = String(describing: v)
            for segment in raw.components(separatedBy: ";") {
                let trimmed = segment.trimmingCharacters(in: .whitespaces)
                if trimmed.hasPrefix("apliot=") {
                    let val = String(trimmed.dropFirst("apliot=".count))
                    if !val.isEmpty { return val }
                }
            }
        }
        return nil
    }

    private func parseServerError(data: Data, status: Int) -> VeecoAPIError {
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let msg = obj["error"] as? String, !msg.isEmpty {
            return .serverError(status: status, message: msg)
        }
        return .serverError(status: status, message: "请求失败（HTTP \(status)）")
    }

    private func performRaw(path: String, method: String = "GET", body: [String: Any]? = nil, extraHeaders: [String: String] = [:], timeout: TimeInterval = 30) async throws -> (Data, HTTPURLResponse) {
        let req = try await buildRequest(path: path, method: method, body: body, extraHeaders: extraHeaders, timeout: timeout)
        let (data, response) = try await apiSession.data(for: req)
        guard let http = response as? HTTPURLResponse else {
            throw VeecoAPIError.serverError(status: 0, message: "无效响应")
        }
        if let cookieToken = extractSessionCookie(from: http) {
            onTokenCaptured(cookieToken)
        }
        if http.statusCode == 401 {
            onUnauthorized()
            throw VeecoAPIError.unauthorized
        }
        if !(200...399).contains(http.statusCode) {
            throw parseServerError(data: data, status: http.statusCode)
        }
        return (data, http)
    }

    private func performJSON<T: Decodable>(_ type: T.Type, path: String, method: String = "GET", body: [String: Any]? = nil, timeout: TimeInterval = 30) async throws -> T {
        let (data, _) = try await performRaw(path: path, method: method, body: body, timeout: timeout)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw VeecoAPIError.decodingFailed(error.localizedDescription)
        }
    }

    // MARK: - Auth & State

    func pair(code: String) async throws {
        _ = try await performRaw(path: "/api/pair", method: "POST", body: ["code": code], timeout: 12)
    }

    func fetchState(etag: String? = nil) async throws -> StateFetchResult {
        var headers: [String: String] = [:]
        if let etag, !etag.isEmpty {
            headers["If-None-Match"] = etag
        }
        let (data, http) = try await performRaw(path: "/api/state?scope=mobile", method: "GET", extraHeaders: headers, timeout: 18)
        let newEtag = http.value(forHTTPHeaderField: "ETag")
        if http.statusCode == 304 {
            return StateFetchResult(notModified: true, etag: newEtag ?? etag, state: nil)
        }
        let state = try JSONDecoder().decode(WorkbenchState.self, from: data)
        return StateFetchResult(notModified: false, etag: newEtag, state: state)
    }

    // MARK: - Tasks & Candidates

    func fetchCandidateDetail(id: String) async throws -> CandidateItem {
        try await performJSON(CandidateItem.self, path: "/api/candidate/\(id)")
    }

    func fetchTaskDetail(id: String) async throws -> TaskDetail {
        try await performJSON(TaskDetail.self, path: "/api/task/\(id)")
    }

    func confirmCandidate(id: String, version: Int) async throws {
        _ = try await performRaw(
            path: "/api/confirm",
            method: "POST",
            body: ["items": [["id": id, "version": version]]]
        )
    }

    func ignoreCandidate(id: String, version: Int) async throws {
        _ = try await performRaw(
            path: "/api/candidate/ignore",
            method: "POST",
            body: ["id": id, "version": version]
        )
    }

    func submitTask(
        line: String,
        title: String,
        body: String,
        agent: String,
        execMode: String,
        planMode: Bool,
        priority: Int,
        runImmediately: Bool,
        attachmentIDs: [String],
        requestID: String
    ) async throws -> String? {
        let isLocal = agent == "local"
        let flow = isLocal ? "archive" : (planMode ? "brief" : "auto")
        let actualAgent = isLocal ? "auto" : agent
        let criteria = flow == "archive" ? "内容与原始输入完全一致" : ""
        let payload: [String: Any] = [
            "line": line,
            "title": title,
            "body": body,
            "flow": flow,
            "criteria": criteria,
            "agent": actualAgent,
            "reviewer": actualAgent,
            "exec_mode": execMode,
            "plan_mode": planMode && !isLocal,
            "priority": priority,
            "attachments": attachmentIDs,
            "target": "",
            "request_id": requestID,
        ]
        let endpoint = runImmediately ? "/api/candidate/run" : "/api/candidate"
        let (data, _) = try await performRaw(path: endpoint, method: "POST", body: payload)
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        return obj["id"] as? String
    }

    func ackTask(id: String, acked: Bool = true) async throws {
        _ = try await performRaw(path: "/api/task/ack", method: "POST", body: ["id": id, "acked": acked])
    }

    func taskAction(id: String, action: String, revision: Int, extra: [String: Any] = [:]) async throws {
        var payload = extra
        payload["id"] = id
        payload["action"] = action
        payload["revision"] = revision
        _ = try await performRaw(path: "/api/task/action", method: "POST", body: payload)
    }

    func followupTask(
        id: String,
        prompt: String,
        revision: Int,
        agent: String? = nil,
        execMode: String? = nil,
        planMode: Bool = false,
        attachmentIDs: [String] = []
    ) async throws {
        var payload: [String: Any] = [
            "id": id,
            "prompt": prompt,
            "revision": revision,
            "plan_mode": planMode,
        ]
        if let agent, !agent.isEmpty { payload["agent"] = agent }
        if let execMode, !execMode.isEmpty { payload["exec_mode"] = execMode }
        if !attachmentIDs.isEmpty { payload["attachment_ids"] = attachmentIDs }
        _ = try await performRaw(path: "/api/task/followup", method: "POST", body: payload)
    }

    func supplementTask(
        id: String,
        revision: Int,
        body: String,
        attachmentIDs: [String] = [],
        interrupt: Bool = true
    ) async throws -> Bool {
        var payload: [String: Any] = [
            "id": id,
            "revision": revision,
            "action": "material",
            "body": body,
            "interrupt": interrupt,
        ]
        if !attachmentIDs.isEmpty {
            payload["attachment_ids"] = attachmentIDs
        }
        let (data, _) = try await performRaw(path: "/api/task/action", method: "POST", body: payload)
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        return (obj["interrupted"] as? Bool) ?? false
    }

    func stopTask(id: String, revision: Int) async throws {
        _ = try await performRaw(
            path: "/api/task/action",
            method: "POST",
            body: ["id": id, "revision": revision, "action": "stop"]
        )
    }

    func enqueueMessage(taskId: String, text: String) async throws {
        _ = try await performRaw(path: "/api/task/queue/add", method: "POST", body: ["id": taskId, "text": text])
    }

    func answerQuestion(taskId: String, answer: String, optionIndex: Int?, revision: Int) async throws {
        var payload: [String: Any] = [
            "id": taskId,
            "answer": answer,
            "revision": revision,
        ]
        if let optionIndex { payload["option_index"] = optionIndex }
        _ = try await performRaw(path: "/api/task/question/answer", method: "POST", body: payload)
    }

    func confirmPlan(taskId: String, decision: String, revision: Int, feedback: String = "") async throws {
        var payload: [String: Any] = [
            "id": taskId,
            "decision": decision,
            "revision": revision,
            "request_id": UUID().uuidString,
        ]
        if !feedback.isEmpty { payload["feedback"] = feedback }
        _ = try await performRaw(path: "/api/task/plan/confirm", method: "POST", body: payload)
    }

    func togglePin(kind: String, id: String, pinned: Bool) async throws {
        _ = try await performRaw(path: "/api/pin", method: "POST", body: ["kind": kind, "id": id, "pinned": pinned])
    }

    func toggleArchive(kind: String, id: String, archived: Bool) async throws {
        _ = try await performRaw(path: "/api/archive", method: "POST", body: ["kind": kind, "id": id, "archived": archived])
    }

    func deleteItem(kind: String, id: String) async throws {
        _ = try await performRaw(path: "/api/item/delete", method: "POST", body: ["kind": kind, "id": id])
    }

    func uploadImage(line: String, filename: String, data: Data) async throws -> UploadedAttachment {
        let prepared = Self.prepareImageDataForUpload(data, originalName: filename)
        let b64 = "data:\(prepared.mime);base64," + prepared.data.base64EncodedString()
        let (respData, _) = try await performRaw(
            path: "/api/office/upload",
            method: "POST",
            body: ["line": line, "filename": prepared.filename, "data_base64": b64],
            timeout: 45
        )
        if let decoded = try? JSONDecoder().decode(UploadedAttachment.self, from: respData), !decoded.id.isEmpty {
            return decoded
        }
        let obj = (try? JSONSerialization.jsonObject(with: respData) as? [String: Any]) ?? [:]
        guard let aid = obj["id"] as? String, !aid.isEmpty else {
            throw VeecoAPIError.serverError(status: 500, message: "上传未返回附件 ID")
        }
        return UploadedAttachment(
            id: aid,
            filename: (obj["filename"] as? String) ?? prepared.filename,
            mime: (obj["mime"] as? String) ?? prepared.mime,
            kind: "image",
            size: prepared.data.count,
            url: (obj["url"] as? String) ?? "/api/office/upload/\(aid)"
        )
    }

    /// Ensure PNG/JPEG/WEBP/GIF magic bytes & <= 5MB limit (auto-transcodes iPhone HEIC & huge camera shots to JPEG).
    private static func prepareImageDataForUpload(_ raw: Data, originalName: String) -> (data: Data, mime: String, filename: String) {
        let maxBytes = 4_800_000
        let detected = detectSafeImageFormat(raw)
        if let detected, raw.count <= maxBytes {
            let name = originalName.isEmpty ? "photo\(detected.ext)" : originalName
            return (raw, detected.mime, name)
        }
        if let uiImage = UIImage(data: raw) {
            let resized = downscaleImageIfNeeded(uiImage, maxDimension: 2560)
            for quality in [CGFloat(0.86), 0.72, 0.56] {
                if let jpeg = resized.jpegData(compressionQuality: quality), jpeg.count <= maxBytes {
                    let stem = (originalName as NSString).deletingPathExtension
                    let cleanName = (stem.isEmpty ? "photo" : stem) + ".jpg"
                    return (jpeg, "image/jpeg", cleanName)
                }
            }
            let smaller = downscaleImageIfNeeded(uiImage, maxDimension: 1600)
            if let jpeg = smaller.jpegData(compressionQuality: 0.65) {
                return (jpeg, "image/jpeg", "photo.jpg")
            }
        }
        let fallbackMime = detected?.mime ?? "image/jpeg"
        return (raw, fallbackMime, originalName.isEmpty ? "photo.jpg" : originalName)
    }

    private static func detectSafeImageFormat(_ data: Data) -> (mime: String, ext: String)? {
        guard data.count >= 12 else { return nil }
        let bytes = [UInt8](data.prefix(12))
        if bytes[0] == 0x89 && bytes[1] == 0x50 && bytes[2] == 0x4E && bytes[3] == 0x47 {
            return ("image/png", ".png")
        }
        if bytes[0] == 0xFF && bytes[1] == 0xD8 && bytes[2] == 0xFF {
            return ("image/jpeg", ".jpg")
        }
        if bytes[0] == 0x47 && bytes[1] == 0x49 && bytes[2] == 0x46 {
            return ("image/gif", ".gif")
        }
        if bytes[0] == 0x52 && bytes[1] == 0x49 && bytes[2] == 0x46 && bytes[3] == 0x46
            && bytes[8] == 0x57 && bytes[9] == 0x45 && bytes[10] == 0x42 && bytes[11] == 0x50 {
            return ("image/webp", ".webp")
        }
        return nil
    }

    private static func downscaleImageIfNeeded(_ image: UIImage, maxDimension: CGFloat) -> UIImage {
        let size = image.size
        let longest = max(size.width, size.height)
        guard longest > maxDimension, longest > 0 else { return image }
        let scale = maxDimension / longest
        let target = CGSize(width: floor(size.width * scale), height: floor(size.height * scale))
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let renderer = UIGraphicsImageRenderer(size: target, format: format)
        return renderer.image { _ in
            image.draw(in: CGRect(origin: .zero, size: target))
        }
    }

    func fetchAuthenticatedData(path: String) async throws -> Data {
        let (data, _) = try await performRaw(path: path, timeout: 45)
        return data
    }

    // MARK: - Workflows

    func decideWorkflowGate(runId: String, revision: Int, decision: String, comment: String = "") async throws {
        _ = try await performRaw(
            path: "/api/my-workflows/run/decide",
            method: "POST",
            body: [
                "run_id": runId,
                "revision": revision,
                "decision": decision,
                "comment": comment,
            ]
        )
    }

    func runWorkflow(workflowId: String, input: String) async throws {
        _ = try await performRaw(
            path: "/api/my-workflows/run",
            method: "POST",
            body: ["id": workflowId, "trigger_input": input]
        )
    }

    // MARK: - Agent Chat

    func fetchThread(id: String) async throws -> AgentThreadDetail {
        try await performJSON(AgentThreadDetail.self, path: "/api/agent/thread/\(id)")
    }

    func createThread(line: String, title: String = "新会话") async throws -> AgentThreadDetail {
        let (data, _) = try await performRaw(
            path: "/api/agent/thread",
            method: "POST",
            body: ["line": line, "title": title]
        )
        struct Resp: Codable { var thread: AgentThreadDetail }
        return try JSONDecoder().decode(Resp.self, from: data).thread
    }

    func sendAgentChat(
        threadId: String?,
        line: String,
        message: String,
        agent: String,
        createNew: Bool,
        attachmentIDs: [String] = []
    ) async throws -> AgentChatResponse {
        var payload: [String: Any] = [
            "message": message,
            "line": line,
            "page_context": "agent",
            "create_new": createNew,
            "state_scope": "mobile",
        ]
        if let threadId, !threadId.isEmpty {
            payload["thread_id"] = threadId
        }
        if agent == "local" || agent == "chat" {
            payload["provider_id"] = "chat"
        }
        if !attachmentIDs.isEmpty {
            payload["attachment_ids"] = attachmentIDs
        }
        let (data, _) = try await performRaw(path: "/api/agent/chat", method: "POST", body: payload, timeout: 120)
        struct WireResp: Codable {
            var thread_id: String?
            var thread: AgentThreadDetail?
            var state: WorkbenchState?
        }
        if let decoded = try? JSONDecoder().decode(WireResp.self, from: data) {
            return AgentChatResponse(
                threadID: decoded.thread_id ?? decoded.thread?.id,
                thread: decoded.thread,
                state: decoded.state
            )
        }
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        let tid = (obj["thread_id"] as? String) ?? ((obj["thread"] as? [String: Any])?["id"] as? String)
        return AgentChatResponse(threadID: tid, thread: nil, state: nil)
    }

    func confirmProposal(id: String) async throws -> WorkbenchState? {
        let (data, _) = try await performRaw(
            path: "/api/agent/proposal/confirm",
            method: "POST",
            body: ["id": id, "state_scope": "mobile"]
        )
        struct Resp: Codable { var state: WorkbenchState? }
        return (try? JSONDecoder().decode(Resp.self, from: data))?.state
    }

    func dismissProposal(id: String) async throws -> WorkbenchState? {
        let (data, _) = try await performRaw(
            path: "/api/agent/proposal/dismiss",
            method: "POST",
            body: ["id": id, "state_scope": "mobile"]
        )
        struct Resp: Codable { var state: WorkbenchState? }
        return (try? JSONDecoder().decode(Resp.self, from: data))?.state
    }

    // MARK: - Artifacts

    func fetchArtifacts(line: String = "", query: String = "") async throws -> [ArtifactItem] {
        var comps = URLComponents()
        comps.path = "/api/artifacts"
        var qItems: [URLQueryItem] = []
        if !line.isEmpty { qItems.append(URLQueryItem(name: "line", value: line)) }
        if !query.isEmpty { qItems.append(URLQueryItem(name: "q", value: query)) }
        if !qItems.isEmpty { comps.queryItems = qItems }
        struct Resp: Codable { var items: [ArtifactItem] }
        let res = try await performJSON(Resp.self, path: comps.string ?? "/api/artifacts")
        return res.items
    }

    func fetchArtifactPreview(id: String) async throws -> ArtifactPreview {
        try await performJSON(ArtifactPreview.self, path: "/api/artifact/\(id)/preview")
    }

    func fetchArtifactRawData(id: String) async throws -> Data {
        let (data, _) = try await performRaw(path: "/api/artifact/\(id)/raw", timeout: 45)
        return data
    }

    // MARK: - Devices & Pairing

    func createPairCode() async throws -> PairCodeResponse {
        try await performJSON(PairCodeResponse.self, path: "/api/device/pair", method: "POST", body: [:])
    }

    func revokeDevice(id: String) async throws {
        _ = try await performRaw(path: "/api/device/revoke", method: "POST", body: ["id": id])
    }

    // MARK: - Live SSE Stream

    func streamTask(id: String) -> AsyncThrowingStream<TaskSSEEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let req = try await buildRequest(
                        path: "/api/task/\(id)/stream",
                        extraHeaders: ["Accept": "text/event-stream"],
                        timeout: 300
                    )
                    let (bytes, response) = try await streamSession.bytes(for: req)
                    guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
                        continuation.finish()
                        return
                    }
                    var currentEvent = "status"
                    for try await line in bytes.lines {
                        if Task.isCancelled { break }
                        if line.hasPrefix("event:") {
                            currentEvent = line.dropFirst(6).trimmingCharacters(in: .whitespaces)
                        } else if line.hasPrefix("data:") {
                            let raw = line.dropFirst(5).trimmingCharacters(in: .whitespaces)
                            var parsed: [String: String] = [:]
                            if let d = raw.data(using: .utf8),
                               let obj = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                                for (k, v) in obj {
                                    if let s = v as? String {
                                        parsed[k] = s
                                    } else if let b = v as? Bool {
                                        parsed[k] = b ? "true" : "false"
                                    } else if let n = v as? NSNumber {
                                        parsed[k] = n.stringValue
                                    }
                                }
                            }
                            continuation.yield(TaskSSEEvent(event: currentEvent, data: parsed))
                            if currentEvent == "done" || currentEvent == "error" {
                                break
                            }
                        }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in
                task.cancel()
            }
        }
    }
}
