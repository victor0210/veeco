import SwiftUI
import UIKit

final class VeecoAppDelegate: NSObject, UIApplicationDelegate {
    static var orientationMask: UIInterfaceOrientationMask = .portrait

    func application(
        _ application: UIApplication,
        supportedInterfaceOrientationsFor window: UIWindow?
    ) -> UIInterfaceOrientationMask {
        Self.orientationMask
    }
}

@MainActor
enum OrientationHelper {
    static func setLandscape(_ enabled: Bool) {
        VeecoAppDelegate.orientationMask = enabled ? [.landscapeLeft, .landscapeRight] : .portrait
        guard let scene = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first else {
            return
        }
        let target: UIInterfaceOrientationMask = enabled ? .landscapeRight : .portrait
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: target)) { _ in }
        for window in scene.windows {
            window.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
        }
    }
}

@main
struct VeecoMobileApp: App {
    @UIApplicationDelegateAdaptor(VeecoAppDelegate.self) private var appDelegate
    @State private var store: WorkbenchStore
    @AppStorage("veeco.appearance") private var appearanceRaw: String = AppAppearance.system.rawValue

    init() {
        let connection = ConnectionManager()
        _store = State(initialValue: WorkbenchStore(connection: connection))
    }

    private var preferredColorScheme: ColorScheme? {
        switch AppAppearance(rawValue: appearanceRaw) ?? .system {
        case .system: return nil
        case .light: return .light
        case .dark: return .dark
        }
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environment(store)
                .preferredColorScheme(preferredColorScheme)
                .onOpenURL { url in
                    store.handleIncomingURL(url)
                }
        }
    }
}
