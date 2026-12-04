import SwiftUI

@main
struct VeecoMobileApp: App {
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
                    _ = store.connection.applyPairInput(url.absoluteString)
                }
        }
    }
}
