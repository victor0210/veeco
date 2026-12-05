package com.veeco.mobile.model

import android.net.Uri
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

val VeecoJson = Json {
    ignoreUnknownKeys = true
    isLenient = true
    coerceInputValues = true
    explicitNulls = false
}

// MARK: - Connection & Pairing Models

@Serializable
enum class EndpointPreference(val label: String) {
    @SerialName("auto") AUTO("自动"),
    @SerialName("lan") LAN("局域网"),
    @SerialName("tailscale") TAILSCALE("远程")
}

@Serializable
enum class ActiveChannel(val displayLabel: String) {
    @SerialName("lan") LAN("局域网直连"),
    @SerialName("bonjour") BONJOUR("局域网自动发现"),
    @SerialName("tailscale") TAILSCALE("Tailscale 远程"),
    @SerialName("cloudflare") CLOUDFLARE("Cloudflare 远程"),
    @SerialName("local") LOCAL("本机调试"),
    @SerialName("offline") OFFLINE("未连接");

    val isOnline: Boolean get() = this != OFFLINE
}

@Serializable
enum class AppAppearance(val label: String) {
    @SerialName("system") SYSTEM("跟随系统"),
    @SerialName("light") LIGHT("浅色"),
    @SerialName("dark") DARK("深色")
}

@Serializable
data class HostProfile(
    val hostname: String = "Veeco Mac",
    val lanURL: String = "",
    val tailscaleURL: String = "",
    val certSHA256: String = "",
    val preference: EndpointPreference = EndpointPreference.AUTO
) {
    val hasAnyEndpoint: Boolean
        get() = lanURL.trim().isNotEmpty() || tailscaleURL.trim().isNotEmpty()

    val normalizedFingerprint: String
        get() = certSHA256.lowercase(Locale.ROOT).filter { it in '0'..'9' || it in 'a'..'f' }

    val remoteChannelKind: ActiveChannel
        get() {
            val host = runCatching { Uri.parse(tailscaleURL).host?.lowercase(Locale.ROOT) }.getOrNull().orEmpty()
            return if (host.endsWith(".ts.net")) ActiveChannel.TAILSCALE else ActiveChannel.CLOUDFLARE
        }
}

data class PairPayload(
    val code: String,
    val hostname: String,
    val lanURL: String,
    val tailscaleURL: String,
    val certSHA256: String
) {
    companion object {
        fun parse(rawInput: String): PairPayload? {
            val trimmed = rawInput.trim()
            if (trimmed.isEmpty()) return null

            // 1. Unified Veeco native pairing URI: veeco://pair?code=...&lan=...&ts=...&fp=...&host=...
            if (trimmed.lowercase(Locale.ROOT).startsWith("veeco://")) {
                val uri = runCatching { Uri.parse(trimmed) }.getOrNull() ?: return null
                fun q(vararg names: String): String {
                    for (n in names) {
                        val v = uri.getQueryParameter(n)
                        if (!v.isNullOrBlank()) return v
                    }
                    return ""
                }
                val code = q("code", "pair")
                val lan = normalizeBaseURL(q("lan"))
                val ts = normalizeBaseURL(q("ts", "remote", "tailscale"))
                val fp = q("fp").lowercase(Locale.ROOT).filter { it in '0'..'9' || it in 'a'..'f' }
                val host = q("host").ifBlank { extractHostLabel(lan.ifBlank { ts }) }
                if (lan.isEmpty() && ts.isEmpty()) return null
                return PairPayload(code, host, lan, ts, fp)
            }

            // 2. Web pairing URL: https://<ip>:8766/#pair=<code> or https://m.veeco.dev/#pair=<code>
            val uri = runCatching { Uri.parse(trimmed) }.getOrNull() ?: return null
            val scheme = uri.scheme?.lowercase(Locale.ROOT)
            val host = uri.host
            if ((scheme == "https" || scheme == "http") && !host.isNullOrBlank()) {
                val portPart = if (uri.port > 0) ":${uri.port}" else ""
                val base = normalizeBaseURL("$scheme://$host$portPart")
                var code = ""
                val frag = uri.fragment.orEmpty()
                for (part in frag.split("&")) {
                    val kv = part.split("=", limit = 2)
                    if (kv.size == 2 && kv[0] == "pair") {
                        code = Uri.decode(kv[1])
                    }
                }
                val isPrivate = isPrivateLanHost(host)
                return PairPayload(
                    code = code,
                    hostname = host,
                    lanURL = if (isPrivate) base else "",
                    tailscaleURL = if (isPrivate) "" else base,
                    certSHA256 = ""
                )
            }
            return null
        }

        fun normalizeBaseURL(raw: String): String {
            var s = raw.trim()
            while (s.endsWith("/")) s = s.dropLast(1)
            val uri = runCatching { Uri.parse(s) }.getOrNull() ?: return ""
            val scheme = uri.scheme?.lowercase(Locale.ROOT)
            if ((scheme != "https" && scheme != "http") || uri.host.isNullOrBlank()) return ""
            return s
        }

        fun extractHostLabel(rawURL: String): String {
            return runCatching { Uri.parse(rawURL).host }.getOrNull()?.takeIf { it.isNotBlank() } ?: "Veeco Mac"
        }

        fun isPrivateLanHost(host: String): Boolean {
            val h = host.lowercase(Locale.ROOT)
            if (h == "localhost" || h == "127.0.0.1" || h == "10.0.2.2" || h.endsWith(".local")) return true
            if (h.startsWith("192.168.") || h.startsWith("10.")) return true
            if (h.startsWith("172.")) {
                val seg = h.split(".").getOrNull(1)?.toIntOrNull() ?: return false
                return seg in 16..31
            }
            return false
        }
    }
}

data class DiscoveredLanHost(
    val id: String,
    val name: String,
    val resolvedHost: String = "",
    val port: Int = 8766,
    val fingerprintPrefix: String = ""
) {
    val httpsURL: String
        get() = if (resolvedHost.isBlank()) "" else "https://$resolvedHost:$port"
}

// MARK: - Workbench Domain Models

@Serializable
data class WorkbenchState(
    val lines: List<OrgLine> = emptyList(),
    val candidates: List<CandidateItem> = emptyList(),
    val tasks: List<TaskSummary> = emptyList(),
    @SerialName("pending_workflow_gates") val pendingWorkflowGates: List<WorkflowGateItem> = emptyList(),
    @SerialName("my_workflows") val myWorkflows: List<WorkflowItem> = emptyList(),
    @SerialName("agent_threads") val agentThreads: List<AgentThreadSummary> = emptyList(),
    @SerialName("agent_proposals") val agentProposalsRaw: JsonElement? = null,
    val goals: List<GoalItem> = emptyList(),
    val schedules: List<ScheduleItem> = emptyList(),
    @SerialName("knowledge_sources") val knowledgeSources: List<KnowledgeSourceItem> = emptyList(),
    val tips: List<TipItem> = emptyList(),
    val agents: List<String> = emptyList(),
    val terminal: TerminalInfo? = null,
    val devices: List<DeviceSession> = emptyList(),
    val providers: ProvidersSnapshot? = null,
    @SerialName("usage_summary") val usageSummary: UsageSummary? = null
) {
    val agentProposals: Map<String, AgentProposal>
        get() = when (val raw = agentProposalsRaw) {
            is JsonObject -> raw.mapNotNull { (k, v) ->
                runCatching { k to VeecoJson.decodeFromJsonElement(AgentProposal.serializer(), v) }.getOrNull()
            }.toMap()
            is JsonArray -> raw.mapNotNull { elem ->
                runCatching {
                    val p = VeecoJson.decodeFromJsonElement(AgentProposal.serializer(), elem)
                    p.id to p
                }.getOrNull()
            }.toMap()
            else -> emptyMap()
        }

    companion object {
        val EMPTY = WorkbenchState()
    }
}

@Serializable
data class OrgLine(
    val id: String = "personal",
    val name: String = "个人工作",
    @SerialName("pinned_at") val pinnedAt: Long = 0
)

@Serializable
data class CandidateItem(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "personal",
    val title: String = "未命名待确认项",
    val body: String = "",
    @SerialName("body_truncated") val bodyTruncated: Boolean = false,
    val criteria: String = "",
    val flow: String = "brief",
    val agent: String = "auto",
    val reviewer: String = "auto",
    val origin: String = "手动",
    val version: Int = 1,
    val created: Long = 0,
    @SerialName("exec_mode") val execMode: String = "full",
    @SerialName("archived_at") val archivedAt: Long = 0,
    @SerialName("pinned_at") val pinnedAt: Long = 0
)

@Serializable
data class PendingQuestion(
    val id: String = "",
    val prompt: String = "",
    val question: String = "",
    val options: List<String> = emptyList(),
    val created: Long = 0
) {
    val effectivePrompt: String get() = prompt.ifBlank { question }
}

@Serializable
data class TaskPlan(
    val status: String = "",
    val revision: Int = 1,
    val summary: String = "",
    @SerialName("steps") val stepsRaw: JsonArray? = null,
    val body: String = "",
    @SerialName("plan_markdown") val planMarkdown: String = ""
) {
    val effectiveBody: String get() = body.ifBlank { planMarkdown }
    val steps: List<String>
        get() = stepsRaw?.mapNotNull { elem ->
            when (elem) {
                is JsonPrimitive -> elem.contentOrNull?.takeIf { it.isNotBlank() }
                is JsonObject -> {
                    val t = elem["title"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                        ?: elem["text"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                        ?: elem["summary"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                    t?.takeIf { it.isNotBlank() }
                }
                else -> null
            }
        } ?: emptyList()
}

@Serializable
data class QueuedMessage(
    val id: String = UUID.randomUUID().toString(),
    val text: String = "",
    val created: Long = 0
)

enum class SemanticTone { NEUTRAL, OK, INFO, WARN, DANGER }

@Serializable
data class TaskSummary(
    val id: String = UUID.randomUUID().toString(),
    val title: String = "未命名任务",
    @SerialName("current_title") val currentTitle: String = "",
    val line: String = "personal",
    val status: String = "queued",
    val reason: String = "",
    val priority: Int = 1,
    val revision: Int = 1,
    val created: Long = 0,
    val updated: Long = 0,
    @SerialName("delivered_at") val deliveredAt: Long = 0,
    @SerialName("acked_at") val ackedAt: Long = 0,
    @SerialName("archived_at") val archivedAt: Long = 0,
    @SerialName("pinned_at") val pinnedAt: Long = 0,
    val flow: String = "brief",
    val agent: String = "auto",
    @SerialName("delivery_agent") val deliveryAgent: String = "",
    @SerialName("delivery_excerpt") val deliveryExcerpt: String = "",
    @SerialName("body_excerpt") val bodyExcerpt: String = "",
    @SerialName("exec_mode") val execMode: String = "full",
    @SerialName("artifacts_count") val artifactsCount: Int = 0,
    @SerialName("turns_count") val turnsCount: Int = 1,
    @SerialName("live_summary") val liveSummary: String = "",
    @SerialName("plan_status") val planStatus: String = "",
    @SerialName("plan_revision") val planRevision: Int = 0,
    val plan: TaskPlan? = null,
    @SerialName("pending_question") val pendingQuestion: PendingQuestion? = null,
    @SerialName("queued_messages") val queuedMessages: List<QueuedMessage> = emptyList()
) {
    val isArchived: Boolean get() = archivedAt > 0
    val isPinned: Boolean get() = pinnedAt > 0
    val isRunning: Boolean get() = status in setOf("queued", "running", "publishing")
    val isBlocked: Boolean get() = status == "blocked"
    val isQuestion: Boolean get() = status == "waiting" && reason == "agent_question"
    val isPlanConfirm: Boolean get() = status == "waiting" && reason == "plan_confirm"
    val isUnackedDelivery: Boolean get() = status == "done" && ackedAt == 0L && !isArchived
    val needsDecision: Boolean get() = !isArchived && (isBlocked || isQuestion || isPlanConfirm)
    val sortTimestamp: Long get() = maxOf(deliveredAt, updated, created)

    val cleanDeliveryPreview: String
        get() = TextClean.markdownPreview(deliveryExcerpt.ifBlank { bodyExcerpt }, maxLength = 120)

    val statusDisplayText: String
        get() = when {
            isRunning -> if (status == "publishing") "发布中" else if (status == "queued") "排队中" else "执行中"
            isPlanConfirm -> "待确认计划"
            isQuestion -> "待回复提问"
            isBlocked -> "需介入处理"
            isUnackedDelivery -> "待验收"
            status == "done" -> "已交付"
            status == "paused" -> "已暂停"
            status == "waiting" -> "等待中"
            else -> status
        }

    val statusTone: SemanticTone
        get() = when {
            isRunning -> SemanticTone.INFO
            isPlanConfirm || isQuestion -> SemanticTone.WARN
            isBlocked -> SemanticTone.DANGER
            isUnackedDelivery -> SemanticTone.OK
            status == "done" -> SemanticTone.NEUTRAL
            else -> SemanticTone.NEUTRAL
        }
}

@Serializable
data class UploadedAttachment(
    val id: String = UUID.randomUUID().toString(),
    val filename: String = "image.jpg",
    val mime: String = "image/jpeg",
    val kind: String = "",
    val size: Int = 0,
    val url: String = ""
) {
    val isImage: Boolean
        get() = kind == "image" || mime.lowercase(Locale.ROOT).startsWith("image/")

    val resolvedPath: String
        get() = url.ifBlank { "/api/office/upload/$id" }
}

@Serializable
data class TaskEvent(
    @SerialName("id") val idRaw: JsonPrimitive? = null,
    val kind: String = "",
    val body: String = "",
    val created: Long = 0,
    val attachments: List<UploadedAttachment> = emptyList()
) {
    val id: String get() = idRaw?.contentOrNull ?: UUID.randomUUID().toString()
}

@Serializable
data class TaskStep(
    val stage: Int = 0,
    val phase: String = "",
    val agent: String = "",
    val verdict: String = "",
    val output: String = "",
    val created: Long = 0
) {
    val id: String get() = "$stage-$agent-$created"
}

@Serializable
data class TaskTurn(
    val round: Int = 1,
    val role: String = "assistant",
    val text: String = "",
    val agent: String = "",
    @SerialName("exec_mode") val execMode: String = "",
    val verdict: String = "",
    val at: Long = 0,
    val attachments: List<UploadedAttachment> = emptyList()
) {
    val id: String get() = "$round-$role-$at"
}

@Serializable
data class TaskDelivery(
    val body: String = "",
    val hash: String = "",
    val created: Long = 0
)

@Serializable
data class LiveActivity(
    val agent: String = "",
    val phase: String = "",
    val summary: String = "",
    @SerialName("started_at") val startedAt: Double = 0.0,
    @SerialName("elapsed_seconds") val elapsedSeconds: Int = 0
)

@Serializable
data class TaskDetail(
    val id: String = "",
    val title: String = "任务详情",
    val body: String = "",
    val criteria: String = "",
    val line: String = "personal",
    val status: String = "queued",
    val reason: String = "",
    val priority: Int = 1,
    val revision: Int = 1,
    val flow: String = "brief",
    val agent: String = "auto",
    @SerialName("exec_mode") val execMode: String = "full",
    val created: Long = 0,
    val updated: Long = 0,
    @SerialName("archived_at") val archivedAt: Long = 0,
    @SerialName("pinned_at") val pinnedAt: Long = 0,
    @SerialName("acked_at") val ackedAt: Long = 0,
    val steps: List<TaskStep> = emptyList(),
    val turns: List<TaskTurn> = emptyList(),
    val events: List<TaskEvent> = emptyList(),
    val attachments: List<UploadedAttachment> = emptyList(),
    val delivery: TaskDelivery? = null,
    val artifacts: List<ArtifactItem> = emptyList(),
    val plan: TaskPlan? = null,
    @SerialName("pending_question") val pendingQuestion: PendingQuestion? = null,
    @SerialName("queued_messages") val queuedMessages: List<QueuedMessage> = emptyList(),
    @SerialName("live_activity") val liveActivity: LiveActivity? = null
) {
    val isRunning: Boolean get() = status in setOf("queued", "running", "publishing")
    val isPlanConfirm: Boolean get() = status == "waiting" && reason == "plan_confirm"
    val isQuestion: Boolean get() = status == "waiting" && reason == "agent_question"
    val isUnackedDelivery: Boolean get() = status == "done" && ackedAt == 0L
}

@Serializable
data class WorkflowGateItem(
    @SerialName("run_id") val runId: String = UUID.randomUUID().toString(),
    @SerialName("workflow_id") val workflowId: String = "",
    @SerialName("workflow_name") val workflowName: String = "工作流审批",
    val line: String = "personal",
    @SerialName("node_title") val nodeTitle: String = "人工审核",
    @SerialName("gate_prompt") val gatePrompt: String = "上游节点已完成，请确认后放行",
    val preview: String = "",
    val revision: Int = 1,
    @SerialName("started_at") val startedAt: Long = 0
) {
    val id: String get() = "$runId:$revision"
}

@Serializable
data class WorkflowLastRun(
    val id: String = "",
    val status: String = "",
    @SerialName("started_at") val startedAt: Long = 0,
    val error: String = ""
)

@Serializable
data class WorkflowItem(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "personal",
    val name: String = "未命名工作流",
    val description: String = "",
    @SerialName("enabled") val enabledRaw: JsonPrimitive? = null,
    @SerialName("trigger_type") val triggerType: String = "manual",
    @SerialName("node_count") val nodeCount: Int = 0,
    val updated: Long = 0,
    @SerialName("last_run") val lastRun: WorkflowLastRun? = null
) {
    val enabled: Boolean get() = enabledRaw?.booleanOrNull ?: ((enabledRaw?.intOrNull ?: 1) != 0)
}

@Serializable
data class AgentThreadSummary(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "",
    val title: String = "新会话",
    val model: String = "",
    @SerialName("exec_agent") val execAgent: String = "",
    val updated: Long = 0,
    val created: Long = 0,
    @SerialName("archived_at") val archivedAt: Long = 0,
    @SerialName("pinned_at") val pinnedAt: Long = 0,
    @SerialName("msg_count") val msgCount: Int = 0,
    @SerialName("last_excerpt") val lastExcerpt: String = ""
)

@Serializable
data class AgentThreadDetail(
    val id: String = "",
    val line: String = "",
    val title: String = "新会话",
    val model: String = "",
    @SerialName("exec_agent") val execAgent: String = "",
    val messages: List<AgentMessage> = emptyList()
)

@Serializable
data class AgentMessage(
    val id: String = UUID.randomUUID().toString(),
    val role: String = "assistant",
    val content: String = "",
    val runtime: String = "",
    val model: String = "",
    val created: Long = System.currentTimeMillis() / 1000L,
    val cards: List<AgentInlineCard> = emptyList(),
    val attachments: List<UploadedAttachment> = emptyList()
)

@Serializable
data class AgentInlineCard(
    val id: String = "",
    val kind: String = "",
    val title: String = "",
    val summary: String = "",
    val body: String = "",
    val status: String = "",
    val line: String = "",
    @SerialName("proposal_id") val proposalId: String = "",
    @SerialName("task_id") val taskId: String = "",
    @SerialName("candidate_id") val candidateId: String = ""
) {
    val effectiveProposalId: String get() = proposalId.ifBlank { id }
    val effectiveSummary: String get() = summary.ifBlank { body }
    val stableId: String get() = id.ifBlank { proposalId }.ifBlank { UUID.randomUUID().toString() }
}

@Serializable
data class ProposalPayload(
    val name: String = "",
    val title: String = "",
    val summary: String = "",
    val locator: String = "",
    val connector: String = "",
    val provider: String = "",
    val instructions: String = "",
    @SerialName("auth_state") val authState: String = "",
    @SerialName("auth_hint") val authHint: String = "",
    val preview: String = "",
    val line: String = "",
    @SerialName("server_name") val serverName: String = "",
    @SerialName("tool_name") val toolName: String = ""
)

@Serializable
data class AgentProposal(
    val id: String = UUID.randomUUID().toString(),
    val kind: String = "",
    val status: String = "pending",
    val line: String = "",
    val title: String = "",
    val summary: String = "",
    val payload: ProposalPayload? = null
) {
    val effectiveLine: String get() = payload?.line?.takeIf { it.isNotBlank() } ?: line
    val displayTitle: String
        get() = payload?.name?.takeIf { it.isNotBlank() }
            ?: payload?.title?.takeIf { it.isNotBlank() }
            ?: payload?.toolName?.takeIf { it.isNotBlank() }
            ?: title.ifBlank { "待确认提案" }
    val displaySubtitle: String
        get() = payload?.locator?.takeIf { it.isNotBlank() }
            ?: payload?.summary?.takeIf { it.isNotBlank() }
            ?: payload?.instructions?.takeIf { it.isNotBlank() }
            ?: payload?.preview?.takeIf { it.isNotBlank() }
            ?: payload?.authHint?.takeIf { it.isNotBlank() }
            ?: summary

    val kindBadgeTitle: String
        get() = when (kind) {
            "knowledge_proposal" -> "知识库接入"
            "goal_proposal" -> "长期目标"
            "schedule_proposal" -> "定时任务"
            "mcp_tool_proposal" -> "MCP 写操作"
            else -> "待确认提案"
        }

    val confirmButtonTitle: String
        get() = when (kind) {
            "knowledge_proposal" -> "确认接入"
            "goal_proposal" -> "确认立项"
            "schedule_proposal" -> "确认创建"
            "mcp_tool_proposal" -> "确认执行"
            else -> "确认并派工"
        }

    val isConfirmed: Boolean get() = status == "confirmed" || status == "done"
    val isDismissed: Boolean get() = status == "dismissed" || status == "cancelled"
}

@Serializable
data class GoalItem(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "personal",
    val title: String = "长期目标",
    val status: String = "active",
    val summary: String = "",
    val progress: Int = 0,
    @SerialName("total_tasks") val totalTasks: Int = 0,
    @SerialName("done_tasks") val doneTasks: Int = 0,
    val updated: Long = 0
)

@Serializable
data class ScheduleItem(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "personal",
    val title: String = "定时任务",
    @SerialName("cron_expr") val cronExpr: String = "",
    val expr: String = "",
    @SerialName("enabled") val enabledRaw: JsonPrimitive? = null,
    @SerialName("next_run") val nextRunAt: Long = 0,
    @SerialName("last_run") val lastRunAt: Long = 0
) {
    val effectiveCron: String get() = cronExpr.ifBlank { expr }
    val enabled: Boolean
        get() = enabledRaw?.booleanOrNull ?: ((enabledRaw?.intOrNull ?: 1) != 0)
}

@Serializable
data class KnowledgeSourceItem(
    val id: String = UUID.randomUUID().toString(),
    val name: String = "知识源",
    val kind: String = "",
    val provider: String = "",
    val locator: String = "",
    val status: String = "",
    val health: String = "",
    @SerialName("doc_count") val docCount: Int = 0
) {
    val effectiveKind: String get() = kind.ifBlank { provider.ifBlank { "local" } }
    val effectiveStatus: String get() = status.ifBlank { health.ifBlank { "ready" } }
}

@Serializable
data class TipItem(
    val id: String = UUID.randomUUID().toString(),
    val line: String = "personal",
    val body: String = "",
    @SerialName("enabled") val enabledRaw: JsonPrimitive? = null,
    val created: Long = 0
) {
    val enabled: Boolean get() = enabledRaw?.booleanOrNull ?: ((enabledRaw?.intOrNull ?: 1) != 0)
}

@Serializable
data class ArtifactItem(
    val id: String = UUID.randomUUID().toString(),
    val task: String = "",
    val line: String = "personal",
    val name: String = "文件",
    @SerialName("rel_path") val relPath: String = "",
    val mime: String = "application/octet-stream",
    val kind: String = "file",
    val size: Long = 0,
    val created: Long = 0,
    val previewable: Boolean = false,
    @SerialName("raw_url") val rawUrl: String = ""
) {
    val resolvedRawUrl: String get() = rawUrl.ifBlank { "/api/artifact/$id/raw" }
    val isHTML: Boolean
        get() = kind == "html" || mime.contains("html", ignoreCase = true) || name.lowercase(Locale.ROOT).endsWith(".html")
    val isImage: Boolean
        get() = kind == "image" || mime.startsWith("image/", ignoreCase = true)
    val formattedSize: String
        get() {
            val s = size.coerceAtLeast(0)
            return when {
                s < 1024 -> "$s B"
                s < 1024 * 1024 -> String.format(Locale.US, "%.1f KB", s / 1024.0)
                else -> String.format(Locale.US, "%.1f MB", s / (1024.0 * 1024.0))
            }
        }
}

@Serializable
data class ArtifactPreview(
    val id: String = "",
    val name: String = "",
    val kind: String = "text",
    val mime: String = "text/plain",
    val content: String = "",
    val truncated: Boolean = false
)

@Serializable
data class TerminalInfo(
    val hostname: String = "Veeco Mac",
    @SerialName("lan_ip") val lanIP: String = "",
    @SerialName("display_addr") val displayAddr: String = "",
    val platform: String = "darwin",
    val agents: List<String> = emptyList(),
    @SerialName("computer_use_enabled") val computerUseEnabled: Boolean = false,
    @SerialName("lan_url") val lanURL: String = "",
    @SerialName("lan_listening") val lanListening: Boolean = false,
    @SerialName("lan_cert_sha256") val lanCertSHA256: String = "",
    @SerialName("remote_url") val remoteURL: String = "",
    @SerialName("tailscale_url") val tailscaleURL: String = ""
) {
    val effectiveRemoteURL: String get() = remoteURL.ifBlank { tailscaleURL }
}

@Serializable
data class DeviceSession(
    val id: String = UUID.randomUUID().toString(),
    val name: String = "终端",
    @SerialName("current") val currentRaw: JsonPrimitive? = null,
    val until: Long = 0
) {
    val current: Boolean get() = currentRaw?.booleanOrNull ?: ((currentRaw?.intOrNull ?: 0) != 0)
}

@Serializable
data class ProvidersSnapshot(
    @SerialName("default_engine") val defaultEngine: String = "auto",
    @SerialName("enabled_cli_agents") val enabledCliAgents: List<String> = emptyList()
)

@Serializable
data class UsageSummary(
    @SerialName("total_tokens") val totalTokens: Long = 0,
    @SerialName("total_cost_usd") val totalCostUSD: Double = 0.0
)

@Serializable
data class PairCodeResponse(
    val code: String = "",
    @SerialName("app_pair_uri") val appPairURI: String = ""
)

data class GalleryImageItem(
    val id: String,
    val title: String,
    val path: String,
    val subtitle: String = ""
)

// MARK: - Text Helpers

object TextClean {
    const val MAX_ATTACHMENTS = 12

    private val autoPlaceholders = setOf(
        "结合附带文件与图片补充处理",
        "结合附带文件与图片继续处理",
        "结合附带图片补充处理",
        "结合附带图片继续处理",
        "分析所附文件与图片内容并给出结论",
        "分析所附图片内容并给出结论",
        "请分析附带图片"
    )

    private val refSeparatorRegex = Regex("""\n\n---\n(?:延续参考对话|延续参考任务)：""")
    private val hrRegex = Regex("""^[-*_]{3,}$""")
    private val tableSepRegex = Regex("""^\|?[\s:|-]+\|?$""")
    private val mdImageRegex = Regex("""!\[([^\]]*)\]\([^)]*\)""")
    private val mdLinkRegex = Regex("""\[([^\]]+)\]\([^)]*\)""")
    private val mdTruncLinkRegex = Regex("""\[([^\]]+)\]\([^)]*$""")
    private val headingRegex = Regex("""^#{1,6}\s+""")
    private val quoteRegex = Regex("""^>+\s*""")
    private val bulletRegex = Regex("""^[-*+]\s+""")
    private val inlineFormatRegex = Regex("""[*_`~\[\]]+""")
    private val multiSpaceRegex = Regex("""\s+""")

    fun cleanUserDisplayText(raw: String, hasAttachments: Boolean): String {
        val m = refSeparatorRegex.find(raw)
        val trimmed = (if (m != null) raw.substring(0, m.range.first) else raw).trim()
        if (hasAttachments && trimmed in autoPlaceholders) return ""
        return trimmed
    }

    fun markdownPreview(raw: String, maxLength: Int = 120): String {
        val cleaned = mutableListOf<String>()
        var inCode = false
        for (rawLine in raw.lines()) {
            val trimmed = rawLine.trim()
            if (trimmed.startsWith("```")) {
                inCode = !inCode
                continue
            }
            if (inCode || trimmed.isEmpty()) continue
            if (hrRegex.matches(trimmed)) continue
            if (trimmed.contains('-') && tableSepRegex.matches(trimmed)) continue

            var line = trimmed
            line = mdImageRegex.replace(line, "$1")
            line = mdLinkRegex.replace(line, "$1")
            line = mdTruncLinkRegex.replace(line, "$1")
            line = headingRegex.replace(line, "")
            line = quoteRegex.replace(line, "")
            line = bulletRegex.replace(line, "")
            line = line.replace("|", " ")
            line = inlineFormatRegex.replace(line, "")
            line = multiSpaceRegex.replace(line, " ").trim()
            if (line.isNotEmpty()) cleaned += line
        }
        val joined = multiSpaceRegex.replace(cleaned.joinToString(" "), " ").trim()
        return if (joined.length <= maxLength) joined else joined.take(maxLength - 1) + "…"
    }

    fun relativeTime(unixSeconds: Long): String {
        if (unixSeconds <= 0) return ""
        val nowSec = System.currentTimeMillis() / 1000L
        val delta = (nowSec - unixSeconds).coerceAtLeast(0)
        return when {
            delta < 45 -> "刚刚"
            delta < 3600 -> "${delta / 60} 分钟前"
            delta < 86400 -> "${delta / 3600} 小时前"
            delta < 7 * 86400 -> "${delta / 86400} 天前"
            else -> SimpleDateFormat("M月d日", Locale.CHINA).format(Date(unixSeconds * 1000L))
        }
    }

    fun agentDisplayName(raw: String): String = when (raw.lowercase(Locale.ROOT)) {
        "", "auto" -> "自动调度"
        "chat" -> "对话助手"
        "antigravity" -> "Antigravity"
        "codex" -> "Codex"
        "claude" -> "Claude Code"
        "local" -> "本机归档"
        "deepseek" -> "DeepSeek"
        "gemini_cli" -> "Gemini CLI"
        else -> when {
            raw.startsWith("cli:") -> raw.removePrefix("cli:").replaceFirstChar { it.uppercase() }
            raw.startsWith("model:") -> raw.removePrefix("model:")
            else -> raw
        }
    }
}
