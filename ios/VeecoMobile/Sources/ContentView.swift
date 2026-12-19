import SwiftUI

enum MainTab: Hashable {
    case tasks
    case chat
    case terminal
}

struct ContentView: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.scenePhase) private var scenePhase
    @State private var selectedTab: MainTab = .tasks
    @State private var quickPairCode: String = ""
    @State private var isSubmittingCode = false
    @FocusState private var isPairCodeFocused: Bool

    var body: some View {
        @Bindable var conn = store.connection

        ZStack(alignment: .top) {
            Group {
                if conn.profile == nil {
                    onboardingView
                } else if conn.requiresPairing || (conn.sessionToken ?? "").isEmpty {
                    pairAuthorizationView
                } else {
                    mainTabView
                }
            }

            if let notice = store.toast {
                ToastOverlayView(notice: notice)
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .allowsHitTesting(false)
                    .zIndex(99)
            }

            if store.liveStage.isActive {
                LiveStageOverlayView()
                    .zIndex(90)
            }
        }
        .tint(.primary)
        .sheet(isPresented: $conn.showScanner) {
            QRScannerSheet { code in
                _ = store.connection.applyPairInput(code)
            }
        }
        .sheet(isPresented: $conn.showManualConfig) {
            ManualConfigSheet()
        }
        .onChange(of: scenePhase) { _, phase in
            store.liveStage.handleScenePhase(phase, api: store.api)
            if phase == .active {
                store.endBackgroundLiveSync()
                store.liveActivity.refreshActivityStatusFromSystem()
                store.startPolling()
                if store.connection.profile != nil && !store.connection.isConnectedAndPaired {
                    Task {
                        await store.connection.resolveEndpoint(forceReconnect: false)
                    }
                }
            } else if phase == .background {
                store.stopPolling()
                store.beginBackgroundLiveSyncIfNeeded()
            }
        }
        .onChange(of: store.requestedTab) { _, nextTab in
            if let nextTab {
                selectedTab = nextTab
                store.requestedTab = nil
            }
        }
        .task {
            #if targetEnvironment(simulator)
            let args = ProcessInfo.processInfo.arguments
            if let idx = args.firstIndex(of: "--veeco-sim-tab"), idx + 1 < args.count {
                switch args[idx + 1] {
                case "chat", "bot": selectedTab = .chat
                case "tasks", "board", "inbox", "deliveries": selectedTab = .tasks
                case "terminal", "workbench": selectedTab = .terminal
                default: selectedTab = .tasks
                }
            }
            if args.contains("--veeco-sim-newchat") || args.contains("--veeco-sim-switcher") {
                selectedTab = .chat
            }
            if let idx = args.firstIndex(of: "--veeco-sim-task"), idx + 1 < args.count {
                let tid = args[idx + 1]
                if !tid.isEmpty {
                    selectedTab = .chat
                    store.openTaskInChat(id: tid)
                }
            }
            if args.contains("--veeco-sim-live-preview") {
                Task {
                    try? await Task.sleep(nanoseconds: 500_000_000)
                    await store.liveActivity.startOrCyclePreview()
                }
            }
            #endif
            store.startPolling()
        }
    }

    // MARK: - 3-Tab Native Workbench (Zero WKWebView, Zero Pixel Office)

    private var mainTabView: some View {
        VStack(spacing: 0) {
            if store.connection.shouldShowOfflineBanner {
                offlineStrip
            }

            TabView(selection: $selectedTab) {
                InboxView()
                    .tag(MainTab.tasks)
                    .tabItem {
                        Label("看板", image: selectedTab == .tasks ? "BoardTabSelected" : "BoardTab")
                    }
                    .badge(store.actionableTasksCount)

                ChatTabView(onBackToBoard: {
                    Haptics.selection()
                    selectedTab = .tasks
                })
                .tag(MainTab.chat)
                .tabItem {
                    Label("Bot", image: selectedTab == .chat ? "BotTabSelected" : "BotTab")
                }

                TerminalView()
                    .tag(MainTab.terminal)
                    .tabItem {
                        Label("工作台", image: selectedTab == .terminal ? "WorkbenchTabSelected" : "WorkbenchTab")
                    }
            }
            .tint(.primary)
            .onChange(of: selectedTab) { _, _ in
                Haptics.selection()
            }
        }
    }

    private var offlineStrip: some View {
        HStack(spacing: 10) {
            Image(systemName: "wifi.exclamationmark")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(VeecoPalette.warn)
            VStack(alignment: .leading, spacing: 1) {
                Text("连接已中断")
                    .font(.caption.weight(.semibold))
                Text(store.connection.statusMessage.isEmpty ? "请确认 Mac 开机联网不休眠" : store.connection.statusMessage)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
            Button("重连") {
                Task { await store.connection.resolveEndpoint(forceReconnect: true) }
            }
            .font(.caption.weight(.semibold))
            .buttonStyle(.borderedProminent)
            .controlSize(.mini)
            .tint(.primary)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(.regularMaterial)
        .overlay(alignment: .bottom) { Divider() }
    }

    // MARK: - Re-Pair / Authorize Device View

    private var pairAuthorizationView: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    VStack(alignment: .leading, spacing: 8) {
                        StatusPill(
                            text: store.connection.activeChannel.displayLabel,
                            tone: store.connection.activeChannel.isOnline ? .ok : .warn,
                            showDot: true
                        )
                        Text("授权连接 \(store.connection.profile?.displayHostname ?? "Veeco Mac")")
                            .font(.title2.weight(.bold))
                        if !store.connection.needsRelayAddress {
                            Text("请输入 Mac 工作台「连接手机端」生成的 15 分钟有效配对码，或直接重新扫码完成认证。")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .padding(.top, 12)

                    if !store.connection.statusMessage.isEmpty {
                        Text(store.connection.statusMessage)
                            .font(.footnote)
                            .foregroundStyle(.primary)
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(VeecoPalette.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    }

                    VStack(spacing: 12) {
                        if store.connection.needsRelayAddress {
                            Button {
                                store.connection.showManualConfig = true
                            } label: {
                                Label("粘贴完整绑定链接", systemImage: "link")
                                    .foregroundStyle(Color(.systemBackground))
                                    .frame(maxWidth: .infinity, minHeight: 44)
                            }
                            .buttonStyle(.borderedProminent)
                        } else {
                            TextField("输入一次性配对码", text: $quickPairCode)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .focused($isPairCodeFocused)
                                .font(.body.monospaced())
                                .padding(.horizontal, 14)
                                .frame(height: 48)
                                .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.8)
                                )

                            Button {
                                Task {
                                    isSubmittingCode = true
                                    defer { isSubmittingCode = false }
                                    let ok = await store.connection.submitPairCode(quickPairCode)
                                    if ok {
                                        quickPairCode = ""
                                        Haptics.success()
                                    } else {
                                        Haptics.error()
                                    }
                                }
                            } label: {
                                HStack {
                                    if isSubmittingCode {
                                        ProgressView().controlSize(.small).tint(Color(.systemBackground))
                                    }
                                    Text("验证并进入工作台")
                                        .font(.headline)
                                }
                                .foregroundStyle(Color(.systemBackground))
                                .frame(maxWidth: .infinity)
                                .frame(height: 50)
                                .background(Color.primary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            }
                            .buttonStyle(.plain)
                            .disabled(isSubmittingCode || store.connection.isPairing || quickPairCode.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        }

                        Button {
                            store.connection.showScanner = true
                        } label: {
                            Label("重新扫码配对", systemImage: "qrcode.viewfinder")
                                .font(.subheadline.weight(.semibold))
                                .frame(maxWidth: .infinity)
                                .frame(height: 46)
                        }
                        .buttonStyle(.bordered)
                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))

                        Button {
                            store.connection.showManualConfig = true
                        } label: {
                            Text("修改连接地址")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(.secondary)
                        }
                        .padding(.top, 4)
                    }
                }
                .padding(22)
            }
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .background(VeecoPalette.canvas)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("解绑", role: .destructive) {
                        store.connection.unbindProfile()
                    }
                    .font(.subheadline)
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("收起") {
                        isPairCodeFocused = false
                        KeyboardHelper.dismiss()
                    }
                }
            }
        }
    }

    // MARK: - Onboarding View

    private var onboardingView: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    VStack(alignment: .leading, spacing: 10) {
                        VeecoBrandBadge(size: 54, cornerRadius: 15, iconSize: 30)

                        Text("Veeco")
                            .font(.system(size: 34, weight: .bold, design: .rounded))
                        Text("原生连接你的 Mac 个人工作台")
                            .font(.title3.weight(.semibold))
                        Text("所有业务数据与 Agent 执行都保留在你的 Mac 本机。一次扫码自动配置局域网直连（锁定 TLS 指纹）与外出远程通道，手机端专注待拍板审批、对话协作与交付验收。")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .lineSpacing(3)
                    }
                    .padding(.top, 16)

                    if !store.connection.statusMessage.isEmpty {
                        Text(store.connection.statusMessage)
                            .font(.footnote)
                            .foregroundStyle(VeecoPalette.warn)
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(VeecoPalette.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    }

                    VStack(spacing: 12) {
                        Button {
                            store.connection.showScanner = true
                        } label: {
                            Label("扫码绑定 Mac 工作台", systemImage: "qrcode.viewfinder")
                                .font(.headline)
                                .foregroundStyle(Color(.systemBackground))
                                .frame(maxWidth: .infinity)
                                .frame(height: 52)
                                .background(Color.primary, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                        }
                        .buttonStyle(.plain)

                        Button {
                            store.connection.showManualConfig = true
                        } label: {
                            Label("手动输入地址与配对码", systemImage: "link")
                                .font(.subheadline.weight(.semibold))
                                .frame(maxWidth: .infinity)
                                .frame(height: 48)
                        }
                        .buttonStyle(.bordered)
                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }

                    if !store.connection.discoveredHosts.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("局域网已发现的 Veeco 终端")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(.secondary)
                            ForEach(store.connection.discoveredHosts) { host in
                                VeecoCard {
                                    HStack(spacing: 12) {
                                        Image(systemName: "laptopcomputer")
                                            .font(.title3)
                                            .foregroundStyle(.secondary)
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text(host.name)
                                                .font(.subheadline.weight(.semibold))
                                            Text(host.httpsURL.isEmpty ? "正在解析地址…" : host.httpsURL)
                                                .font(.caption.monospaced())
                                                .foregroundStyle(.secondary)
                                        }
                                        Spacer()
                                        if !host.httpsURL.isEmpty {
                                            SecondaryCapsuleButton(title: "选用") {
                                                store.connection.showManualConfig = true
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                .padding(22)
            }
            .background(VeecoPalette.canvas)
        }
    }
}

// MARK: - Manual Config Sheet

private struct ManualConfigSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var pairURI = ""
    @State private var validationError: String?
    @State private var hostname = ""
    @State private var lanURL = ""
    @State private var remoteURL = ""
    @State private var certSHA256 = ""
    @State private var pairCode = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("方式一：粘贴一次绑定链接") {
                    SecureField("veeco://pair?code=...", text: $pairURI)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("解析并绑定") {
                        if store.connection.applyPairInput(pairURI) {
                            dismiss()
                        } else {
                            validationError = store.connection.statusMessage
                        }
                    }
                    .disabled(pairURI.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }

                Section("方式二：手动填写通道") {
                    TextField("主机名（可选）", text: $hostname)
                        .textInputAutocapitalization(.never)
                    TextField("局域网地址（如 https://192.168.1.11:8766）", text: $lanURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                    if let region = RelayEndpoint.region(for: remoteURL) {
                        LabeledContent("云中继", value: region)
                        Button("更换远程地址") { remoteURL = "" }
                    } else {
                        TextField("远程地址（云中继需含 /t/节点 ID）", text: $remoteURL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                    }
                    TextField("局域网证书 SHA-256（可选，64 位十六进制）", text: $certSHA256)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("一次性配对码（首次绑定必填）", text: $pairCode)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
            }
            .alert("请检查连接地址", isPresented: Binding(
                get: { validationError != nil },
                set: { if !$0 { validationError = nil } }
            )) {
                Button("好", role: .cancel) {}
            } message: {
                Text(validationError ?? "")
            }
            .navigationTitle("配置桌面终端")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        if store.connection.saveManualConfig(
                            hostname: hostname,
                            lanURL: lanURL,
                            remoteURL: remoteURL,
                            certSHA256: certSHA256,
                            pairCode: pairCode
                        ) {
                            dismiss()
                        } else {
                            validationError = store.connection.statusMessage
                        }
                    }
                    .fontWeight(.semibold)
                }
            }
            .onAppear {
                if let p = store.connection.profile {
                    hostname = p.displayHostname
                    lanURL = p.lanURL
                    remoteURL = p.remoteURL
                    certSHA256 = p.certSHA256
                } else if let first = store.connection.discoveredHosts.first, !first.httpsURL.isEmpty {
                    hostname = first.name
                    lanURL = first.httpsURL
                }
            }
        }
    }
}
