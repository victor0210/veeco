package com.veeco.mobile.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.WebView
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.PlaylistAdd
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class FollowupExecMode(val label: String, val shortLabel: String, val icon: ImageVector) {
    TURBO("自动推进", "自动", Icons.Rounded.Bolt),
    PLAN("先规划确认", "先规划", Icons.Rounded.Checklist),
    SANDBOX("沙盒只读", "只读", Icons.Rounded.Shield)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TaskDetailScreen(
    taskID: String,
    embeddedInChat: Boolean,
    store: WorkbenchStore,
    onBack: () -> Unit,
    onOpenSessionSwitcher: (() -> Unit)? = null,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val keyboard = LocalSoftwareKeyboardController.current

    var detail by remember(taskID) { mutableStateOf<TaskDetail?>(null) }
    var isLoading by remember(taskID) { mutableStateOf(true) }
    var errorMessage by remember(taskID) { mutableStateOf("") }

    var liveStreamText by remember(taskID) { mutableStateOf("") }
    var liveStreamLine by remember(taskID) { mutableStateOf("") }
    var elapsedSeconds by remember(taskID) { mutableIntStateOf(0) }

    var followupText by remember(taskID) { mutableStateOf("") }
    var followupAgent by remember(taskID) { mutableStateOf("") }
    var followupModelParams by remember(taskID) { mutableStateOf(ModelParams()) }
    var followupExecMode by remember(taskID) { mutableStateOf(FollowupExecMode.TURBO) }
    var runningSteer by remember(taskID) { mutableStateOf(true) }
    var pendingAttachments by remember(taskID) { mutableStateOf<List<UploadedAttachment>>(emptyList()) }
    var isUploading by remember(taskID) { mutableStateOf(false) }
    var isSending by remember(taskID) { mutableStateOf(false) }
    var isStopping by remember(taskID) { mutableStateOf(false) }
    var isFocused by remember(taskID) { mutableStateOf(false) }

    var showArtifactsSheet by remember { mutableStateOf(false) }
    var showStepsSheet by remember { mutableStateOf(false) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var showModeMenu by remember { mutableStateOf(false) }
    var showDeleteConfirm by remember { mutableStateOf(false) }
    var previewArtifact by remember { mutableStateOf<ArtifactItem?>(null) }

    var questionReply by remember(taskID) { mutableStateOf("") }
    var planFeedback by remember(taskID) { mutableStateOf("") }

    suspend fun loadDetail() {
        runCatching { store.api.fetchTaskDetail(taskID) }
            .onSuccess { loaded ->
                detail = loaded
                errorMessage = ""
                if (followupAgent.isEmpty() && loaded.agent.isNotBlank()) {
                    followupAgent = loaded.agent
                }
                if (followupModelParams.isEmpty) {
                    val effAgent = followupAgent.ifBlank { loaded.agent }
                    followupModelParams = loaded.modelParams?.takeIf { !it.isEmpty }
                        ?: ui.defaultModelParams(effAgent, loaded.line)
                }
                val liveSec = when {
                    (loaded.liveActivity?.elapsedSeconds ?: 0) > 0 -> loaded.liveActivity!!.elapsedSeconds
                    loaded.isRunning && loaded.runStartedAt > 0 ->
                        ((System.currentTimeMillis() / 1000L) - loaded.runStartedAt).coerceAtLeast(0L).toInt()
                    else -> 0
                }
                if (liveSec > 0) elapsedSeconds = maxOf(elapsedSeconds, liveSec)
                else if (!loaded.isRunning) {
                    elapsedSeconds = 0
                    liveStreamText = ""
                    liveStreamLine = ""
                }
                if (liveStreamLine.isEmpty() && !loaded.liveActivity?.summary.isNullOrBlank()) {
                    liveStreamLine = loaded.liveActivity!!.summary
                }
            }
            .onFailure { errorMessage = it.message ?: "加载任务失败" }
        isLoading = false
    }

    LaunchedEffect(taskID) {
        isLoading = true
        loadDetail()
    }

    // Live SSE + elapsed ticker while running
    val isRunning = detail?.isRunning == true
    LaunchedEffect(taskID, isRunning) {
        if (!isRunning) return@LaunchedEffect
        val ticker = launch {
            while (true) {
                delay(1000L)
                elapsedSeconds++
            }
        }
        val sse = launch {
            runCatching {
                store.api.streamTask(taskID).collect { ev ->
                    val summary = ev.data["summary"] ?: ev.data["line"] ?: ev.data["status_line"]
                    if (!summary.isNullOrBlank()) liveStreamLine = summary
                    val delta = ev.data["delta"] ?: ev.data["text"] ?: ev.data["chunk"]
                    if (ev.event in setOf("delta", "chunk", "message", "output") && !delta.isNullOrBlank()) {
                        liveStreamText += delta
                    }
                    if (ev.event in setOf("done", "error", "status")) {
                        loadDetail()
                        store.refresh(force = false)
                    }
                }
            }
        }
        val fallbackPoll = launch {
            while (true) {
                delay(4000L)
                loadDetail()
            }
        }
        try {
            sse.join()
        } finally {
            ticker.cancel()
            fallbackPoll.cancel()
        }
    }

    val photoPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickMultipleVisualMedia(maxItems = TextClean.MAX_ATTACHMENTS)
    ) { uris: List<Uri> ->
        val cur = detail ?: return@rememberLauncherForActivityResult
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.launch {
            isUploading = true
            uploadPickedVisualMedia(
                context = context,
                store = store,
                line = cur.line,
                uris = uris,
                currentCount = pendingAttachments.size,
                prefix = "task"
            ) { att ->
                pendingAttachments = pendingAttachments + att
            }
            isUploading = false
        }
    }

    val canSend = followupText.trim().isNotEmpty() || pendingAttachments.isNotEmpty()

    fun submitFollowup(d: TaskDetail) {
        val text = followupText.trim()
        val atts = pendingAttachments
        if ((text.isEmpty() && atts.isEmpty()) || isSending) return
        val queuePrefixRegex = Regex("^/queue(?:\\s+([\\s\\S]*)|\\s*)$", RegexOption.IGNORE_CASE)
        val queueMatch = if (d.isRunning) queuePrefixRegex.matchEntire(text) else null
        val isExplicitQueue = queueMatch != null
        val queueBody = queueMatch?.groupValues?.getOrNull(1)?.trim() ?: text
        if (isExplicitQueue && queueBody.isEmpty() && atts.isEmpty()) {
            store.showToast("请在 /queue 后输入要排队接续的指令")
            return
        }
        val steerPrefixRegex = Regex("^/steer(?:\\s+([\\s\\S]*)|\\s*)$", RegexOption.IGNORE_CASE)
        val steerMatch = if (d.isRunning && !isExplicitQueue) steerPrefixRegex.matchEntire(text) else null
        val steerBody = steerMatch?.groupValues?.getOrNull(1)?.trim() ?: text
        followupText = ""
        pendingAttachments = emptyList()
        keyboard?.hide()
        scope.launch {
            isSending = true
            try {
                if (d.isRunning) {
                    val useQueue = (isExplicitQueue || !runningSteer) && atts.isEmpty()
                    if (useQueue) {
                        val effective = queueBody.ifEmpty { TextClean.defaultAttachmentPrompt(atts, followup = true) }
                        store.api.enqueueMessage(d.id, effective)
                        store.showToast("已加入排队续接")
                    } else {
                        val effective = steerBody.ifEmpty { TextClean.defaultAttachmentPrompt(atts, followup = true) }
                        store.api.supplementTask(d.id, d.revision, effective, atts.map { it.id }, interrupt = true)
                        store.showToast("已发送插话补充，正在生效")
                    }
                } else {
                    val effective = text.ifEmpty { TextClean.defaultAttachmentPrompt(atts, followup = true) }
                    val eng = followupAgent.ifBlank { d.agent }
                    store.api.followupTask(
                        id = d.id,
                        prompt = effective,
                        revision = d.revision,
                        agent = eng,
                        execMode = if (followupExecMode == FollowupExecMode.SANDBOX) "sandbox" else "full",
                        planMode = followupExecMode == FollowupExecMode.PLAN,
                        attachmentIDs = atts.map { it.id },
                        modelParams = followupModelParams
                    )
                    store.showToast("已发起新一轮跟进")
                }
                loadDetail()
                store.refresh(force = true)
            } catch (e: Exception) {
                followupText = text
                pendingAttachments = atts
                store.showToast(e.message ?: "发送失败", isError = true)
            } finally {
                isSending = false
            }
        }
    }

    val listState = rememberLazyListState()
    val cur = detail

    Scaffold(
        containerColor = c.background,
        topBar = {
            CenterAlignedTopAppBar(
                colors = TopAppBarDefaults.centerAlignedTopAppBarColors(containerColor = c.background),
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, "返回", tint = c.ink)
                    }
                },
                title = {
                    val titleText = cur?.title ?: "任务会话"
                    if (embeddedInChat && onOpenSessionSwitcher != null) {
                        Row(
                            modifier = Modifier
                                .clip(CircleShape)
                                .clickable(onClick = onOpenSessionSwitcher)
                                .padding(horizontal = 8.dp, vertical = 5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(3.dp)
                        ) {
                            Text(
                                titleText,
                                color = c.ink,
                                fontSize = 15.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.widthIn(max = 165.dp)
                            )
                            Icon(Icons.Rounded.KeyboardArrowDown, null, tint = c.secondaryInk, modifier = Modifier.size(16.dp))
                        }
                    } else {
                        Text(
                            titleText,
                            color = c.ink,
                            fontSize = 15.5.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.widthIn(max = 180.dp)
                        )
                    }
                },
                actions = {
                    if (cur != null && cur.artifacts.isNotEmpty()) {
                        Surface(
                            onClick = { keyboard?.hide(); showArtifactsSheet = true },
                            shape = CircleShape,
                            color = c.subtleFill,
                            modifier = Modifier.padding(end = 4.dp)
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Icon(Icons.Rounded.FolderOpen, "产物文件", tint = c.ink, modifier = Modifier.size(15.dp))
                                Text("${cur.artifacts.size}", color = c.ink, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                    if (cur != null) {
                        Box {
                            IconButton(onClick = { showMoreMenu = true }) {
                                Icon(Icons.Rounded.MoreHoriz, "更多操作", tint = c.ink)
                            }
                            DropdownMenu(expanded = showMoreMenu, onDismissRequest = { showMoreMenu = false }) {
                                if (cur.artifacts.isNotEmpty()) {
                                    DropdownMenuItem(
                                        text = { Text("产物文件 (${cur.artifacts.size})") },
                                        leadingIcon = { Icon(Icons.Rounded.FolderOpen, null) },
                                        onClick = { showMoreMenu = false; showArtifactsSheet = true }
                                    )
                                }
                                if (cur.steps.isNotEmpty()) {
                                    DropdownMenuItem(
                                        text = { Text("执行步骤与过程 (${cur.steps.size})") },
                                        leadingIcon = { Icon(Icons.Rounded.History, null) },
                                        onClick = { showMoreMenu = false; showStepsSheet = true }
                                    )
                                }
                                if (cur.isRunning) {
                                    DropdownMenuItem(
                                        text = { Text("停止执行") },
                                        leadingIcon = { Icon(Icons.Rounded.StopCircle, null) },
                                        onClick = {
                                            showMoreMenu = false
                                            scope.launch {
                                                isStopping = true
                                                runCatching { store.api.stopTask(cur.id, cur.revision) }
                                                    .onSuccess { store.showToast("已请求停止执行"); loadDetail(); store.refresh(force = true) }
                                                    .onFailure { store.showToast(it.message ?: "停止失败", isError = true) }
                                                isStopping = false
                                            }
                                        }
                                    )
                                } else if (cur.status in setOf("paused", "waiting", "blocked")) {
                                    DropdownMenuItem(
                                        text = { Text("恢复执行") },
                                        leadingIcon = { Icon(Icons.Rounded.PlayCircle, null) },
                                        onClick = {
                                            showMoreMenu = false
                                            scope.launch {
                                                runCatching { store.api.taskAction(cur.id, "resume", cur.revision) }
                                                    .onSuccess { store.showToast("已恢复执行"); loadDetail(); store.refresh(force = true) }
                                                    .onFailure { store.showToast(it.message ?: "操作失败", isError = true) }
                                            }
                                        }
                                    )
                                }
                                DropdownMenuItem(
                                    text = { Text(if (cur.pinnedAt > 0) "取消置顶" else "置顶任务") },
                                    leadingIcon = { Icon(Icons.Rounded.PushPin, null) },
                                    onClick = {
                                        showMoreMenu = false
                                        scope.launch { store.togglePin("task", cur.id, cur.pinnedAt > 0); loadDetail() }
                                    }
                                )
                                val deliveryBody = cur.delivery?.body.orEmpty()
                                if (deliveryBody.isNotBlank()) {
                                    DropdownMenuItem(
                                        text = { Text("复制交付正文") },
                                        leadingIcon = { Icon(Icons.Rounded.ContentCopy, null) },
                                        onClick = {
                                            showMoreMenu = false
                                            val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                            cm.setPrimaryClip(ClipData.newPlainText(cur.title, deliveryBody))
                                            store.showToast("已复制交付正文")
                                        }
                                    )
                                    DropdownMenuItem(
                                        text = { Text("分享交付内容") },
                                        leadingIcon = { Icon(Icons.Rounded.Share, null) },
                                        onClick = {
                                            showMoreMenu = false
                                            val intent = Intent(Intent.ACTION_SEND).apply {
                                                type = "text/plain"
                                                putExtra(Intent.EXTRA_SUBJECT, cur.title)
                                                putExtra(Intent.EXTRA_TEXT, deliveryBody)
                                            }
                                            context.startActivity(Intent.createChooser(intent, "分享交付内容"))
                                        }
                                    )
                                }
                                DropdownMenuItem(
                                    text = { Text(if (cur.archivedAt > 0) "恢复显示" else "归档任务") },
                                    leadingIcon = { Icon(Icons.Rounded.Archive, null) },
                                    onClick = {
                                        showMoreMenu = false
                                        scope.launch { store.toggleArchive("task", cur.id, cur.archivedAt > 0); loadDetail() }
                                    }
                                )
                                DropdownMenuItem(
                                    text = { Text("删除任务", color = c.danger) },
                                    leadingIcon = { Icon(Icons.Rounded.DeleteOutline, null, tint = c.danger) },
                                    onClick = { showMoreMenu = false; showDeleteConfirm = true }
                                )
                            }
                        }
                    }
                }
            )
        },
        bottomBar = {
            if (cur != null) {
                val activeAgent = followupAgent.ifBlank { cur.agent }
                val placeholder = when {
                    cur.isRunning && runningSteer -> "补充要求立即插话（支持图片/视频）…"
                    cur.isRunning -> "排队续接（本轮结束后自动继续）…"
                    else -> "继续追问、补充说明或附带图片/视频…"
                }
                VeecoComposerShell(isFocused = isFocused) {
                    ComposerAttachmentsStrip(
                        attachments = pendingAttachments,
                        isUploading = isUploading,
                        store = store,
                        onRemove = { rid -> pendingAttachments = pendingAttachments.filterNot { it.id == rid } },
                        onPreview = onOpenGallery
                    )

                    ComposerInputField(
                        value = followupText,
                        onValueChange = { followupText = it },
                        placeholder = placeholder,
                        hasAttachments = pendingAttachments.isNotEmpty() || isUploading,
                        onFocusChange = { isFocused = it }
                    )

                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp)
                            .padding(bottom = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.dp)
                    ) {
                        val slotsLeft = (TextClean.MAX_ATTACHMENTS - pendingAttachments.size).coerceAtLeast(0)
                        IconButton(
                            onClick = { photoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo)) },
                            enabled = slotsLeft > 0 && !isUploading,
                            modifier = Modifier.size(34.dp)
                        ) {
                            Icon(
                                Icons.Rounded.Add,
                                "附带图片或视频",
                                tint = if (slotsLeft > 0) c.secondaryInk else c.tertiaryInk,
                                modifier = Modifier.size(21.dp)
                            )
                        }

                        Row(
                            modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            if (cur.isRunning) {
                                ComposerRunningSegment(isSteer = runningSteer) { runningSteer = it }
                            } else {
                                ComposerEngineModelSelector(
                                    ui = ui,
                                    activeAgent = activeAgent,
                                    engines = ui.availableEngines.filter { it != "chat" && it != "local" },
                                    params = followupModelParams,
                                    onSelectAgent = { eng ->
                                        followupAgent = eng
                                        followupModelParams = ui.defaultModelParams(eng, cur.line)
                                    },
                                    onChangeParams = { followupModelParams = it },
                                    maxLabelWidth = 108.dp
                                )

                                ComposerInlineDivider()

                                Box {
                                    ComposerInlineSelector(
                                        icon = followupExecMode.icon,
                                        label = followupExecMode.shortLabel,
                                        highlighted = followupExecMode != FollowupExecMode.TURBO,
                                        onClick = { showModeMenu = true }
                                    )
                                    DropdownMenu(expanded = showModeMenu, onDismissRequest = { showModeMenu = false }) {
                                        FollowupExecMode.entries.forEach { m ->
                                            DropdownMenuItem(
                                                text = { Text(m.label) },
                                                leadingIcon = { Icon(if (followupExecMode == m) Icons.Rounded.Check else m.icon, null) },
                                                onClick = { followupExecMode = m; showModeMenu = false }
                                            )
                                        }
                                    }
                                }
                            }
                        }

                        if (isFocused) {
                            IconButton(onClick = { keyboard?.hide() }, modifier = Modifier.size(32.dp)) {
                                Icon(Icons.Rounded.KeyboardHide, "收起键盘", tint = c.secondaryInk, modifier = Modifier.size(18.dp))
                            }
                        }

                        if (cur.isRunning && !canSend) {
                            ComposerActionCircle(
                                isLoading = isStopping,
                                isStop = true,
                                onClick = {
                                    scope.launch {
                                        isStopping = true
                                        runCatching { store.api.stopTask(cur.id, cur.revision) }
                                            .onSuccess { store.showToast("已请求停止执行"); loadDetail(); store.refresh(force = true) }
                                            .onFailure { store.showToast(it.message ?: "停止失败", isError = true) }
                                        isStopping = false
                                    }
                                }
                            )
                        } else {
                            ComposerActionCircle(
                                isLoading = isSending,
                                canSend = canSend && !isUploading,
                                onClick = { submitFollowup(cur) }
                            )
                        }
                    }
                }
            }
        }
    ) { padding ->
        if (isLoading && cur == null) {
            Box(Modifier.fillMaxSize().padding(padding), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = c.ink, strokeWidth = 2.dp)
            }
        } else if (cur == null) {
            Column(
                Modifier.fillMaxSize().padding(padding).padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Text(errorMessage.ifBlank { "无法加载任务详情" }, color = c.secondaryInk)
                Spacer(Modifier.height(12.dp))
                SecondaryCapsuleButton("重试") { scope.launch { loadDetail() } }
            }
        } else {
            val allSessionImages = remember(cur) {
                buildList {
                    cur.attachments.filter { it.isImage }.forEach { add(GalleryImageItem(it.id, it.filename, it.resolvedPath)) }
                    cur.turns.flatMap { it.attachments }.filter { it.isImage }.forEach { add(GalleryImageItem(it.id, it.filename, it.resolvedPath)) }
                    cur.events.flatMap { it.attachments }.filter { it.isImage }.forEach { add(GalleryImageItem(it.id, it.filename, it.resolvedPath)) }
                }.distinctBy { it.id }
            }

            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize().padding(padding),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                // Header metadata strip
                item(key = "meta") {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        val tone = when {
                            cur.isRunning -> SemanticTone.INFO
                            cur.isPlanConfirm || cur.isQuestion -> SemanticTone.WARN
                            cur.status == "blocked" -> SemanticTone.DANGER
                            cur.isUnackedDelivery -> SemanticTone.OK
                            else -> SemanticTone.NEUTRAL
                        }
                        val statusLabel = when {
                            cur.isRunning -> "执行中"
                            cur.isPlanConfirm -> "待确认计划"
                            cur.isQuestion -> "待回复提问"
                            cur.status == "blocked" -> "需介入"
                            cur.isUnackedDelivery -> "待验收"
                            cur.status == "done" -> "已交付"
                            else -> cur.status
                        }
                        StatusPill(statusLabel, tone, showDot = true)
                        Text(ui.lineName(cur.line), color = c.secondaryInk, fontSize = 12.5.sp)
                        Text("·", color = c.tertiaryInk)
                        val metaModel = cur.modelParams?.model?.takeIf { it.isNotBlank() }?.let { " (${TextClean.shortModelDisplayName(it, 16)})" } ?: ""
                        Text(ui.agentDisplayName(cur.agent) + metaModel, color = c.secondaryInk, fontSize = 12.5.sp)
                    }
                }

                // Conversation turns (or initial body + delivery fallback)
                if (cur.turns.isNotEmpty()) {
                    items(cur.turns, key = { it.id }) { turn ->
                        TaskTurnRow(turn, store, allSessionImages, onOpenGallery)
                    }
                } else {
                    if (cur.body.isNotBlank() || cur.attachments.isNotEmpty()) {
                        item(key = "orig_body") {
                            TaskTurnRow(
                                TaskTurn(round = 1, role = "user", text = cur.body, at = cur.created, attachments = cur.attachments),
                                store,
                                allSessionImages,
                                onOpenGallery
                            )
                        }
                    }
                    val delBody = cur.delivery?.body.orEmpty()
                    if (delBody.isNotBlank()) {
                        item(key = "delivery_body") {
                            VeecoMarkdownText(markdown = delBody)
                        }
                    }
                }

                // Live running stream (minimalist Style D 2-line stream)
                if (cur.isRunning) {
                    item(key = "live_stream") {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                Box(modifier = Modifier.size(7.dp).clip(CircleShape).background(c.info))
                                Text(
                                    "${TextClean.agentDisplayName(cur.liveActivity?.agent?.ifBlank { cur.agent } ?: cur.agent)} 思考与执行中",
                                    color = c.ink,
                                    fontSize = 13.5.sp,
                                    fontWeight = FontWeight.SemiBold
                                )
                                if (elapsedSeconds > 0) {
                                    Text("${elapsedSeconds}s", color = c.tertiaryInk, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                                }
                            }
                            if (liveStreamLine.isNotBlank()) {
                                Text(
                                    liveStreamLine,
                                    color = c.secondaryInk,
                                    fontSize = 12.5.sp,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                            if (liveStreamText.isNotBlank()) {
                                VeecoMarkdownText(markdown = liveStreamText)
                            }
                        }
                    }
                }

                // Interactive Plan Confirm Card
                if (cur.isPlanConfirm && cur.plan != null) {
                    item(key = "plan_confirm") {
                        val plan = cur.plan
                        VeecoCard(borderColor = c.warn.copy(alpha = 0.4f)) {
                            StatusPill("待你确认执行计划", SemanticTone.WARN, showDot = true)
                            Spacer(Modifier.height(8.dp))
                            if (plan.summary.isNotBlank()) {
                                Text(plan.summary, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                Spacer(Modifier.height(6.dp))
                            }
                            if (plan.effectiveBody.isNotBlank()) {
                                VeecoMarkdownText(plan.effectiveBody)
                            } else {
                                plan.steps.forEachIndexed { idx, s ->
                                    Text("${idx + 1}. $s", color = c.ink, fontSize = 13.5.sp, modifier = Modifier.padding(vertical = 2.dp))
                                }
                            }
                            Spacer(Modifier.height(10.dp))
                            OutlinedTextField(
                                value = planFeedback,
                                onValueChange = { planFeedback = it },
                                placeholder = { Text("如需调整计划，可写修改意见（选填）") },
                                singleLine = true,
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth()
                            )
                            Spacer(Modifier.height(10.dp))
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                SecondaryCapsuleButton("退回修改") {
                                    scope.launch {
                                        runCatching { store.api.confirmPlan(cur.id, "revise", cur.revision, planFeedback) }
                                            .onSuccess { planFeedback = ""; store.showToast("已退回修订计划"); loadDetail(); store.refresh(force = true) }
                                            .onFailure { store.showToast(it.message ?: "操作失败", isError = true) }
                                    }
                                }
                                Spacer(Modifier.width(8.dp))
                                PrimaryCapsuleButton("批准并执行", Icons.Rounded.PlayArrow) {
                                    scope.launch {
                                        runCatching { store.api.confirmPlan(cur.id, "approve", cur.revision, planFeedback) }
                                            .onSuccess { planFeedback = ""; store.showToast("已批准计划开始执行"); loadDetail(); store.refresh(force = true) }
                                            .onFailure { store.showToast(it.message ?: "操作失败", isError = true) }
                                    }
                                }
                            }
                        }
                    }
                }

                // Interactive Agent Question Card
                if (cur.isQuestion && cur.pendingQuestion != null) {
                    item(key = "question_card") {
                        val q = cur.pendingQuestion
                        VeecoCard(borderColor = c.warn.copy(alpha = 0.4f)) {
                            StatusPill("Agent 需要你的确认", SemanticTone.WARN, showDot = true)
                            Spacer(Modifier.height(8.dp))
                            Text(q.effectivePrompt, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                            if (q.options.isNotEmpty()) {
                                Spacer(Modifier.height(8.dp))
                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    q.options.forEachIndexed { idx, opt ->
                                        SecondaryCapsuleButton(opt, modifier = Modifier.fillMaxWidth()) {
                                            scope.launch {
                                                runCatching { store.api.answerQuestion(cur.id, opt, idx, cur.revision) }
                                                    .onSuccess { store.showToast("已回复并继续执行"); loadDetail(); store.refresh(force = true) }
                                                    .onFailure { store.showToast(it.message ?: "回复失败", isError = true) }
                                            }
                                        }
                                    }
                                }
                            }
                            Spacer(Modifier.height(8.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                                OutlinedTextField(
                                    value = questionReply,
                                    onValueChange = { questionReply = it },
                                    placeholder = { Text("或直接输入自定义回复…") },
                                    singleLine = true,
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier.weight(1f)
                                )
                                PrimaryCapsuleButton("回复") {
                                    val ans = questionReply.trim()
                                    if (ans.isEmpty()) return@PrimaryCapsuleButton
                                    scope.launch {
                                        runCatching { store.api.answerQuestion(cur.id, ans, null, cur.revision) }
                                            .onSuccess { questionReply = ""; store.showToast("已回复"); loadDetail(); store.refresh(force = true) }
                                            .onFailure { store.showToast(it.message ?: "回复失败", isError = true) }
                                    }
                                }
                            }
                        }
                    }
                }

                // Delivery Ack Card (when unacked)
                if (cur.isUnackedDelivery) {
                    item(key = "ack_card") {
                        VeecoCard(borderColor = c.ok.copy(alpha = 0.35f)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text("交付已完成，请确认验收", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                    Text("验收后可随时在下方继续追问", color = c.secondaryInk, fontSize = 12.sp)
                                }
                                PrimaryCapsuleButton("验收通过", Icons.Rounded.Check) {
                                    scope.launch {
                                        runCatching { store.api.ackTask(cur.id, true) }
                                            .onSuccess { store.showToast("已验收通过"); loadDetail(); store.refresh(force = true) }
                                            .onFailure { store.showToast(it.message ?: "操作失败", isError = true) }
                                    }
                                }
                            }
                        }
                    }
                }

                // Queued messages strip
                if (cur.queuedMessages.isNotEmpty()) {
                    item(key = "queued_msgs") {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("排队待续接 (${cur.queuedMessages.size})", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                            cur.queuedMessages.forEach { qm ->
                                Surface(shape = RoundedCornerShape(10.dp), color = c.elevated) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(10.dp),
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                        verticalAlignment = Alignment.CenterVertically
                                    ) {
                                        Icon(Icons.AutoMirrored.Rounded.PlaylistAdd, null, tint = c.secondaryInk, modifier = Modifier.size(16.dp))
                                        Text(qm.text, color = c.ink, fontSize = 13.sp)
                                    }
                                }
                            }
                        }
                    }
                }

                item { Spacer(Modifier.height(8.dp)) }
            }
        }
    }

    // On-Demand Artifacts BottomSheet (3-column image grid + HTML prototypes + files)
    if (showArtifactsSheet && cur != null) {
        TaskArtifactsBottomSheet(
            artifacts = cur.artifacts,
            store = store,
            onOpenGallery = { items, id ->
                showArtifactsSheet = false
                onOpenGallery(items, id)
            },
            onOpenPreview = { art ->
                showArtifactsSheet = false
                previewArtifact = art
            },
            onDismiss = { showArtifactsSheet = false }
        )
    }

    // On-Demand Execution Steps BottomSheet
    if (showStepsSheet && cur != null) {
        ModalBottomSheet(onDismissRequest = { showStepsSheet = false }, containerColor = c.canvas) {
            Column(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                Text("执行步骤与过程 (${cur.steps.size})", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.heightIn(max = 460.dp)) {
                    items(cur.steps, key = { it.id }) { st ->
                        VeecoCard {
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                Text(st.phase.ifBlank { "阶段 ${st.stage}" }, color = c.ink, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                                Text(TextClean.agentDisplayName(st.agent), color = c.secondaryInk, fontSize = 12.sp)
                            }
                            if (st.output.isNotBlank()) {
                                Spacer(Modifier.height(6.dp))
                                Text(TextClean.markdownPreview(st.output, 220), color = c.secondaryInk, fontSize = 12.5.sp)
                            }
                        }
                    }
                }
            }
        }
    }

    // Document / HTML Artifact Preview Sheet
    previewArtifact?.let { art ->
        ArtifactDocumentPreviewSheet(artifact = art, store = store) { previewArtifact = null }
    }

    if (showDeleteConfirm && cur != null) {
        val isRunning = cur.status in setOf("queued", "running", "publishing")
        AlertDialog(
            onDismissRequest = { showDeleteConfirm = false },
            title = { Text("确认删除任务？") },
            text = {
                Text(
                    if (isRunning) {
                        "该任务正在执行，删除后将立即中止并从工作台移除，无法恢复。"
                    } else {
                        "删除后将从工作台移除该任务及其记录，无法恢复。"
                    }
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    showDeleteConfirm = false
                    onBack()
                    scope.launch { store.deleteTask(cur.id) }
                }) { Text(if (isRunning) "中止并删除" else "确认删除", color = c.danger) }
            },
            dismissButton = {
                TextButton(onClick = { showDeleteConfirm = false }) { Text("取消") }
            }
        )
    }
}

@Composable
private fun TaskTurnRow(
    turn: TaskTurn,
    store: WorkbenchStore,
    allImages: List<GalleryImageItem>,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    if (turn.role == "user") {
        val display = remember(turn.text, turn.attachments) {
            TextClean.cleanUserDisplayText(turn.text, turn.attachments.isNotEmpty())
        }
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.End,
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            if (turn.attachments.isNotEmpty()) {
                MessageAttachmentsView(turn.attachments, store, alignEnd = true, galleryImages = allImages, onOpenGallery = onOpenGallery)
            }
            if (display.isNotBlank()) {
                Surface(shape = RoundedCornerShape(18.dp), color = c.ink.copy(alpha = 0.08f)) {
                    Text(display, color = c.ink, fontSize = 15.sp, lineHeight = 22.sp, modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp))
                }
            }
            if (turn.at > 0) {
                Text(TextClean.relativeTime(turn.at), color = c.tertiaryInk, fontSize = 11.sp)
            }
        }
    } else {
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (turn.text.isNotBlank()) {
                VeecoMarkdownText(markdown = turn.text)
            }
            if (turn.attachments.isNotEmpty()) {
                MessageAttachmentsView(turn.attachments, store, alignEnd = false, galleryImages = allImages, onOpenGallery = onOpenGallery)
            }
            val meta = listOfNotNull(
                turn.agent.takeIf { it.isNotBlank() }?.let { TextClean.agentDisplayName(it) },
                if (turn.at > 0) TextClean.relativeTime(turn.at) else null
            ).joinToString(" · ")
            if (meta.isNotBlank()) {
                Text(meta, color = c.tertiaryInk, fontSize = 11.5.sp)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TaskArtifactsBottomSheet(
    artifacts: List<ArtifactItem>,
    store: WorkbenchStore,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit,
    onOpenPreview: (ArtifactItem) -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val htmls = remember(artifacts) { artifacts.filter { it.isHTML } }
    val images = remember(artifacts) { artifacts.filter { it.isImage } }
    val others = remember(artifacts) { artifacts.filter { !it.isHTML && !it.isImage } }
    val galleryItems = remember(images) {
        images.map { GalleryImageItem(it.id, it.name, it.resolvedRawUrl, it.formattedSize) }
    }

    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = c.canvas) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.75f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("产物文件 (${artifacts.size})", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onDismiss) { Text("完成", color = c.ink, fontWeight = FontWeight.SemiBold) }
            }

            if (htmls.isNotEmpty()) {
                Text("可交互原型", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                htmls.forEach { art ->
                    VeecoCard(onClick = { onOpenPreview(art) }) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Icon(Icons.Rounded.Code, null, tint = c.info)
                            Column(modifier = Modifier.weight(1f)) {
                                Text(art.name, color = c.ink, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                                Text(art.formattedSize, color = c.tertiaryInk, fontSize = 12.sp)
                            }
                            Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk)
                        }
                    }
                }
            }

            if (images.isNotEmpty()) {
                Text("图片与截图 (${images.size})", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    images.chunked(3).forEach { row ->
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            row.forEach { art ->
                                Column(
                                    modifier = Modifier
                                        .weight(1f)
                                        .clip(RoundedCornerShape(12.dp))
                                        .clickable { onOpenGallery(galleryItems, art.id) },
                                    verticalArrangement = Arrangement.spacedBy(4.dp)
                                ) {
                                    AuthenticatedRemoteImage(
                                        path = art.resolvedRawUrl,
                                        store = store,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .aspectRatio(1f)
                                            .clip(RoundedCornerShape(12.dp))
                                            .border(0.6.dp, c.separator, RoundedCornerShape(12.dp))
                                    )
                                    Text(art.name, color = c.secondaryInk, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                }
                            }
                            repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
            }

            if (others.isNotEmpty()) {
                Text("文档与数据", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                others.forEach { art ->
                    VeecoCard(onClick = { onOpenPreview(art) }) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Icon(Icons.Rounded.Description, null, tint = c.secondaryInk)
                            Column(modifier = Modifier.weight(1f)) {
                                Text(art.name, color = c.ink, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                                Text("${art.formattedSize} · ${art.mime}", color = c.tertiaryInk, fontSize = 11.5.sp)
                            }
                            Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk)
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ArtifactDocumentPreviewSheet(
    artifact: ArtifactItem,
    store: WorkbenchStore,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    var textContent by remember(artifact.id) { mutableStateOf<String?>(null) }
    var error by remember(artifact.id) { mutableStateOf("") }

    LaunchedEffect(artifact.id) {
        runCatching {
            if (artifact.isHTML) {
                store.api.fetchAuthenticatedData(artifact.resolvedRawUrl).decodeToString()
            } else {
                store.api.fetchArtifactPreview(artifact.id).content
            }
        }.onSuccess { textContent = it }
            .onFailure { error = it.message ?: "无法预览该文件" }
    }

    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = c.surface) {
        Column(modifier = Modifier.fillMaxWidth().fillMaxHeight(0.84f).padding(horizontal = 16.dp).padding(bottom = 16.dp)) {
            Row(modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(artifact.name, color = c.ink, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                TextButton(onClick = onDismiss) { Text("关闭", color = c.ink) }
            }
            when {
                error.isNotBlank() -> Text(error, color = c.danger, fontSize = 13.5.sp)
                textContent == null -> Box(Modifier.fillMaxWidth().height(200.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = c.ink, strokeWidth = 2.dp)
                }
                artifact.isHTML -> AndroidView(
                    factory = { ctx ->
                        WebView(ctx).apply {
                            settings.javaScriptEnabled = true
                            loadDataWithBaseURL(null, textContent!!, "text/html", "UTF-8", null)
                        }
                    },
                    modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(12.dp))
                )
                else -> Column(modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                    if (artifact.name.endsWith(".md", ignoreCase = true)) {
                        VeecoMarkdownText(textContent!!)
                    } else {
                        Text(textContent!!, color = c.ink, fontSize = 12.5.sp, fontFamily = FontFamily.Monospace, lineHeight = 18.sp)
                    }
                }
            }
        }
    }
}
