import ActivityKit
import SwiftUI
import WidgetKit

struct VeecoLiveActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: VeecoLiveActivityAttributes.self) { context in
            VeecoLockScreenBannerView(
                state: context.state,
                isPreview: context.attributes.isPreview,
                isStale: context.isStale
            )
            .widgetURL(deepLinkURL(for: context.state))
            .activityBackgroundTint(Color(.systemBackground).opacity(0.92))
            .activitySystemActionForegroundColor(.primary)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 7) {
                        VeecoPorcelainMascotView(
                            form: context.state.mascotForm,
                            phase: context.state.phase,
                            size: 22
                        )
                        Text(context.state.engineName)
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.white)
                            .lineLimit(1)
                    }
                    .padding(.leading, 4)
                    .padding(.top, 2)
                }

                DynamicIslandExpandedRegion(.trailing) {
                    expandedTrailingBadge(context.state, isStale: context.isStale)
                        .padding(.trailing, 4)
                        .padding(.top, 2)
                }

                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(context.state.title)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.white)
                            .lineLimit(1)

                        Text(
                            context.isStale && context.state.phase == .running
                                ? "后台已暂停同步 · 轻点查看最新状态"
                                : context.state.detail
                        )
                            .font(.caption)
                            .foregroundStyle(.white.opacity(0.76))
                            .lineLimit(2)

                        HStack(spacing: 8) {
                            Label(context.state.lineName, systemImage: "folder")
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.white.opacity(0.68))
                                .lineLimit(1)

                            if context.state.runningCount > 1 {
                                Text("共 \(context.state.runningCount) 项运行中")
                                    .font(.caption2.weight(.medium))
                                    .foregroundStyle(notchRunningInk)
                            } else if context.state.attentionCount > 0 && context.state.phase != .attention {
                                Text("\(context.state.attentionCount) 项待拍板")
                                    .font(.caption2.weight(.medium))
                                    .foregroundStyle(notchAttentionInk)
                            } else if context.state.artifactsCount > 0 && context.state.phase == .done {
                                Text("\(context.state.artifactsCount) 个产物")
                                    .font(.caption2.weight(.medium))
                                    .foregroundStyle(notchDoneInk)
                            }

                            Spacer(minLength: 4)

                            Text(context.attributes.isPreview ? "预览" : "点按直达")
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.white.opacity(0.5))
                        }
                        .padding(.top, 2)
                    }
                    .padding(.horizontal, 4)
                    .padding(.bottom, 2)
                }
            } compactLeading: {
                compactLeadingView(context.state)
            } compactTrailing: {
                compactTrailingView(context.state, isStale: context.isStale)
            } minimal: {
                minimalView(context.state)
            }
            .widgetURL(deepLinkURL(for: context.state))
            .keylineTint(phaseAccent(context.state.phase))
        }
    }

    // MARK: - Compact & Minimal Subviews

    @ViewBuilder
    private func compactLeadingView(_ state: VeecoLiveActivityAttributes.ContentState) -> some View {
        HStack(spacing: 3) {
            VeecoPorcelainMascotView(
                form: state.mascotForm,
                phase: state.phase,
                size: 21
            )

            if state.phase == .running && state.runningCount > 1 {
                Text("\(state.runningCount)")
                    .font(.system(size: 10, weight: .bold).monospacedDigit())
                    .foregroundStyle(notchRunningInk)
            } else if state.phase == .attention && state.attentionCount > 1 {
                Text("\(state.attentionCount)")
                    .font(.system(size: 10, weight: .bold).monospacedDigit())
                    .foregroundStyle(notchAttentionInk)
            }
        }
        .padding(.leading, 1)
    }

    @ViewBuilder
    private func compactTrailingView(
        _ state: VeecoLiveActivityAttributes.ContentState,
        isStale: Bool
    ) -> some View {
        switch state.phase {
        case .running:
            if isStale {
                Text("待刷新")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.white.opacity(0.68))
                    .padding(.trailing, 2)
            } else if state.isQueued {
                Text("排队")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(notchRunningInk)
                    .padding(.trailing, 2)
            } else {
                Text(state.startedAt, style: .timer)
                    .font(.caption2.weight(.semibold).monospacedDigit())
                    .foregroundStyle(.white.opacity(0.92))
                    .multilineTextAlignment(.trailing)
                    .frame(minWidth: 32, maxWidth: 48, alignment: .trailing)
                    .padding(.trailing, 2)
            }
        case .attention:
            Text("拍板")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(notchAttentionInk)
                .padding(.trailing, 2)
        case .done:
            Text("完成")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(notchDoneInk)
                .padding(.trailing, 2)
        }
    }

    @ViewBuilder
    private func minimalView(_ state: VeecoLiveActivityAttributes.ContentState) -> some View {
        VeecoPorcelainMascotView(
            form: state.mascotForm,
            phase: state.phase,
            size: 19
        )
    }

    @ViewBuilder
    private func expandedTrailingBadge(
        _ state: VeecoLiveActivityAttributes.ContentState,
        isStale: Bool
    ) -> some View {
        switch state.phase {
        case .running:
            if isStale {
                Text("待刷新")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.white.opacity(0.76))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Color.white.opacity(0.12), in: Capsule())
            } else if state.isQueued {
                Text("排队中")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(notchRunningInk)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(notchRunningInk.opacity(0.18), in: Capsule())
            } else {
                HStack(spacing: 5) {
                    Text(state.startedAt, style: .timer)
                        .font(.caption.weight(.semibold).monospacedDigit())
                        .foregroundStyle(.white)
                        .multilineTextAlignment(.trailing)
                        .frame(maxWidth: 58, alignment: .trailing)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(Color.white.opacity(0.14), in: Capsule())
            }
        case .attention:
            Text(state.statusLabel)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(notchAttentionInk)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(notchAttentionInk.opacity(0.18), in: Capsule())
        case .done:
            Text(state.statusLabel)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(notchDoneInk)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(notchDoneInk.opacity(0.18), in: Capsule())
        }
    }

    // Mac Notch Pet refined muted tones (from desktop/electron/notch.html)
    private var notchRunningInk: Color {
        Color(red: 157.0 / 255.0, green: 179.0 / 255.0, blue: 202.0 / 255.0)
    }

    private var notchAttentionInk: Color {
        Color(red: 237.0 / 255.0, green: 197.0 / 255.0, blue: 126.0 / 255.0)
    }

    private var notchDoneInk: Color {
        Color(red: 128.0 / 255.0, green: 221.0 / 255.0, blue: 176.0 / 255.0)
    }

    private func phaseAccent(_ phase: VeecoLiveActivityPhase) -> Color {
        switch phase {
        case .running:
            return notchRunningInk
        case .attention:
            return notchAttentionInk
        case .done:
            return notchDoneInk
        }
    }

    private func deepLinkURL(for state: VeecoLiveActivityAttributes.ContentState) -> URL {
        let trimmed = state.taskId.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty,
           let encoded = trimmed.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
           let url = URL(string: "veeco://task/\(encoded)") {
            return url
        }
        return URL(string: "veeco://tasks")!
    }
}

// MARK: - Lock Screen & StandBy Live Activity Banner

private struct VeecoLockScreenBannerView: View {
    let state: VeecoLiveActivityAttributes.ContentState
    let isPreview: Bool
    let isStale: Bool

    private var accentColor: Color {
        switch state.phase {
        case .running:
            return Color(red: 0.16, green: 0.49, blue: 0.96)
        case .attention:
            return .orange
        case .done:
            return Color(red: 0.12, green: 0.66, blue: 0.36)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                HStack(spacing: 7) {
                    VeecoPorcelainMascotBadge(
                        form: state.mascotForm,
                        phase: state.phase,
                        size: 22
                    )
                    Text("Veeco")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.primary)
                    Text("·")
                        .foregroundStyle(.tertiary)
                    Text(state.engineName)
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                Spacer(minLength: 6)

                HStack(spacing: 6) {
                    if state.phase == .running && !isStale && !state.isQueued {
                        Text(state.startedAt, style: .timer)
                            .font(.caption.weight(.semibold).monospacedDigit())
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.trailing)
                            .frame(maxWidth: 56, alignment: .trailing)
                    }
                    Text(state.phase == .running && isStale ? "待刷新" : state.statusLabel)
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(state.phase == .running && isStale ? .secondary : accentColor)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(
                            (state.phase == .running && isStale ? Color.secondary : accentColor).opacity(0.14),
                            in: Capsule()
                        )
                }
            }

            Text(state.title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.primary)
                .lineLimit(1)

            Text(state.phase == .running && isStale ? "后台已暂停同步 · 轻点查看最新状态" : state.detail)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(2)

            HStack(spacing: 10) {
                Label(state.lineName, systemImage: "folder")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)

                if state.runningCount > 1 {
                    Text("共 \(state.runningCount) 项运行中")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(accentColor)
                }

                if state.attentionCount > 0 && state.phase != .attention {
                    Text("\(state.attentionCount) 项待拍板")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.orange)
                }

                if state.artifactsCount > 0 && state.phase == .done {
                    Text("\(state.artifactsCount) 个产物")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(accentColor)
                }

                Spacer(minLength: 4)

                Text(isPreview ? "灵动岛预览" : "轻点查看")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
    }
}
