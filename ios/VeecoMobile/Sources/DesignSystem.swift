import SwiftUI
import UIKit

// MARK: - Style D × iOS Native Design Tokens

enum VeecoPalette {
    static let canvas = Color(.systemGroupedBackground)
    static let surface = Color(.secondarySystemGroupedBackground)
    static let elevated = Color(.tertiarySystemGroupedBackground)
    static let separator = Color(.separator).opacity(0.45)

    // Unified elevated composer card tokens (crisp white elevated card in light, sleek charcoal in dark)
    static let composerSurface = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.115, green: 0.115, blue: 0.125, alpha: 1.0)
            : UIColor.white
    })
    static let composerThumb = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.22, green: 0.22, blue: 0.24, alpha: 1.0)
            : UIColor.white
    })
    static let composerFill = composerSurface
    static let composerChipFill = Color.primary.opacity(0.055)
    static let composerBorder = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.12)
            : UIColor.black.withAlphaComponent(0.09)
    })
    static let composerFocusedBorder = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.26)
            : UIColor.black.withAlphaComponent(0.22)
    })

    // Restrained semantic accents (dots, compact pills, decision callouts only)
    static let ok = Color(red: 0.08, green: 0.64, blue: 0.42)
    static let info = Color(red: 0.16, green: 0.46, blue: 0.88)
    static let warn = Color(red: 0.85, green: 0.49, blue: 0.06)
    static let danger = Color(red: 0.84, green: 0.24, blue: 0.24)
}

enum SemanticTone {
    case neutral, ok, info, warn, danger

    var color: Color {
        switch self {
        case .neutral: return .secondary
        case .ok: return VeecoPalette.ok
        case .info: return VeecoPalette.info
        case .warn: return VeecoPalette.warn
        case .danger: return VeecoPalette.danger
        }
    }

    var pillBackground: Color {
        switch self {
        case .neutral: return Color.primary.opacity(0.06)
        case .ok: return VeecoPalette.ok.opacity(0.13)
        case .info: return VeecoPalette.info.opacity(0.13)
        case .warn: return VeecoPalette.warn.opacity(0.14)
        case .danger: return VeecoPalette.danger.opacity(0.14)
        }
    }
}

enum Haptics {
    @MainActor static func selection() {
        UISelectionFeedbackGenerator().selectionChanged()
    }

    @MainActor static func light() {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }

    @MainActor static func success() {
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    }

    @MainActor static func warning() {
        UINotificationFeedbackGenerator().notificationOccurred(.warning)
    }

    @MainActor static func error() {
        UINotificationFeedbackGenerator().notificationOccurred(.error)
    }
}

// MARK: - Reusable Native Components

struct StatusPill: View {
    let text: String
    let tone: SemanticTone
    var showDot: Bool = false

    var body: some View {
        HStack(spacing: 5) {
            if showDot {
                Circle()
                    .fill(tone.color)
                    .frame(width: 6, height: 6)
            }
            Text(text)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(tone == .neutral ? .secondary : tone.color)
                .lineLimit(1)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(tone.pillBackground, in: Capsule())
    }
}

struct VeecoCard<Content: View>: View {
    var borderColor: Color = VeecoPalette.separator
    @ViewBuilder var content: () -> Content

    var body: some View {
        content()
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(borderColor, lineWidth: 0.75)
            )
    }
}

struct PrimaryCapsuleButton: View {
    let title: String
    var systemImage: String? = nil
    var isBusy: Bool = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if isBusy {
                    ProgressView()
                        .controlSize(.mini)
                        .tint(Color(.systemBackground))
                } else if let systemImage {
                    Image(systemName: systemImage)
                        .font(.footnote.weight(.semibold))
                }
                Text(title)
                    .font(.subheadline.weight(.semibold))
            }
            .foregroundStyle(Color(.systemBackground))
            .padding(.horizontal, 14)
            .frame(height: 36)
            .background(Color.primary, in: Capsule())
        }
        .buttonStyle(.plain)
        .disabled(isBusy)
    }
}

struct SecondaryCapsuleButton: View {
    let title: String
    var systemImage: String? = nil
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let systemImage {
                    Image(systemName: systemImage)
                        .font(.footnote.weight(.medium))
                }
                Text(title)
                    .font(.subheadline.weight(.medium))
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 13)
            .frame(height: 36)
            .background(Color.primary.opacity(0.07), in: Capsule())
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Unified Floating Composer Chrome (Apple-Native Elevated Card, Concentric Corners)

struct VeecoComposerShell<Content: View>: View {
    let isFocused: Bool
    var bottomPadding: CGFloat = 8
    @Environment(\.colorScheme) private var colorScheme
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            content()
                .background(
                    VeecoPalette.composerSurface,
                    in: RoundedRectangle(cornerRadius: 26, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 26, style: .continuous)
                        .strokeBorder(
                            isFocused ? VeecoPalette.composerFocusedBorder : VeecoPalette.composerBorder,
                            lineWidth: isFocused ? 1.0 : 0.75
                        )
                )
                .shadow(
                    color: colorScheme == .dark ? Color.black.opacity(0.32) : Color.black.opacity(0.065),
                    radius: isFocused ? 16 : 12,
                    x: 0,
                    y: isFocused ? 5 : 3
                )
                .shadow(
                    color: colorScheme == .dark ? .clear : Color.black.opacity(0.03),
                    radius: 2,
                    x: 0,
                    y: 1
                )
                .padding(.horizontal, 12)
                .padding(.top, 4)
                .padding(.bottom, bottomPadding)
        }
        .background(
            VStack(spacing: 0) {
                LinearGradient(
                    colors: [Color(.systemBackground).opacity(0), Color(.systemBackground).opacity(0.92), Color(.systemBackground)],
                    startPoint: .top,
                    endPoint: .bottom
                )
                .frame(height: 18)
                Color(.systemBackground)
            }
            .ignoresSafeArea(edges: .bottom)
        )
        .animation(.snappy(duration: 0.18), value: isFocused)
    }
}

struct ComposerInlineSelector: View {
    let icon: String
    let label: String
    var highlighted: Bool = false

    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(highlighted ? Color.primary : Color.secondary)
            Text(label)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(highlighted ? Color.primary : Color.primary.opacity(0.84))
                .lineLimit(1)
            Image(systemName: "chevron.down")
                .font(.system(size: 8, weight: .semibold))
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 5.5)
        .frame(height: 30)
        .background(
            highlighted ? Color.primary.opacity(0.055) : Color.clear,
            in: Capsule()
        )
        .contentShape(Capsule())
    }
}

struct ComposerInlineDivider: View {
    var body: some View {
        Rectangle()
            .fill(Color.primary.opacity(0.10))
            .frame(width: 0.75, height: 10)
            .padding(.horizontal, 0.5)
    }
}

struct ComposerActionCircle: View {
    enum Mode {
        case send(enabled: Bool)
        case stop
        case loading
    }

    let mode: Mode

    var body: some View {
        Group {
            switch mode {
            case .loading:
                ProgressView()
                    .controlSize(.small)
                    .tint(Color(.systemBackground))
                    .frame(width: 34, height: 34)
                    .background(Color.primary, in: Circle())
            case .stop:
                Image(systemName: "stop.fill")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundStyle(Color(.systemBackground))
                    .frame(width: 34, height: 34)
                    .background(Color.primary, in: Circle())
            case .send(let enabled):
                Image(systemName: "arrow.up")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(enabled ? Color(.systemBackground) : Color.secondary.opacity(0.55))
                    .frame(width: 34, height: 34)
                    .background(enabled ? Color.primary : Color.primary.opacity(0.06), in: Circle())
            }
        }
        .animation(.snappy(duration: 0.16), value: isActive)
    }

    private var isActive: Bool {
        switch mode {
        case .send(let enabled): return enabled
        case .stop, .loading: return true
        }
    }
}

struct ToastOverlayView: View {
    let notice: ToastNotice

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: notice.isError ? "exclamationmark.circle.fill" : "checkmark.circle.fill")
                .font(.subheadline)
                .foregroundStyle(notice.isError ? VeecoPalette.danger : VeecoPalette.ok)
            Text(notice.message)
                .font(.footnote.weight(.medium))
                .foregroundStyle(.primary)
                .lineLimit(2)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(.regularMaterial, in: Capsule())
        .overlay(
            Capsule()
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
        .shadow(color: Color.black.opacity(0.08), radius: 10, y: 4)
        .padding(.horizontal, 20)
    }
}

// MARK: - Keyboard Dismissal Helpers

enum KeyboardHelper {
    @MainActor static func dismiss() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }
}

extension View {
    func dismissKeyboardOnTap() -> some View {
        self.simultaneousGesture(
            TapGesture().onEnded {
                KeyboardHelper.dismiss()
            }
        )
    }
}

// MARK: - Authenticated Image Cache, Thumbnails & Lightbox

@MainActor
final class RemoteImageCache {
    static let shared = RemoteImageCache()
    private let cache = NSCache<NSString, UIImage>()

    private init() {
        cache.countLimit = 120
        cache.totalCostLimit = 64 * 1024 * 1024
    }

    func image(for key: String) -> UIImage? {
        cache.object(forKey: key as NSString)
    }

    func set(_ image: UIImage, for key: String) {
        let cost = Int(image.size.width * image.size.height * image.scale * image.scale * 4)
        cache.setObject(image, forKey: key as NSString, cost: max(1, cost))
    }
}

struct AuthenticatedRemoteImage: View {
    let path: String
    var contentMode: ContentMode = .fill
    @Environment(WorkbenchStore.self) private var store
    @State private var uiImage: UIImage?
    @State private var failed = false

    var body: some View {
        Group {
            if let uiImage {
                Image(uiImage: uiImage)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else if failed {
                ZStack {
                    Color.primary.opacity(0.05)
                    Image(systemName: "photo")
                        .font(.callout)
                        .foregroundStyle(.tertiary)
                }
            } else {
                ZStack {
                    Color.primary.opacity(0.04)
                    ProgressView()
                        .controlSize(.mini)
                }
            }
        }
        .task(id: path) {
            if let cached = RemoteImageCache.shared.image(for: path) {
                uiImage = cached
                failed = false
                return
            }
            failed = false
            do {
                let data = try await store.api.fetchAuthenticatedData(path: path)
                if let img = UIImage(data: data) {
                    RemoteImageCache.shared.set(img, for: path)
                    uiImage = img
                } else {
                    failed = true
                }
            } catch {
                failed = true
            }
        }
    }
}

struct GalleryImageItem: Identifiable, Hashable, Sendable {
    let id: String
    let title: String
    let path: String
    var subtitle: String = ""
}

struct ImageGalleryPresentation: Identifiable, Equatable {
    let id = UUID()
    let items: [GalleryImageItem]
    let initialID: String
}

/// Native UIScrollView-backed zoomable image canvas (Apple Photos pattern):
/// - Auto aspect-fit centered at 1.0x (never overflows screen)
/// - Pinch zoom (1.0x...up to 8.0x) with native momentum & centering
/// - Double-tap focal zoom in/out
/// - Single-tap chrome toggle
/// - Downward swipe-to-dismiss at 1.0x without fighting horizontal paging
@MainActor
final class CenteringZoomScrollView: UIScrollView, UIScrollViewDelegate, UIGestureRecognizerDelegate {
    let imageView = UIImageView()
    var onSingleTap: (() -> Void)?
    var onZoomScaleChange: ((CGFloat) -> Void)?
    var onDismissDragChanged: ((CGSize) -> Void)?
    var onDismissDragEnded: ((Bool) -> Void)?

    private var lastLayoutSize: CGSize = .zero
    private lazy var doubleTapGesture: UITapGestureRecognizer = {
        let g = UITapGestureRecognizer(target: self, action: #selector(handleDoubleTap(_:)))
        g.numberOfTapsRequired = 2
        return g
    }()

    private lazy var singleTapGesture: UITapGestureRecognizer = {
        let g = UITapGestureRecognizer(target: self, action: #selector(handleSingleTap))
        g.numberOfTapsRequired = 1
        return g
    }()

    private lazy var dismissPanGesture: UIPanGestureRecognizer = {
        let g = UIPanGestureRecognizer(target: self, action: #selector(handleDismissPan(_:)))
        g.maximumNumberOfTouches = 1
        g.delegate = self
        return g
    }()

    override init(frame: CGRect) {
        super.init(frame: frame)
        delegate = self
        showsHorizontalScrollIndicator = false
        showsVerticalScrollIndicator = false
        bounces = true
        bouncesZoom = true
        alwaysBounceVertical = false
        alwaysBounceHorizontal = false
        contentInsetAdjustmentBehavior = .never
        backgroundColor = .clear
        decelerationRate = .fast

        imageView.contentMode = .scaleAspectFit
        imageView.clipsToBounds = true
        imageView.isUserInteractionEnabled = false
        addSubview(imageView)

        singleTapGesture.require(toFail: doubleTapGesture)
        addGestureRecognizer(doubleTapGesture)
        addGestureRecognizer(singleTapGesture)
        addGestureRecognizer(dismissPanGesture)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func setImage(_ image: UIImage?) {
        if imageView.image === image { return }
        imageView.image = image
        fitImageToBounds()
    }

    func resetZoom(animated: Bool) {
        if zoomScale > minimumZoomScale + 0.01 {
            setZoomScale(minimumZoomScale, animated: animated)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.size.width > 1, bounds.size.height > 1 else { return }
        if bounds.size != lastLayoutSize {
            lastLayoutSize = bounds.size
            fitImageToBounds()
        } else {
            centerImageView()
        }
    }

    private func fitImageToBounds() {
        let boundsSize = bounds.size
        guard boundsSize.width > 1, boundsSize.height > 1 else { return }
        guard let image = imageView.image, image.size.width > 0, image.size.height > 0 else {
            imageView.frame = .zero
            contentSize = .zero
            return
        }

        if zoomScale != 1.0 {
            setZoomScale(1.0, animated: false)
        }

        let widthRatio = boundsSize.width / image.size.width
        let heightRatio = boundsSize.height / image.size.height
        // Cap upscaling for tiny icons while fitting normal photos/screenshots cleanly
        let fitScale = min(widthRatio, heightRatio, 2.0)
        let fittedWidth = max(1, image.size.width * fitScale)
        let fittedHeight = max(1, image.size.height * fitScale)
        let fittedSize = CGSize(width: fittedWidth, height: fittedHeight)

        imageView.transform = .identity
        imageView.frame = CGRect(origin: .zero, size: fittedSize)
        contentSize = fittedSize
        contentOffset = .zero

        let nativeScale = max(image.size.width / fittedSize.width, image.size.height / fittedSize.height)
        minimumZoomScale = 1.0
        maximumZoomScale = min(max(4.5, nativeScale * 1.5), 8.0)

        centerImageView()
        onZoomScaleChange?(1.0)
    }

    private func centerImageView() {
        let boundsSize = bounds.size
        guard boundsSize.width > 0, boundsSize.height > 0 else { return }
        let offsetX = max((boundsSize.width - contentSize.width) * 0.5, 0)
        let offsetY = max((boundsSize.height - contentSize.height) * 0.5, 0)
        imageView.center = CGPoint(
            x: contentSize.width * 0.5 + offsetX,
            y: contentSize.height * 0.5 + offsetY
        )
    }

    @objc private func handleSingleTap() {
        onSingleTap?()
    }

    @objc private func handleDoubleTap(_ gesture: UITapGestureRecognizer) {
        guard imageView.image != nil else { return }
        if zoomScale > minimumZoomScale + 0.05 {
            setZoomScale(minimumZoomScale, animated: true)
            return
        }
        let targetScale = min(2.6, maximumZoomScale)
        let rawPoint = gesture.location(in: imageView)
        let clampedX = min(max(rawPoint.x, 0), imageView.bounds.width)
        let clampedY = min(max(rawPoint.y, 0), imageView.bounds.height)
        let width = bounds.width / targetScale
        let height = bounds.height / targetScale
        let zoomRect = CGRect(
            x: clampedX - width * 0.5,
            y: clampedY - height * 0.5,
            width: width,
            height: height
        )
        zoom(to: zoomRect, animated: true)
    }

    @objc private func handleDismissPan(_ gesture: UIPanGestureRecognizer) {
        switch gesture.state {
        case .changed:
            let t = gesture.translation(in: self)
            let dy = t.y < 0 ? t.y * 0.22 : t.y
            onDismissDragChanged?(CGSize(width: t.x * 0.5, height: dy))
        case .ended:
            let t = gesture.translation(in: self)
            let v = gesture.velocity(in: self)
            let shouldDismiss = t.y > 105 || v.y > 680
            onDismissDragEnded?(shouldDismiss)
        case .cancelled, .failed:
            onDismissDragEnded?(false)
        default:
            break
        }
    }

    // MARK: - UIScrollViewDelegate

    func viewForZooming(in scrollView: UIScrollView) -> UIView? {
        imageView
    }

    func scrollViewDidZoom(_ scrollView: UIScrollView) {
        centerImageView()
        onZoomScaleChange?(scrollView.zoomScale)
    }

    func scrollViewDidEndZooming(_ scrollView: UIScrollView, with view: UIView?, atScale scale: CGFloat) {
        centerImageView()
        onZoomScaleChange?(scale)
    }

    // MARK: - UIGestureRecognizerDelegate

    override func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
        if gestureRecognizer === dismissPanGesture {
            guard zoomScale <= minimumZoomScale + 0.015 else { return false }
            let v = dismissPanGesture.velocity(in: self)
            return v.y > 20 && abs(v.y) > abs(v.x) * 1.35
        }
        return super.gestureRecognizerShouldBegin(gestureRecognizer)
    }

    func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
    ) -> Bool {
        false
    }
}

struct ZoomableImageView: UIViewRepresentable {
    let image: UIImage
    var resetToken: Int = 0
    var onSingleTap: () -> Void = {}
    var onZoomScaleChange: (CGFloat) -> Void = { _ in }
    var onDismissDragChanged: (CGSize) -> Void = { _ in }
    var onDismissDragEnded: (Bool) -> Void = { _ in }

    final class Coordinator {
        var lastResetToken: Int = 0
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> CenteringZoomScrollView {
        let view = CenteringZoomScrollView()
        context.coordinator.lastResetToken = resetToken
        view.onSingleTap = onSingleTap
        view.onZoomScaleChange = onZoomScaleChange
        view.onDismissDragChanged = onDismissDragChanged
        view.onDismissDragEnded = onDismissDragEnded
        view.setImage(image)
        return view
    }

    func updateUIView(_ uiView: CenteringZoomScrollView, context: Context) {
        uiView.onSingleTap = onSingleTap
        uiView.onZoomScaleChange = onZoomScaleChange
        uiView.onDismissDragChanged = onDismissDragChanged
        uiView.onDismissDragEnded = onDismissDragEnded
        uiView.setImage(image)
        if resetToken != context.coordinator.lastResetToken {
            context.coordinator.lastResetToken = resetToken
            uiView.resetZoom(animated: true)
        }
    }
}

private struct GalleryPageContentView: View {
    let item: GalleryImageItem
    let resetToken: Int
    let onSingleTap: () -> Void
    let onZoomScaleChange: (CGFloat) -> Void
    let onDismissDragChanged: (CGSize) -> Void
    let onDismissDragEnded: (Bool) -> Void
    let onImageLoaded: (UIImage) -> Void

    @Environment(WorkbenchStore.self) private var store
    @State private var uiImage: UIImage?
    @State private var failed = false
    @State private var reloadNonce = 0

    init(
        item: GalleryImageItem,
        resetToken: Int,
        onSingleTap: @escaping () -> Void,
        onZoomScaleChange: @escaping (CGFloat) -> Void,
        onDismissDragChanged: @escaping (CGSize) -> Void,
        onDismissDragEnded: @escaping (Bool) -> Void,
        onImageLoaded: @escaping (UIImage) -> Void
    ) {
        self.item = item
        self.resetToken = resetToken
        self.onSingleTap = onSingleTap
        self.onZoomScaleChange = onZoomScaleChange
        self.onDismissDragChanged = onDismissDragChanged
        self.onDismissDragEnded = onDismissDragEnded
        self.onImageLoaded = onImageLoaded
        _uiImage = State(initialValue: RemoteImageCache.shared.image(for: item.path))
    }

    var body: some View {
        ZStack {
            if let uiImage {
                ZoomableImageView(
                    image: uiImage,
                    resetToken: resetToken,
                    onSingleTap: onSingleTap,
                    onZoomScaleChange: onZoomScaleChange,
                    onDismissDragChanged: onDismissDragChanged,
                    onDismissDragEnded: onDismissDragEnded
                )
            } else if failed {
                VStack(spacing: 12) {
                    Image(systemName: "photo")
                        .font(.system(size: 34))
                        .foregroundStyle(.white.opacity(0.55))
                    Text("图片加载失败")
                        .font(.subheadline)
                        .foregroundStyle(.white.opacity(0.78))
                    Button {
                        Haptics.light()
                        reloadNonce += 1
                    } label: {
                        Text("重试")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 18)
                            .padding(.vertical, 8)
                            .background(Color.white.opacity(0.18), in: Capsule())
                    }
                    .buttonStyle(.plain)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
                .onTapGesture { onSingleTap() }
            } else {
                ProgressView()
                    .tint(.white)
                    .controlSize(.regular)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .contentShape(Rectangle())
                    .onTapGesture { onSingleTap() }
            }
        }
        .task(id: "\(item.path)#\(reloadNonce)") {
            if let cached = RemoteImageCache.shared.image(for: item.path) {
                uiImage = cached
                failed = false
                onImageLoaded(cached)
                return
            }
            failed = false
            do {
                let data = try await store.api.fetchAuthenticatedData(path: item.path)
                if let img = UIImage(data: data) {
                    RemoteImageCache.shared.set(img, for: item.path)
                    uiImage = img
                    onImageLoaded(img)
                } else {
                    failed = true
                }
            } catch {
                failed = true
            }
        }
    }
}

struct ImageGalleryLightbox: View {
    let items: [GalleryImageItem]
    let initialID: String

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var selectedID: String
    @State private var showChrome = true
    @State private var zoomScaleByID: [String: CGFloat] = [:]
    @State private var resetTokenByID: [String: Int] = [:]
    @State private var loadedImages: [String: UIImage] = [:]
    @State private var dismissOffset: CGSize = .zero

    init(items: [GalleryImageItem], initialID: String) {
        self.items = items
        self.initialID = initialID
        if items.contains(where: { $0.id == initialID }) {
            _selectedID = State(initialValue: initialID)
        } else {
            _selectedID = State(initialValue: items.first?.id ?? "")
        }
    }

    private var currentIndex: Int {
        items.firstIndex(where: { $0.id == selectedID }) ?? 0
    }

    private var currentItem: GalleryImageItem? {
        guard !items.isEmpty else { return nil }
        return items[min(max(0, currentIndex), items.count - 1)]
    }

    private var currentZoomScale: CGFloat {
        zoomScaleByID[selectedID] ?? 1.0
    }

    private var dismissProgress: CGFloat {
        min(max(dismissOffset.height / 240.0, 0), 1)
    }

    var body: some View {
        ZStack {
            Color.black
                .opacity(Double(max(0.12, 1.0 - dismissProgress * 0.88)))
                .ignoresSafeArea()

            TabView(selection: $selectedID) {
                ForEach(items) { item in
                    GalleryPageContentView(
                        item: item,
                        resetToken: resetTokenByID[item.id] ?? 0,
                        onSingleTap: {
                            withAnimation(.easeInOut(duration: 0.2)) {
                                showChrome.toggle()
                            }
                        },
                        onZoomScaleChange: { scale in
                            zoomScaleByID[item.id] = scale
                        },
                        onDismissDragChanged: { offset in
                            dismissOffset = offset
                        },
                        onDismissDragEnded: { shouldDismiss in
                            if shouldDismiss {
                                Haptics.light()
                                dismiss()
                            } else {
                                withAnimation(.spring(response: 0.28, dampingFraction: 0.86)) {
                                    dismissOffset = .zero
                                }
                            }
                        },
                        onImageLoaded: { img in
                            loadedImages[item.id] = img
                        }
                    )
                    .tag(item.id)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
            .offset(dismissOffset)
            .scaleEffect(max(0.84, 1.0 - dismissProgress * 0.14))

            if showChrome && dismissProgress < 0.04 {
                VStack(spacing: 0) {
                    topBar
                    Spacer()
                    bottomControls
                }
                .transition(.opacity)
            }
        }
        .preferredColorScheme(.dark)
        .statusBarHidden(!showChrome)
        .onChange(of: selectedID) { oldID, newID in
            if oldID != newID {
                resetTokenByID[oldID, default: 0] += 1
                zoomScaleByID[oldID] = 1.0
                if let cached = RemoteImageCache.shared.image(for: currentItem?.path ?? "") {
                    loadedImages[newID] = cached
                }
                prefetchNeighbors(around: currentIndex)
            }
        }
        .task {
            if let item = currentItem, let cached = RemoteImageCache.shared.image(for: item.path) {
                loadedImages[item.id] = cached
            }
            prefetchNeighbors(around: currentIndex)
        }
    }

    private var topBar: some View {
        HStack(spacing: 12) {
            Button {
                Haptics.light()
                dismiss()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 36, height: 36)
                    .background(Color.black.opacity(0.62), in: Circle())
                    .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("关闭预览")

            Spacer(minLength: 4)

            VStack(spacing: 1) {
                if items.count > 1 {
                    Text("\(currentIndex + 1) / \(items.count)")
                        .font(.caption.weight(.semibold).monospacedDigit())
                        .foregroundStyle(.white)
                }
                if let item = currentItem {
                    Text(item.title)
                        .font(items.count > 1 ? .caption2 : .footnote.weight(.semibold))
                        .foregroundStyle(items.count > 1 ? .white.opacity(0.84) : .white)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    if items.count == 1 && !item.subtitle.isEmpty {
                        Text(item.subtitle)
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.72))
                            .lineLimit(1)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
            .background(Color.black.opacity(0.62), in: Capsule())
            .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 0.6))
            .layoutPriority(1)

            Spacer(minLength: 4)

            if let item = currentItem, let img = loadedImages[item.id] {
                let previewImage = Image(uiImage: img)
                ShareLink(
                    item: previewImage,
                    preview: SharePreview(item.title, image: previewImage)
                ) {
                    Image(systemName: "square.and.arrow.up")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 36, height: 36)
                        .background(Color.black.opacity(0.62), in: Circle())
                        .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("分享或保存图片")
            } else {
                Color.clear
                    .frame(width: 36, height: 36)
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 10)
        .padding(.bottom, 16)
        .background(
            LinearGradient(
                colors: [Color.black.opacity(0.65), Color.black.opacity(0.22), Color.clear],
                startPoint: .top,
                endPoint: .bottom
            )
            .ignoresSafeArea(edges: .top)
        )
    }

    private var bottomControls: some View {
        VStack(spacing: 10) {
            if currentZoomScale > 1.05 {
                Button {
                    Haptics.light()
                    resetTokenByID[selectedID, default: 0] += 1
                    zoomScaleByID[selectedID] = 1.0
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "arrow.down.right.and.arrow.up.left")
                            .font(.system(size: 11, weight: .semibold))
                        Text(String(format: "%.1f× · 还原", currentZoomScale))
                            .font(.caption.weight(.medium).monospacedDigit())
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Color.black.opacity(0.65), in: Capsule())
                    .overlay(Capsule().strokeBorder(Color.white.opacity(0.22), lineWidth: 0.6))
                }
                .buttonStyle(.plain)
            }

            if items.count > 1 {
                HStack(spacing: 8) {
                    Button {
                        step(by: -1)
                    } label: {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(currentIndex > 0 ? .white : .white.opacity(0.35))
                            .frame(width: 32, height: 32)
                            .background(Color.black.opacity(0.62), in: Circle())
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                    }
                    .buttonStyle(.plain)
                    .disabled(currentIndex == 0)
                    .accessibilityLabel("上一张")

                    ScrollViewReader { proxy in
                        ScrollView(.horizontal, showsIndicators: false) {
                            LazyHStack(spacing: 8) {
                                ForEach(items) { item in
                                    let isSelected = item.id == selectedID
                                    Button {
                                        guard item.id != selectedID else { return }
                                        Haptics.selection()
                                        withAnimation(.snappy(duration: 0.22)) {
                                            selectedID = item.id
                                        }
                                    } label: {
                                        AuthenticatedRemoteImage(path: item.path, contentMode: .fill)
                                            .frame(width: isSelected ? 48 : 42, height: isSelected ? 48 : 42)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .overlay(
                                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                                    .strokeBorder(
                                                        isSelected ? Color.white : Color.white.opacity(0.28),
                                                        lineWidth: isSelected ? 2.2 : 0.6
                                                    )
                                            )
                                            .shadow(color: .black.opacity(0.45), radius: 3, y: 1)
                                            .opacity(isSelected ? 1.0 : 0.68)
                                    }
                                    .buttonStyle(.plain)
                                    .id(item.id)
                                }
                            }
                            .padding(.horizontal, 6)
                            .padding(.vertical, 4)
                        }
                        .frame(height: 56)
                        .onChange(of: selectedID) { _, newID in
                            withAnimation(.snappy(duration: 0.22)) {
                                proxy.scrollTo(newID, anchor: .center)
                            }
                        }
                        .onAppear {
                            proxy.scrollTo(selectedID, anchor: .center)
                        }
                    }

                    Button {
                        step(by: 1)
                    } label: {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(currentIndex < items.count - 1 ? .white : .white.opacity(0.35))
                            .frame(width: 32, height: 32)
                            .background(Color.black.opacity(0.62), in: Circle())
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                    }
                    .buttonStyle(.plain)
                    .disabled(currentIndex >= items.count - 1)
                    .accessibilityLabel("下一张")
                }
                .padding(.horizontal, 12)
                .padding(.top, 12)
                .padding(.bottom, 8)
                .background(
                    LinearGradient(
                        colors: [Color.clear, Color.black.opacity(0.62), Color.black.opacity(0.88)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                    .ignoresSafeArea(edges: .bottom)
                )
            }
        }
    }

    private func step(by delta: Int) {
        let next = currentIndex + delta
        guard next >= 0, next < items.count else { return }
        Haptics.selection()
        withAnimation(.snappy(duration: 0.22)) {
            selectedID = items[next].id
        }
    }

    private func prefetchNeighbors(around index: Int) {
        let neighborIndices = [index - 1, index + 1, index + 2].filter { $0 >= 0 && $0 < items.count }
        let pathsToLoad = neighborIndices.compactMap { idx -> String? in
            let path = items[idx].path
            return RemoteImageCache.shared.image(for: path) == nil ? path : nil
        }
        guard !pathsToLoad.isEmpty else { return }
        let api = store.api
        Task {
            for path in pathsToLoad {
                guard !Task.isCancelled else { break }
                if RemoteImageCache.shared.image(for: path) != nil { continue }
                if let data = try? await api.fetchAuthenticatedData(path: path),
                   let img = UIImage(data: data) {
                    RemoteImageCache.shared.set(img, for: path)
                }
            }
        }
    }
}

struct ImageLightboxSheet: View {
    let title: String
    let path: String

    var body: some View {
        ImageGalleryLightbox(
            items: [GalleryImageItem(id: path, title: title, path: path)],
            initialID: path
        )
    }
}

struct MessageAttachmentsView: View {
    let attachments: [UploadedAttachment]
    var alignRight: Bool = true
    var galleryImages: [GalleryImageItem]? = nil
    @State private var imageGallery: ImageGalleryPresentation?

    private var imageAttachments: [UploadedAttachment] {
        attachments.filter(\.isImage)
    }

    private var fileAttachments: [UploadedAttachment] {
        attachments.filter { !$0.isImage }
    }

    private func openPreview(for att: UploadedAttachment) {
        Haptics.light()
        let items: [GalleryImageItem]
        if let provided = galleryImages, provided.contains(where: { $0.id == att.id }) {
            items = provided
        } else {
            items = imageAttachments.map {
                GalleryImageItem(id: $0.id, title: $0.filename, path: $0.resolvedPath)
            }
        }
        imageGallery = ImageGalleryPresentation(items: items, initialID: att.id)
    }

    var body: some View {
        VStack(alignment: alignRight ? .trailing : .leading, spacing: 6) {
            if !imageAttachments.isEmpty {
                if imageAttachments.count == 1, let only = imageAttachments.first {
                    Button {
                        openPreview(for: only)
                    } label: {
                        AuthenticatedRemoteImage(path: only.resolvedPath, contentMode: .fill)
                            .frame(width: 190, height: 145)
                            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                            )
                    }
                    .buttonStyle(.plain)
                } else {
                    let cols = Array(repeating: GridItem(.fixed(82), spacing: 6), count: min(3, imageAttachments.count))
                    LazyVGrid(columns: cols, alignment: alignRight ? .trailing : .leading, spacing: 6) {
                        ForEach(imageAttachments) { att in
                            Button {
                                openPreview(for: att)
                            } label: {
                                AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                    .frame(width: 82, height: 82)
                                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                                            .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                    )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }

            if !fileAttachments.isEmpty {
                VStack(alignment: alignRight ? .trailing : .leading, spacing: 4) {
                    ForEach(fileAttachments) { att in
                        HStack(spacing: 6) {
                            Image(systemName: "doc.text")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Text(att.filename)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.primary)
                                .lineLimit(1)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                        )
                    }
                }
            }
        }
        .fullScreenCover(item: $imageGallery) { presentation in
            ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
        }
    }
}

struct ComposerAttachmentsStrip: View {
    let attachments: [UploadedAttachment]
    let isUploading: Bool
    var horizontalPadding: CGFloat = 12
    let onRemove: (String) -> Void
    @State private var imageGallery: ImageGalleryPresentation?

    private var imageAttachments: [UploadedAttachment] {
        attachments.filter(\.isImage)
    }

    var body: some View {
        if !attachments.isEmpty || isUploading {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(attachments) { att in
                        ZStack(alignment: .topTrailing) {
                            if att.isImage {
                                Button {
                                    Haptics.light()
                                    let items = imageAttachments.map {
                                        GalleryImageItem(id: $0.id, title: $0.filename, path: $0.resolvedPath)
                                    }
                                    imageGallery = ImageGalleryPresentation(items: items, initialID: att.id)
                                } label: {
                                    AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                        .frame(width: 50, height: 50)
                                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                        )
                                }
                                .buttonStyle(.plain)
                            } else {
                                VStack(spacing: 2) {
                                    Image(systemName: "doc.text")
                                        .font(.caption)
                                    Text(att.filename)
                                        .font(.caption2)
                                        .lineLimit(1)
                                }
                                .frame(width: 64, height: 50)
                                .padding(.horizontal, 4)
                                .background(Color(.systemBackground), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                )
                            }

                            Button {
                                Haptics.light()
                                onRemove(att.id)
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .font(.system(size: 16))
                                    .symbolRenderingMode(.palette)
                                    .foregroundStyle(Color(.systemBackground), Color.primary.opacity(0.85))
                            }
                            .offset(x: 5, y: -5)
                            .buttonStyle(.plain)
                        }
                        .padding(.top, 6)
                    }

                    if isUploading {
                        VStack(spacing: 3) {
                            ProgressView().controlSize(.small)
                            Text("上传中")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        .frame(width: 50, height: 50)
                        .background(Color(.systemBackground), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                        )
                        .padding(.top, 6)
                    }
                }
                .padding(.horizontal, horizontalPadding)
                .padding(.top, 4)
                .padding(.bottom, 2)
            }
            .fullScreenCover(item: $imageGallery) { presentation in
                ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
            }
        }
    }
}

// MARK: - Rich Native Markdown Renderer (Headings, Lists, Tables, Quotes, Code, Inline)

struct MarkdownContentView: View {
    let markdown: String

    private enum Block: Identifiable {
        case heading(id: Int, level: Int, text: String)
        case paragraph(id: Int, text: String)
        case bullet(id: Int, indent: Int, text: String)
        case numbered(id: Int, indent: Int, number: String, text: String)
        case quote(id: Int, text: String)
        case rule(id: Int)
        case code(id: Int, lang: String, code: String)
        case table(id: Int, headers: [String], rows: [[String]])

        var id: Int {
            switch self {
            case .heading(let id, _, _),
                 .paragraph(let id, _),
                 .bullet(let id, _, _),
                 .numbered(let id, _, _, _),
                 .quote(let id, _),
                 .rule(let id),
                 .code(let id, _, _),
                 .table(let id, _, _):
                return id
            }
        }
    }

    private var blocks: [Block] {
        Self.parseBlocks(markdown)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(blocks) { block in
                switch block {
                case .heading(_, let level, let text):
                    Text(inlineAttributed(text))
                        .font(headingFont(level))
                        .foregroundStyle(.primary)
                        .padding(.top, level <= 2 ? 6 : 3)
                        .textSelection(.enabled)

                case .paragraph(_, let text):
                    Text(inlineAttributed(text))
                        .font(.body)
                        .foregroundStyle(.primary)
                        .lineSpacing(4)
                        .textSelection(.enabled)

                case .bullet(_, let indent, let text):
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(indent > 0 ? "◦" : "•")
                            .font(.body.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: 10, alignment: .center)
                        Text(inlineAttributed(text))
                            .font(.body)
                            .foregroundStyle(.primary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.leading, CGFloat(min(indent, 3)) * 16)

                case .numbered(_, let indent, let number, let text):
                    HStack(alignment: .firstTextBaseline, spacing: 7) {
                        Text("\(number).")
                            .font(.subheadline.weight(.semibold).monospacedDigit())
                            .foregroundStyle(.secondary)
                            .frame(minWidth: 18, alignment: .trailing)
                        Text(inlineAttributed(text))
                            .font(.body)
                            .foregroundStyle(.primary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.leading, CGFloat(min(indent, 3)) * 16)

                case .quote(_, let text):
                    HStack(alignment: .top, spacing: 10) {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(VeecoPalette.separator)
                            .frame(width: 3)
                        Text(inlineAttributed(text))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                    }
                    .padding(.vertical, 2)

                case .rule:
                    Divider()
                        .padding(.vertical, 4)

                case .code(_, let lang, let code):
                    codeBlockView(lang: lang, code: code)

                case .table(_, let headers, let rows):
                    tableView(headers: headers, rows: rows)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func headingFont(_ level: Int) -> Font {
        switch level {
        case 1: return .title3.weight(.bold)
        case 2: return .headline
        case 3: return .subheadline.weight(.semibold)
        default: return .footnote.weight(.semibold)
        }
    }

    private static func parseBlocks(_ raw: String) -> [Block] {
        let lines = raw.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var result: [Block] = []
        var paraBuf: [String] = []
        var quoteBuf: [String] = []
        var codeBuf: [String] = []
        var codeLang = ""
        var inCode = false
        var idx = 0
        var i = 0

        func flushPara() {
            let joined = paraBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                result.append(.paragraph(id: idx, text: joined))
                idx += 1
            }
            paraBuf.removeAll()
        }

        func flushQuote() {
            let joined = quoteBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                result.append(.quote(id: idx, text: joined))
                idx += 1
            }
            quoteBuf.removeAll()
        }

        while i < lines.count {
            let line = lines[i]
            let trimmed = line.trimmingCharacters(in: .whitespaces)

            if trimmed.hasPrefix("```") {
                flushPara()
                flushQuote()
                if inCode {
                    result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
                    idx += 1
                    codeBuf.removeAll()
                    codeLang = ""
                    inCode = false
                } else {
                    inCode = true
                    codeLang = String(trimmed.dropFirst(3)).trimmingCharacters(in: .whitespaces)
                }
                i += 1
                continue
            }

            if inCode {
                codeBuf.append(line)
                i += 1
                continue
            }

            if trimmed.isEmpty {
                flushPara()
                flushQuote()
                i += 1
                continue
            }

            // Horizontal rule
            if trimmed == "---" || trimmed == "***" || trimmed == "___" {
                flushPara()
                flushQuote()
                result.append(.rule(id: idx))
                idx += 1
                i += 1
                continue
            }

            // Markdown table detection (header + separator row)
            if trimmed.contains("|"),
               i + 1 < lines.count,
               isTableSeparator(lines[i + 1]) {
                flushPara()
                flushQuote()
                let headers = splitTableRow(line)
                i += 2
                var tableRows: [[String]] = []
                while i < lines.count {
                    let rowLine = lines[i].trimmingCharacters(in: .whitespaces)
                    if rowLine.isEmpty || !rowLine.contains("|") { break }
                    tableRows.append(splitTableRow(lines[i]))
                    i += 1
                }
                if !headers.isEmpty {
                    result.append(.table(id: idx, headers: headers, rows: tableRows))
                    idx += 1
                }
                continue
            }

            // Headings (# to ####)
            if let (level, content) = parseHeading(trimmed) {
                flushPara()
                flushQuote()
                result.append(.heading(id: idx, level: level, text: content))
                idx += 1
                i += 1
                continue
            }

            // Blockquote
            if trimmed.hasPrefix(">") {
                flushPara()
                let qText = String(trimmed.dropFirst()).trimmingCharacters(in: .whitespaces)
                quoteBuf.append(qText)
                i += 1
                continue
            } else {
                flushQuote()
            }

            // Unordered list item (- / * / •)
            if let (indent, content) = parseBullet(line) {
                flushPara()
                result.append(.bullet(id: idx, indent: indent, text: content))
                idx += 1
                i += 1
                continue
            }

            // Ordered list item (1. / 2. ...)
            if let (indent, number, content) = parseNumbered(line) {
                flushPara()
                result.append(.numbered(id: idx, indent: indent, number: number, text: content))
                idx += 1
                i += 1
                continue
            }

            paraBuf.append(line)
            i += 1
        }

        if inCode && !codeBuf.isEmpty {
            result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
        } else {
            flushPara()
            flushQuote()
        }
        return result
    }

    private static func parseHeading(_ trimmed: String) -> (Int, String)? {
        for level in [4, 3, 2, 1] {
            let prefix = String(repeating: "#", count: level) + " "
            if trimmed.hasPrefix(prefix) {
                return (level, String(trimmed.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces))
            }
        }
        return nil
    }

    private static func parseBullet(_ line: String) -> (Int, String)? {
        var leadingSpaces = 0
        for ch in line {
            if ch == " " { leadingSpaces += 1 }
            else if ch == "\t" { leadingSpaces += 2 }
            else { break }
        }
        let rest = line.dropFirst(line.prefix(while: { $0 == " " || $0 == "\t" }).count)
        for prefix in ["- ", "* ", "• ", "+ "] {
            if rest.hasPrefix(prefix) {
                let text = String(rest.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
                if !text.isEmpty {
                    return (leadingSpaces / 2, text)
                }
            }
        }
        return nil
    }

    private static func parseNumbered(_ line: String) -> (Int, String, String)? {
        var leadingSpaces = 0
        for ch in line {
            if ch == " " { leadingSpaces += 1 }
            else if ch == "\t" { leadingSpaces += 2 }
            else { break }
        }
        let rest = String(line.dropFirst(line.prefix(while: { $0 == " " || $0 == "\t" }).count))
        guard let dotIdx = rest.firstIndex(of: ".") else { return nil }
        let numPart = String(rest[..<dotIdx])
        guard !numPart.isEmpty, numPart.count <= 3, numPart.allSatisfy(\.isNumber) else { return nil }
        let afterDot = rest[rest.index(after: dotIdx)...]
        guard afterDot.hasPrefix(" ") else { return nil }
        let content = afterDot.trimmingCharacters(in: .whitespaces)
        guard !content.isEmpty else { return nil }
        return (leadingSpaces / 2, numPart, content)
    }

    private static func isTableSeparator(_ line: String) -> Bool {
        let t = line.trimmingCharacters(in: .whitespaces)
        guard t.contains("|") && t.contains("-") else { return false }
        let cells = splitTableRow(t)
        guard !cells.isEmpty else { return false }
        return cells.allSatisfy { cell in
            let s = cell.trimmingCharacters(in: .whitespaces)
            return !s.isEmpty && s.allSatisfy { $0 == "-" || $0 == ":" }
        }
    }

    private static func splitTableRow(_ line: String) -> [String] {
        var s = line.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("|") { s.removeFirst() }
        if s.hasSuffix("|") { s.removeLast() }
        return s.components(separatedBy: "|").map {
            $0.trimmingCharacters(in: .whitespaces)
                .replacingOccurrences(of: "<br>", with: "\n", options: .caseInsensitive)
                .replacingOccurrences(of: "<br/>", with: "\n", options: .caseInsensitive)
        }
    }

    private func sanitizeInlineMarkdown(_ raw: String) -> String {
        // Convert local Mac file:// links like [server.py](file:///Users/...) to clean inline code `server.py`
        let pattern = #"\[([^\]]+)\]\(file://[^\)]+\)"#
        if let regex = try? NSRegularExpression(pattern: pattern) {
            let range = NSRange(raw.startIndex..., in: raw)
            return regex.stringByReplacingMatches(in: raw, range: range, withTemplate: "`$1`")
        }
        return raw
    }

    private func inlineAttributed(_ raw: String) -> AttributedString {
        let cleaned = sanitizeInlineMarkdown(raw)
        if let attr = try? AttributedString(
            markdown: cleaned,
            options: AttributedString.MarkdownParsingOptions(
                interpretedSyntax: .inlineOnlyPreservingWhitespace
            )
        ) {
            return attr
        }
        return AttributedString(cleaned)
    }

    private func tableView(headers: [String], rows: [[String]]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .top, spacing: 0) {
                    ForEach(Array(headers.enumerated()), id: \.offset) { idx, h in
                        Text(inlineAttributed(h))
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.primary)
                            .frame(width: idx == headers.count - 1 ? 200 : 120, alignment: .leading)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 8)
                    }
                }
                .background(Color.primary.opacity(0.05))

                ForEach(Array(rows.enumerated()), id: \.offset) { rIdx, row in
                    Divider()
                    HStack(alignment: .top, spacing: 0) {
                        ForEach(0..<headers.count, id: \.self) { cIdx in
                            let val = cIdx < row.count ? row[cIdx] : ""
                            Text(inlineAttributed(val))
                                .font(.caption)
                                .foregroundStyle(.primary)
                                .frame(width: cIdx == headers.count - 1 ? 200 : 120, alignment: .leading)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 8)
                        }
                    }
                    .background(rIdx % 2 == 1 ? Color.primary.opacity(0.02) : Color.clear)
                }
            }
        }
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
    }

    private func codeBlockView(lang: String, code: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(lang.isEmpty ? "代码" : lang)
                    .font(.caption2.weight(.medium).monospaced())
                    .foregroundStyle(.secondary)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    Haptics.light()
                } label: {
                    Label("复制", systemImage: "doc.on.doc")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(Color.primary.opacity(0.05))

            ScrollView(.horizontal, showsIndicators: false) {
                Text(code)
                    .font(.system(.caption, design: .monospaced))
                    .textSelection(.enabled)
                    .padding(12)
            }
        }
        .background(Color(.tertiarySystemBackground), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
    }
}

// MARK: - Task Status Helpers

extension TaskSummary {
    var statusDisplayText: String {
        if isArchived { return "已归档" }
        if isQuestion { return "待回答" }
        if isPlanConfirm { return "待批计划" }
        if isBlocked { return "需接管" }
        if isUnackedDelivery { return "新交付" }
        if status == "done" { return "已验收" }
        if isRunning { return "进行中" }
        if status == "paused" { return "已暂停" }
        return "等待中"
    }

    var statusTone: SemanticTone {
        if isArchived { return .neutral }
        if isBlocked { return .danger }
        if isQuestion { return .warn }
        if isPlanConfirm { return .info }
        if isUnackedDelivery { return .ok }
        if isRunning { return .info }
        return .neutral
    }

    var statusSymbol: String {
        if isArchived { return "archivebox" }
        if isBlocked { return "exclamationmark.triangle" }
        if isQuestion { return "questionmark.bubble" }
        if isPlanConfirm { return "list.clipboard" }
        if isUnackedDelivery { return "checkmark.seal" }
        if status == "done" { return "checkmark.circle" }
        if isRunning { return "arrow.trianglehead.2.clockwise" }
        if status == "paused" { return "pause.circle" }
        return "clock"
    }
}
