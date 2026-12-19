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

    private var audioEngine: AVAudioEngine?
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var speechRecognizer: SFSpeechRecognizer?
    private var rolloverTask: Task<Void, Never>?
    nonisolated(unsafe) private var interruptionObserver: NSObjectProtocol?
    nonisolated(unsafe) private var resignObserver: NSObjectProtocol?

    private var basePrefix: String = ""
    private var committedText: String = ""
    private var onTranscriptCallback: ((String) -> Void)?
    private var onInterruptedCallback: ((String) -> Void)?
    private var generation: Int = 0
    private var lastLevelEmit: TimeInterval = 0

    // Intentionally empty: SwiftUI @State(wrappedValue:) evaluates eagerly,
    // so never touch SFSpeechRecognizer XPC or NotificationCenter in init().
    init() {}

    deinit {
        if let obs = interruptionObserver { NotificationCenter.default.removeObserver(obs) }
        if let obs = resignObserver { NotificationCenter.default.removeObserver(obs) }
    }

    private func installObserversIfNeeded() {
        if interruptionObserver == nil {
            interruptionObserver = NotificationCenter.default.addObserver(
                forName: AVAudioSession.interruptionNotification,
                object: nil,
                queue: .main
            ) { [weak self] note in
                let typeVal = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                let type = typeVal.flatMap(AVAudioSession.InterruptionType.init(rawValue:))
                Task { @MainActor [weak self] in
                    guard let self, self.isRecording, type == .began else { return }
                    let draft = self.combinedText()
                    self.stopInternal(restoreAudio: false)
                    // Never auto-send on phone call / audio interruption — keep draft safely.
                    self.onInterruptedCallback?(draft)
                }
            }
        }
        if resignObserver == nil {
            resignObserver = NotificationCenter.default.addObserver(
                forName: UIApplication.willResignActiveNotification,
                object: nil,
                queue: .main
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

    private func removeObservers() {
        if let obs = interruptionObserver {
            NotificationCenter.default.removeObserver(obs)
            interruptionObserver = nil
        }
        if let obs = resignObserver {
            NotificationCenter.default.removeObserver(obs)
            resignObserver = nil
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
        let speechStatus = await withCheckedContinuation { cont in
            SFSpeechRecognizer.requestAuthorization { status in
                cont.resume(returning: status)
            }
        }
        guard speechStatus == .authorized else {
            permissionDenied = true
            errorMessage = "请在系统设置中开启语音识别权限"
            return false
        }
        let micGranted: Bool = await withCheckedContinuation { cont in
            AVAudioApplication.requestRecordPermission { granted in
                cont.resume(returning: granted)
            }
        }
        guard micGranted else {
            permissionDenied = true
            errorMessage = "请在系统设置中开启麦克风权限"
            return false
        }
        permissionDenied = false
        errorMessage = ""
        return true
    }

    func start(
        targetID: String = "default",
        existingPrefix: String,
        initialMode: VoicePTTMode,
        onTranscript: @escaping (String) -> Void,
        onInterrupted: ((String) -> Void)? = nil
    ) async -> Bool {
        if isRecording { stopInternal(restoreAudio: true) }
        guard await requestPermissions() else { return false }
        if speechRecognizer == nil {
            speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN")) ?? SFSpeechRecognizer()
        }
        guard let recognizer = speechRecognizer, recognizer.isAvailable else {
            errorMessage = "当前系统语音识别暂不可用"
            return false
        }
        installObserversIfNeeded()
        basePrefix = existingPrefix
        committedText = ""
        liveSegment = ""
        onTranscriptCallback = onTranscript
        onInterruptedCallback = onInterrupted
        activeTargetID = targetID
        mode = initialMode
        isRecording = true
        errorMessage = ""

        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(
                .playAndRecord,
                mode: .default,
                options: [.defaultToSpeaker, .allowBluetoothHFP, .allowBluetoothA2DP, .duckOthers]
            )
            try session.setActive(true, options: .notifyOthersOnDeactivation)
            try startSegment(recognizer: recognizer)
            return true
        } catch {
            stopInternal(restoreAudio: true)
            errorMessage = "无法启动麦克风：\(error.localizedDescription)"
            return false
        }
    }

    private func startSegment(recognizer: SFSpeechRecognizer) throws {
        generation += 1
        let myGen = generation
        recognitionTask?.cancel()
        recognitionTask = nil
        recognitionRequest?.endAudio()
        recognitionRequest = nil

        if let engine = audioEngine {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        } else {
            audioEngine = AVAudioEngine()
        }

        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        req.addsPunctuation = true
        recognitionRequest = req

        guard let engine = audioEngine else { return }
        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)
        inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self, weak req] buffer, _ in
            req?.append(buffer)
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
            let now = Date().timeIntervalSinceReferenceDate
            Task { @MainActor [weak self] in
                guard let self, self.isRecording, self.generation == myGen else { return }
                if now - self.lastLevelEmit >= 0.05 {
                    self.lastLevelEmit = now
                    self.audioLevel = norm * 0.65 + self.audioLevel * 0.35
                }
            }
        }

        engine.prepare()
        try engine.start()

        recognitionTask = recognizer.recognitionTask(with: req) { [weak self] result, error in
            let text = result?.bestTranscription.formattedString
            let isFinal = result?.isFinal ?? false
            Task { @MainActor [weak self] in
                guard let self, self.generation == myGen else { return }
                if let text {
                    self.liveSegment = text
                    self.onTranscriptCallback?(self.combinedText())
                }
                if error != nil || isFinal {
                    // Commit whatever was transcribed in this segment if still active.
                    if self.isRecording, error == nil, let seg = self.liveSegment.nilIfEmpty {
                        self.committedText = self.appendSegment(self.committedText, seg)
                        self.liveSegment = ""
                    }
                }
            }
        }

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
            if let rec = self.speechRecognizer, rec.isAvailable {
                try? self.startSegment(recognizer: rec)
            }
        }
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
        recognitionRequest?.endAudio()
        recognitionRequest = nil
        recognitionTask?.cancel()
        recognitionTask = nil
        if let engine = audioEngine {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        }
        isRecording = false
        activeTargetID = ""
        mode = .idle
        audioLevel = 0
        removeObservers()
        if restoreAudio {
            Task.detached(priority: .utility) {
                try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            }
        }
    }
}

private extension String {
    var nilIfEmpty: String? {
        let trimmed = trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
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
                            text = voice.stop()
                            Haptics.light()
                        } else {
                            Haptics.light()
                            Task { @MainActor in
                                let ok = await voice.start(
                                    targetID: targetID,
                                    existingPrefix: text,
                                    initialMode: .streamingDictation,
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
