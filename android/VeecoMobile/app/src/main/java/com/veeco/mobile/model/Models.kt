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
import kotlinx.serialization.json.jsonPrimitive
import java.net.URI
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
    @SerialName("relay") RELAY("Veeco 云中继"),
    @SerialName("cloudflare") CLOUDFLARE("远程 HTTPS"),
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
    val hostId: String = "",
    val hostname: String = "Veeco Mac",
    val lanURL: String = "",
    val tailscaleURL: String = "",
    val certSHA256: String = "",
    val preference: EndpointPreference = EndpointPreference.AUTO
) {
    val stableId: String
        get() {
            val clean = hostId.trim()
            if (clean.isNotEmpty()) return clean
            val fp = normalizedFingerprint
            if (fp.length >= 16) return "fp_${fp.take(24)}"
            val raw = "${lanURL.lowercase(Locale.ROOT)}|${tailscaleURL.lowercase(Locale.ROOT)}|${hostname.lowercase(Locale.ROOT)}"
            val sanitized = raw.map { if (it.isLetterOrDigit()) it else '_' }.joinToString("")
                .replace(Regex("_+"), "_")
                .trim('_')
            return sanitized.ifEmpty { "host_default" }.take(48)
        }

    val displayHostname: String get() = RelayEndpoint.regionForHost(hostname) ?: hostname

    val hasAnyEndpoint: Boolean
        get() = lanURL.trim().isNotEmpty() || tailscaleURL.trim().isNotEmpty()

    val normalizedFingerprint: String
        get() = certSHA256.lowercase(Locale.ROOT).filter { it in '0'..'9' || it in 'a'..'f' }

    val remoteChannelKind: ActiveChannel
        get() {
            val uri = runCatching { Uri.parse(tailscaleURL) }.getOrNull()
            val host = uri?.host?.lowercase(Locale.ROOT).orEmpty()
            return when {
                host.endsWith(".ts.net") -> ActiveChannel.TAILSCALE
                RelayEndpoint.isRelay(tailscaleURL) -> ActiveChannel.RELAY
                else -> ActiveChannel.CLOUDFLARE
            }
        }
}

data class CrossHostAttentionItem(
    val hostId: String,
    val hostName: String,
    val kind: String,
    val itemId: String,
    val title: String,
    val subtitle: String,
    val badge: String,
    val updatedAt: Long
) {
    val id: String get() = "$hostId:$kind:$itemId"
}

object RelayEndpoint {
    const val ADDRESS_HELP =
        "云中继地址缺少有效节点。请在 Mac「连接手机端」选择「Veeco App」，复制完整链接后重新绑定。"

    private val nodePathRegex = Regex("^/t/[A-Za-z0-9_-]{16,64}/?$")

    private val regions = mapOf("m.veeco.dev" to "US", "veeco-test.oneday.xin" to "CN")

    fun regionForHost(host: String?): String? =
        host?.lowercase(Locale.ROOT)?.trimEnd('.')?.let { regions[it] }

    fun region(base: String): String? = regionForHost(runCatching { URI(base.trim()).host }.getOrNull())

    fun displayError(message: String): String {
        val region = regions.entries.firstOrNull { message.contains(it.key, ignoreCase = true) }?.value
            ?: return message
        return "云中继 $region 连接失败，请检查网络后重试。"
    }

    fun isRelay(base: String): Boolean {
        val trimmed = base.trim()
        if (trimmed.isEmpty()) return false
        val uri = runCatching { URI(trimmed) }.getOrNull() ?: return false
        val path = uri.rawPath.orEmpty()
        return regionForHost(uri.host) != null || path.contains("/t/")
    }

    // Both official regions require a node path. Self-hosted proxies can add prefixes.
    fun isInvalid(raw: String): Boolean {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return false
        val uri = runCatching { URI(trimmed) }.getOrNull()
            ?: return regions.keys.any { trimmed.contains(it, ignoreCase = true) }
        if (regionForHost(uri.host) == null) return false
        val scheme = uri.scheme?.lowercase(Locale.ROOT)
        if (scheme != "https") return true
        if (uri.rawUserInfo != null || uri.rawQuery != null || uri.rawFragment != null) return true
        val path = uri.rawPath.orEmpty()
        return !nodePathRegex.matches(path)
    }
}

enum class EndpointHealth(val failurePriority: Int) {
    READY(-1),
    INVALID_RELAY(3),
    OFFLINE(2),
    TIMED_OUT(1),
    UNAVAILABLE(0);

    companion object {
        fun classify(status: Int, body: String): EndpointHealth {
            val obj = runCatching { VeecoJson.parseToJsonElement(body).jsonObject }.getOrNull()
                ?: return UNAVAILABLE
            val offline = (obj["offline"] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull == true
            if (status == 503 && offline) return OFFLINE
            if (status !in 200..299) return UNAVAILABLE
            val service = (obj["service"] as? JsonPrimitive)?.contentOrNull
            if (service == "veeco-relay") return INVALID_RELAY
            val ok = (obj["ok"] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull == true
            return if (ok) READY else UNAVAILABLE
        }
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

            // 2. Web pairing URL: https://<ip>:8766/#pair=<code> or https://m.veeco.dev/t/<node_id>/#pair=<code>
            val uri = runCatching { Uri.parse(trimmed) }.getOrNull() ?: return null
            val scheme = uri.scheme?.lowercase(Locale.ROOT)
            val host = uri.host
            if ((scheme == "https" || scheme == "http") && !host.isNullOrBlank()) {
                val withoutFragment = trimmed.substringBefore('#').trimEnd('/')
                val base = if (RelayEndpoint.isInvalid(withoutFragment)) {
                    withoutFragment
                } else {
                    val portPart = if (uri.port > 0) ":${uri.port}" else ""
                    val pathPart = uri.path.orEmpty().trimEnd('/')
                    normalizeBaseURL("$scheme://$host$portPart$pathPart")
                }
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
    @SerialName("line_last_exec") val lineLastExec: Map<String, LineLastExec> = emptyMap(),
    @SerialName("usage_summary") val usageSummary: UsageSummary? = null,
    @SerialName("bot_group") val botGroup: BotGroupState? = null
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
    val kind: String = "",
    val domain: String = "",
    val prompt: String = "",
    val question: String = "",
    val context: String = "",
    @SerialName("options") val optionsRaw: JsonArray? = null,
    val created: Long = 0
) {
    val effectivePrompt: String get() = prompt.ifBlank { question }
    val options: List<String>
        get() = optionsRaw?.mapNotNull { elem ->
            when (elem) {
                is JsonPrimitive -> elem.contentOrNull?.takeIf { it.isNotBlank() }
                is JsonObject -> {
                    val lbl = elem["label"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                        ?: elem["title"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                        ?: elem["value"]?.let { (it as? JsonPrimitive)?.contentOrNull }
                    lbl?.takeIf { it.isNotBlank() }
                }
                else -> null
            }
        } ?: emptyList()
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
    @SerialName("run_started_at") val runStartedAt: Long = 0,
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
    @SerialName("model_params") val modelParams: ModelParams? = null,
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
    val isRunning: Boolean get() = status in setOf("queued", "running", "publishing", "remote")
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
    val size: Long = 0,
    val url: String = "",
    @SerialName("poster_url") val posterUrl: String = "",
    val duration: Double? = null,
    val width: Int? = null,
    val height: Int? = null
) {
    val isVideo: Boolean
        get() {
            val k = kind.lowercase(Locale.ROOT)
            val m = mime.lowercase(Locale.ROOT)
            val ext = filename.substringAfterLast('.', "").lowercase(Locale.ROOT)
            return k == "video" || m.startsWith("video/") || ext in setOf("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp", "ts", "flv")
        }

    val isImage: Boolean
        get() = !isVideo && (kind.lowercase(Locale.ROOT) == "image" || mime.lowercase(Locale.ROOT).startsWith("image/"))

    val resolvedPath: String
        get() = url.ifBlank { "/api/office/upload/$id" }

    val posterPath: String
        get() = posterUrl.ifBlank { if (isVideo) "$resolvedPath?poster=1" else "" }

    val formattedDuration: String
        get() {
            val sec = duration ?: return ""
            if (!sec.isFinite() || sec < 0) return ""
            val total = kotlin.math.round(sec).toInt()
            val h = total / 3600
            val m = (total % 3600) / 60
            val s = total % 60
            return if (h > 0) String.format(Locale.US, "%d:%02d:%02d", h, m, s)
            else String.format(Locale.US, "%d:%02d", m, s)
        }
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
    @SerialName("model_params") val modelParams: ModelParams? = null,
    val created: Long = 0,
    val updated: Long = 0,
    @SerialName("run_started_at") val runStartedAt: Long = 0,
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
    val isRunning: Boolean get() = status in setOf("queued", "running", "publishing", "remote")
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
data class BotGroupState(
    val members: List<BotGroupMember> = emptyList()
)

@Serializable
data class BotGroupMember(
    val id: String = "master",
    val name: String = "Veeco Bot",
    val role: String = "",
    val shape: String = "origami-v",
    val color: String = "neutral",
    val line: String = "",
    @SerialName("line_name") val lineName: String = "",
    @SerialName("is_master") val isMaster: Boolean = false,
    val status: String = "idle",
    @SerialName("status_label") val statusLabel: String = "",
    @SerialName("progress_text") val progressText: String = "",
    @SerialName("focus_title") val focusTitle: String = "",
    @SerialName("thread_id") val threadId: String = ""
) {
    val shortName: String
        get() {
            val clean = name.trim().ifBlank { if (isMaster || id == "master") "Veeco Bot" else "专职 Bot" }
            return if (clean.length <= 14) clean else clean.take(13) + "…"
        }

    val isBusyOrUrgent: Boolean
        get() = status.lowercase(Locale.ROOT) in setOf(
            "running", "working", "busy", "active",
            "waiting", "blocked", "urgent", "needs_decision", "pending"
        )

    val statusTone: SemanticTone
        get() = when (status.lowercase(Locale.ROOT)) {
            "running", "working", "busy", "active" -> SemanticTone.INFO
            "waiting", "urgent", "needs_decision", "pending" -> SemanticTone.WARN
            "blocked", "error", "failed" -> SemanticTone.DANGER
            "done", "ready" -> SemanticTone.OK
            else -> SemanticTone.NEUTRAL
        }

    val effectiveStatusLabel: String
        get() = statusLabel.ifBlank {
            when (status.lowercase(Locale.ROOT)) {
                "running", "working", "busy", "active" -> "推进中"
                "waiting", "urgent", "needs_decision", "pending" -> "待拍板"
                "blocked" -> "需介入"
                else -> if (isMaster || id == "master") "全局待命" else "待命"
            }
        }

    companion object {
        val DEFAULT_MASTER = BotGroupMember(
            id = "master",
            name = "Veeco Bot",
            role = "跨工作线全局调度",
            shape = "origami-v",
            color = "neutral",
            isMaster = true,
            status = "idle",
            statusLabel = "全局待命"
        )

        fun fromJsonObject(obj: JsonObject): BotGroupMember {
            fun str(vararg keys: String, default: String = ""): String {
                for (k in keys) {
                    val v = (obj[k] as? JsonPrimitive)?.contentOrNull?.trim()
                    if (!v.isNullOrEmpty() && v != "null") return v
                }
                return default
            }
            fun bool(vararg keys: String, default: Boolean = false): Boolean {
                for (k in keys) {
                    val p = obj[k] as? JsonPrimitive ?: continue
                    p.booleanOrNull?.let { return it }
                    p.intOrNull?.let { return it != 0 }
                    val c = p.contentOrNull?.trim()?.lowercase(Locale.ROOT)
                    if (c == "true" || c == "1") return true
                    if (c == "false" || c == "0") return false
                }
                return default
            }
            val rawId = str("id", "member_id", default = "master")
            val master = bool("is_master", "isMaster", default = rawId == "master")
            return BotGroupMember(
                id = rawId,
                name = str("name", "title", default = if (master) "Veeco Bot" else "专职 Bot"),
                role = str("role", "duty", "description", default = if (master) "跨工作线全局调度" else ""),
                shape = str("shape", "avatar_shape", default = if (master) "origami-v" else "closeup-fox"),
                color = str("color", "accent", default = if (master) "neutral" else "amber"),
                line = str("line", "line_id"),
                lineName = str("line_name", "lineName"),
                isMaster = master,
                status = str("status", default = "idle"),
                statusLabel = str("status_label", "statusLabel"),
                progressText = str("progress_text", "progressText"),
                focusTitle = str("focus_title", "focusTitle"),
                threadId = str("thread_id", "threadId")
            )
        }

        fun parseListFromJson(elem: JsonElement?): List<BotGroupMember> {
            if (elem == null) return emptyList()
            if (elem is JsonArray) {
                return elem.mapNotNull { (it as? JsonObject)?.let(::fromJsonObject) }
            }
            if (elem is JsonObject) {
                for (key in listOf("members", "items", "bots")) {
                    val arr = elem[key] as? JsonArray
                    if (arr != null) {
                        return arr.mapNotNull { (it as? JsonObject)?.let(::fromJsonObject) }
                    }
                }
                val nested = (elem["group"] as? JsonObject)?.get("members") as? JsonArray
                if (nested != null) {
                    return nested.mapNotNull { (it as? JsonObject)?.let(::fromJsonObject) }
                }
            }
            return emptyList()
        }
    }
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
            "goal_proposal" -> "专项"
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
    val title: String = "专项",
    val status: String = "active",
    val summary: String = "",
    val progress: Int = 0,
    @SerialName("total_tasks") val totalTasks: Int = 0,
    @SerialName("done_tasks") val doneTasks: Int = 0,
    val updated: Long = 0
) {
    val effectiveProgress: Int
        get() = when {
            progress > 0 -> progress.coerceIn(0, 100)
            totalTasks > 0 && doneTasks > 0 -> ((doneTasks * 100) / totalTasks).coerceIn(0, 100)
            status.lowercase(Locale.ROOT) in setOf("done", "completed", "achieved") -> 100
            else -> 0
        }

    val statusDisplayText: String
        get() = when (status.lowercase(Locale.ROOT)) {
            "planning", "draft" -> "方案共创中"
            "active", "running", "in_progress" -> "推进中"
            "done", "completed", "achieved" -> "已达成"
            "paused", "on_hold" -> "已暂停"
            "archived" -> "已归档"
            else -> status.ifBlank { "推进中" }
        }

    val statusTone: SemanticTone
        get() = when (status.lowercase(Locale.ROOT)) {
            "active", "running", "in_progress" -> SemanticTone.INFO
            "done", "completed", "achieved" -> SemanticTone.OK
            "paused", "on_hold" -> SemanticTone.WARN
            else -> SemanticTone.NEUTRAL
        }
}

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
data class ModelChoice(
    val id: String = "",
    val label: String = ""
) {
    val displayLabel: String get() = label.ifBlank { id }
}

@Serializable
data class ModelCapabilities(
    val model: Boolean = false,
    val efforts: List<String> = emptyList(),
    val speeds: List<String> = emptyList(),
    @SerialName("context_windows") val contextWindows: List<String> = emptyList()
)

@Serializable
data class AgentModelSpec(
    val id: String = "",
    val label: String = "",
    val kind: String = "cli",
    val enabled: Boolean = true,
    val model: String = "",
    @SerialName("local_default_model") val localDefaultModel: String = "",
    val effort: String = "",
    @SerialName("local_default_effort") val localDefaultEffort: String = "",
    val speed: String = "",
    @SerialName("local_default_speed") val localDefaultSpeed: String = "",
    @SerialName("context_window") val contextWindow: String = "",
    @SerialName("supports_model_select") val supportsModelSelect: Boolean = false,
    val capabilities: ModelCapabilities = ModelCapabilities(),
    val models: List<ModelChoice> = emptyList()
) {
    val effectiveDefaultModel: String
        get() = model.ifBlank { localDefaultModel }

    val effectiveDefaultEffort: String
        get() = effort.ifBlank { localDefaultEffort }

    val effectiveDefaultSpeed: String
        get() = speed.ifBlank { localDefaultSpeed }

    val hasSelectableOptions: Boolean
        get() = (supportsModelSelect && models.isNotEmpty()) ||
            capabilities.efforts.size > 1 ||
            capabilities.speeds.size > 1
}

@Serializable
data class ModelParams(
    val model: String = "",
    val effort: String = "",
    val speed: String = "",
    @SerialName("context_window") val contextWindow: String = ""
) {
    val isEmpty: Boolean
        get() = model.isBlank() && effort.isBlank() && speed.isBlank() && contextWindow.isBlank()

    fun toJsonObjectOrNull(): JsonObject? {
        val entries = buildMap<String, JsonElement> {
            if (model.isNotBlank()) put("model", JsonPrimitive(model.trim()))
            if (effort.isNotBlank()) put("effort", JsonPrimitive(effort.trim()))
            if (speed.isNotBlank()) put("speed", JsonPrimitive(speed.trim()))
            if (contextWindow.isNotBlank()) put("context_window", JsonPrimitive(contextWindow.trim()))
        }
        return if (entries.isEmpty()) null else JsonObject(entries)
    }
}

@Serializable
data class LineLastExec(
    val agent: String = "",
    @SerialName("exec_mode") val execMode: String = "",
    @SerialName("model_params") val modelParams: ModelParams? = null
)

@Serializable
data class ProvidersSnapshot(
    @SerialName("default_engine") val defaultEngine: String = "auto",
    @SerialName("default_engine_label") val defaultEngineLabel: String = "",
    @SerialName("enabled_cli_agents") val enabledCliAgents: List<String> = emptyList(),
    @SerialName("enabled_custom_agents") val enabledCustomAgents: List<String> = emptyList(),
    @SerialName("enabled_model_agents") val enabledModelAgents: List<String> = emptyList(),
    @SerialName("agent_order") val agentOrder: List<String> = emptyList(),
    @SerialName("agent_models") val agentModels: List<AgentModelSpec> = emptyList()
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
        "结合附带视频补充处理",
        "结合附带视频继续处理",
        "结合附带媒体与文件补充处理",
        "结合附带媒体与文件继续处理",
        "分析所附文件与图片内容并给出结论",
        "分析所附图片内容并给出结论",
        "分析所附视频内容并给出结论",
        "分析所附内容并给出结论",
        "请分析附带图片",
        "请分析附带视频",
        "请分析附带文件",
        "请分析附带内容"
    )

    fun defaultAttachmentPrompt(attachments: List<UploadedAttachment>, followup: Boolean = false): String {
        val hasVideo = attachments.any { it.isVideo }
        val hasImage = attachments.any { it.isImage }
        val hasOther = attachments.any { !it.isVideo && !it.isImage }
        return if (followup) {
            when {
                hasVideo && !hasImage && !hasOther -> "结合附带视频继续处理"
                hasImage && !hasVideo && !hasOther -> "结合附带图片继续处理"
                hasVideo || hasOther -> "结合附带媒体与文件继续处理"
                else -> "结合附带图片继续处理"
            }
        } else {
            when {
                hasVideo && !hasImage && !hasOther -> "请分析附带视频"
                hasImage && !hasVideo && !hasOther -> "请分析附带图片"
                hasVideo || hasOther -> "请分析附带内容"
                else -> "请分析附带图片"
            }
        }
    }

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

    fun agentDisplayName(raw: String, specLabel: String = ""): String = when (raw.lowercase(Locale.ROOT)) {
        "", "auto" -> "自动调度"
        "chat" -> "对话助手"
        "antigravity" -> "Antigravity"
        "codex" -> "Codex"
        "claude" -> "Claude Code"
        "local" -> "本机归档"
        "deepseek" -> "DeepSeek"
        "gemini_cli" -> "Gemini CLI"
        else -> when {
            specLabel.isNotBlank() -> specLabel
            raw.startsWith("cli:") -> raw.removePrefix("cli:").replaceFirstChar { it.uppercase() }
            raw.startsWith("model:") -> raw.removePrefix("model:")
            else -> raw
        }
    }

    fun effortDisplayName(raw: String): String = when (raw.trim().lowercase(Locale.ROOT)) {
        "none" -> "无推理"
        "minimal" -> "极简"
        "low" -> "低推理"
        "medium" -> "中推理"
        "high" -> "高推理"
        "xhigh" -> "超高推理"
        "max" -> "最高推理"
        else -> raw
    }

    fun speedDisplayName(raw: String): String = when (raw.trim().lowercase(Locale.ROOT)) {
        "fast" -> "Fast 快速"
        "standard" -> "标准"
        else -> raw
    }

    fun shortModelDisplayName(raw: String, maxLength: Int = 18): String {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return ""
        val clean = trimmed.substringAfterLast('/')
        return if (clean.length <= maxLength) clean else clean.take(maxLength - 1) + "…"
    }

    fun compactModelDisplayName(raw: String, label: String? = null, maxLength: Int = 16): String {
        val preferred = label?.trim().orEmpty()
        var s = if (preferred.isNotEmpty()) preferred else raw.trim().substringAfterLast('/')
        s = s.replace(Regex("""\s*\([^)]*\)\s*$"""), "")
            .replace(Regex("""-20\d{6}$"""), "")
            .replace(Regex("""-orchestrator-""", RegexOption.IGNORE_CASE), "-")
            .replace(Regex("""-preview$""", RegexOption.IGNORE_CASE), "")
            .replace(Regex("""-latest$""", RegexOption.IGNORE_CASE), "")
            .trim()
        if (s.isEmpty()) return "默认模型"
        return if (s.length <= maxLength || maxLength < 6) s else s.take(maxLength - 1) + "…"
    }

    fun compactAgentDisplayName(raw: String, label: String? = null): String {
        val low = raw.trim().lowercase(Locale.ROOT)
        return when (low) {
            "", "auto" -> "自动"
            "chat" -> "对话"
            "antigravity" -> "Antigravity"
            "codex" -> "Codex"
            "claude" -> "Claude"
            "gemini_cli" -> "Gemini"
            "deepseek" -> "DeepSeek"
            "local" -> "归档"
            else -> {
                var display = label?.trim().orEmpty().ifEmpty { agentDisplayName(raw) }
                if (display.length > 11) {
                    display = display.replace(Regex("""\s+(?:CLI|Code|Agent)$""", RegexOption.IGNORE_CASE), "").trim()
                }
                if (display.length > 12) display.take(11) + "…" else display.ifEmpty { "自动" }
            }
        }
    }
}
