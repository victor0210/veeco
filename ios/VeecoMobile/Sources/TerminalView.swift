import SwiftUI

struct TerminalView: View {
    @Environment(WorkbenchStore.self) private var store
    @AppStorage("veeco.appearance") private var appearanceRaw: String = AppAppearance.system.rawValue
    @State private var showUnbindAlert = false

    private var appearance: Binding<AppAppearance> {
        Binding(
            get: { AppAppearance(rawValue: appearanceRaw) ?? .system },
            set: {
                appearanceRaw = $0.rawValue
                Haptics.selection()
            }
        )
    }

    private var preferenceBinding: Binding<EndpointPreference> {
        Binding(
            get: { store.connection.profile?.preference ?? .auto },
            set: { store.connection.switchPreference($0) }
        )
    }

    private var hostname: String {
        store.state.terminal?.hostname ?? store.connection.profile?.displayHostname ?? "Veeco Mac"
    }

    private var readyAgentsList: [String] {
        let terminalAgents = store.state.terminal?.agents ?? []
        if !terminalAgents.isEmpty {
            return terminalAgents
        }
        if !store.state.agents.isEmpty {
            return store.state.agents
        }
        return store.availableEngines.filter { $0 != "auto" && $0 != "local" && $0 != "chat" }
    }

    private var enginesSummary: String {
        guard !readyAgentsList.isEmpty else { return "本机默认" }
        return readyAgentsList.map { TextClean.agentDisplayName($0) }.joined(separator: " · ")
    }

    private var enabledSchedulesCount: Int {
        store.state.schedules.filter(\.enabled).count
    }

    private var activeGoalsCount: Int {
        store.scopedGoals.filter { $0.status.lowercased() != "done" && $0.status.lowercased() != "completed" }.count
    }

    private var knowledgeSubtitle: String {
        let srcCount = store.state.knowledgeSources.count
        let tipCount = store.state.tips.filter(\.enabled).count
        if srcCount == 0 && tipCount == 0 {
            return "绑定资料源与双向沉淀经验"
        }
        return "\(srcCount) 个知识源 · \(tipCount) 条经验规则"
    }

    private var usageAndEnginesSummary: String {
        let totalTokens = store.state.usageSummary?.totalTokens ?? 0
        let tokensLabel = "\(TextClean.compactTokenCount(totalTokens)) Tokens"
        let readyCount = readyAgentsList.count
        return "\(tokensLabel) · \(readyCount) 个引擎就绪"
    }

    private var liveActivityEnabledBinding: Binding<Bool> {
        Binding(
            get: { store.liveActivity.isEnabled },
            set: { next in
                store.liveActivity.isEnabled = next
                Haptics.selection()
                if next {
                    Task { await store.syncLiveActivity() }
                }
            }
        )
    }

    private var liveActivityStatusText: String {
        if !store.liveActivity.systemEnabled {
            return "系统实时活动权限未开启"
        }
        if !store.liveActivity.isEnabled {
            return "已关闭"
        }
        if store.liveActivity.isActive {
            let phaseLabel = store.liveActivity.activePhase?.shortLabel ?? "展示中"
            if store.liveActivity.isPreviewActive {
                return "预览中（\(phaseLabel)）"
            }
            return "\(phaseLabel) · \(store.liveActivity.activeTitle)"
        }
        return "待命中 · 任务执行或待拍板时自动上岛"
    }

    var body: some View {
        NavigationStack {
            List {
                // Section 1: Mac Terminal Status Hero + Dual-Channel Segmented Picker
                Section {
                    terminalHeroContent
                        .listRowInsets(EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16))

                    Button {
                        Haptics.selection()
                        store.liveStage.open(lineId: store.selectedLineID.isEmpty ? "personal" : store.selectedLineID, api: store.api)
                    } label: {
                        HStack(spacing: 10) {
                            Image(systemName: "display")
                                .font(.body.weight(.semibold))
                                .foregroundStyle(store.liveStage.isActive ? VeecoPalette.ok : .primary)
                                .frame(width: 24)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(store.liveStage.isActive ? "展开电脑实时画面" : "查看电脑实时界面（全屏）")
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(.primary)
                                Text(store.liveStage.isActive ? "常驻运行中 · 支持悬浮小窗与语音操控" : "低延迟触控板、横屏沉浸与语音操控")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            if store.liveStage.isActive {
                                StatusPill(text: "运行中", tone: .ok, showDot: true)
                            }
                        }
                    }

                    Picker("连接策略", selection: preferenceBinding) {
                        ForEach(EndpointPreference.allCases) { pref in
                            Text(pref.label).tag(pref)
                        }
                    }
                    .pickerStyle(.segmented)
                    .listRowInsets(EdgeInsets(top: 10, leading: 16, bottom: 10, trailing: 16))
                } header: {
                    Text("已连接终端")
                } footer: {
                    Text("支持同时绑定并切换多台 Mac / PC 工作台；所有任务执行与业务数据均保留在对应电脑本机。")
                }

                if store.connection.savedHosts.count > 1 {
                    Section("多台电脑快速切换 (\(store.connection.savedHosts.count))") {
                        ForEach(store.connection.savedHosts) { host in
                            let isCur = store.connection.profile?.stableID == host.stableID
                            Button {
                                Haptics.selection()
                                store.connection.switchHost(host.stableID)
                            } label: {
                                HStack(spacing: 12) {
                                    Image(systemName: isCur ? "laptopcomputer.and.iphone" : "laptopcomputer")
                                        .font(.body.weight(.medium))
                                        .foregroundStyle(isCur ? .primary : .secondary)
                                        .frame(width: 24)
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(host.displayHostname)
                                            .font(.subheadline.weight(isCur ? .semibold : .medium))
                                            .foregroundStyle(.primary)
                                        Text(host.lanURL.isEmpty ? (RelayEndpoint.region(for: host.remoteURL) ?? host.remoteURL) : host.lanURL)
                                            .font(.caption2.monospaced())
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                    }
                                    Spacer()
                                    if isCur {
                                        StatusPill(text: "当前", tone: .ok, showDot: true)
                                    } else {
                                        Text("切换")
                                            .font(.caption.weight(.medium))
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                                if !isCur {
                                    Button(role: .destructive) {
                                        store.connection.removeHost(host.stableID)
                                    } label: {
                                        Label("移除", systemImage: "trash")
                                    }
                                }
                            }
                        }
                    }
                }

                // Section 2: Workbench Modules (定时任务 / 目标与里程碑 / 产物文件库)
                Section("工作台模块") {
                    NavigationLink {
                        SchedulesView()
                    } label: {
                        moduleRow(
                            title: "定时任务",
                            subtitle: enabledSchedulesCount > 0
                                ? "\(enabledSchedulesCount) 项周期巡检已启用"
                                : "周期巡检与自动汇总",
                            symbol: "calendar.badge.clock",
                            badgeCount: enabledSchedulesCount,
                            badgeTone: .neutral
                        )
                    }

                    NavigationLink {
                        GoalsView()
                    } label: {
                        moduleRow(
                            title: "专项与里程碑",
                            subtitle: store.scopedGoals.isEmpty
                                ? "跨阶段专项立项与任务拆解"
                                : "共 \(store.scopedGoals.count) 项专项",
                            symbol: "flag",
                            badgeCount: activeGoalsCount,
                            badgeTone: .info
                        )
                    }

                    NavigationLink {
                        ArtifactsBrowserView()
                    } label: {
                        moduleRow(
                            title: "产物文件库",
                            subtitle: "浏览报告、图片与交互原型",
                            symbol: "folder",
                            badgeCount: 0,
                            badgeTone: .neutral
                        )
                    }
                }

                // Section 3: Quick Settings (Codex-Style Two-Level Feel)
                Section("快捷设置") {
                    // 1) In-place 外观主题 (浅色 / 暗色 / 跟随系统)
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 12) {
                            Image(systemName: "circle.lefthalf.filled")
                                .font(.body.weight(.medium))
                                .foregroundStyle(.secondary)
                                .frame(width: 24)
                            Text("外观主题")
                                .font(.subheadline.weight(.medium))
                            Spacer()
                            Text(appearance.wrappedValue.label)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }

                        Picker("外观主题", selection: appearance) {
                            ForEach(AppAppearance.allCases) { item in
                                Text(item.label).tag(item)
                            }
                        }
                        .pickerStyle(.segmented)
                    }
                    .padding(.vertical, 3)

                    // 2) 灵动岛实时任务 toggle + Live Activity / Dynamic Island controls
                    Toggle(isOn: liveActivityEnabledBinding) {
                        HStack(spacing: 12) {
                            VeecoPorcelainMascotBadge(
                                form: store.liveActivity.activeMascotForm,
                                phase: store.liveActivity.activePhase ?? .running,
                                size: 24
                            )
                            VStack(alignment: .leading, spacing: 2) {
                                Text("灵动岛实时任务")
                                    .font(.subheadline.weight(.medium))
                                Text(liveActivityStatusText)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                        }
                    }

                    if !store.liveActivity.systemEnabled {
                        Button {
                            if let url = URL(string: UIApplication.openSettingsURLString) {
                                UIApplication.shared.open(url)
                            }
                        } label: {
                            Label("前往系统设置开启实时活动", systemImage: "gearshape")
                                .font(.subheadline.weight(.medium))
                        }
                    } else if store.liveActivity.isEnabled {
                        Button {
                            Haptics.light()
                            Task {
                                await store.liveActivity.startOrCyclePreview()
                                if !store.liveActivity.lastError.isEmpty {
                                    store.showToast(store.liveActivity.lastError, isError: true)
                                } else if let phase = store.liveActivity.activePhase {
                                    store.showToast("灵动岛预览：\(phase.shortLabel)（切回桌面或锁屏可查看）")
                                }
                            }
                        } label: {
                            Label(
                                store.liveActivity.isPreviewActive ? "切换灵动岛预览状态" : "在灵动岛预览效果",
                                systemImage: "rectangle.topthird.inset.filled"
                            )
                            .font(.subheadline.weight(.medium))
                        }

                        if store.liveActivity.isActive {
                            Button(role: .destructive) {
                                Haptics.light()
                                Task {
                                    await store.liveActivity.stopAllActivities(immediate: true)
                                    store.showToast("已结束当前灵动岛显示")
                                }
                            } label: {
                                Label("结束当前灵动岛", systemImage: "xmark.circle")
                                    .font(.subheadline.weight(.medium))
                            }
                        }
                    }

                    // 3) 上下文与知识库 -> KnowledgeView
                    NavigationLink {
                        KnowledgeView()
                    } label: {
                        settingsDetailRow(
                            title: "上下文与知识库",
                            subtitle: knowledgeSubtitle,
                            symbol: "book.closed"
                        )
                    }

                    // 4) 近 30 天用量与引擎 summary -> two-level detail view
                    NavigationLink {
                        UsageAndEnginesDetailView(readyAgents: readyAgentsList)
                    } label: {
                        settingsDetailRow(
                            title: "近 30 天用量与引擎",
                            subtitle: usageAndEnginesSummary,
                            symbol: "cpu"
                        )
                    }
                }

                // Section 4: Pair / Device Management & Version
                Section("设备连接与版本") {
                    NavigationLink {
                        PairedDevicesView()
                    } label: {
                        settingsDetailRow(
                            title: "配对与设备管理",
                            subtitle: store.connection.isCertPinned
                                ? "TLS 指纹已锁定 · \(max(1, store.state.devices.count)) 台授权设备"
                                : "管理已授权终端与一次性配对码",
                            symbol: "lock.shield"
                        )
                    }

                    Button {
                        Haptics.light()
                        store.connection.showScanner = true
                    } label: {
                        Label("扫码添加另一台 Mac（保留已绑定电脑）", systemImage: "qrcode.viewfinder")
                            .font(.subheadline.weight(.medium))
                    }

                    Button {
                        Haptics.light()
                        store.connection.showManualConfig = true
                    } label: {
                        Label("编辑通道地址", systemImage: "link")
                            .font(.subheadline.weight(.medium))
                    }

                    HStack(spacing: 12) {
                        Image(systemName: "info.circle")
                            .font(.body.weight(.medium))
                            .foregroundStyle(.secondary)
                            .frame(width: 24)
                        Text("版本")
                            .font(.subheadline.weight(.medium))
                        Spacer()
                        Text("v\(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0.7.0")")
                            .font(.footnote.monospaced())
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 2)
                }

                Section {
                    Button(role: .destructive) {
                        showUnbindAlert = true
                    } label: {
                        HStack {
                            Spacer()
                            Text("解除当前 Mac 绑定")
                                .font(.subheadline.weight(.medium))
                            Spacer()
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("工作台")
            .toolbar(.visible, for: .tabBar)
            .veecoRefreshable {
                await store.pullToRefresh(reconnectFirst: true)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Haptics.light()
                        Task {
                            await store.connection.resolveEndpoint(forceReconnect: true)
                            await store.refresh(force: true)
                            store.showToast("已重新检测连接通道")
                        }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("重新检测连接")
                }
            }
            .alert("解除当前 Mac 绑定？", isPresented: $showUnbindAlert) {
                Button("取消", role: .cancel) {}
                Button("解除绑定", role: .destructive) {
                    store.stopPolling()
                    Task { await store.liveActivity.stopAllActivities(immediate: true) }
                    store.connection.unbindProfile()
                }
            } message: {
                Text("将清除手机端保存的地址、证书指纹与会话凭证，需要重新扫码才能连回。")
            }
        }
    }

    private var terminalHeroContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                ZStack {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Color.primary.opacity(0.07))
                        .frame(width: 44, height: 44)
                    Image(systemName: "laptopcomputer")
                        .font(.title3.weight(.medium))
                        .foregroundStyle(.primary)
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text(hostname)
                        .font(.headline)
                        .lineLimit(1)
                    Text("引擎：\(enginesSummary)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                Spacer()

                StatusPill(
                    text: store.connection.activeChannel.displayLabel,
                    tone: store.connection.activeChannel.isOnline ? .ok : .danger,
                    showDot: true
                )
            }

            if let profile = store.connection.profile {
                VStack(spacing: 6) {
                    if !profile.lanURL.isEmpty {
                        channelInfoRow(title: "局域网", value: cleanHost(profile.lanURL))
                    }
                    if !profile.remoteURL.isEmpty {
                        channelInfoRow(
                            title: profile.remoteChannelKind == .relay ? "云中继" : (profile.remoteChannelKind == .tailscale ? "Tailscale" : "Cloudflare"),
                            value: RelayEndpoint.region(for: profile.remoteURL) ?? cleanHost(profile.remoteURL)
                        )
                    }
                }
                .padding(.top, 2)
            }
        }
    }

    private func channelInfoRow(title: String, value: String) -> some View {
        HStack {
            Text(title)
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Text(value)
                .font(.caption.monospaced())
                .foregroundStyle(.primary)
                .lineLimit(1)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }

    private func moduleRow(
        title: String,
        subtitle: String,
        symbol: String,
        badgeCount: Int,
        badgeTone: SemanticTone
    ) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.body.weight(.medium))
                .foregroundStyle(.secondary)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if badgeCount > 0 {
                StatusPill(text: "\(badgeCount)", tone: badgeTone)
            }
        }
        .padding(.vertical, 2)
    }

    private func settingsDetailRow(title: String, subtitle: String, symbol: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.body.weight(.medium))
                .foregroundStyle(.secondary)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .padding(.vertical, 2)
    }

    private func cleanHost(_ rawURL: String) -> String {
        guard let comps = URLComponents(string: rawURL), let host = comps.host else { return rawURL }
        if let port = comps.port {
            return "\(host):\(port)"
        }
        return host
    }
}

// MARK: - Codex-Style Two-Level Detail: 30-Day Usage & Ready Execution Engines

private struct UsageAndEnginesDetailView: View {
    let readyAgents: [String]
    @Environment(WorkbenchStore.self) private var store

    var body: some View {
        let totalTokens = store.state.usageSummary?.totalTokens ?? 0
        let totalCost = store.state.usageSummary?.totalCostUSD ?? 0

        List {
            Section("近 30 天累计用量") {
                HStack {
                    Text("Token 消耗总量")
                        .font(.subheadline)
                    Spacer()
                    Text("\(TextClean.compactTokenCount(totalTokens)) (\(totalTokens.formatted()))")
                        .font(.subheadline.weight(.semibold).monospacedDigit())
                }

                if totalCost > 0 {
                    HStack {
                        Text("估算 API 成本")
                            .font(.subheadline)
                        Spacer()
                        Text(String(format: "$%.2f", totalCost))
                            .font(.subheadline.weight(.semibold).monospacedDigit())
                    }
                }
            }

            Section("已就绪执行引擎 (\(readyAgents.count))") {
                if readyAgents.isEmpty {
                    Text("Mac 终端暂未上报可用 CLI 或模型引擎")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(readyAgents, id: \.self) { agent in
                        let displayName = store.agentDisplayName(agent)
                        let spec = store.agentModelSpec(for: agent)
                        HStack(spacing: 12) {
                            AgentVendorIcon(
                                agent: agent,
                                hint: displayName,
                                size: 18,
                                monochromeTint: .primary
                            )
                            .frame(width: 24)

                            VStack(alignment: .leading, spacing: 2) {
                                Text(displayName)
                                    .font(.subheadline.weight(.medium))
                                if let spec, !spec.effectiveDefaultModel.isEmpty {
                                    Text(TextClean.compactModelDisplayName(spec.effectiveDefaultModel, maxLength: 28))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }

                            Spacer()

                            StatusPill(text: "就绪", tone: .ok, showDot: true)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("近 30 天用量与引擎")
        .navigationBarTitleDisplayMode(.inline)
    }
}
