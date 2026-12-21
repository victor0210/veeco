import AVFAudio
import Observation
import Speech
import SwiftUI
import UIKit

enum VoicePTTMode: Equatable {
    case idle
    case streamingDictation
    case pttActive
    case pttCancel
    case pttToEdit
}

// MARK: - Nonisolated Audio & Speech Backend (Zero Swift 6 @MainActor Callback Traps)

enum VoiceAudioError: LocalizedError {
    case recognizerUnavailable
    case invalidInputFormat

    var errorDescription: String? {
        switch self {
        case .recognizerUnavailable: return "当前系统语音识别暂不可用"
        case .invalidInputFormat: return "麦克风输入通道暂未就绪，请稍后重试"
        }
    }
}

private final class TapThrottleState: @unchecked Sendable {
    var lastEmitTime: TimeInterval = 0
}

private final class ActiveRequestBox: @unchecked Sendable {
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?

    func set(_ req: SFSpeechAudioBufferRecognitionRequest?) {
        lock.lock()
        request = req
        lock.unlock()
    }

    func append(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        let req = request
        lock.unlock()
        req?.append(buffer)
    }
}

private final class VoiceAudioBackend: @unchecked Sendable {
    private let queue = DispatchQueue(label: "com.veeco.mobile.voice-audio", qos: .userInitiated)
    private var audioEngine: AVAudioEngine?
    private let activeRequestBox = ActiveRequestBox()
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var speechRecognizer: SFSpeechRecognizer?
    private var tapInstalled: Bool = false

    static func requestSpeechAndMicPermissions() async -> (speech: SFSpeechRecognizerAuthorizationStatus, mic: Bool) {
        let currentSpeech = SFSpeechRecognizer.authorizationStatus()
        let speechStatus: SFSpeechRecognizerAuthorizationStatus
        if currentSpeech == .authorized || currentSpeech == .denied || currentSpeech == .restricted {
            speechStatus = currentSpeech
        } else {
            speechStatus = await withCheckedContinuation(isolation: nil) { cont in
                SFSpeechRecognizer.requestAuthorization { status in
                    cont.resume(returning: status)
                }
            }
        }
        guard speechStatus == .authorized else {
            return (speechStatus, false)
        }

        let currentMic = AVAudioApplication.shared.recordPermission
        let micGranted: Bool
        if currentMic == .granted {
            micGranted = true
        } else if currentMic == .denied {
            micGranted = false
        } else {
            micGranted = await withCheckedContinuation(isolation: nil) { cont in
                AVAudioApplication.requestRecordPermission { granted in
                    cont.resume(returning: granted)
                }
            }
        }
        return (speechStatus, micGranted)
    }

    func startSessionAndSegment(
        localeIdentifier: String = "zh-CN",
        configureSession: Bool,
        fullDuplexVoiceChat: Bool = false,
        onLevel: @escaping @Sendable (CGFloat) -> Void,
        onResult: @escaping @Sendable (_ text: String?, _ isFinal: Bool, _ hadError: Bool) -> Void
    ) async throws {
        try await withCheckedThrowingContinuation(isolation: nil) { (cont: CheckedContinuation<Void, Error>) in
            queue.async { [weak self] in
                guard let self else {
                    cont.resume(throwing: VoiceAudioError.recognizerUnavailable)
                    return
                }
                do {
                    if self.speechRecognizer == nil {
                        self.speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: localeIdentifier))
                            ?? SFSpeechRecognizer()
                    }
                    guard let recognizer = self.speechRecognizer, recognizer.isAvailable else {
                        throw VoiceAudioError.recognizerUnavailable
                    }

                    self.teardownSegmentLocked()

                    if configureSession {
                        let session = AVAudioSession.sharedInstance()
                        if fullDuplexVoiceChat {
                            // Hardware AEC via .voiceChat so TTS playback does not feed back into mic.
                            let opts: AVAudioSession.CategoryOptions = [
                                .defaultToSpeaker, .allowBluetoothHFP, .allowBluetoothA2DP,
                            ]
                            do {
                                try session.setCategory(.playAndRecord, mode: .voiceChat, options: opts)
                            } catch {
                                try session.setCategory(.playAndRecord, mode: .default, options: opts)
                            }
                        } else {
                            let opts: AVAudioSession.CategoryOptions = [
                                .defaultToSpeaker, .allowBluetoothHFP, .allowBluetoothA2DP, .duckOthers,
                            ]
                            do {
                                try session.setCategory(.playAndRecord, mode: .measurement, options: opts)
                            } catch {
                                try session.setCategory(.playAndRecord, mode: .default, options: opts)
                            }
                        }
                        try session.setActive(true, options: .notifyOthersOnDeactivation)
                    }

                    let engine = self.audioEngine ?? AVAudioEngine()
                    self.audioEngine = engine
                    let inputNode = engine.inputNode
                    inputNode.removeTap(onBus: 0)
                    self.tapInstalled = false

                    let hwFormat = inputNode.inputFormat(forBus: 0)
                    let outFormat = inputNode.outputFormat(forBus: 0)
                    let validInput = hwFormat.sampleRate > 0 && hwFormat.channelCount > 0
                    let validOutput = outFormat.sampleRate > 0 && outFormat.channelCount > 0
                    guard validInput || validOutput else {
                        throw VoiceAudioError.invalidInputFormat
                    }

                    let req = SFSpeechAudioBufferRecognitionRequest()
                    req.shouldReportPartialResults = true
                    req.addsPunctuation = true
                    self.recognitionRequest = req
                    self.activeRequestBox.set(req)

                    let throttle = TapThrottleState()
                    let box = self.activeRequestBox
                    inputNode.installTap(onBus: 0, bufferSize: 1024, format: nil) { buffer, _ in
                        box.append(buffer)
                        let now = Date().timeIntervalSinceReferenceDate
                        guard now - throttle.lastEmitTime >= 0.065 else { return }
                        throttle.lastEmitTime = now
                        guard let channelData = buffer.floatChannelData?[0] else { return }
                        let count = Int(buffer.frameLength)
                        guard count > 0 else { return }
                        var sum: Float = 0
                        var i = 0
                        while i < count {
                            let s = channelData[i]
                            sum += s * s
                            i += 2
                        }
                        let rms = sqrt(sum / max(1, Float(count / 2)))
                        let norm = CGFloat(min(1.0, max(0.05, rms * 11.0)))
                        onLevel(norm)
                    }
                    self.tapInstalled = true

                    engine.prepare()
                    try engine.start()

                    self.recognitionTask = recognizer.recognitionTask(with: req) { result, error in
                        let text = result?.bestTranscription.formattedString
                        let isFinal = result?.isFinal ?? false
                        onResult(text, isFinal, error != nil)
                    }
                    cont.resume()
                } catch {
                    self.teardownSegmentLocked()
                    cont.resume(throwing: error)
                }
            }
        }
    }

    func rotateRecognitionOnly(
        localeIdentifier: String = "zh-CN",
        onResult: @escaping @Sendable (_ text: String?, _ isFinal: Bool, _ hadError: Bool) -> Void
    ) async throws {
        try await withCheckedThrowingContinuation(isolation: nil) { (cont: CheckedContinuation<Void, Error>) in
            queue.async { [weak self] in
                guard let self else {
                    cont.resume(throwing: VoiceAudioError.recognizerUnavailable)
                    return
                }
                guard let engine = self.audioEngine, engine.isRunning, self.tapInstalled else {
                    cont.resume(throwing: VoiceAudioError.invalidInputFormat)
                    return
                }
                if self.speechRecognizer == nil {
                    self.speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: localeIdentifier))
                        ?? SFSpeechRecognizer()
                }
                guard let recognizer = self.speechRecognizer, recognizer.isAvailable else {
                    cont.resume(throwing: VoiceAudioError.recognizerUnavailable)
                    return
                }
                // Rotate only the speech request/task so AVAudioEngine keeps streaming with 0ms gap.
                self.recognitionRequest?.endAudio()
                self.recognitionTask?.cancel()
                let req = SFSpeechAudioBufferRecognitionRequest()
                req.shouldReportPartialResults = true
                req.addsPunctuation = true
                self.recognitionRequest = req
                self.activeRequestBox.set(req)
                self.recognitionTask = recognizer.recognitionTask(with: req) { result, error in
                    let text = result?.bestTranscription.formattedString
                    let isFinal = result?.isFinal ?? false
                    onResult(text, isFinal, error != nil)
                }
                cont.resume()
            }
        }
    }

    private func teardownSegmentLocked() {
        activeRequestBox.set(nil)
        recognitionRequest?.endAudio()
        recognitionRequest = nil
        recognitionTask?.cancel()
        recognitionTask = nil
        if let engine = audioEngine {
            if engine.isRunning {
                engine.stop()
            }
            if tapInstalled {
                engine.inputNode.removeTap(onBus: 0)
                tapInstalled = false
            } else {
                engine.inputNode.removeTap(onBus: 0)
            }
        }
    }

    func stop(deactivateSession: Bool) {
        queue.async { [weak self] in
            guard let self else { return }
            self.teardownSegmentLocked()
            if deactivateSession {
                try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            }
        }
    }
}

private func registerVoiceObserver(
    name: Notification.Name,
    handler: @escaping @Sendable (UInt?) -> Void
) -> NSObjectProtocol {
    NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { note in
        let typeVal = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
        handler(typeVal)
    }
}

@MainActor
@Observable
final class VoiceInputController {
    var isRecording: Bool = false
    var activeTargetID: String = ""
    var mode: VoicePTTMode = .idle
    var audioLevel: CGFloat = 0
    var liveSegment: String = ""
    var permissionDenied: Bool = false
    var errorMessage: String = ""

    private let backend = VoiceAudioBackend()
    private var rolloverTask: Task<Void, Never>?
    private var silenceTask: Task<Void, Never>?
    private var silenceSendDelay: TimeInterval = 0
    private var minAutoSendChars: Int = 2
    private var fullDuplexVoiceChat: Bool = false
    private var continuousStream: Bool = false
    private var onSilenceAutoSendCallback: ((String) -> Void)?
    private var onSpeechDetectedCallback: ((String) -> Void)?
    private var isStarting: Bool = false
    nonisolated private let observerBox = ObserverBox()

    private final class ObserverBox: @unchecked Sendable {
        var interruptionObserver: NSObjectProtocol?
        var resignObserver: NSObjectProtocol?
        func removeAll() {
            if let obs = interruptionObserver {
                NotificationCenter.default.removeObserver(obs)
                interruptionObserver = nil
            }
            if let obs = resignObserver {
                NotificationCenter.default.removeObserver(obs)
                resignObserver = nil
            }
        }
    }

    private var basePrefix: String = ""
    private var committedText: String = ""
    private var onTranscriptCallback: ((String) -> Void)?
    private var onInterruptedCallback: ((String) -> Void)?
    private var generation: Int = 0

    // Intentionally empty: SwiftUI @State(wrappedValue:) evaluates eagerly,
    // so never touch SFSpeechRecognizer XPC or NotificationCenter in init().
    init() {}

    deinit {
        observerBox.removeAll()
    }

    private func installObserversIfNeeded() {
        if observerBox.interruptionObserver == nil {
            observerBox.interruptionObserver = registerVoiceObserver(
                name: AVAudioSession.interruptionNotification
            ) { [weak self] typeVal in
                let type = typeVal.flatMap(AVAudioSession.InterruptionType.init(rawValue:))
                Task { @MainActor [weak self] in
                    guard let self, self.isRecording, type == .began else { return }
                    let draft = self.combinedText()
                    self.stopInternal(restoreAudio: false)
                    self.onInterruptedCallback?(draft)
                }
            }
        }
        if observerBox.resignObserver == nil {
            observerBox.resignObserver = registerVoiceObserver(
                name: UIApplication.willResignActiveNotification
            ) { [weak self] _ in
                Task { @MainActor [weak self] in
                    guard let self, self.isRecording else { return }
                    let draft = self.combinedText()
                    self.stopInternal(restoreAudio: true)
                    self.onInterruptedCallback?(draft)
                }
            }
        }
    }

    func combinedText() -> String {
        let seg = liveSegment.trimmingCharacters(in: .whitespacesAndNewlines)
        let prefix = (basePrefix + committedText)
        if seg.isEmpty { return prefix }
        if prefix.isEmpty { return seg }
        let needsSpace = prefix.last?.isASCII == true && seg.first?.isASCII == true && !prefix.hasSuffix(" ")
        return prefix + (needsSpace ? " " : "") + seg
    }

    static func effectiveCharCount(_ raw: String) -> Int {
        raw.unicodeScalars.filter { scalar in
            CharacterSet.alphanumerics.contains(scalar) || (scalar.value >= 0x4E00 && scalar.value <= 0x9FFF)
        }.count
    }

    func requestPermissions() async -> Bool {
        let perms = await VoiceAudioBackend.requestSpeechAndMicPermissions()
        guard perms.speech == .authorized else {
            permissionDenied = true
            errorMessage = "请在系统设置中开启语音识别权限"
            return false
        }
        guard perms.mic else {
            permissionDenied = true
            errorMessage = "请在系统设置中开启麦克风权限"
            return false
        }
        permissionDenied = false
        errorMessage = ""
        return true
    }

    func updateTiming(silenceSendDelay: TimeInterval, minEffectiveChars: Int) {
        self.silenceSendDelay = max(0, silenceSendDelay)
        self.minAutoSendChars = max(1, minEffectiveChars)
    }

    func start(
        targetID: String = "default",
        existingPrefix: String,
        initialMode: VoicePTTMode,
        silenceSendDelay: TimeInterval = 0,
        minEffectiveChars: Int = 2,
        fullDuplexVoiceChat: Bool = false,
        continuousStream: Bool = false,
        onSilenceAutoSend: ((String) -> Void)? = nil,
        onSpeechDetected: ((String) -> Void)? = nil,
        onTranscript: @escaping (String) -> Void,
        onInterrupted: ((String) -> Void)? = nil
    ) async -> Bool {
        guard !isStarting else { return false }
        isStarting = true
        defer { isStarting = false }

        if isRecording { stopInternal(restoreAudio: false) }
        guard await requestPermissions() else { return false }

        installObserversIfNeeded()
        basePrefix = existingPrefix
        committedText = ""
        liveSegment = ""
        self.silenceSendDelay = max(0, silenceSendDelay)
        self.minAutoSendChars = max(1, minEffectiveChars)
        self.fullDuplexVoiceChat = fullDuplexVoiceChat
        self.continuousStream = continuousStream
        self.onSilenceAutoSendCallback = onSilenceAutoSend
        self.onSpeechDetectedCallback = onSpeechDetected
        onTranscriptCallback = onTranscript
        onInterruptedCallback = onInterrupted
        activeTargetID = targetID
        mode = initialMode
        isRecording = true
        errorMessage = ""

        do {
            try await startSegment(configureSession: true)
            return true
        } catch {
            stopInternal(restoreAudio: true)
            errorMessage = "无法启动麦克风：\(error.localizedDescription)"
            return false
        }
    }

    private func handleRecognitionResult(myGen: Int, text: String?, isFinal: Bool, hadError: Bool) {
        guard generation == myGen else { return }
        var didChange = false
        if let text {
            didChange = (text != liveSegment)
            liveSegment = text
            onTranscriptCallback?(combinedText())
        }
        if hadError || isFinal {
            if isRecording, !hadError, let seg = liveSegment.nilIfEmpty {
                committedText = appendSegment(committedText, seg)
                liveSegment = ""
            }
        }
        let currentText = combinedText().trimmingCharacters(in: .whitespacesAndNewlines)
        let effCount = VoiceInputController.effectiveCharCount(currentText)
        if isRecording, didChange, effCount >= minAutoSendChars, let speechCb = onSpeechDetectedCallback {
            speechCb(currentText)
        }
        if isRecording,
           mode == .streamingDictation,
           silenceSendDelay > 0,
           let cb = onSilenceAutoSendCallback,
           (didChange || isFinal) {
            if effCount >= minAutoSendChars {
                silenceTask?.cancel()
                let delaySec = isFinal ? min(0.25, silenceSendDelay) : silenceSendDelay
                silenceTask = Task { @MainActor [weak self] in
                    try? await Task.sleep(nanoseconds: UInt64(delaySec * 1_000_000_000))
                    guard let self, !Task.isCancelled, self.isRecording, self.generation == myGen else { return }
                    if self.continuousStream {
                        let finalTxt = self.combinedText().trimmingCharacters(in: .whitespacesAndNewlines)
                        self.committedText = ""
                        self.liveSegment = ""
                        self.onTranscriptCallback?("")
                        self.silenceTask = nil
                        if VoiceInputController.effectiveCharCount(finalTxt) >= self.minAutoSendChars {
                            cb(finalTxt)
                        }
                        self.rotateContinuousSegment()
                    } else {
                        let finalTxt = self.stop().trimmingCharacters(in: .whitespacesAndNewlines)
                        if VoiceInputController.effectiveCharCount(finalTxt) >= self.minAutoSendChars {
                            cb(finalTxt)
                        }
                    }
                }
            }
        }
    }

    private func scheduleRollover(myGen: Int) {
        // Seamless rollover at 55s before Apple's 60s hard stop.
        rolloverTask?.cancel()
        rolloverTask = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 55_000_000_000)
            guard let self, self.isRecording, self.generation == myGen else { return }
            let seg = self.liveSegment.trimmingCharacters(in: .whitespacesAndNewlines)
            if !seg.isEmpty {
                self.committedText = self.appendSegment(self.committedText, seg)
                self.liveSegment = ""
            }
            if self.continuousStream {
                self.rotateContinuousSegment()
            } else {
                try? await self.startSegment(configureSession: false)
            }
        }
    }

    private func rotateContinuousSegment() {
        guard isRecording else { return }
        generation += 1
        let nextGen = generation
        Task { @MainActor [weak self] in
            guard let self, self.isRecording, self.generation == nextGen else { return }
            do {
                try await self.backend.rotateRecognitionOnly(
                    localeIdentifier: "zh-CN",
                    onResult: { [weak self] text, isFinal, hadError in
                        Task { @MainActor [weak self] in
                            self?.handleRecognitionResult(myGen: nextGen, text: text, isFinal: isFinal, hadError: hadError)
                        }
                    }
                )
                self.scheduleRollover(myGen: nextGen)
            } catch {
                guard self.isRecording, self.generation == nextGen else { return }
                try? await self.startSegment(configureSession: false)
            }
        }
    }

    private func startSegment(configureSession: Bool) async throws {
        generation += 1
        let myGen = generation
        try await backend.startSessionAndSegment(
            localeIdentifier: "zh-CN",
            configureSession: configureSession,
            fullDuplexVoiceChat: fullDuplexVoiceChat,
            onLevel: { [weak self] norm in
                Task { @MainActor [weak self] in
                    guard let self, self.isRecording, self.generation == myGen else { return }
                    self.audioLevel = norm * 0.65 + self.audioLevel * 0.35
                }
            },
            onResult: { [weak self] text, isFinal, hadError in
                Task { @MainActor [weak self] in
                    self?.handleRecognitionResult(myGen: myGen, text: text, isFinal: isFinal, hadError: hadError)
                }
            }
        )
        scheduleRollover(myGen: myGen)
    }

    private func appendSegment(_ base: String, _ seg: String) -> String {
        if base.isEmpty { return seg }
        let needsSpace = base.last?.isASCII == true && seg.first?.isASCII == true && !base.hasSuffix(" ")
        return base + (needsSpace ? " " : "") + seg
    }

    @discardableResult
    func stop() -> String {
        let final = combinedText()
        stopInternal(restoreAudio: true)
        return final
    }

    func cancelAndRestorePrefix() -> String {
        let restored = basePrefix
        stopInternal(restoreAudio: true)
        return restored
    }

    private func stopInternal(restoreAudio: Bool) {
        generation += 1
        rolloverTask?.cancel()
        rolloverTask = nil
        silenceTask?.cancel()
        silenceTask = nil
        onSilenceAutoSendCallback = nil
        onSpeechDetectedCallback = nil
        silenceSendDelay = 0
        minAutoSendChars = 2
        fullDuplexVoiceChat = false
        continuousStream = false
        backend.stop(deactivateSession: restoreAudio)
        isRecording = false
        activeTargetID = ""
        mode = .idle
        audioLevel = 0
        observerBox.removeAll()
    }
}

private extension String {
    var nilIfEmpty: String? {
        let trimmed = trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }
}

// MARK: - Full-Duplex Live Voice Speaker (AVSpeechSynthesizer Sharing .voiceChat Hardware AEC)

private final class LiveVoiceSpeakerDelegate: NSObject, AVSpeechSynthesizerDelegate, @unchecked Sendable {
    var onStateChange: (@Sendable (Bool) -> Void)?

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
        onStateChange?(true)
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        onStateChange?(false)
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        onStateChange?(false)
    }
}

@MainActor
@Observable
final class LiveVoiceSpeaker {
    var isSpeaking: Bool = false
    var isMuted: Bool = false

    private let synthesizer = AVSpeechSynthesizer()
    private let delegateProxy = LiveVoiceSpeakerDelegate()

    init() {
        synthesizer.delegate = delegateProxy
        delegateProxy.onStateChange = { [weak self] speaking in
            Task { @MainActor [weak self] in
                self?.isSpeaking = speaking
            }
        }
    }

    func speak(_ rawText: String) {
        guard !isMuted else { return }
        let cleaned = Self.sanitizeForSpeech(rawText)
        guard !cleaned.isEmpty else { return }
        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }
        let utterance = AVSpeechUtterance(string: cleaned)
        let asciiCount = cleaned.unicodeScalars.filter { $0.isASCII && $0.properties.isAlphabetic }.count
        let cjkCount = cleaned.unicodeScalars.filter { $0.value >= 0x4E00 && $0.value <= 0x9FFF }.count
        let lang = (cjkCount == 0 && asciiCount > 4) ? "en-US" : "zh-CN"
        utterance.voice = AVSpeechSynthesisVoice(language: lang)
        utterance.rate = 0.53
        utterance.pitchMultiplier = 1.02
        utterance.volume = 0.95
        synthesizer.speak(utterance)
    }

    func stop() {
        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }
        isSpeaking = false
    }

    private static func sanitizeForSpeech(_ raw: String) -> String {
        var s = raw
        if let rx = try? NSRegularExpression(pattern: "https?://\\S+", options: [.caseInsensitive]) {
            s = rx.stringByReplacingMatches(in: s, range: NSRange(s.startIndex..., in: s), withTemplate: "")
        }
        s = s.replacingOccurrences(of: "`", with: "")
            .replacingOccurrences(of: "**", with: "")
            .replacingOccurrences(of: "##", with: "")
            .replacingOccurrences(of: "#", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if s.count > 56 {
            s = String(s.prefix(56))
        }
        return s
    }
}

// MARK: - Reusable Sharkode-Style Mic Button (Tap = Stream Dictate, Hold = PTT Send / Slide Up Cancel / Slide Left Edit)

struct VoiceMicButton: View {
    @Bindable var voice: VoiceInputController
    var targetID: String = "default"
    @Binding var text: String
    var visualSize: CGFloat = 34
    var hitSize: CGFloat = 44
    var fillsWhenIdle: Bool = false
    var foregroundColor: Color = .primary
    var activeColor: Color = .red
    var autoSendOnSilence: Bool = false
    var silenceSendDelay: TimeInterval = 1.25
    var tapStopAutoSends: Bool = false
    var onBeforeStart: (() -> Void)? = nil
    var accessibilityHintText: String = "轻点听写，长按说话松手发送"
    var onAutoSend: (String) -> Void
    var onNotice: ((String, Bool) -> Void)? = nil

    @State private var pressStartDate: Date?
    @State private var isLongPressing = false
    @State private var prePressDraft = ""
    @State private var pttHintText = "松手发送 · 上滑取消 · 左滑编辑"
    @State private var startTask: Task<Void, Never>?

    private var isActiveHere: Bool {
        voice.isRecording && voice.activeTargetID == targetID
    }

    var body: some View {
        ZStack {
            if isActiveHere {
                Circle()
                    .fill(activeColor.opacity(0.18))
                    .frame(width: visualSize + voice.audioLevel * 12, height: visualSize + voice.audioLevel * 12)
                    .animation(.easeOut(duration: 0.08), value: voice.audioLevel)
            }
            Circle()
                .fill(
                    isActiveHere
                        ? activeColor
                        : (fillsWhenIdle ? Color.primary.opacity(0.065) : Color.clear)
                )
                .frame(width: visualSize, height: visualSize)
                .overlay(
                    Image(systemName: isActiveHere ? "waveform" : "mic")
                        .font(.system(size: visualSize * 0.46, weight: .semibold, design: .rounded))
                        .foregroundStyle(isActiveHere ? Color.white : foregroundColor)
                )
        }
        .frame(width: hitSize, height: hitSize)
        .contentShape(Rectangle())
        .overlay(alignment: .top) {
            if isLongPressing && isActiveHere {
                pttOverlayBadge
                    .offset(y: -52)
                    .transition(.scale(scale: 0.9).combined(with: .opacity))
            }
        }
        .gesture(
            DragGesture(minimumDistance: 0)
                .onChanged { val in
                    if pressStartDate == nil {
                        pressStartDate = Date()
                        prePressDraft = text
                        isLongPressing = false
                        pttHintText = "松手发送 · 上滑取消 · 左滑编辑"
                        guard !isActiveHere else { return }
                        startTask = Task { @MainActor in
                            try? await Task.sleep(nanoseconds: 270_000_000)
                            guard !Task.isCancelled, pressStartDate != nil else { return }
                            isLongPressing = true
                            Haptics.medium()
                            onBeforeStart?()
                            let ok = await voice.start(
                                targetID: targetID,
                                existingPrefix: prePressDraft,
                                initialMode: .pttActive,
                                onTranscript: { updated in text = updated },
                                onInterrupted: { draft in
                                    text = draft
                                    isLongPressing = false
                                    pressStartDate = nil
                                    onNotice?("通话/切后台已暂停，草稿已保留", false)
                                }
                            )
                            if !ok {
                                isLongPressing = false
                                pressStartDate = nil
                                handlePermissionOrError()
                            }
                        }
                    } else if isLongPressing && isActiveHere {
                        if val.translation.height < -44 {
                            voice.mode = .pttCancel
                            pttHintText = "松开取消发送"
                        } else if val.translation.width < -48 {
                            voice.mode = .pttToEdit
                            pttHintText = "松开转文字编辑"
                        } else {
                            voice.mode = .pttActive
                            pttHintText = "松手发送 · 上滑取消 · 左滑编辑"
                        }
                    }
                }
                .onEnded { val in
                    startTask?.cancel()
                    startTask = nil
                    let elapsed = pressStartDate.map { Date().timeIntervalSince($0) } ?? 0
                    pressStartDate = nil

                    if isLongPressing {
                        isLongPressing = false
                        if val.translation.height < -44 || voice.mode == .pttCancel {
                            text = voice.cancelAndRestorePrefix()
                            Haptics.light()
                            onNotice?("已取消语音发送", false)
                        } else if val.translation.width < -48 || voice.mode == .pttToEdit {
                            text = voice.stop()
                            Haptics.selection()
                            onNotice?("已转为草稿，可继续修改", false)
                        } else {
                            let finalTxt = voice.stop().trimmingCharacters(in: .whitespacesAndNewlines)
                            if VoiceInputController.effectiveCharCount(finalTxt) < 2 {
                                text = prePressDraft
                                Haptics.light()
                                onNotice?("未听清，已取消发送", false)
                            } else {
                                text = finalTxt
                                Haptics.success()
                                onAutoSend(finalTxt)
                            }
                        }
                    } else if elapsed < 0.28 {
                        if isActiveHere {
                            let finalTxt = voice.stop().trimmingCharacters(in: .whitespacesAndNewlines)
                            text = finalTxt
                            if tapStopAutoSends && VoiceInputController.effectiveCharCount(finalTxt) >= 2 {
                                Haptics.success()
                                onAutoSend(finalTxt)
                            } else {
                                Haptics.light()
                            }
                        } else {
                            Haptics.light()
                            onBeforeStart?()
                            Task { @MainActor in
                                let ok = await voice.start(
                                    targetID: targetID,
                                    existingPrefix: text,
                                    initialMode: .streamingDictation,
                                    silenceSendDelay: autoSendOnSilence ? silenceSendDelay : 0,
                                    onSilenceAutoSend: autoSendOnSilence ? { finalTxt in
                                        text = finalTxt
                                        Haptics.success()
                                        onAutoSend(finalTxt)
                                    } : nil,
                                    onTranscript: { updated in text = updated },
                                    onInterrupted: { draft in
                                        text = draft
                                        onNotice?("通话/切后台已暂停，草稿已保留", false)
                                    }
                                )
                                if !ok { handlePermissionOrError() }
                            }
                        }
                    }
                }
        )
        .accessibilityLabel(isActiveHere ? "停止语音输入" : "语音输入")
        .accessibilityHint(accessibilityHintText)
    }

    private var pttOverlayBadge: some View {
        HStack(spacing: 6) {
            Image(systemName: voice.mode == .pttCancel ? "xmark.circle.fill" : (voice.mode == .pttToEdit ? "pencil.circle.fill" : "waveform"))
                .font(.caption.weight(.bold))
                .foregroundStyle(voice.mode == .pttCancel ? .red : (voice.mode == .pttToEdit ? .blue : .white))
            Text(pttHintText)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.white)
                .lineLimit(1)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .fixedSize()
        .background(Color.black.opacity(0.84), in: Capsule())
        .shadow(color: Color.black.opacity(0.25), radius: 8, y: 3)
        .allowsHitTesting(false)
    }

    private func handlePermissionOrError() {
        if voice.permissionDenied {
            onNotice?(voice.errorMessage.isEmpty ? "请前往系统设置开启麦克风与语音识别权限" : voice.errorMessage, true)
        } else if !voice.errorMessage.isEmpty {
            onNotice?(voice.errorMessage, true)
        }
    }
}
