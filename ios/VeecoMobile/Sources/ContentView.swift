import SwiftUI

struct ContentView: View {
    @ObservedObject var manager: ConnectionManager
    @State private var showManualConfig = false

    var body: some View {
        Group {
            if let _ = manager.profile, manager.activeURL != nil {
                ZStack(alignment: .top) {
                    WorkbenchWebView(manager: manager)
                        .ignoresSafeArea()

                    if manager.activeChannel == .offline {
                        offlineBanner
                            .padding(.horizontal, 16)
                            .padding(.top, 8)
                    }
                }
            } else {
                onboardingView
            }
        }
        .sheet(isPresented: $manager.showScanner) {
            QRScannerSheet { code in
                _ = manager.applyPairInput(code)
            }
        }
        .sheet(isPresented: $showManualConfig) {
            ManualConfigSheet(manager: manager)
        }
    }

    private var offlineBanner: some View {
        HStack(spacing: 10) {
            Image(systemName: "wifi.exclamationmark")
                .foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text("连接已中断")
                    .font(.subheadline.weight(.semibold))
                Text(manager.statusMessage.isEmpty ? "请确认 Mac 开机联网不休眠" : manager.statusMessage)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
            Spacer(minLength: 4)
            Button("重连") {
                Task { await manager.resolveEndpoint(forceReload: true) }
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.small)
            .tint(.primary)
            Button {
                showManualConfig = true
            } label: {
                Image(systemName: "slider.horizontal.3")
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
        }
        .padding(12)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(Color.primary.opacity(0.12), lineWidth: 1)
        )
    }

    private var onboardingView: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Veeco")
                            .font(.system(size: 34, weight: .bold, design: .rounded))
                        Text("连接你的个人 Mac 工作台")
                            .font(.title3.weight(.semibold))
                        Text("所有数据与 Agent 执行均留在你的 Mac 本地。一次扫码锁定局域网证书指纹并同步 Tailscale 外出通道，在家直连、出门自动切私网。")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.top, 12)

                    if !manager.statusMessage.isEmpty {
                        Text(manager.statusMessage)
                            .font(.footnote)
                            .foregroundStyle(.orange)
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.orange.opacity(0.1), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    }

                    VStack(spacing: 12) {
                        Button {
                            manager.showScanner = true
                        } label: {
                            Label("扫码绑定 Mac 工作台", systemImage: "qrcode.viewfinder")
                                .font(.headline)
                                .frame(maxWidth: .infinity)
                                .frame(height: 52)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.primary)
                        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))

                        Button {
                            showManualConfig = true
                        } label: {
                            Label("手动输入地址与配对码", systemImage: "link")
                                .font(.subheadline.weight(.semibold))
                                .frame(maxWidth: .infinity)
                                .frame(height: 46)
                        }
                        .buttonStyle(.bordered)
                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }

                    if !manager.discoveredHosts.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("局域网已发现的 Veeco 终端")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(.secondary)
                            ForEach(manager.discoveredHosts) { host in
                                HStack {
                                    Image(systemName: "laptopcomputer")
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
                                        Button("选用") {
                                            showManualConfig = true
                                        }
                                        .buttonStyle(.bordered)
                                        .controlSize(.small)
                                    }
                                }
                                .padding(12)
                                .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            }
                        }
                    }

                    if manager.profile != nil {
                        Button(role: .destructive) {
                            manager.unbindProfile()
                        } label: {
                            Text("清除当前绑定配置")
                                .font(.footnote)
                        }
                        .padding(.top, 8)
                    }
                }
                .padding(22)
            }
            .background(Color(.systemBackground))
        }
    }
}

private struct ManualConfigSheet: View {
    @ObservedObject var manager: ConnectionManager
    @Environment(\.dismiss) private var dismiss

    @State private var pairURI = ""
    @State private var hostname = ""
    @State private var lanURL = ""
    @State private var tailscaleURL = ""
    @State private var certSHA256 = ""
    @State private var pairCode = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("方式一：粘贴一次绑定链接") {
                    TextField("veeco://pair?code=...", text: $pairURI)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("解析并绑定") {
                        if manager.applyPairInput(pairURI) {
                            dismiss()
                        }
                    }
                    .disabled(pairURI.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }

                Section("方式二：手动填写双通道") {
                    TextField("主机名（可选）", text: $hostname)
                        .textInputAutocapitalization(.never)
                    TextField("局域网地址（如 https://192.168.1.10:8766）", text: $lanURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                    TextField("Tailscale 地址（如 https://mac.ts.net）", text: $tailscaleURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                    TextField("局域网证书 SHA-256（64 位十六进制）", text: $certSHA256)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("一次性配对码（首次绑定必填）", text: $pairCode)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
            }
            .navigationTitle("配置桌面终端")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        if manager.saveManualConfig(
                            hostname: hostname,
                            lanURL: lanURL,
                            tailscaleURL: tailscaleURL,
                            certSHA256: certSHA256,
                            pairCode: pairCode
                        ) {
                            dismiss()
                        }
                    }
                }
            }
            .onAppear {
                if let p = manager.profile {
                    hostname = p.hostname
                    lanURL = p.lanURL
                    tailscaleURL = p.tailscaleURL
                    certSHA256 = p.certSHA256
                } else if let first = manager.discoveredHosts.first, !first.httpsURL.isEmpty {
                    hostname = first.name
                    lanURL = first.httpsURL
                }
            }
        }
    }
}
