import AVFoundation
import CoreTransferable
import Foundation
import ImageIO
import UIKit
import UniformTypeIdentifiers

struct PickedVideoFile: Transferable, Sendable {
    let url: URL
    let filename: String

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(contentType: .movie) { video in
            SentTransferredFile(video.url)
        } importing: { received in
            let ext = received.file.pathExtension.isEmpty ? "mp4" : received.file.pathExtension
            let cleanBase = received.file.deletingPathExtension().lastPathComponent
            let targetName = (cleanBase.isEmpty ? "video" : cleanBase) + "." + ext
            let dest = FileManager.default.temporaryDirectory
                .appendingPathComponent("veeco-pick-\(UUID().uuidString)-\(targetName)")
            try? FileManager.default.removeItem(at: dest)
            try FileManager.default.copyItem(at: received.file, to: dest)
            return PickedVideoFile(url: dest, filename: targetName)
        }
    }
}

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

struct BotThreadFetchResult: Sendable {
    var notModified: Bool
    var etag: String?
    var thread: AgentThreadDetail?
}

struct TaskDetailFetchResult: Sendable {
    var notModified: Bool
    var etag: String?
    var detail: TaskDetail?
}

struct TaskSSEEvent: Sendable {
    var event: String
    var data: [String: String]
    var rawJSON: String = ""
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

private final class UploadProgressDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    private let onProgress: @Sendable (Double) -> Void
    private let lock = NSLock()
    private var lastReported: Double = -1

    init(onProgress: @escaping @Sendable (Double) -> Void) {
        self.onProgress = onProgress
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0 else { return }
        let ratio = min(1.0, max(0.0, Double(totalBytesSent) / Double(totalBytesExpectedToSend)))
        lock.lock()
        let shouldEmit = ratio >= 1.0 || (ratio - lastReported) >= 0.02
        if shouldEmit { lastReported = ratio }
        lock.unlock()
        if shouldEmit {
            onProgress(ratio)
        }
    }
}

struct LiveStageDecodedFrame: Sendable {
    let image: UIImage
    let byteCount: Int
    let v264Seq: UInt32

    init(image: UIImage, byteCount: Int, v264Seq: UInt32 = 0) {
        self.image = image
        self.byteCount = byteCount
        self.v264Seq = v264Seq
    }
}

private final class LiveStageStreamSessionDelegate: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private let pinProvider: @Sendable () -> String
    private let onFrame: @Sendable (LiveStageDecodedFrame) -> Void
    private let onNeedKeyframe: @Sendable () -> Void
    private let onDropped: @Sendable (Int) -> Void
    private let onFinish: @Sendable (Error?) -> Void
    private let h264Decoder = LiveStageH264Decoder()
    private var buffer = Data()
    private var lastKeyframeReqAt: TimeInterval = 0
    private let maxFrameBytes = 8 * 1024 * 1024

    init(
        pinProvider: @escaping @Sendable () -> String,
        onFrame: @escaping @Sendable (LiveStageDecodedFrame) -> Void,
        onNeedKeyframe: @escaping @Sendable () -> Void,
        onDropped: @escaping @Sendable (Int) -> Void = { _ in },
        onFinish: @escaping @Sendable (Error?) -> Void
    ) {
        self.pinProvider = pinProvider
        self.onFrame = onFrame
        self.onNeedKeyframe = onNeedKeyframe
        self.onDropped = onDropped
        self.onFinish = onFinish
    }

    private func notifyNeedKeyframeDebounced() {
        let drops = h264Decoder.consumeDroppedCount()
        if drops > 0 {
            onDropped(drops)
        }
        let now = Date().timeIntervalSinceReferenceDate
        guard (now - lastKeyframeReqAt) >= 0.45 else { return }
        lastKeyframeReqAt = now
        onNeedKeyframe()
    }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let host = challenge.protectionSpace.host
        if CertificatePinning.evaluate(serverTrust: trust, host: host, pinnedSHA256: pinProvider()) {
            completionHandler(.useCredential, URLCredential(trust: trust))
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }

    func urlSession(
        _ session: URLSession,
        dataTask: URLSessionDataTask,
        didReceive response: URLResponse,
        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void
    ) {
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            completionHandler(.cancel)
            onFinish(VeecoAPIError.serverError(status: http.statusCode, message: "实时流连接失败（HTTP \(http.statusCode)）"))
            return
        }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        buffer.append(data)
        var packets: [Data] = []
        var consumedTotal = 0
        while buffer.count >= 4 {
            let b0 = Int(buffer[buffer.startIndex])
            let b1 = Int(buffer[buffer.startIndex + 1])
            let b2 = Int(buffer[buffer.startIndex + 2])
            let b3 = Int(buffer[buffer.startIndex + 3])
            let flen = (b0 << 24) | (b1 << 16) | (b2 << 8) | b3
            if flen == 0 {
                buffer.removeSubrange(buffer.startIndex..<(buffer.startIndex + 4))
                continue
            }
            if flen < 0 || flen > maxFrameBytes {
                dataTask.cancel()
                onFinish(VeecoAPIError.decodingFailed("帧头异常"))
                return
            }
            if buffer.count < 4 + flen {
                break
            }
            let start = buffer.startIndex + 4
            let end = start + flen
            packets.append(buffer.subdata(in: start..<end))
            consumedTotal += flen
            buffer.removeSubrange(buffer.startIndex..<end)
        }
        guard !packets.isEmpty else { return }

        if packets.contains(where: { LiveStageH264Decoder.isV264Packet($0) }) {
            let v264Packets = packets.filter { LiveStageH264Decoder.isV264Packet($0) }
            let lastIdx = v264Packets.count - 1
            var latestImage: UIImage?
            for (idx, pkt) in v264Packets.enumerated() {
                if let img = h264Decoder.decodePacket(
                    pkt,
                    emitImage: idx == lastIdx,
                    onNeedKeyframe: { notifyNeedKeyframeDebounced() }
                ) {
                    latestImage = img
                }
            }
            if let img = latestImage {
                onFrame(LiveStageDecodedFrame(image: img, byteCount: consumedTotal, v264Seq: h264Decoder.currentLastSeq))
            }
            return
        }

        if let payload = packets.last, let rawImg = UIImage(data: payload) {
            // Decode off the main thread so SwiftUI only blits a ready bitmap.
            let ready = rawImg.preparingForDisplay() ?? rawImg
            onFrame(LiveStageDecodedFrame(image: ready, byteCount: consumedTotal))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        h264Decoder.reset()
        onFinish(error)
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
    private let uploadSession: URLSession
    private let mediaSession: URLSession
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

        // Dedicated upload session so large video/file uploads stream smoothly without starving JSON APIs.
        let uploadConfig = URLSessionConfiguration.ephemeral
        uploadConfig.timeoutIntervalForRequest = 60
        uploadConfig.timeoutIntervalForResource = 300
        uploadConfig.httpMaximumConnectionsPerHost = 3
        uploadConfig.httpShouldSetCookies = false
        uploadConfig.httpCookieAcceptPolicy = .never
        uploadConfig.waitsForConnectivity = false
        let uploadDelegate = PinnedProbeDelegate(pinProvider: { box.get() })
        self.uploadSession = URLSession(configuration: uploadConfig, delegate: uploadDelegate, delegateQueue: nil)

        // Separate session for image/media downloads so gallery thumbnails never starve chat/state JSON requests.
        let mediaConfig = URLSessionConfiguration.ephemeral
        mediaConfig.timeoutIntervalForRequest = 30
        mediaConfig.timeoutIntervalForResource = 90
        mediaConfig.httpMaximumConnectionsPerHost = 4
        mediaConfig.httpShouldSetCookies = false
        mediaConfig.httpCookieAcceptPolicy = .never
        mediaConfig.waitsForConnectivity = false
        let mediaDelegate = PinnedProbeDelegate(pinProvider: { box.get() })
        self.mediaSession = URLSession(configuration: mediaConfig, delegate: mediaDelegate, delegateQueue: nil)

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
        uploadSession.finishTasksAndInvalidate()
        mediaSession.finishTasksAndInvalidate()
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

    private func performJSON<T: Decodable & Sendable>(_ type: T.Type, path: String, method: String = "GET", body: [String: Any]? = nil, timeout: TimeInterval = 30) async throws -> T {
        let (data, _) = try await performRaw(path: path, method: method, body: body, timeout: timeout)
        return try await Task.detached(priority: .userInitiated) {
            do {
                return try JSONDecoder().decode(T.self, from: data)
            } catch {
                throw VeecoAPIError.decodingFailed(error.localizedDescription)
            }
        }.value
    }

    // MARK: - Auth & State

    // Bind the request to this probe's winner. Never send an existing session cookie with a pair code.
    func pair(code: String, at base: URL, pinnedSHA256: String) async throws -> String {
        guard !RelayEndpoint.isInvalid(base.absoluteString) else { throw VeecoAPIError.invalidURL }
        pinBox.update(pinnedSHA256)
        var request = URLRequest(url: base.appendingPathComponent("api/pair"), timeoutInterval: 12)
        request.httpMethod = "POST"
        request.setValue("Veeco-iOS/1.0 (iPhone; Native SwiftUI)", forHTTPHeaderField: "User-Agent")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(["code": code])
        let (data, response) = try await apiSession.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw VeecoAPIError.invalidURL }
        guard http.statusCode == 200, let token = extractSessionCookie(from: http) else {
            if http.statusCode == 404 && RelayEndpoint.isRelay(base.absoluteString) {
                throw VeecoAPIError.serverError(status: 404, message: "未找到云中继配对接口，请检查节点地址或重新导入 Mac 绑定链接。")
            }
            throw parseServerError(data: data, status: http.statusCode)
        }
        return token
    }

    // Startup and foreground probes share the same TLS policy, response checks and warm session.
    func probeHealth(baseURLString: String, pinnedSHA256: String) async -> EndpointHealth {
        if RelayEndpoint.isInvalid(baseURLString) { return .invalidRelay }
        guard let base = URL(string: baseURLString) else { return .unavailable }
        pinBox.update(pinnedSHA256)
        let relay = RelayEndpoint.isRelay(baseURLString)
        var request = URLRequest(url: base.appendingPathComponent("health"),
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: relay ? 5 : 1.8)
        request.setValue("Veeco-iOS/1.0 (iPhone; Native SwiftUI)", forHTTPHeaderField: "User-Agent")
        for attempt in 0..<(relay ? 2 : 1) {
            guard !Task.isCancelled else { return .unavailable }
            do {
                let (data, response) = try await apiSession.data(for: request)
                guard let http = response as? HTTPURLResponse else { return .unavailable }
                return .classify(status: http.statusCode, data: data)
            } catch let error as URLError where error.code == .timedOut {
                if !relay || attempt == 1 { return .timedOut }
            } catch {
                return .unavailable
            }
        }
        return .timedOut
    }

    func fetchState(etag: String? = nil, timeout: TimeInterval = 18) async throws -> StateFetchResult {
        var headers: [String: String] = [:]
        if let etag, !etag.isEmpty {
            headers["If-None-Match"] = etag
        }
        let (data, http) = try await performRaw(path: "/api/state?scope=mobile&lite=1", method: "GET", extraHeaders: headers, timeout: timeout)
        let newEtag = http.value(forHTTPHeaderField: "ETag")
        if http.statusCode == 304 {
            return StateFetchResult(notModified: true, etag: newEtag ?? etag, state: nil)
        }
        let state = try await Task.detached(priority: .userInitiated) {
            try JSONDecoder().decode(WorkbenchState.self, from: data)
        }.value
        return StateFetchResult(notModified: false, etag: newEtag, state: state)
    }

    // MARK: - Tasks & Candidates

    func fetchCandidateDetail(id: String) async throws -> CandidateItem {
        try await performJSON(CandidateItem.self, path: "/api/candidate/\(id)")
    }

    func fetchTaskDetailResult(id: String, etag: String? = nil) async throws -> TaskDetailFetchResult {
        var extraHeaders: [String: String] = [:]
        if let etag, !etag.isEmpty {
            extraHeaders["If-None-Match"] = etag
        }
        let (data, http) = try await performRaw(path: "/api/task/\(id)", method: "GET", extraHeaders: extraHeaders)
        let newEtag = http.value(forHTTPHeaderField: "ETag")
        if http.statusCode == 304 {
            return TaskDetailFetchResult(notModified: true, etag: newEtag ?? etag, detail: nil)
        }
        let detail = try await Task.detached(priority: .userInitiated) {
            do {
                return try JSONDecoder().decode(TaskDetail.self, from: data)
            } catch {
                throw VeecoAPIError.decodingFailed(error.localizedDescription)
            }
        }.value
        return TaskDetailFetchResult(notModified: false, etag: newEtag, detail: detail)
    }

    func fetchTaskDetail(id: String) async throws -> TaskDetail {
        let res = try await fetchTaskDetailResult(id: id, etag: nil)
        guard let detail = res.detail else {
            throw VeecoAPIError.decodingFailed("空任务详情响应")
        }
        return detail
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
        requestID: String,
        modelParams: ModelParams = ModelParams()
    ) async throws -> String? {
        let isLocal = agent == "local"
        let flow = isLocal ? "archive" : (planMode ? "brief" : "auto")
        let actualAgent = isLocal ? "auto" : agent
        let criteria = flow == "archive" ? "内容与原始输入完全一致" : ""
        var payload: [String: Any] = [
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
        if !isLocal && !modelParams.isEmpty {
            payload["model_params"] = modelParams.asPayload
        }
        let endpoint = runImmediately ? "/api/candidate/run" : "/api/candidate"
        let (data, _) = try await performRaw(path: endpoint, method: "POST", body: payload)
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        return obj["id"] as? String
    }

    func ackTask(id: String, acked: Bool = true, verify: Bool? = nil) async throws {
        var body: [String: Any] = ["id": id, "acked": acked]
        if verify ?? acked {
            body["verify"] = true
            body["verify_source"] = "manual"
        }
        _ = try await performRaw(path: "/api/task/ack", method: "POST", body: body)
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
        attachmentIDs: [String] = [],
        modelParams: ModelParams = ModelParams()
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
        if !modelParams.isEmpty { payload["model_params"] = modelParams.asPayload }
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

    func answerQuestion(
        taskId: String,
        answer: String,
        optionIndex: Int?,
        revision: Int,
        answers: [[String: String]]? = nil,
        dismissed: Bool = false
    ) async throws {
        var payload: [String: Any] = [
            "id": taskId,
            "answer": answer,
            "revision": revision,
        ]
        if let optionIndex { payload["option_index"] = optionIndex }
        if let answers, !answers.isEmpty { payload["answers"] = answers }
        if dismissed { payload["dismissed"] = true }
        _ = try await performRaw(path: "/api/task/question/answer", method: "POST", body: payload)
    }

    // MARK: - Work Tracks & Code Changes

    func updateTrack(
        trackId: String,
        state: String? = nil,
        progressSummary: String? = nil,
        nextAction: String? = nil,
        expectedRevision: Int? = nil
    ) async throws -> WorkTrackDetail? {
        var payload: [String: Any] = ["track_id": trackId]
        if let state { payload["track_state"] = state }
        if let progressSummary { payload["progress_summary"] = progressSummary }
        if let nextAction { payload["next_action"] = nextAction }
        if let expectedRevision { payload["expected_revision"] = expectedRevision }
        let (data, _) = try await performRaw(path: "/api/tracks/update", method: "POST", body: payload)
        struct Resp: Codable { var track: WorkTrackDetail? }
        return (try? JSONDecoder().decode(Resp.self, from: data))?.track
    }

    func triggerTrackSelfReview(trackId: String) async throws -> (message: String, continued: Bool, track: WorkTrackDetail?) {
        let (data, _) = try await performRaw(
            path: "/api/tracks/review",
            method: "POST",
            body: ["track_id": trackId]
        )
        struct Resp: Codable {
            var message: String?
            var continued: Bool?
            var track: WorkTrackDetail?
        }
        let decoded = try? JSONDecoder().decode(Resp.self, from: data)
        return (decoded?.message ?? "已完成 AI 自审", decoded?.continued ?? false, decoded?.track)
    }

    func toggleTrackItemStatus(trackId: String, itemId: String, status: String) async throws -> WorkTrackDetail? {
        let (data, _) = try await performRaw(
            path: "/api/tracks/item/upsert",
            method: "POST",
            body: ["track_id": trackId, "item_id": itemId, "status": status]
        )
        struct Resp: Codable { var track: WorkTrackDetail? }
        return (try? JSONDecoder().decode(Resp.self, from: data))?.track
    }

    func fetchTaskChangeReview(taskId: String, round: String = "") async throws -> CodeChangeReview {
        var comps = URLComponents()
        comps.path = "/api/task/\(taskId)/changes"
        if !round.isEmpty {
            comps.queryItems = [URLQueryItem(name: "round", value: round)]
        }
        return try await performJSON(CodeChangeReview.self, path: comps.string ?? "/api/task/\(taskId)/changes")
    }

    func fetchLineGitStatus(line: String) async throws -> LineGitStatus {
        var comps = URLComponents()
        comps.path = "/api/line/git"
        comps.queryItems = [
            URLQueryItem(name: "line", value: line),
            URLQueryItem(name: "branches", value: "0"),
        ]
        return try await performJSON(LineGitStatus.self, path: comps.string ?? "/api/line/git")
    }

    func fetchLineWorkingTreeDiff(line: String) async throws -> CodeChangeReview {
        var comps = URLComponents()
        comps.path = "/api/line/git/diff"
        comps.queryItems = [URLQueryItem(name: "line", value: line)]
        return try await performJSON(CodeChangeReview.self, path: comps.string ?? "/api/line/git/diff")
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
        _ = try await performRaw(path: "/api/pin", method: "POST", body: ["kind": kind, "id": id, "pinned": pinned, "light": true])
    }

    func toggleArchive(kind: String, id: String, archived: Bool) async throws {
        _ = try await performRaw(path: "/api/archive", method: "POST", body: ["kind": kind, "id": id, "archived": archived])
    }

    func deleteItem(kind: String, id: String) async throws {
        _ = try await performRaw(path: "/api/item/delete", method: "POST", body: ["kind": kind, "id": id, "light": true])
    }

    func savePreferredExecAgent(_ agent: String, line: String = "") async throws {
        let clean = agent.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !clean.isEmpty, clean != "local", clean != "chat" else { return }
        _ = try await performRaw(
            path: "/api/ui/prefs",
            method: "POST",
            body: ["preferred_exec_agent": clean, "line": line, "light": true],
            timeout: 12
        )
    }

    func uploadImage(line: String, filename: String, data: Data) async throws -> UploadedAttachment {
        let prepared = await Task.detached(priority: .userInitiated) {
            Self.prepareImageDataForUpload(data, originalName: filename)
        }.value

        let respData: Data
        do {
            respData = try await performBinaryUpload(
                line: line,
                filename: prepared.filename,
                mime: prepared.mime,
                payload: prepared.data,
                timeout: 120
            )
        } catch VeecoAPIError.serverError(let status, _) where status == 415 || status == 400 {
            // Backward-compatible fallback for older Mac servers that only accept JSON base64
            let b64 = "data:\(prepared.mime);base64," + prepared.data.base64EncodedString()
            let (legacyData, _) = try await performRaw(
                path: "/api/office/upload",
                method: "POST",
                body: ["line": line, "filename": prepared.filename, "data_base64": b64],
                timeout: 120
            )
            respData = legacyData
        }

        let attachment: UploadedAttachment
        if let decoded = try? JSONDecoder().decode(UploadedAttachment.self, from: respData), !decoded.id.isEmpty {
            attachment = decoded
        } else {
            let obj = (try? JSONSerialization.jsonObject(with: respData) as? [String: Any]) ?? [:]
            guard let aid = obj["id"] as? String, !aid.isEmpty else {
                throw VeecoAPIError.serverError(status: 500, message: "上传未返回附件 ID")
            }
            attachment = UploadedAttachment(
                id: aid,
                filename: (obj["filename"] as? String) ?? prepared.filename,
                mime: (obj["mime"] as? String) ?? prepared.mime,
                kind: "image",
                size: prepared.data.count,
                url: (obj["url"] as? String) ?? "/api/office/upload/\(aid)"
            )
        }

        // Seed local memory + disk cache across thumbnail buckets so just-sent photos render in 0ms without re-downloading.
        if let preview = prepared.previewImage ?? UIImage(data: prepared.data) {
            let rawBytes = prepared.data
            let resolved = attachment.resolvedPath
            let idPath = "/api/office/upload/\(attachment.id)"
            await MainActor.run {
                RemoteImageCache.shared.seedUploadedImage(preview, rawData: rawBytes, paths: [resolved, idPath])
            }
        }
        return attachment
    }

    private func performBinaryUpload(
        line: String,
        filename: String,
        mime: String,
        payload: Data,
        kind: String? = nil,
        timeout: TimeInterval
    ) async throws -> Data {
        var req = try await buildUploadRequest(
            line: line,
            filename: filename,
            mime: mime,
            kind: kind,
            timeout: timeout
        )
        req.httpBody = payload
        let (data, response) = try await uploadSession.data(for: req)
        return try finalizeUploadResponse(data: data, response: response)
    }

    private func performBinaryFileUpload(
        line: String,
        filename: String,
        mime: String,
        fileURL: URL,
        kind: String? = nil,
        timeout: TimeInterval,
        onProgress: (@Sendable (Double) -> Void)? = nil
    ) async throws -> Data {
        let req = try await buildUploadRequest(
            line: line,
            filename: filename,
            mime: mime,
            kind: kind,
            timeout: timeout
        )
        let delegate = onProgress.map { UploadProgressDelegate(onProgress: $0) }
        let (data, response) = try await uploadSession.upload(for: req, fromFile: fileURL, delegate: delegate)
        return try finalizeUploadResponse(data: data, response: response)
    }

    private func buildUploadRequest(
        line: String,
        filename: String,
        mime: String,
        kind: String?,
        timeout: TimeInterval
    ) async throws -> URLRequest {
        var comps = URLComponents()
        comps.path = "/api/office/upload"
        var qItems = [
            URLQueryItem(name: "line", value: line),
            URLQueryItem(name: "filename", value: filename),
        ]
        if let kind, !kind.isEmpty {
            qItems.append(URLQueryItem(name: "kind", value: kind))
        }
        comps.queryItems = qItems
        var extra: [String: String] = [
            "Content-Type": mime,
            "X-Veeco-Line": line,
            "X-Veeco-Filename": filename.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? filename,
        ]
        if let kind, !kind.isEmpty {
            extra["X-Veeco-Kind"] = kind
        }
        return try await buildRequest(
            path: comps.string ?? "/api/office/upload",
            method: "POST",
            body: nil,
            extraHeaders: extra,
            timeout: timeout
        )
    }

    private func finalizeUploadResponse(data: Data, response: URLResponse) throws -> Data {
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
        return data
    }

    static func videoThumbnailImage(from url: URL, maxDimension: CGFloat = 480) async -> UIImage? {
        let asset = AVURLAsset(url: url)
        let generator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: maxDimension, height: maxDimension)
        if let (cgImg, _) = try? await generator.image(at: .zero) {
            return UIImage(cgImage: cgImg)
        }
        return nil
    }

    private static func exportCompressedVideoWithPreset(
        from sourceURL: URL,
        presetName: String,
        maxBytes: Int
    ) async -> URL? {
        let asset = AVURLAsset(url: sourceURL)
        guard let session = AVAssetExportSession(asset: asset, presetName: presetName) else {
            return nil
        }
        let outURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("veeco-comp-\(UUID().uuidString).mp4")
        try? FileManager.default.removeItem(at: outURL)
        session.shouldOptimizeForNetworkUse = true
        if #available(iOS 18.0, *) {
            do {
                try await session.export(to: outURL, as: .mp4)
                let size = (try? outURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
                if size > 0 && size <= maxBytes {
                    return outURL
                }
            } catch {
                try? FileManager.default.removeItem(at: outURL)
                return nil
            }
            try? FileManager.default.removeItem(at: outURL)
            return nil
        } else {
            session.outputURL = outURL
            session.outputFileType = .mp4
            let ok: Bool = await withCheckedContinuation { continuation in
                nonisolated(unsafe) let box = session
                box.exportAsynchronously {
                    continuation.resume(returning: box.status == .completed)
                }
            }
            if ok {
                let size = (try? outURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
                if size > 0 && size <= maxBytes {
                    return outURL
                }
            }
            try? FileManager.default.removeItem(at: outURL)
            return nil
        }
    }

    /// Fast hardware VideoToolbox H.264 re-encode targeting crisp mobile-readable 720p/1280px @ <=30fps (~1.8–2.2 Mbps).
    /// Shrinks typical iPhone screen recordings (1320x2868@60fps) & 4K camera clips by 5–8x in ~1–2s.
    private static func prepareVideoForUpload(
        from sourceURL: URL,
        origSize: Int,
        maxBytes: Int,
        onProgress: (@Sendable (Double) -> Void)?
    ) async -> URL? {
        let fastPassMaxBytes = 4 * 1024 * 1024
        if origSize <= fastPassMaxBytes {
            return nil
        }

        let asset = AVURLAsset(url: sourceURL)
        guard let videoTrack = try? await asset.loadTracks(withMediaType: .video).first else {
            return origSize > 115 * 1024 * 1024
                ? await exportCompressedVideoWithPreset(from: sourceURL, presetName: AVAssetExportPresetMediumQuality, maxBytes: maxBytes)
                : nil
        }

        let natSize = (try? await videoTrack.load(.naturalSize)) ?? .zero
        let transform = (try? await videoTrack.load(.preferredTransform)) ?? .identity
        let nominalFPS = (try? await videoTrack.load(.nominalFrameRate)) ?? 30
        let estRate = (try? await videoTrack.load(.estimatedDataRate)) ?? 0
        let durationCM = (try? await asset.load(.duration)) ?? .zero
        let durationSec = durationCM.isNumeric && durationCM.seconds.isFinite ? max(0, durationCM.seconds) : 0

        let natW = abs(natSize.width)
        let natH = abs(natSize.height)
        guard natW >= 16, natH >= 16 else { return nil }
        let longestEdge = max(natW, natH)

        // Already compact, <=1280px, <=30fps, <=2.4Mbps -> upload directly without re-encoding.
        if origSize <= 12 * 1024 * 1024
            && longestEdge <= 1280
            && nominalFPS <= 35
            && estRate > 0
            && estRate <= 2_400_000 {
            return nil
        }

        let maxEdge: CGFloat = 1280
        let scale = longestEdge > maxEdge ? (maxEdge / longestEdge) : 1.0
        let targetW = max(16, (Int((natW * scale).rounded()) / 2) * 2)
        let targetH = max(16, (Int((natH * scale).rounded()) / 2) * 2)
        let pixelRatio = Double(targetW * targetH) / Double(1280 * 720)
        var targetBitrate = Int(min(2_200_000, max(1_200_000, 1_900_000 * sqrt(max(0.25, pixelRatio)))))
        if durationSec > 10 {
            // Keep long recordings safely under maxBytes (~105 MB ceiling including audio)
            let budgetBps = Int(((Double(maxBytes) * 0.85) * 8.0) / durationSec) - 110_000
            if budgetBps > 450_000 {
                targetBitrate = min(targetBitrate, budgetBps)
            }
        }

        let audioTrack = try? await asset.loadTracks(withMediaType: .audio).first
        let outURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("veeco-opt-\(UUID().uuidString).mp4")
        try? FileManager.default.removeItem(at: outURL)

        let transcoded = await transcodeWithHardwareWriter(
            asset: asset,
            videoTrack: videoTrack,
            audioTrack: audioTrack,
            outputURL: outURL,
            targetWidth: targetW,
            targetHeight: targetH,
            transform: transform,
            targetBitrate: targetBitrate,
            capTo30FPS: nominalFPS > 35,
            durationSeconds: durationSec,
            onProgress: onProgress
        )

        if transcoded {
            let outSize = (try? outURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            let mustCompress = origSize > 115 * 1024 * 1024
            if outSize > 0 && outSize <= maxBytes && (mustCompress || outSize < Int(Double(origSize) * 0.85)) {
                return outURL
            }
        }
        try? FileManager.default.removeItem(at: outURL)

        if origSize > 115 * 1024 * 1024 {
            if let hd = await exportCompressedVideoWithPreset(from: sourceURL, presetName: AVAssetExportPreset1280x720, maxBytes: maxBytes) {
                return hd
            }
            return await exportCompressedVideoWithPreset(from: sourceURL, presetName: AVAssetExportPresetMediumQuality, maxBytes: maxBytes)
        }
        return nil
    }

    private static func transcodeWithHardwareWriter(
        asset: AVURLAsset,
        videoTrack: AVAssetTrack,
        audioTrack: AVAssetTrack?,
        outputURL: URL,
        targetWidth: Int,
        targetHeight: Int,
        transform: CGAffineTransform,
        targetBitrate: Int,
        capTo30FPS: Bool,
        durationSeconds: Double,
        onProgress: (@Sendable (Double) -> Void)?
    ) async -> Bool {
        guard let reader = try? AVAssetReader(asset: asset),
              let writer = try? AVAssetWriter(outputURL: outputURL, fileType: .mp4) else {
            return false
        }
        writer.shouldOptimizeForNetworkUse = true

        let videoReadSettings: [String: Any] = [
            kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
        ]
        let videoOutput = AVAssetReaderTrackOutput(track: videoTrack, outputSettings: videoReadSettings)
        videoOutput.alwaysCopiesSampleData = false
        guard reader.canAdd(videoOutput) else { return false }
        reader.add(videoOutput)

        let videoWriteSettings: [String: Any] = [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: targetWidth,
            AVVideoHeightKey: targetHeight,
            AVVideoScalingModeKey: AVVideoScalingModeResizeAspectFill,
            AVVideoCompressionPropertiesKey: [
                AVVideoAverageBitRateKey: targetBitrate,
                AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                AVVideoMaxKeyFrameIntervalKey: 60,
                AVVideoExpectedSourceFrameRateKey: 30,
            ],
        ]
        let videoInput = AVAssetWriterInput(mediaType: .video, outputSettings: videoWriteSettings)
        videoInput.expectsMediaDataInRealTime = false
        videoInput.transform = transform
        guard writer.canAdd(videoInput) else { return false }
        writer.add(videoInput)

        var audioOutput: AVAssetReaderTrackOutput?
        var audioInput: AVAssetWriterInput?
        if let audioTrack {
            let pcmSettings: [String: Any] = [
                AVFormatIDKey: kAudioFormatLinearPCM,
                AVLinearPCMBitDepthKey: 16,
                AVLinearPCMIsBigEndianKey: false,
                AVLinearPCMIsFloatKey: false,
                AVLinearPCMIsNonInterleaved: false,
            ]
            let aOut = AVAssetReaderTrackOutput(track: audioTrack, outputSettings: pcmSettings)
            aOut.alwaysCopiesSampleData = false
            let aacSettings: [String: Any] = [
                AVFormatIDKey: kAudioFormatMPEG4AAC,
                AVNumberOfChannelsKey: 2,
                AVSampleRateKey: 44100,
                AVEncoderBitRateKey: 96_000,
            ]
            let aIn = AVAssetWriterInput(mediaType: .audio, outputSettings: aacSettings)
            aIn.expectsMediaDataInRealTime = false
            if reader.canAdd(aOut) && writer.canAdd(aIn) {
                reader.add(aOut)
                writer.add(aIn)
                audioOutput = aOut
                audioInput = aIn
            }
        }

        guard writer.startWriting(), reader.startReading() else {
            return false
        }
        writer.startSession(atSourceTime: .zero)

        let videoQueue = DispatchQueue(label: "veeco.video.transcode.v", qos: .userInitiated)
        let audioQueue = DispatchQueue(label: "veeco.video.transcode.a", qos: .userInitiated)

        final class TranscodeBox: @unchecked Sendable {
            let reader: AVAssetReader
            let writer: AVAssetWriter
            let videoOutput: AVAssetReaderTrackOutput
            let videoInput: AVAssetWriterInput
            let audioOutput: AVAssetReaderTrackOutput?
            let audioInput: AVAssetWriterInput?
            var videoFinished = false
            var audioFinished = false
            var lastVideoPTS = CMTime.invalid
            var lastProgressEmit: Double = -1

            init(
                reader: AVAssetReader,
                writer: AVAssetWriter,
                videoOutput: AVAssetReaderTrackOutput,
                videoInput: AVAssetWriterInput,
                audioOutput: AVAssetReaderTrackOutput?,
                audioInput: AVAssetWriterInput?
            ) {
                self.reader = reader
                self.writer = writer
                self.videoOutput = videoOutput
                self.videoInput = videoInput
                self.audioOutput = audioOutput
                self.audioInput = audioInput
            }
        }

        let box = TranscodeBox(
            reader: reader,
            writer: writer,
            videoOutput: videoOutput,
            videoInput: videoInput,
            audioOutput: audioOutput,
            audioInput: audioInput
        )

        return await withCheckedContinuation { continuation in
            let group = DispatchGroup()
            let minFrameStep = CMTime(value: 1, timescale: 32)

            group.enter()
            box.videoInput.requestMediaDataWhenReady(on: videoQueue) {
                while box.videoInput.isReadyForMoreMediaData {
                    guard !box.videoFinished else { break }
                    if box.reader.status != .reading || box.writer.status != .writing {
                        box.videoFinished = true
                        box.videoInput.markAsFinished()
                        group.leave()
                        break
                    }
                    guard let sample = box.videoOutput.copyNextSampleBuffer() else {
                        box.videoFinished = true
                        box.videoInput.markAsFinished()
                        group.leave()
                        break
                    }
                    let pts = CMSampleBufferGetPresentationTimeStamp(sample)
                    if capTo30FPS && box.lastVideoPTS.isValid && pts.isValid {
                        let delta = CMTimeSubtract(pts, box.lastVideoPTS)
                        if delta < minFrameStep {
                            continue
                        }
                    }
                    if box.videoInput.append(sample) {
                        if pts.isValid {
                            box.lastVideoPTS = pts
                            if durationSeconds > 0.2, let onProgress {
                                let ratio = min(0.99, max(0.0, pts.seconds / durationSeconds))
                                if ratio - box.lastProgressEmit >= 0.04 {
                                    box.lastProgressEmit = ratio
                                    onProgress(ratio)
                                }
                            }
                        }
                    } else {
                        box.videoFinished = true
                        box.videoInput.markAsFinished()
                        group.leave()
                        break
                    }
                }
            }

            if box.audioOutput != nil, box.audioInput != nil {
                group.enter()
                box.audioInput?.requestMediaDataWhenReady(on: audioQueue) {
                    guard let aIn = box.audioInput, let aOut = box.audioOutput else { return }
                    while aIn.isReadyForMoreMediaData {
                        guard !box.audioFinished else { break }
                        if box.reader.status != .reading || box.writer.status != .writing {
                            box.audioFinished = true
                            aIn.markAsFinished()
                            group.leave()
                            break
                        }
                        guard let sample = aOut.copyNextSampleBuffer() else {
                            box.audioFinished = true
                            aIn.markAsFinished()
                            group.leave()
                            break
                        }
                        if !aIn.append(sample) {
                            box.audioFinished = true
                            aIn.markAsFinished()
                            group.leave()
                            break
                        }
                    }
                }
            }

            group.notify(queue: videoQueue) {
                if box.reader.status == .failed || box.writer.status == .failed {
                    box.reader.cancelReading()
                    box.writer.cancelWriting()
                    continuation.resume(returning: false)
                    return
                }
                box.writer.finishWriting {
                    continuation.resume(returning: box.writer.status == .completed)
                }
            }
        }
    }

    func uploadVideo(
        line: String,
        filename: String,
        fileURL: URL,
        existingPoster: UIImage? = nil,
        onStageProgress: (@Sendable (String, Double?) -> Void)? = nil
    ) async throws -> UploadedAttachment {
        let maxVideoBytes = 120 * 1024 * 1024
        var uploadURL = fileURL
        var cleanupCompressedURL: URL?
        defer {
            if let cleanupCompressedURL {
                try? FileManager.default.removeItem(at: cleanupCompressedURL)
            }
        }
        let origSize = (try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        if origSize > 4 * 1024 * 1024 {
            onStageProgress?("优化中", nil)
            if let optimized = await Self.prepareVideoForUpload(
                from: fileURL,
                origSize: origSize,
                maxBytes: maxVideoBytes,
                onProgress: { ratio in
                    let pct = Int((ratio * 100).rounded())
                    onStageProgress?("优化 \(pct)%", ratio * 0.35)
                }
            ) {
                uploadURL = optimized
                cleanupCompressedURL = optimized
            }
        }
        let finalSize = (try? uploadURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        guard finalSize > 0 && finalSize <= maxVideoBytes else {
            throw VeecoAPIError.serverError(status: 400, message: "视频文件超过 120MB 上限")
        }
        let ext = uploadURL.pathExtension.lowercased()
        let mime: String
        switch ext {
        case "mov": mime = "video/quicktime"
        case "webm": mime = "video/webm"
        case "m4v": mime = "video/mp4"
        default: mime = "video/mp4"
        }
        let stem = (filename as NSString).deletingPathExtension
        let finalName = (stem.isEmpty ? "video" : stem) + "." + (ext.isEmpty ? "mp4" : ext)
        let localPoster: UIImage? = if let existingPoster {
            existingPoster
        } else {
            await Self.videoThumbnailImage(from: uploadURL, maxDimension: 480)
        }
        onStageProgress?("上传 0%", 0.35)
        let respData = try await performBinaryFileUpload(
            line: line,
            filename: finalName,
            mime: mime,
            fileURL: uploadURL,
            kind: "video",
            timeout: 300,
            onProgress: { ratio in
                let pct = Int((ratio * 100).rounded())
                onStageProgress?("\(pct)%", 0.35 + ratio * 0.65)
            }
        )
        let attachment: UploadedAttachment
        if let decoded = try? JSONDecoder().decode(UploadedAttachment.self, from: respData), !decoded.id.isEmpty {
            attachment = decoded
        } else {
            let obj = (try? JSONSerialization.jsonObject(with: respData) as? [String: Any]) ?? [:]
            guard let aid = obj["id"] as? String, !aid.isEmpty else {
                throw VeecoAPIError.serverError(status: 500, message: "上传未返回视频 ID")
            }
            attachment = UploadedAttachment(
                id: aid,
                filename: (obj["filename"] as? String) ?? finalName,
                mime: (obj["mime"] as? String) ?? mime,
                kind: "video",
                size: finalSize,
                url: (obj["url"] as? String) ?? "/api/office/upload/\(aid)",
                posterURL: obj["poster_url"] as? String,
                duration: obj["duration"] as? Double
            )
        }
        if let localPoster, let pPath = attachment.posterPath {
            await MainActor.run {
                RemoteImageCache.shared.set(localPoster, for: pPath)
            }
        }
        return attachment
    }

    func uploadFile(
        line: String,
        fileURL: URL,
        onStageProgress: (@Sendable (String, Double?) -> Void)? = nil
    ) async throws -> UploadedAttachment {
        let maxFileBytes = 64 * 1024 * 1024
        let accessed = fileURL.startAccessingSecurityScopedResource()
        defer {
            if accessed { fileURL.stopAccessingSecurityScopedResource() }
        }
        let filename = fileURL.lastPathComponent.isEmpty ? "document.dat" : fileURL.lastPathComponent
        let ext = fileURL.pathExtension.lowercased()
        if ["png", "jpg", "jpeg", "gif", "webp", "heic", "heif"].contains(ext) {
            let imgData = try Data(contentsOf: fileURL)
            return try await uploadImage(line: line, filename: filename, data: imgData)
        }
        if ["mp4", "mov", "m4v", "webm"].contains(ext) {
            return try await uploadVideo(line: line, filename: filename, fileURL: fileURL, onStageProgress: onStageProgress)
        }
        let fileSize = (try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        guard fileSize > 0 && fileSize <= maxFileBytes else {
            throw VeecoAPIError.serverError(status: 400, message: "文件为空或超过 64MB 上限")
        }
        let mime: String = {
            if let ut = UTType(filenameExtension: ext), let preferred = ut.preferredMIMEType {
                return preferred
            }
            return "application/octet-stream"
        }()
        let respData = try await performBinaryFileUpload(
            line: line,
            filename: filename,
            mime: mime,
            fileURL: fileURL,
            kind: "file",
            timeout: 180,
            onProgress: { ratio in
                let pct = Int((ratio * 100).rounded())
                onStageProgress?("\(pct)%", ratio)
            }
        )
        if let decoded = try? JSONDecoder().decode(UploadedAttachment.self, from: respData), !decoded.id.isEmpty {
            return decoded
        }
        let obj = (try? JSONSerialization.jsonObject(with: respData) as? [String: Any]) ?? [:]
        guard let aid = obj["id"] as? String, !aid.isEmpty else {
            throw VeecoAPIError.serverError(status: 500, message: "上传未返回文件 ID")
        }
        return UploadedAttachment(
            id: aid,
            filename: (obj["filename"] as? String) ?? filename,
            mime: (obj["mime"] as? String) ?? mime,
            kind: "file",
            size: fileSize,
            url: (obj["url"] as? String) ?? "/api/office/upload/\(aid)"
        )
    }

    func downloadAuthenticatedFile(path: String, filename: String) async throws -> URL {
        let ext = (filename as NSString).pathExtension
        let safeExt = ext.isEmpty ? "mp4" : ext
        let keyPart = path.replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "?", with: "_")
        let dest = FileManager.default.temporaryDirectory
            .appendingPathComponent("veeco-dl-\(keyPart.suffix(36)).\(safeExt)")
        if FileManager.default.fileExists(atPath: dest.path),
           let sz = try? dest.resourceValues(forKeys: [.fileSizeKey]).fileSize, sz > 0 {
            return dest
        }
        let req = try await buildRequest(path: path, timeout: 180)
        let (tmpURL, response) = try await apiSession.download(for: req)
        defer { try? FileManager.default.removeItem(at: tmpURL) }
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
        guard (200...399).contains(http.statusCode) else {
            throw VeecoAPIError.serverError(status: http.statusCode, message: "视频加载失败 (HTTP \(http.statusCode))")
        }
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmpURL, to: dest)
        return dest
    }

    /// Fast hardware-accelerated ImageIO thumbnail for immediate local upload preview (~5ms).
    static func quickPreviewImage(from data: Data, maxPixelSize: CGFloat = 220) -> UIImage? {
        guard let src = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let opts: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
        ]
        guard let cgImg = CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary) else {
            return nil
        }
        return UIImage(cgImage: cgImg)
    }

    /// Fast ImageIO resize & JPEG compression:
    /// - Keeps animated GIFs and tiny already-compact images (<= 320KB & <= 1600px) lossless.
    /// - Downscales large iPhone Retina PNG screenshots & 12-48MP HEIC/JPEG photos to max 1600px JPEG (~6-10x smaller).
    private static func prepareImageDataForUpload(
        _ raw: Data,
        originalName: String
    ) -> (data: Data, mime: String, filename: String, previewImage: UIImage?) {
        let maxBytes = 24_000_000
        let fastPassBytes = 1_500_000
        let targetMaxDimension: CGFloat = 1600
        let detected = detectSafeImageFormat(raw)

        if let src = CGImageSourceCreateWithData(raw as CFData, nil) {
            let frameCount = CGImageSourceGetCount(src)
            if detected?.mime == "image/gif", frameCount > 1, raw.count <= maxBytes {
                let name = originalName.isEmpty ? "photo.gif" : originalName
                return (raw, "image/gif", name, quickPreviewImage(from: raw, maxPixelSize: 1200))
            }

            let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any]
            let pxW = (props?[kCGImagePropertyPixelWidth] as? CGFloat) ?? 0
            let pxH = (props?[kCGImagePropertyPixelHeight] as? CGFloat) ?? 0
            let longest = max(pxW, pxH)

            if let detected, raw.count <= fastPassBytes, longest > 0, longest <= targetMaxDimension {
                let name = originalName.isEmpty ? "photo\(detected.ext)" : originalName
                return (raw, detected.mime, name, UIImage(data: raw))
            }

            let thumbOpts: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: true,
                kCGImageSourceThumbnailMaxPixelSize: targetMaxDimension,
            ]
            if let cgImg = CGImageSourceCreateThumbnailAtIndex(src, 0, thumbOpts as CFDictionary) {
                let resized = UIImage(cgImage: cgImg)
                let stem = (originalName as NSString).deletingPathExtension
                let cleanName = (stem.isEmpty ? "photo" : stem) + ".jpg"
                for quality in [CGFloat(0.86), 0.74, 0.62] {
                    if let jpeg = resized.jpegData(compressionQuality: quality) {
                        if jpeg.count <= 4_500_000 || (quality <= 0.62 && jpeg.count <= maxBytes) {
                            // If original was already JPEG and somehow smaller than re-encoded, keep original
                            if detected?.mime == "image/jpeg", raw.count < jpeg.count, raw.count <= maxBytes {
                                let name = originalName.isEmpty ? "photo.jpg" : originalName
                                return (raw, "image/jpeg", name, resized)
                            }
                            return (jpeg, "image/jpeg", cleanName, resized)
                        }
                    }
                }
                let smallerOpts: [CFString: Any] = [
                    kCGImageSourceCreateThumbnailFromImageAlways: true,
                    kCGImageSourceCreateThumbnailWithTransform: true,
                    kCGImageSourceShouldCacheImmediately: true,
                    kCGImageSourceThumbnailMaxPixelSize: 1200,
                ]
                if let smallCG = CGImageSourceCreateThumbnailAtIndex(src, 0, smallerOpts as CFDictionary) {
                    let smallImg = UIImage(cgImage: smallCG)
                    if let jpeg = smallImg.jpegData(compressionQuality: 0.62) {
                        return (jpeg, "image/jpeg", cleanName, smallImg)
                    }
                }
            }
        }

        if let detected, raw.count <= maxBytes {
            let name = originalName.isEmpty ? "photo\(detected.ext)" : originalName
            return (raw, detected.mime, name, UIImage(data: raw))
        }
        let fallbackMime = detected?.mime ?? "image/jpeg"
        return (raw, fallbackMime, originalName.isEmpty ? "photo.jpg" : originalName, UIImage(data: raw))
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

    func fetchAuthenticatedData(path: String, priority: Float = URLSessionTask.defaultPriority) async throws -> Data {
        let req = try await buildRequest(
            path: path,
            method: "GET",
            extraHeaders: ["Accept": "image/*, */*;q=0.8"],
            timeout: 35
        )
        let (data, response) = try await performMediaData(request: req, priority: priority)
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
        return data
    }

    private func performMediaData(request: URLRequest, priority: Float) async throws -> (Data, URLResponse) {
        final class TaskBox: @unchecked Sendable {
            private let lock = NSLock()
            var task: URLSessionDataTask?
            func set(_ t: URLSessionDataTask) {
                lock.lock(); task = t; lock.unlock()
            }
            func cancel() {
                lock.lock(); let t = task; lock.unlock()
                t?.cancel()
            }
        }
        let box = TaskBox()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { cont in
                let t = mediaSession.dataTask(with: request) { data, response, error in
                    if let error {
                        cont.resume(throwing: error)
                    } else if let data, let response {
                        cont.resume(returning: (data, response))
                    } else {
                        cont.resume(throwing: VeecoAPIError.serverError(status: 0, message: "空响应"))
                    }
                }
                t.priority = min(max(priority, URLSessionTask.lowPriority), URLSessionTask.highPriority)
                box.set(t)
                t.resume()
            }
        } onCancel: {
            box.cancel()
        }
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
        attachmentIDs: [String] = [],
        modelParams: ModelParams = ModelParams(),
        pageContext: String? = nil,
        botMemberID: String? = nil
    ) async throws -> AgentChatResponse {
        let resolvedContext = (pageContext?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false)
            ? pageContext!.trimmingCharacters(in: .whitespacesAndNewlines)
            : "agent"
        var payload: [String: Any] = [
            "message": message,
            "line": line,
            "page_context": resolvedContext,
            "create_new": createNew,
            "state_scope": "mobile",
            "state_lite": true,
        ]
        if resolvedContext == "bot" {
            payload["remember_selection"] = false
            if let botMemberID, !botMemberID.isEmpty {
                payload["bot_member_id"] = botMemberID
            }
            let cleanAgent = agent.trimmingCharacters(in: .whitespacesAndNewlines)
            payload["inherit_project_exec"] = (cleanAgent.isEmpty || cleanAgent == "auto") && modelParams.isEmpty
            if !cleanAgent.isEmpty,
               cleanAgent != "auto",
               cleanAgent != "local",
               cleanAgent != "chat",
               !cleanAgent.hasPrefix("model:") {
                payload["cli_agent"] = cleanAgent
                payload["exec_agent"] = cleanAgent
                payload["agent"] = cleanAgent
            }
        }
        if let threadId, !threadId.isEmpty {
            payload["thread_id"] = threadId
        }
        if agent == "local" || agent == "chat" {
            payload["provider_id"] = "chat"
        } else if agent.hasPrefix("model:") {
            payload["provider_id"] = String(agent.dropFirst("model:".count))
        }
        if !modelParams.isEmpty {
            payload["model_params"] = modelParams.asPayload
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

    // MARK: - Bot Group & Multi-Bot Threads

    func fetchBotGroup(line: String = "") async throws -> [BotGroupMember] {
        var comps = URLComponents()
        comps.path = "/api/bot/group"
        let trimmedLine = line.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedLine.isEmpty {
            comps.queryItems = [URLQueryItem(name: "line", value: trimmedLine)]
        }
        let payload = try await performJSON(BotGroupPayload.self, path: comps.string ?? "/api/bot/group", timeout: 15)
        return payload.members
    }

    func fetchBotMemberThreadResult(memberID: String, etag: String? = nil) async throws -> BotThreadFetchResult {
        let cleanID = memberID.trimmingCharacters(in: .whitespacesAndNewlines)
        let path: String
        if cleanID.isEmpty || cleanID == "master" {
            path = "/api/bot/thread?lite=1"
        } else {
            let encoded = cleanID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? cleanID
            path = "/api/bot/group/members/\(encoded)/thread?lite=1"
        }
        var extraHeaders: [String: String] = [:]
        if let etag, !etag.isEmpty {
            extraHeaders["If-None-Match"] = etag
        }
        let (data, http) = try await performRaw(path: path, method: "GET", extraHeaders: extraHeaders, timeout: 20)
        let newEtag = http.value(forHTTPHeaderField: "ETag")
        if http.statusCode == 304 {
            return BotThreadFetchResult(notModified: true, etag: newEtag ?? etag, thread: nil)
        }
        let thread = await Task.detached(priority: .userInitiated) {
            Self.decodeBotThreadEnvelope(from: data)
        }.value
        return BotThreadFetchResult(notModified: false, etag: newEtag, thread: thread)
    }

    func fetchBotMemberThread(memberID: String) async throws -> AgentThreadDetail? {
        try await fetchBotMemberThreadResult(memberID: memberID, etag: nil).thread
    }

    func startNewBotMemberThread(memberID: String) async throws -> AgentThreadDetail? {
        let cleanID = memberID.trimmingCharacters(in: .whitespacesAndNewlines)
        let path: String
        if cleanID.isEmpty || cleanID == "master" {
            path = "/api/bot/thread/new"
        } else {
            let encoded = cleanID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? cleanID
            path = "/api/bot/group/members/\(encoded)/thread/new"
        }
        let (data, _) = try await performRaw(path: path, method: "POST", body: [:], timeout: 20)
        return Self.decodeBotThreadEnvelope(from: data)
    }

    func createBotGroupMember(
        name: String,
        role: String,
        line: String,
        shape: String,
        color: String
    ) async throws -> (member: BotGroupMember?, members: [BotGroupMember]) {
        let body: [String: Any] = [
            "name": name,
            "role": role,
            "line": line,
            "shape": shape,
            "color": color,
            "ctx_mode": "rw",
        ]
        let (data, _) = try await performRaw(path: "/api/bot/group/members", method: "POST", body: body, timeout: 20)
        struct CreateResp: Decodable {
            var member: BotGroupMember?
            var members: [BotGroupMember]?
        }
        let decoded = try? JSONDecoder().decode(CreateResp.self, from: data)
        let payloadMembers = (try? JSONDecoder().decode(BotGroupPayload.self, from: data))?.members ?? []
        let list = decoded?.members ?? payloadMembers
        return (decoded?.member, list)
    }

    private nonisolated static func decodeBotThreadEnvelope(from data: Data) -> AgentThreadDetail? {
        struct Envelope: Decodable {
            var thread: AgentThreadDetail?
        }
        if let env = try? JSONDecoder().decode(Envelope.self, from: data), let th = env.thread {
            return th
        }
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            if let threadDict = obj["thread"] as? [String: Any],
               let threadData = try? JSONSerialization.data(withJSONObject: threadDict),
               let decoded = try? JSONDecoder().decode(AgentThreadDetail.self, from: threadData) {
                return decoded
            }
            if obj["messages"] != nil,
               let direct = try? JSONDecoder().decode(AgentThreadDetail.self, from: data) {
                return direct
            }
        }
        return nil
    }

    func confirmProposal(id: String) async throws -> WorkbenchState? {
        let (data, _) = try await performRaw(
            path: "/api/agent/proposal/confirm",
            method: "POST",
            body: ["id": id, "state_scope": "mobile", "state_lite": true]
        )
        struct Resp: Codable { var state: WorkbenchState? }
        return (try? JSONDecoder().decode(Resp.self, from: data))?.state
    }

    func dismissProposal(id: String) async throws -> WorkbenchState? {
        let (data, _) = try await performRaw(
            path: "/api/agent/proposal/dismiss",
            method: "POST",
            body: ["id": id, "state_scope": "mobile", "state_lite": true]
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

    // MARK: - Live Stage (Full-Screen / Window / Browser)

    func fetchP2PInfo() async throws -> P2PPeerInfo? {
        struct Wrapper: Decodable {
            let p2p: P2PPeerInfo?
        }
        return try await performJSON(Wrapper.self, path: "/api/p2p/info", method: "GET").p2p
    }

    func liveStagePreflight() async throws -> LiveStagePreflightResponse {
        try await performJSON(LiveStagePreflightResponse.self, path: "/api/live-stage/preflight", method: "GET")
    }

    func startLiveStage(
        taskId: String = "",
        lineId: String = "personal",
        mode: String = "desktop",
        displayId: String = "",
        windowId: String = "",
        windowTitle: String = "",
        quality: String = "auto",
        fps: Int = 10,
        codec: String = "h264",
        keepAwake: Bool = true,
        replaceSessionId: String = ""
    ) async throws -> LiveStageSession {
        var body: [String: Any] = [
            "task_id": taskId,
            "line_id": lineId,
            "mode": mode,
            "quality": quality,
            "fps": fps,
            "codec": codec,
            "keep_awake": keepAwake,
        ]
        if !replaceSessionId.isEmpty { body["replace_session_id"] = replaceSessionId }
        if !displayId.isEmpty { body["display_id"] = displayId }
        if !windowId.isEmpty { body["window_id"] = windowId }
        if !windowTitle.isEmpty { body["window_title"] = windowTitle }
        let resp: LiveStageStartResponse = try await performJSON(
            LiveStageStartResponse.self,
            path: "/api/live-stage/start",
            method: "POST",
            body: body
        )
        return resp.session
    }

    func switchLiveStage(
        sessionId: String,
        mode: String,
        quality: String,
        fps: Int? = nil,
        codec: String? = nil,
        displayId: String = "",
        windowId: String = "",
        windowTitle: String = ""
    ) async throws -> LiveStageSession {
        var body: [String: Any] = [
            "session_id": sessionId,
            "mode": mode,
            "quality": quality,
        ]
        if let fps { body["fps"] = fps }
        if let codec, !codec.isEmpty { body["codec"] = codec }
        body["display_id"] = displayId
        body["window_id"] = windowId
        body["window_title"] = windowTitle
        let resp: LiveStageStartResponse = try await performJSON(
            LiveStageStartResponse.self,
            path: "/api/live-stage/switch",
            method: "POST",
            body: body
        )
        return resp.session
    }

    func stopLiveStage(sessionId: String) async throws {
        _ = try await performRaw(path: "/api/live-stage/stop", method: "POST", body: ["session_id": sessionId])
    }

    func fetchLiveStageFrame(sessionId: String) async throws -> Data {
        let (data, _) = try await performRaw(path: "/api/live-stage/frame/\(sessionId)", method: "GET", timeout: 10)
        return data
    }

    func requestLiveStageKeyframe(sessionId: String, bitrateKbps: Int? = nil) async throws {
        var body: [String: Any] = ["session_id": sessionId]
        if let bitrateKbps { body["bitrate_kbps"] = bitrateKbps }
        _ = try await performRaw(path: "/api/live-stage/keyframe", method: "POST", body: body, timeout: 6)
    }

    func streamLiveStageFrames(
        sessionId: String,
        onNeedKeyframe: (@Sendable () -> Void)? = nil,
        onDropped: (@Sendable (Int) -> Void)? = nil
    ) -> AsyncThrowingStream<LiveStageDecodedFrame, Error> {
        let box = self.pinBox
        final class StreamBox: @unchecked Sendable {
            private let lock = NSLock()
            private var session: URLSession?
            private var finished = false

            func attach(_ s: URLSession) -> Bool {
                lock.lock()
                defer { lock.unlock() }
                if finished { return false }
                session = s
                return true
            }

            func finish() -> (alreadyFinished: Bool, session: URLSession?) {
                lock.lock()
                defer { lock.unlock() }
                if finished { return (true, nil) }
                finished = true
                let s = session
                session = nil
                return (false, s)
            }
        }
        return AsyncThrowingStream(bufferingPolicy: .bufferingNewest(1)) { continuation in
            let state = StreamBox()
            let finishOnce: @Sendable (Error?) -> Void = { err in
                let res = state.finish()
                guard !res.alreadyFinished else { return }
                res.session?.invalidateAndCancel()
                if let err {
                    continuation.finish(throwing: err)
                } else {
                    continuation.finish()
                }
            }

            let starter = Task.detached(priority: .userInitiated) { [weak self] in
                guard let self else {
                    finishOnce(nil)
                    return
                }
                do {
                    let req = try await self.buildRequest(
                        path: "/api/live-stage/stream/\(sessionId)?format=bin",
                        extraHeaders: ["Accept": "application/octet-stream"],
                        timeout: 300
                    )
                    if Task.isCancelled {
                        finishOnce(nil)
                        return
                    }
                    let cfg = URLSessionConfiguration.ephemeral
                    cfg.timeoutIntervalForRequest = 90
                    cfg.timeoutIntervalForResource = 3600
                    cfg.httpShouldSetCookies = false
                    cfg.httpCookieAcceptPolicy = .never
                    cfg.waitsForConnectivity = false
                    let q = OperationQueue()
                    q.maxConcurrentOperationCount = 1
                    q.qualityOfService = .userInteractive
                    let delegate = LiveStageStreamSessionDelegate(
                        pinProvider: { box.get() },
                        onFrame: { frame in
                            continuation.yield(frame)
                        },
                        onNeedKeyframe: {
                            onNeedKeyframe?()
                        },
                        onDropped: { count in
                            onDropped?(count)
                        },
                        onFinish: { err in
                            finishOnce(err)
                        }
                    )
                    let session = URLSession(configuration: cfg, delegate: delegate, delegateQueue: q)
                    if !state.attach(session) {
                        session.invalidateAndCancel()
                        return
                    }
                    session.dataTask(with: req).resume()
                } catch {
                    finishOnce(error)
                }
            }

            continuation.onTermination = { _ in
                starter.cancel()
                finishOnce(nil)
            }
        }
    }

    func pingLiveStage(
        sessionId: String,
        lastRttMs: Int = 0,
        dropped: Int = 0,
        clientV264Seq: Int = 0
    ) async throws -> (
        rttMs: Int,
        pilotActive: Bool,
        pilotStatus: String,
        pilotSummary: String,
        pilotInstruction: String,
        pilotConfirmId: String,
        pilotEngineLabel: String,
        pilotRunToken: Int,
        speakText: String,
        secureInput: Bool,
        mode: String,
        windowId: String,
        windowTitle: String,
        rateState: String,
        rateBitrateKbps: Int,
        rateFps: Int,
        allowControl: Bool,
        serverV264Seq: Int,
        lagFrames: Int
    ) {
        var qs = "session_id=\(sessionId)"
        if lastRttMs > 0 {
            qs += "&rtt_ms=\(lastRttMs)"
        }
        if dropped > 0 {
            qs += "&dropped=\(dropped)"
        }
        if clientV264Seq > 0 {
            qs += "&client_v264_seq=\(clientV264Seq)"
        }
        let t0 = Date()
        let (data, _) = try await performRaw(path: "/api/live-stage/pilot?\(qs)", method: "GET", timeout: 6)
        let rtt = max(1, Int(Date().timeIntervalSince(t0) * 1000.0))
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        let sec = (obj["secure_input"] as? Bool) ?? false
        let pilot = (obj["pilot"] as? [String: Any]) ?? [:]
        let rate = (obj["rate"] as? [String: Any]) ?? [:]
        let policy = (obj["policy"] as? [String: Any]) ?? [:]
        let summary = (pilot["summary"] as? String) ?? ""
        return (
            rttMs: rtt,
            pilotActive: (pilot["active"] as? Bool) ?? false,
            pilotStatus: (pilot["status"] as? String) ?? "idle",
            pilotSummary: summary,
            pilotInstruction: (pilot["instruction"] as? String) ?? "",
            pilotConfirmId: (pilot["confirm_id"] as? String) ?? "",
            pilotEngineLabel: (pilot["engine_label"] as? String) ?? "",
            pilotRunToken: (pilot["run_token"] as? Int) ?? 0,
            speakText: (pilot["speak_text"] as? String) ?? String(summary.prefix(60)),
            secureInput: sec,
            mode: (obj["mode"] as? String) ?? "",
            windowId: (obj["window_id"] as? String) ?? "",
            windowTitle: (obj["window_title"] as? String) ?? "",
            rateState: (rate["state"] as? String) ?? "steady",
            rateBitrateKbps: (rate["bitrate_kbps"] as? Int) ?? 0,
            rateFps: (rate["fps"] as? Int) ?? 0,
            allowControl: (policy["allow_control"] as? Bool) ?? true,
            serverV264Seq: (obj["server_v264_seq"] as? Int) ?? 0,
            lagFrames: (obj["lag_frames"] as? Int) ?? 0
        )
    }

    @discardableResult
    func sendLiveStageInput(sessionId: String, payload: [String: Any]) async throws -> [String: Any] {
        var body = payload
        body["session_id"] = sessionId
        let (data, _) = try await performRaw(path: "/api/live-stage/input", method: "POST", body: body, timeout: 8)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    func sendLiveStagePilot(
        sessionId: String,
        instruction: String,
        confirmed: Bool = false,
        engine: String = "",
        bargeIn: Bool = false
    ) async throws -> [String: Any] {
        var body: [String: Any] = ["session_id": sessionId, "instruction": instruction, "confirmed": confirmed]
        body["engine"] = engine.isEmpty ? "auto" : engine
        if bargeIn {
            body["barge_in"] = true
        }
        let (data, _) = try await performRaw(
            path: "/api/live-stage/pilot",
            method: "POST",
            body: body
        )
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    func stopLiveStagePilot(sessionId: String) async throws {
        _ = try await performRaw(path: "/api/live-stage/pilot/stop", method: "POST", body: ["session_id": sessionId])
    }

    func handbackLiveStage(sessionId: String, taskId: String) async throws {
        _ = try await performRaw(
            path: "/api/live-stage/handback",
            method: "POST",
            body: ["session_id": sessionId, "task_id": taskId]
        )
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
                            continuation.yield(TaskSSEEvent(event: currentEvent, data: parsed, rawJSON: raw))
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
