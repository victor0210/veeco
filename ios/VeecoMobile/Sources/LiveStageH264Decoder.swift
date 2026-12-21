import CoreMedia
import Foundation
import UIKit
import VideoToolbox

/// Hardware-accelerated low-latency H.264 (AVCC "V264" wire format) decoder using VideoToolbox.
final class LiveStageH264Decoder: @unchecked Sendable {
    private var formatDesc: CMVideoFormatDescription?
    private var session: VTDecompressionSession?
    private var lastSps: Data?
    private var lastPps: Data?
    private var lastSeq: UInt32 = 0
    private var waitingForKeyframe: Bool = true
    private var droppedOrGapCount: Int = 0
    private let lock = NSLock()

    func consumeDroppedCount() -> Int {
        lock.lock()
        let v = droppedOrGapCount
        droppedOrGapCount = 0
        lock.unlock()
        return v
    }

    var currentLastSeq: UInt32 {
        lock.lock()
        let s = lastSeq
        lock.unlock()
        return s
    }

    private final class DecodedBox: @unchecked Sendable {
        var pixelBuffer: CVPixelBuffer?
        var status: OSStatus = noErr
    }

    static func isV264Packet(_ data: Data) -> Bool {
        guard data.count >= 8 else { return false }
        let s = data.startIndex
        return data[s] == 0x56 && data[s + 1] == 0x32 && data[s + 2] == 0x36 && data[s + 3] == 0x34
    }

    deinit {
        reset()
    }

    func reset() {
        lock.lock()
        let old = session
        session = nil
        formatDesc = nil
        lastSps = nil
        lastPps = nil
        lastSeq = 0
        waitingForKeyframe = true
        lock.unlock()
        if let old {
            VTDecompressionSessionWaitForAsynchronousFrames(old)
            VTDecompressionSessionInvalidate(old)
        }
    }

    private func ensureSessionLocked(sps: Data, pps: Data) -> Bool {
        if session != nil, lastSps == sps, lastPps == pps, formatDesc != nil {
            return true
        }
        if let old = session {
            VTDecompressionSessionInvalidate(old)
            session = nil
        }
        formatDesc = nil

        var fmtOut: CMVideoFormatDescription?
        let fmtStatus: OSStatus = sps.withUnsafeBytes { spsRaw in
            pps.withUnsafeBytes { ppsRaw in
                guard let sp = spsRaw.bindMemory(to: UInt8.self).baseAddress,
                      let pp = ppsRaw.bindMemory(to: UInt8.self).baseAddress else {
                    return -1
                }
                let ptrs: [UnsafePointer<UInt8>] = [sp, pp]
                let sizes: [Int] = [sps.count, pps.count]
                return ptrs.withUnsafeBufferPointer { ptrBuf in
                    sizes.withUnsafeBufferPointer { sizeBuf in
                        CMVideoFormatDescriptionCreateFromH264ParameterSets(
                            allocator: kCFAllocatorDefault,
                            parameterSetCount: 2,
                            parameterSetPointers: ptrBuf.baseAddress!,
                            parameterSetSizes: sizeBuf.baseAddress!,
                            nalUnitHeaderLength: 4,
                            formatDescriptionOut: &fmtOut
                        )
                    }
                }
            }
        }
        guard fmtStatus == noErr, let fd = fmtOut else {
            return false
        }

        let dstAttrs: [CFString: Any] = [
            kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_32BGRA,
            kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
        ]
        var newSession: VTDecompressionSession?
        let sessStatus = VTDecompressionSessionCreate(
            allocator: kCFAllocatorDefault,
            formatDescription: fd,
            decoderSpecification: nil,
            imageBufferAttributes: dstAttrs as CFDictionary,
            outputCallback: nil,
            decompressionSessionOut: &newSession
        )
        guard sessStatus == noErr, let s = newSession else {
            return false
        }
        VTSessionSetProperty(s, key: kVTDecompressionPropertyKey_RealTime, value: kCFBooleanTrue)
        self.formatDesc = fd
        self.session = s
        self.lastSps = sps
        self.lastPps = pps
        return true
    }

    func decodePacket(
        _ payload: Data,
        emitImage: Bool = true,
        onNeedKeyframe: () -> Void
    ) -> UIImage? {
        guard Self.isV264Packet(payload) else { return nil }
        let base = payload.startIndex
        let flags = payload[base + 4]
        let isKey = (flags & 0x01) != 0
        let hasSpsPps = (flags & 0x02) != 0
        let seq = (UInt32(payload[base + 5]) << 16) | (UInt32(payload[base + 6]) << 8) | UInt32(payload[base + 7])

        var offset = base + 8
        var sps: Data?
        var pps: Data?
        if hasSpsPps {
            guard payload.endIndex - offset >= 4 else { return nil }
            let spsLen = (Int(payload[offset]) << 8) | Int(payload[offset + 1])
            offset += 2
            guard spsLen > 0, payload.endIndex - offset >= spsLen + 2 else { return nil }
            sps = payload.subdata(in: offset..<(offset + spsLen))
            offset += spsLen
            let ppsLen = (Int(payload[offset]) << 8) | Int(payload[offset + 1])
            offset += 2
            guard ppsLen > 0, payload.endIndex - offset >= ppsLen else { return nil }
            pps = payload.subdata(in: offset..<(offset + ppsLen))
            offset += ppsLen
        }
        let avccLen = payload.endIndex - offset
        guard avccLen > 4 else { return nil }

        lock.lock()
        if let sps, let pps {
            guard ensureSessionLocked(sps: sps, pps: pps) else {
                waitingForKeyframe = true
                lock.unlock()
                onNeedKeyframe()
                return nil
            }
        }
        let expectedNext: UInt32 = (lastSeq % 0xFFFFFF) + 1
        if !isKey && (waitingForKeyframe || session == nil || formatDesc == nil || (lastSeq != 0 && seq != expectedNext)) {
            droppedOrGapCount += 1
            waitingForKeyframe = true
            lock.unlock()
            onNeedKeyframe()
            return nil
        }
        guard let s = session, let fd = formatDesc else {
            waitingForKeyframe = true
            lock.unlock()
            onNeedKeyframe()
            return nil
        }
        lock.unlock()

        let avcc = payload.subdata(in: offset..<payload.endIndex)
        var blockBufOpt: CMBlockBuffer?
        let bbStatus = CMBlockBufferCreateWithMemoryBlock(
            allocator: kCFAllocatorDefault,
            memoryBlock: nil,
            blockLength: avccLen,
            blockAllocator: kCFAllocatorDefault,
            customBlockSource: nil,
            offsetToData: 0,
            dataLength: avccLen,
            flags: 0,
            blockBufferOut: &blockBufOpt
        )
        guard bbStatus == kCMBlockBufferNoErr, let blockBuf = blockBufOpt else {
            return nil
        }
        let fillStatus = avcc.withUnsafeBytes { raw -> OSStatus in
            guard let ptr = raw.baseAddress else { return -1 }
            return CMBlockBufferReplaceDataBytes(with: ptr, blockBuffer: blockBuf, offsetIntoDestination: 0, dataLength: avccLen)
        }
        guard fillStatus == kCMBlockBufferNoErr else {
            return nil
        }

        var sampleSize = avccLen
        var sampleBufOpt: CMSampleBuffer?
        let sbStatus = CMSampleBufferCreateReady(
            allocator: kCFAllocatorDefault,
            dataBuffer: blockBuf,
            formatDescription: fd,
            sampleCount: 1,
            sampleTimingEntryCount: 0,
            sampleTimingArray: nil,
            sampleSizeEntryCount: 1,
            sampleSizeArray: &sampleSize,
            sampleBufferOut: &sampleBufOpt
        )
        guard sbStatus == noErr, let sampleBuf = sampleBufOpt else {
            return nil
        }
        if let atts = CMSampleBufferGetSampleAttachmentsArray(sampleBuf, createIfNecessary: true) as? [NSMutableDictionary],
           let dict = atts.first {
            dict[kCMSampleAttachmentKey_DisplayImmediately] = true
            if !isKey {
                dict[kCMSampleAttachmentKey_NotSync] = true
            }
        }

        let box = DecodedBox()
        var infoFlags = VTDecodeInfoFlags()
        let decodeStatus = VTDecompressionSessionDecodeFrame(
            s,
            sampleBuffer: sampleBuf,
            flags: [],
            infoFlagsOut: &infoFlags
        ) { status, _, imageBuffer, _, _ in
            box.status = status
            if status == noErr, let img = imageBuffer {
                box.pixelBuffer = img
            }
        }

        if decodeStatus != noErr || box.status != noErr {
            lock.lock()
            droppedOrGapCount += 1
            lock.unlock()
            reset()
            onNeedKeyframe()
            return nil
        }

        lock.lock()
        lastSeq = seq
        waitingForKeyframe = false
        lock.unlock()

        guard emitImage, let pb = box.pixelBuffer else {
            return nil
        }
        var cgOpt: CGImage?
        guard VTCreateCGImageFromCVPixelBuffer(pb, options: nil, imageOut: &cgOpt) == noErr,
              let cg = cgOpt else {
            return nil
        }
        return UIImage(cgImage: cg)
    }
}
