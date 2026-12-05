import SwiftUI

struct TerminalView: View {
    @Environment(WorkbenchStore.self) private var store
    @AppStorage("veeco.appearance") private var appearanceRaw: String = AppAppearance.system.rawValue
    @State private var showUnbindAlert = false

    private var appearance: Binding<AppAppearance> {
        Binding(
            get: { AppAppearance(rawValue: appearanceRaw) ?? .system },
            set: { appearanceRaw = $0.rawValue }
        )
    }

    private var preferenceBinding: Binding<EndpointPreference> {
        Binding(
            get: { store.connection.profile?.preference ?? .auto },
            set: { store.connection.switchPreference($0) }
        )
    }

    private var hostname: String {
        store.state.terminal?.hostname ?? store.connection.profile?.hostname ?? "Veeco Mac"
    }

    private var enginesSummary: String {
        let raw = store.state.terminal?.agents ?? store.state.agents
        guard !raw.isEmpty else { return "本机默认" }
        return raw.map { TextClean.agentDisplayName($0) }.joined(separator: " · ")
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
            return "系统实时活动已关闭"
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
        return "待命中 · 有进行中或待拍板任务时自动上岛"
    }

    var body: some View {
        NavigationStack {
            List {
                // Section 1: Mac Terminal Status
                Section {
                    terminalHeroContent
                        .listRowInsets(EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16))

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
                    Text("所有任务执行与业务数据均保留在你的 Mac 本机，外出回连需保持 Mac 开机联网不休眠。")
                }

                // Section 2: Workflows, Goals & Schedules (Mobile-useful modules only — NO Pixel Office / Skin Market)
                Section("自动化与进度") {
                    NavigationLink {
                        WorkflowsView()
                    } label: {
                        moduleRow(
                            title: "我的工作流",
                            subtitle: "审批门禁与手动触发",
                            symbol: "arrow.triangle.branch",
                            badgeCount: store.scopedWorkflowGates.count,
                            badgeTone: .warn
                        )
                    }

                    NavigationLink {
                        GoalsView()
                    } label: {
                        moduleRow(
                            title: "长期目标",
                            subtitle: "阶段进度与交付拆解",
                            symbol: "flag",
                            badgeCount: store.state.goals.filter { $0.status == "blocked" || $0.status == "review" }.count,
                            badgeTone: .info
                        )
                    }

                    NavigationLink {
                        SchedulesView()
                    } label: {
                        moduleRow(
                            title: "定时任务",
                            subtitle: "周期巡检与自动汇总",
                            symbol: "calendar.badge.clock",
                            badgeCount: 0,
                            badgeTone: .neutral
                        )
                    }
                }

                // Section 3: Knowledge & Artifacts
                Section("资料与产物") {
                    NavigationLink {
                        ArtifactsBrowserView()
                    } label: {
                        moduleRow(
                            title: "产物文件库",
                            subtitle: "浏览报告、图片与原型",
                            symbol: "folder",
                            badgeCount: 0,
                            badgeTone: .neutral
                        )
                    }

                    NavigationLink {
                        KnowledgeView()
                    } label: {
                        moduleRow(
                            title: "知识库与经验",
                            subtitle: "已绑定资料源与沉淀规则",
                            symbol: "book.closed",
                            badgeCount: 0,
                            badgeTone: .neutral
                        )
                    }
                }

                // Section 4: Dynamic Island & Live Activities
                Section {
                    Toggle(isOn: liveActivityEnabledBinding) {
                        HStack(spacing: 12) {
                            Image(systemName: "sparkles.rectangle.stack")
                                .font(.body.weight(.medium))
                                .foregroundStyle(.secondary)
                                .frame(width: 24)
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
                    } else {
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
                } header: {
                    Text("灵动岛")
                } footer: {
                    Text("任务执行中、待拍板或刚交付时自动在灵动岛与锁屏展示进度与计时，轻点直达任务详情。")
                }

                // Section 5: Appearance & Security
                Section("外观与连接") {
                    Picker("外观模式", selection: appearance) {
                        ForEach(AppAppearance.allCases) { item in
                            Text(item.label).tag(item)
                        }
                    }

                    NavigationLink {
                        PairedDevicesView()
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: "lock.shield")
                                .font(.body.weight(.medium))
                                .foregroundStyle(.secondary)
                                .frame(width: 24)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("配对与设备安全")
                                    .font(.subheadline.weight(.medium))
                                Text(store.connection.isCertPinned ? "局域网 TLS 指纹已锁定" : "管理已授权终端与配对码")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }

                    Button {
                        Haptics.light()
                        store.connection.showScanner = true
                    } label: {
                        Label("扫码绑定或切换 Mac", systemImage: "qrcode.viewfinder")
                            .font(.subheadline.weight(.medium))
                    }

                    Button {
                        Haptics.light()
                        store.connection.showManualConfig = true
                    } label: {
                        Label("编辑通道地址", systemImage: "link")
                            .font(.subheadline.weight(.medium))
                    }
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
            .navigationTitle("终端")
            .refreshable {
                await store.connection.resolveEndpoint(forceReconnect: false)
                await store.refresh(force: true)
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
                            title: profile.remoteChannelKind == .tailscale ? "Tailscale" : "Cloudflare",
                            value: cleanHost(profile.remoteURL)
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

    private func cleanHost(_ rawURL: String) -> String {
        guard let comps = URLComponents(string: rawURL), let host = comps.host else { return rawURL }
        if let port = comps.port {
            return "\(host):\(port)"
        }
        return host
    }
}
