import SwiftUI

@main
struct VeecoMobileApp: App {
    @StateObject private var manager = ConnectionManager()

    var body: some Scene {
        WindowGroup {
            ContentView(manager: manager)
                .onOpenURL { url in
                    _ = manager.applyPairInput(url.absoluteString)
                }
        }
    }
}
