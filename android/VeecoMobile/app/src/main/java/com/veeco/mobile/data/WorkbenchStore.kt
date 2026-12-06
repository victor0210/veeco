package com.veeco.mobile.data

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import com.veeco.mobile.model.*
import com.veeco.mobile.net.VeecoAPIClient
import com.veeco.mobile.net.VeecoAPIException
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.util.Locale
import java.util.UUID

data class ToastNotice(
    val id: String = UUID.randomUUID().toString(),
    val message: String,
    val isError: Boolean = false
)

data class WorkbenchUiState(
    val state: WorkbenchState = WorkbenchState.EMPTY,
    val selectedLineID: String = "",
    val isRefreshing: Boolean = false,
    val hasLoadedOnce: Boolean = false,
    val lastError: String = "",
    val toast: ToastNotice? = null,
    val activeThreadID: String? = null,
    val activeThread: AgentThreadDetail? = null,
    val isLoadingThread: Boolean = false,
    val isSendingChat: Boolean = false
) {
    fun lineName(id: String): String {
        if (id.isEmpty()) return "全部项目"
        return state.lines.firstOrNull { it.id == id }?.name ?: if (id == "personal") "个人工作" else id
    }

    val defaultLineID: String
        get() = if (selectedLineID.isNotEmpty() && state.lines.any { it.id == selectedLineID }) {
            selectedLineID
        } else state.lines.firstOrNull()?.id ?: "personal"

    val scopedCandidates: List<CandidateItem>
        get() = state.candidates.filter { selectedLineID.isEmpty() || it.line == selectedLineID }

    val scopedTasks: List<TaskSummary>
        get() = state.tasks.filter { selectedLineID.isEmpty() || it.line == selectedLineID }

    val scopedWorkflowGates: List<WorkflowGateItem>
        get() = state.pendingWorkflowGates.filter { selectedLineID.isEmpty() || it.line.isEmpty() || it.line == selectedLineID }

    val scopedThreads: List<AgentThreadSummary>
        get() = state.agentThreads.filter {
            it.archivedAt == 0L && (selectedLineID.isEmpty() || it.line.isEmpty() || it.line == selectedLineID)
        }

    val decisionCount: Int
        get() = scopedCandidates.count { it.archivedAt == 0L } +
            scopedWorkflowGates.size +
            scopedTasks.count { it.needsDecision }

    val unackedDeliveryCount: Int
        get() = scopedTasks.count { it.isUnackedDelivery }

    val actionableTasksCount: Int
        get() = decisionCount + unackedDeliveryCount

    val recentActiveTasks: List<TaskSummary>
        get() = scopedTasks
            .filter { !it.isArchived }
            .sortedWith(compareByDescending<TaskSummary> { it.isPinned }.thenByDescending { it.sortTimestamp })

    val availableEngines: List<String>
        get() {
            val list = mutableListOf("auto")
            val order = state.providers?.agentOrder.orEmpty()
            val raw = state.providers?.let { p ->
                p.enabledCliAgents + p.enabledCustomAgents + p.enabledModelAgents
            }?.takeIf { it.isNotEmpty() }
                ?: state.terminal?.agents?.takeIf { it.isNotEmpty() }
                ?: state.agents
            for (a in order) {
                if (a !in list && a != "local" && a != "chat" && (a in raw || state.providers?.agentModels?.any { it.id == a && it.enabled } == true)) {
                    list += a
                }
            }
            for (a in raw) {
                if (a !in list && a != "local" && a != "chat") list += a
            }
            if (raw.isEmpty()) {
                for (fb in listOf("antigravity", "codex", "claude")) {
                    if (fb !in list) list += fb
                }
            }
            list += "local"
            list += "chat"
            return list
        }

    fun agentModelSpec(agent: String): AgentModelSpec? {
        val key = agent.trim().lowercase(Locale.ROOT)
        if (key.isEmpty() || key in setOf("auto", "local", "chat")) return null
        return state.providers?.agentModels?.firstOrNull { it.id.lowercase(Locale.ROOT) == key }
    }

    fun agentDisplayName(agent: String): String {
        val label = agentModelSpec(agent)?.label.orEmpty()
        return TextClean.agentDisplayName(agent, label)
    }

    fun defaultModelParams(agent: String, line: String): ModelParams {
        val spec = agentModelSpec(agent)
        val last = state.lineLastExec[line]
        val useLast = last != null && last.agent.equals(agent, ignoreCase = true)
        val lp = if (useLast) last?.modelParams else null
        val defaultModel = lp?.model?.takeIf { it.isNotBlank() } ?: spec?.effectiveDefaultModel.orEmpty()
        val defaultEffort = lp?.effort?.takeIf { it.isNotBlank() } ?: spec?.effectiveDefaultEffort.orEmpty()
        val defaultSpeed = lp?.speed?.takeIf { it.isNotBlank() } ?: spec?.effectiveDefaultSpeed.orEmpty()
        val defaultCtx = lp?.contextWindow?.takeIf { it.isNotBlank() } ?: spec?.contextWindow.orEmpty()
        return ModelParams(
            model = defaultModel,
            effort = defaultEffort,
            speed = defaultSpeed,
            contextWindow = defaultCtx
        )
    }

    fun effectiveModelLabel(agent: String, params: ModelParams): String {
        val spec = agentModelSpec(agent) ?: return ""
        val pickedModel = params.model.ifBlank { spec.effectiveDefaultModel }
        val choiceLabel = spec.models.firstOrNull { it.id == pickedModel }?.displayLabel
        val shortModel = TextClean.compactModelDisplayName(pickedModel, label = choiceLabel, maxLength = 16)
        val parts = mutableListOf<String>()
        if (shortModel.isNotBlank()) parts += shortModel
        val eff = params.effort.ifBlank { spec.effectiveDefaultEffort }
        if (eff.isNotBlank() && spec.capabilities.efforts.size > 1) {
            parts += TextClean.effortDisplayName(eff)
        }
        val spd = params.speed.ifBlank { spec.effectiveDefaultSpeed }
        if (spd == "fast" && spec.capabilities.speeds.size > 1) {
            parts += "Fast"
        }
        return if (parts.isEmpty()) "模型" else parts.joinToString("·")
    }
}

object RemoteBitmapCache {
    private val maxKb = (Runtime.getRuntime().maxMemory() / 1024L / 8L).toInt().coerceIn(8192, 65536)
    private val cache = object : LruCache<String, Bitmap>(maxKb) {
        override fun sizeOf(key: String, value: Bitmap): Int = (value.byteCount / 1024).coerceAtLeast(1)
    }

    fun get(key: String): Bitmap? = cache.get(key)
    fun put(key: String, bmp: Bitmap) { cache.put(key, bmp) }
}

class WorkbenchStore(
    val connection: ConnectionManager,
    private val scope: CoroutineScope
) {
    val api: VeecoAPIClient = connection.makeAPIClient()

    private val _ui = MutableStateFlow(WorkbenchUiState())
    val ui: StateFlow<WorkbenchUiState> = _ui.asStateFlow()

    private var lastETag: String? = null
    private var pollJob: Job? = null
    private var toastJob: Job? = null
    private var consecutiveRefreshFailures: Int = 0
    private var offlineRetryMs: Long = 5000L

    init {
        connection.onReadyForSync = { refresh(force = true) }
    }

    fun startPolling() {
        stopPolling()
        pollJob = scope.launch {
            while (isActive) {
                val connState = connection.state.value
                if (connState.isConnectedAndPaired) {
                    offlineRetryMs = 5000L
                    refresh(force = false)
                    val hasRunning = _ui.value.state.tasks.any { !it.isArchived && it.isRunning }
                    delay(if (hasRunning) 3000L else 12000L)
                } else if (connState.profile != null && !connState.requiresPairing && !connState.sessionToken.isNullOrBlank()) {
                    if (!connState.isProbing) {
                        connection.resolveEndpoint(forceReconnect = false)
                    }
                    val waitMs = if (connection.state.value.isConnectedAndPaired) 3000L else offlineRetryMs
                    if (!connection.state.value.isConnectedAndPaired) {
                        offlineRetryMs = (offlineRetryMs + 5000L).coerceAtMost(20000L)
                    } else {
                        offlineRetryMs = 5000L
                    }
                    delay(waitMs)
                } else {
                    delay(5000L)
                }
            }
        }
    }

    fun stopPolling() {
        pollJob?.cancel()
        pollJob = null
    }

    fun selectLine(id: String) {
        _ui.update { it.copy(selectedLineID = id) }
    }

    suspend fun refresh(force: Boolean = false) {
        if (!connection.state.value.isConnectedAndPaired) return
        if (force) lastETag = null
        _ui.update { it.copy(isRefreshing = true) }
        try {
            val res = api.fetchState(etag = lastETag)
            if (res.etag != null) lastETag = res.etag
            if (!res.notModified && res.state != null) {
                consecutiveRefreshFailures = 0
                _ui.update { it.copy(state = res.state, hasLoadedOnce = true, lastError = "") }
            } else if (res.notModified) {
                consecutiveRefreshFailures = 0
                _ui.update { it.copy(hasLoadedOnce = true, lastError = "") }
            }
        } catch (_: VeecoAPIException.Unauthorized) {
            _ui.update { it.copy(lastError = "会话已过期，请重新配对") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            android.util.Log.w("VeecoStore", "refresh failed: ${e.message}", e)
            _ui.update { it.copy(lastError = e.message ?: "刷新失败") }
            consecutiveRefreshFailures += 1
            val ch = connection.state.value.activeChannel
            val isLan = ch == ActiveChannel.LAN || ch == ActiveChannel.BONJOUR || ch == ActiveChannel.LOCAL
            if (isLan || consecutiveRefreshFailures >= 2) {
                consecutiveRefreshFailures = 0
                connection.handleTransportFailure()
            }
        } finally {
            _ui.update { it.copy(isRefreshing = false) }
        }
    }

    fun showToast(message: String, isError: Boolean = false) {
        toastJob?.cancel()
        _ui.update { it.copy(toast = ToastNotice(message = message, isError = isError)) }
        toastJob = scope.launch {
            delay(2600L)
            _ui.update { it.copy(toast = null) }
        }
    }

    suspend fun loadRemoteBitmap(path: String): Bitmap? {
        RemoteBitmapCache.get(path)?.let { return it }
        return withContext(Dispatchers.IO) {
            runCatching {
                val data = api.fetchAuthenticatedData(path)
                val bmp = BitmapFactory.decodeByteArray(data, 0, data.size)
                if (bmp != null) RemoteBitmapCache.put(path, bmp)
                bmp
            }.getOrNull()
        }
    }

    suspend fun confirmCandidate(cand: CandidateItem) {
        runCatching { api.confirmCandidate(cand.id, cand.version) }
            .onSuccess {
                showToast("已确认并开始执行")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun ignoreCandidate(cand: CandidateItem) {
        runCatching { api.ignoreCandidate(cand.id, cand.version) }
            .onSuccess {
                showToast("已忽略该待确认项")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun approveWorkflowGate(gate: WorkflowGateItem, comment: String = "") {
        runCatching { api.decideWorkflowGate(gate.runId, gate.revision, "approve", comment) }
            .onSuccess {
                showToast("已放行流程继续执行")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun rejectWorkflowGate(gate: WorkflowGateItem, comment: String = "手机端退回") {
        runCatching { api.decideWorkflowGate(gate.runId, gate.revision, "reject", comment) }
            .onSuccess {
                showToast("已驳回该审批节点")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun ackTask(task: TaskSummary) {
        runCatching { api.ackTask(task.id, true) }
            .onSuccess {
                showToast("已标记验收通过")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun togglePin(kind: String, id: String, currentlyPinned: Boolean) {
        runCatching { api.togglePin(kind, id, !currentlyPinned) }
            .onSuccess {
                showToast(if (currentlyPinned) "已取消置顶" else "已置顶")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun toggleArchive(kind: String, id: String, currentlyArchived: Boolean) {
        runCatching { api.toggleArchive(kind, id, !currentlyArchived) }
            .onSuccess {
                showToast(if (currentlyArchived) "已恢复到列表" else "已归档")
                refresh(force = true)
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }

    suspend fun loadThread(id: String) {
        _ui.update { it.copy(activeThreadID = id, isLoadingThread = true) }
        try {
            val detail = api.fetchThread(id)
            _ui.update { it.copy(activeThread = detail) }
        } catch (e: Exception) {
            showToast(e.message ?: "加载对话失败", isError = true)
        } finally {
            _ui.update { it.copy(isLoadingThread = false) }
        }
    }

    fun startNewThreadDraft() {
        _ui.update { it.copy(activeThreadID = null, activeThread = null) }
    }

    suspend fun sendChatMessage(
        text: String,
        line: String,
        agent: String,
        attachments: List<UploadedAttachment> = emptyList(),
        modelParams: ModelParams? = null
    ) {
        val trimmed = text.trim()
        if ((trimmed.isEmpty() && attachments.isEmpty()) || _ui.value.isSendingChat) return
        val effectiveMsg = trimmed.ifEmpty { TextClean.defaultAttachmentPrompt(attachments) }
        val prevThread = _ui.value.activeThread
        val currentThreadId = _ui.value.activeThreadID
        val optimistic = AgentMessage(role = "user", content = effectiveMsg, attachments = attachments)
        val defaultTitle = if (attachments.any { it.isVideo }) "视频对话" else "图片对话"
        val updatedThread = if (prevThread != null) {
            prevThread.copy(messages = prevThread.messages + optimistic)
        } else {
            AgentThreadDetail(
                id = currentThreadId.orEmpty(),
                line = line,
                title = trimmed.take(24).ifBlank { defaultTitle },
                messages = listOf(optimistic)
            )
        }
        _ui.update { it.copy(isSendingChat = true, activeThread = updatedThread) }
        try {
            val resp = api.sendAgentChat(
                threadId = currentThreadId,
                line = line,
                message = effectiveMsg,
                agent = agent,
                createNew = currentThreadId == null,
                attachmentIDs = attachments.map { it.id },
                modelParams = modelParams
            )
            if (resp.thread != null) {
                _ui.update { it.copy(activeThreadID = resp.thread.id, activeThread = resp.thread) }
            } else if (!resp.threadID.isNullOrBlank()) {
                val loaded = api.fetchThread(resp.threadID)
                _ui.update { it.copy(activeThreadID = resp.threadID, activeThread = loaded) }
            }
            if (resp.state != null) {
                lastETag = null
                _ui.update { it.copy(state = resp.state, hasLoadedOnce = true, lastError = "") }
            } else {
                refresh(force = true)
            }
        } catch (e: Exception) {
            _ui.update { it.copy(activeThread = prevThread) }
            showToast(e.message ?: "发送失败", isError = true)
        } finally {
            _ui.update { it.copy(isSendingChat = false) }
        }
    }

    suspend fun confirmProposal(id: String) {
        runCatching { api.confirmProposal(id) }
            .onSuccess { inlineState ->
                showToast("已确认并派工")
                if (inlineState != null) {
                    lastETag = null
                    _ui.update { it.copy(state = inlineState, hasLoadedOnce = true) }
                } else {
                    refresh(force = true)
                }
                _ui.value.activeThreadID?.let { tid ->
                    runCatching { api.fetchThread(tid) }.getOrNull()?.let { th ->
                        _ui.update { it.copy(activeThread = th) }
                    }
                }
            }
            .onFailure { showToast(it.message ?: "确认失败", isError = true) }
    }

    suspend fun dismissProposal(id: String) {
        runCatching { api.dismissProposal(id) }
            .onSuccess { inlineState ->
                showToast("已忽略提案")
                if (inlineState != null) {
                    lastETag = null
                    _ui.update { it.copy(state = inlineState, hasLoadedOnce = true) }
                } else {
                    refresh(force = true)
                }
                _ui.value.activeThreadID?.let { tid ->
                    runCatching { api.fetchThread(tid) }.getOrNull()?.let { th ->
                        _ui.update { it.copy(activeThread = th) }
                    }
                }
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }
}
