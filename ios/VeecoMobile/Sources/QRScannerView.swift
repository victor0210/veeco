@preconcurrency import AVFoundation
import SwiftUI
import UIKit

struct QRScannerSheet: View {
    let onScanned: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var manualText: String = ""
    @State private var cameraError: String = ""

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                ZStack {
                    if cameraError.isEmpty {
                        CameraQRPreview(
                            onCode: { code in
                                UINotificationFeedbackGenerator().notificationOccurred(.success)
                                onScanned(code)
                                dismiss()
                            },
                            onError: { msg in
                                cameraError = msg
                            }
                        )
                    } else {
                        VStack(spacing: 10) {
                            Image(systemName: "qrcode.viewfinder")
                                .font(.system(size: 40, weight: .regular))
                                .foregroundStyle(.secondary)
                            Text(cameraError)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .multilineTextAlignment(.center)
                                .padding(.horizontal, 20)
                        }
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(Color(.secondarySystemBackground))
                    }
                }
                .frame(height: 290)
                .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .stroke(Color.primary.opacity(0.12), lineWidth: 1)
                )

                Text("对准 Mac 上「连接手机端 -> Veeco iOS App 扫码」的二维码，一次锁定证书并同步局域网 + Tailscale 通道。")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 8)

                VStack(alignment: .leading, spacing: 8) {
                    Text("或粘贴配对链接 (veeco://pair?... / https://...)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    HStack(spacing: 8) {
                        TextField("veeco://pair?code=...", text: $manualText)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .padding(.horizontal, 12)
                            .frame(height: 44)
                            .background(Color(.secondarySystemBackground))
                            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))

                        Button("绑定") {
                            let val = manualText.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !val.isEmpty else { return }
                            onScanned(val)
                            dismiss()
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.primary)
                        .disabled(manualText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }

                Spacer()
            }
            .padding(20)
            .navigationTitle("扫码绑定终端")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
        }
    }
}

private struct CameraQRPreview: UIViewControllerRepresentable {
    let onCode: (String) -> Void
    let onError: (String) -> Void

    func makeUIViewController(context: Context) -> QRPreviewController {
        let vc = QRPreviewController()
        vc.onCode = onCode
        vc.onError = onError
        return vc
    }

    func updateUIViewController(_ uiViewController: QRPreviewController, context: Context) {}
}

private final class QRPreviewController: UIViewController, @preconcurrency AVCaptureMetadataOutputObjectsDelegate {
    var onCode: ((String) -> Void)?
    var onError: ((String) -> Void)?

    private let session = AVCaptureSession()
    private var previewLayer: AVCaptureVideoPreviewLayer?
    private var didEmit = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black

        #if targetEnvironment(simulator)
        onError?("iOS 模拟器不支持相机扫码，请在下方直接粘贴 veeco://pair 链接完成测试。")
        return
        #else
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            configureSession()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
                DispatchQueue.main.async {
                    if granted { self?.configureSession() }
                    else { self?.onError?("未获得相机权限，请在系统设置中开启或在下方粘贴配对链接。") }
                }
            }
        default:
            onError?("未获得相机权限，请在系统设置中开启或在下方粘贴配对链接。")
        }
        #endif
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        previewLayer?.frame = view.bounds
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        let cap = session
        if cap.isRunning {
            DispatchQueue.global(qos: .userInitiated).async {
                cap.stopRunning()
            }
        }
    }

    private func configureSession() {
        guard let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            onError?("当前设备相机不可用，请在下方粘贴配对链接。")
            return
        }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else {
            onError?("无法初始化二维码扫描器。")
            return
        }
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]

        let layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        layer.frame = view.bounds
        view.layer.addSublayer(layer)
        previewLayer = layer

        let cap = session
        DispatchQueue.global(qos: .userInitiated).async {
            cap.startRunning()
        }
    }

    func metadataOutput(
        _ output: AVCaptureMetadataOutput,
        didOutput metadataObjects: [AVMetadataObject],
        from connection: AVCaptureConnection
    ) {
        guard !didEmit,
              let obj = metadataObjects.first as? AVMetadataMachineReadableCodeObject,
              let value = obj.stringValue, !value.isEmpty else {
            return
        }
        didEmit = true
        session.stopRunning()
        onCode?(value)
    }
}
