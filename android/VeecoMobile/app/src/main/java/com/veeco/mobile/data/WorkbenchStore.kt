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
    val crossHostAttention: List<CrossHostAttentionItem> = emptyList(),
    val selectedLineID: String = "",
    val isRefreshing: Boolean = false,
    val hasLoadedOnce: Boolean = false,
    val lastError: String = "",
    val toast: ToastNotice? = null,
    val activeThreadID: String? = null,
    val activeThread: AgentThreadDetail? = null,
    val isLoadingThread: Boolean = false,
    val isSendingChat: Boolean = false,
    val botMembers: List<BotGroupMember> = listOf(BotGroupMember.DEFAULT_MASTER),
    val activeBotId: String = "master",
    val botThreads: Map<String, AgentThreadDetail> = emptyMap(),
    val isLoadingBotThread: Boolean = false
) {
    val activeBot: BotGroupMember
        get() = botMembers.firstOrNull { it.id == activeBotId }
            ?: botMembers.firstOrNull { it.isMaster || it.id == "master" }
            ?: BotGroupMember.DEFAULT_MASTER

    val activeBotThread: AgentThreadDetail?
        get() = botThreads[activeBot.id]

    // Empty means global. The first listed project is not an explicit selection.
    val botChatLine: String
        get() = activeBot.line.takeIf { !activeBot.isMaster && it.isNotBlank() } ?: selectedLineID

    val otherBotsHaveActiveOrUrgent: Boolean
        get() = botMembers.any { it.id != activeBot.id && it.isBusyOrUrgent }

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

    val scopedGoals: List<GoalItem>
        get() = state.goals.filter {
            selectedLineID.isEmpty() || it.line.isEmpty() || it.line == selectedLineID
        }

    val readyEnginesCount: Int
        get() {
            val p = state.providers
            val raw = if (p != null) {
                (p.enabledCliAgents + p.enabledCustomAgents + p.enabledModelAgents)
                    .map { it.trim() }
                    .filter { it.isNotEmpty() && it !in setOf("auto", "local", "chat") }
                    .distinct()
            } else {
                (state.terminal?.agents?.takeIf { it.isNotEmpty() } ?: state.agents)
                    .map { it.trim() }
                    .filter { it.isNotEmpty() && it !in setOf("auto", "local", "chat") }
                    .distinct()
            }
            return raw.size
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
    fun clear() { cache.evictAll() }
}

class WorkbenchStore(
    val connection: ConnectionManager,
    private val scope: CoroutineScope
) {
    val api: VeecoAPIClient get() = connection.activeAPIClient()

    private val _ui = MutableStateFlow(WorkbenchUiState())
    val ui: StateFlow<WorkbenchUiState> = _ui.asStateFlow()

    private var lastETag: String? = null
    private val pendingDeletedTaskIDs = mutableSetOf<String>()
    private var pollJob: Job? = null
    private var toastJob: Job? = null
    private var consecutiveRefreshFailures: Int = 0
    private var offlineRetryMs: Long = 5000L

    init {
        connection.onReadyForSync = { refresh(force = true) }
        connection.onHostSwitched = {
            lastETag = null
            consecutiveRefreshFailures = 0
            RemoteBitmapCache.clear()
            _ui.update {
                WorkbenchUiState(
                    crossHostAttention = it.crossHostAttention,
                    toast = it.toast
                )
            }
        }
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

    private fun normalizeBotMembers(raw: List<BotGroupMember>): List<BotGroupMember> {
        if (raw.isEmpty()) return listOf(BotGroupMember.DEFAULT_MASTER)
        val masters = raw.filter { it.isMaster || it.id == "master" }
        val specialists = raw.filterNot { it.isMaster || it.id == "master" }
        return if (masters.isNotEmpty()) {
            masters + specialists
        } else {
            listOf(BotGroupMember.DEFAULT_MASTER) + specialists
        }
    }

    private fun applyFetchedBotMembers(members: List<BotGroupMember>) {
        if (members.isEmpty()) return
        val normalized = normalizeBotMembers(members)
        _ui.update { cur ->
            val nextActive = if (normalized.any { it.id == cur.activeBotId }) {
                cur.activeBotId
            } else {
                normalized.first().id
            }
            cur.copy(botMembers = normalized, activeBotId = nextActive)
        }
    }

    private suspend fun refreshBotGroupNonFatal() {
        runCatching { api.fetchBotGroup() }.getOrNull()?.let { fetched ->
            applyFetchedBotMembers(fetched)
        }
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
                val filteredState = if (pendingDeletedTaskIDs.isEmpty()) {
                    res.state
                } else {
                    res.state.copy(tasks = res.state.tasks.filterNot { it.id in pendingDeletedTaskIDs })
                }
                _ui.update { it.copy(state = filteredState, hasLoadedOnce = true, lastError = "") }
                val inlineMembers = res.state.botGroup?.members.orEmpty()
                if (inlineMembers.isNotEmpty()) {
                    applyFetchedBotMembers(inlineMembers)
                } else {
                    refreshBotGroupNonFatal()
                }
                if (connection.state.value.savedHosts.size > 1) {
                    scope.launch {
                        val cross = runCatching { connection.pollOtherHostsAttention() }.getOrDefault(emptyList())
                        _ui.update { it.copy(crossHostAttention = cross) }
                    }
                } else if (_ui.value.crossHostAttention.isNotEmpty()) {
                    _ui.update { it.copy(crossHostAttention = emptyList()) }
                }
            } else if (res.notModified) {
                consecutiveRefreshFailures = 0
                _ui.update { it.copy(hasLoadedOnce = true, lastError = "") }
                if (force || _ui.value.botMembers.size <= 1) {
                    refreshBotGroupNonFatal()
                }
                if (connection.state.value.savedHosts.size > 1) {
                    scope.launch {
                        val cross = runCatching { connection.pollOtherHostsAttention() }.getOrDefault(emptyList())
                        _ui.update { it.copy(crossHostAttention = cross) }
                    }
                }
            }
        } catch (_: VeecoAPIException.Unauthorized) {
            _ui.update { it.copy(lastError = "会话已过期，请重新配对") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            android.util.Log.w("VeecoStore", "refresh failed: ${e.message}", e)
            _ui.update { it.copy(lastError = RelayEndpoint.displayError(e.message ?: "刷新失败")) }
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
        val text = if (isError) RelayEndpoint.displayError(message) else message
        _ui.update { it.copy(toast = ToastNotice(message = text, isError = isError)) }
        toastJob = scope.launch {
            delay(2600L)
            _ui.update { it.copy(toast = null) }
        }
    }

    suspend fun loadRemoteBitmap(path: String): Bitmap? {
        val hostPrefix = connection.state.value.activeHostId.ifBlank { "default" }
        val cacheKey = "$hostPrefix:$path"
        RemoteBitmapCache.get(cacheKey)?.let { return it }
        return withContext(Dispatchers.IO) {
            runCatching {
                val data = api.fetchAuthenticatedData(path)
                val bmp = BitmapFactory.decodeByteArray(data, 0, data.size)
                if (bmp != null) RemoteBitmapCache.put(cacheKey, bmp)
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

    suspend fun deleteTask(taskID: String): Boolean {
        if (!pendingDeletedTaskIDs.add(taskID)) return false
        val currentTasks = _ui.value.state.tasks
        val removedIdx = currentTasks.indexOfFirst { it.id == taskID }
        val removedTask = if (removedIdx >= 0) currentTasks[removedIdx] else null
        val wasRunning = removedTask?.isRunning == true
        if (removedIdx >= 0) {
            _ui.update { cur ->
                cur.copy(
                    state = cur.state.copy(tasks = cur.state.tasks.filterNot { it.id == taskID }),
                    activeChatTaskID = if (cur.activeChatTaskID == taskID) null else cur.activeChatTaskID
                )
            }
        }
        return runCatching { api.deleteItem("task", taskID) }
            .fold(
                onSuccess = {
                    pendingDeletedTaskIDs.remove(taskID)
                    lastETag = null
                    showToast(if (wasRunning) "已中止并删除任务" else "已删除任务")
                    scope.launch { refresh(force = true) }
                    true
                },
                onFailure = { err ->
                    pendingDeletedTaskIDs.remove(taskID)
                    if (removedTask != null) {
                        _ui.update { cur ->
                            if (cur.state.tasks.any { it.id == taskID }) {
                                cur
                            } else {
                                val next = cur.state.tasks.toMutableList()
                                val insertAt = removedIdx.coerceIn(0, next.size)
                                next.add(insertAt, removedTask)
                                cur.copy(state = cur.state.copy(tasks = next))
                            }
                        }
                    }
                    showToast(err.message ?: "删除失败", isError = true)
                    false
                }
            )
    }

    suspend fun togglePin(kind: String, id: String, currentlyPinned: Boolean) {
        val prevPinnedAt = if (kind == "task") _ui.value.state.tasks.firstOrNull { it.id == id }?.pinnedAt else null
        if (kind == "task" && prevPinnedAt != null) {
            val nextPinned = if (currentlyPinned) 0L else (System.currentTimeMillis() / 1000L)
            _ui.update { cur ->
                cur.copy(state = cur.state.copy(tasks = cur.state.tasks.map {
                    if (it.id == id) it.copy(pinnedAt = nextPinned) else it
                }))
            }
        }
        runCatching { api.togglePin(kind, id, !currentlyPinned) }
            .onSuccess {
                lastETag = null
                showToast(if (currentlyPinned) "已取消置顶" else "已置顶")
                scope.launch { refresh(force = true) }
            }
            .onFailure {
                if (kind == "task" && prevPinnedAt != null) {
                    _ui.update { cur ->
                        cur.copy(state = cur.state.copy(tasks = cur.state.tasks.map {
                            if (it.id == id) it.copy(pinnedAt = prevPinnedAt) else it
                        }))
                    }
                }
                showToast(it.message ?: "操作失败", isError = true)
            }
    }

    suspend fun toggleArchive(kind: String, id: String, currentlyArchived: Boolean) {
        val prevArchivedAt = if (kind == "task") _ui.value.state.tasks.firstOrNull { it.id == id }?.archivedAt else null
        if (kind == "task" && prevArchivedAt != null) {
            val nextArchived = if (currentlyArchived) 0L else (System.currentTimeMillis() / 1000L)
            _ui.update { cur ->
                cur.copy(state = cur.state.copy(tasks = cur.state.tasks.map {
                    if (it.id == id) it.copy(archivedAt = nextArchived) else it
                }))
            }
        }
        runCatching { api.toggleArchive(kind, id, !currentlyArchived) }
            .onSuccess {
                lastETag = null
                showToast(if (currentlyArchived) "已恢复到列表" else "已归档")
                scope.launch { refresh(force = true) }
            }
            .onFailure {
                if (kind == "task" && prevArchivedAt != null) {
                    _ui.update { cur ->
                        cur.copy(state = cur.state.copy(tasks = cur.state.tasks.map {
                            if (it.id == id) it.copy(archivedAt = prevArchivedAt) else it
                        }))
                    }
                }
                showToast(it.message ?: "操作失败", isError = true)
            }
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

    fun selectBotMember(id: String) {
        val cleanId = id.trim().ifBlank { "master" }
        _ui.update { it.copy(activeBotId = cleanId) }
        scope.launch { loadActiveBotThread() }
    }

    suspend fun loadActiveBotThread() {
        if (!connection.state.value.isConnectedAndPaired) return
        val botId = _ui.value.activeBot.id
        _ui.update { it.copy(isLoadingBotThread = true) }
        try {
            val detail = runCatching { api.fetchBotMemberThread(botId) }.getOrNull()
            if (detail != null) {
                _ui.update { cur -> cur.copy(botThreads = cur.botThreads + (botId to detail)) }
            }
        } finally {
            _ui.update { it.copy(isLoadingBotThread = false) }
        }
    }

    suspend fun resetActiveBotThread() {
        val botId = _ui.value.activeBot.id
        _ui.update { it.copy(isLoadingBotThread = true) }
        try {
            val res = runCatching { api.startNewBotMemberThread(botId) }
            val nextDetail = res.getOrNull()
            _ui.update { cur ->
                val updatedMap = if (nextDetail != null) {
                    cur.botThreads + (botId to nextDetail)
                } else {
                    cur.botThreads - botId
                }
                cur.copy(botThreads = updatedMap)
            }
            refreshBotGroupNonFatal()
            showToast("已开启新会话")
        } finally {
            _ui.update { it.copy(isLoadingBotThread = false) }
        }
    }

    suspend fun createSpecialistBot(
        name: String,
        role: String,
        line: String,
        shape: String = "closeup-fox",
        color: String = "amber"
    ): BotGroupMember? {
        val cleanName = name.trim()
        if (cleanName.isEmpty()) {
            showToast("请输入专职 Bot 名称", isError = true)
            return null
        }
        return runCatching {
            api.createBotGroupMember(
                name = cleanName,
                role = role.trim().ifBlank { "项目专职协作与执行" },
                line = line.ifBlank { _ui.value.defaultLineID },
                shape = shape,
                color = color
            )
        }.fold(
            onSuccess = { (created, members) ->
                val merged = when {
                    members.isNotEmpty() -> normalizeBotMembers(members)
                    created != null -> normalizeBotMembers(_ui.value.botMembers + created)
                    else -> _ui.value.botMembers
                }
                val targetId = created?.id ?: merged.lastOrNull()?.id ?: _ui.value.activeBotId
                _ui.update { it.copy(botMembers = merged, activeBotId = targetId) }
                loadActiveBotThread()
                showToast("已创建 ${created?.name ?: cleanName}")
                created ?: merged.firstOrNull { it.id == targetId }
            },
            onFailure = { err ->
                showToast(err.message ?: "创建专职 Bot 失败", isError = true)
                null
            }
        )
    }

    suspend fun sendBotMessage(
        text: String,
        agent: String = "auto",
        attachments: List<UploadedAttachment> = emptyList(),
        modelParams: ModelParams? = null
    ) {
        val trimmed = text.trim()
        if ((trimmed.isEmpty() && attachments.isEmpty()) || _ui.value.isSendingChat) return
        val current = _ui.value
        val bot = current.activeBot
        val botId = bot.id
        val effectiveLine = current.botChatLine
        val effectiveMsg = trimmed.ifEmpty { TextClean.defaultAttachmentPrompt(attachments) }
        val prevThread = current.botThreads[botId]
        val existingThreadId = prevThread?.id?.takeIf { it.isNotBlank() }
            ?: bot.threadId.takeIf { it.isNotBlank() }
        val optimistic = AgentMessage(role = "user", content = effectiveMsg, attachments = attachments)
        val optimisticThread = (prevThread ?: AgentThreadDetail(
            id = existingThreadId.orEmpty(),
            line = effectiveLine,
            title = bot.name
        )).copy(messages = prevThread?.messages.orEmpty() + optimistic)

        _ui.update { cur ->
            cur.copy(
                isSendingChat = true,
                botThreads = cur.botThreads + (botId to optimisticThread)
            )
        }
        try {
            val resp = api.sendAgentChat(
                threadId = existingThreadId,
                line = effectiveLine,
                message = trimmed, // The fallback is display-only, never a user instruction.
                agent = agent,
                createNew = existingThreadId == null,
                attachmentIDs = attachments.map { it.id },
                modelParams = modelParams,
                pageContext = "bot",
                botMemberId = botId
            )
            val finalThread = when {
                resp.thread != null -> resp.thread
                !resp.threadID.isNullOrBlank() -> runCatching { api.fetchThread(resp.threadID) }.getOrNull()
                else -> runCatching { api.fetchBotMemberThread(botId) }.getOrNull()
            }
            if (finalThread != null) {
                _ui.update { cur -> cur.copy(botThreads = cur.botThreads + (botId to finalThread)) }
            }
            if (resp.state != null) {
                lastETag = null
                _ui.update { it.copy(state = resp.state, hasLoadedOnce = true, lastError = "") }
                val inlineMembers = resp.state.botGroup?.members.orEmpty()
                if (inlineMembers.isNotEmpty()) {
                    applyFetchedBotMembers(inlineMembers)
                } else if (_ui.value.botMembers.size <= 1) {
                    refreshBotGroupNonFatal()
                }
            } else {
                refresh(force = true)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _ui.update { cur ->
                val reverted = if (prevThread != null) cur.botThreads + (botId to prevThread) else cur.botThreads - botId
                cur.copy(botThreads = reverted)
            }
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
                val botId = _ui.value.activeBot.id
                _ui.value.botThreads[botId]?.id?.takeIf { it.isNotBlank() }?.let { tid ->
                    runCatching { api.fetchThread(tid) }.getOrNull()?.let { th ->
                        _ui.update { cur -> cur.copy(botThreads = cur.botThreads + (botId to th)) }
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
                val botId = _ui.value.activeBot.id
                _ui.value.botThreads[botId]?.id?.takeIf { it.isNotBlank() }?.let { tid ->
                    runCatching { api.fetchThread(tid) }.getOrNull()?.let { th ->
                        _ui.update { cur -> cur.copy(botThreads = cur.botThreads + (botId to th)) }
                    }
                }
            }
            .onFailure { showToast(it.message ?: "操作失败", isError = true) }
    }
}
