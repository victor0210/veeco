package com.veeco.mobile.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.material.icons.automirrored.rounded.HelpOutline
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

sealed interface ChatRoute {
    data object NewChat : ChatRoute
    data class Thread(val id: String) : ChatRoute
    data class Task(val id: String) : ChatRoute
}

enum class NewChatExecMode(val title: String, val shortTitle: String, val icon: ImageVector) {
    TURBO("自动推进", "自动", Icons.Rounded.Bolt),
    PLAN("先规划确认", "先规划", Icons.Rounded.Checklist),
    REVIEW("先存待确认", "待确认", Icons.Rounded.Inbox),
    SANDBOX("沙盒只读", "只读", Icons.Rounded.Shield)
}

// MARK: - Chat Hub Root (Zero Bottom Composer Stacking with NavigationBar)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatHubScreen(
    store: WorkbenchStore,
    onOpenRoute: (ChatRoute) -> Unit,
    onOpenComposeSheet: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val conn by store.connection.state.collectAsState()
    val scope = rememberCoroutineScope()
    var searchText by remember { mutableStateOf("") }
    var showLineMenu by remember { mutableStateOf(false) }

    fun matches(vararg fields: String): Boolean {
        val q = searchText.trim()
        if (q.isEmpty()) return true
        return fields.any { it.contains(q, ignoreCase = true) }
    }

    val runningTasks = remember(ui.scopedTasks, searchText) {
        ui.recentActiveTasks.filter {
            it.isRunning && matches(it.title, it.liveSummary, it.bodyExcerpt, ui.lineName(it.line))
        }
    }
    val recentTasks = remember(ui.scopedTasks, runningTasks, searchText) {
        val runIds = runningTasks.map { it.id }.toSet()
        ui.recentActiveTasks.filter {
            it.id !in runIds && matches(it.title, it.deliveryExcerpt, it.bodyExcerpt, ui.lineName(it.line))
        }
    }
    val threads = remember(ui.scopedThreads, searchText) {
        ui.scopedThreads
            .filter { matches(it.title, it.lastExcerpt, ui.lineName(it.line)) }
            .sortedWith(compareByDescending<AgentThreadSummary> { it.pinnedAt > 0 }.thenByDescending { maxOf(it.updated, it.created) })
    }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = { Text("对话", color = c.ink, fontWeight = FontWeight.Bold, fontSize = 22.sp) },
                navigationIcon = {
                    Box(modifier = Modifier.padding(start = 10.dp)) {
                        Surface(
                            onClick = { showLineMenu = true },
                            shape = CircleShape,
                            color = c.subtleFill
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp)
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(7.dp)
                                        .clip(CircleShape)
                                        .background(if (conn.activeChannel.isOnline) c.ok else c.warn)
                                )
                                Text(
                                    ui.lineName(ui.selectedLineID),
                                    color = c.ink,
                                    fontSize = 13.sp,
                                    fontWeight = FontWeight.Medium,
                                    maxLines = 1
                                )
                                Icon(Icons.Rounded.KeyboardArrowDown, null, tint = c.secondaryInk, modifier = Modifier.size(15.dp))
                            }
                        }
                        DropdownMenu(expanded = showLineMenu, onDismissRequest = { showLineMenu = false }) {
                            DropdownMenuItem(
                                text = { Text("全部项目") },
                                leadingIcon = {
                                    Icon(if (ui.selectedLineID.isEmpty()) Icons.Rounded.Check else Icons.Rounded.GridView, null)
                                },
                                onClick = {
                                    store.selectLine("")
                                    showLineMenu = false
                                }
                            )
                            ui.state.lines.forEach { org ->
                                DropdownMenuItem(
                                    text = { Text(org.name) },
                                    leadingIcon = {
                                        Icon(if (ui.selectedLineID == org.id) Icons.Rounded.Check else Icons.Rounded.Folder, null)
                                    },
                                    onClick = {
                                        store.selectLine(org.id)
                                        showLineMenu = false
                                    }
                                )
                            }
                        }
                    }
                },
                actions = {
                    IconButton(onClick = { scope.launch { store.refresh(force = true) } }) {
                        Icon(Icons.Rounded.Refresh, "刷新", tint = c.secondaryInk)
                    }
                    IconButton(onClick = { onOpenRoute(ChatRoute.NewChat) }) {
                        Icon(Icons.Rounded.EditNote, "开启新会话", tint = c.ink)
                    }
                }
            )
        }
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Compact Search Bar
            item(key = "search") {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = c.surface,
                    border = BorderStroke(0.75.dp, c.separator),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(Icons.Rounded.Search, null, tint = c.tertiaryInk, modifier = Modifier.size(18.dp))
                        Box(modifier = Modifier.weight(1f)) {
                            if (searchText.isEmpty()) {
                                Text("搜索任务会话或对话记录", color = c.tertiaryInk, fontSize = 14.sp)
                            }
                            androidx.compose.foundation.text.BasicTextField(
                                value = searchText,
                                onValueChange = { searchText = it },
                                singleLine = true,
                                textStyle = LocalTextStyle.current.copy(color = c.ink, fontSize = 14.sp),
                                cursorBrush = androidx.compose.ui.graphics.SolidColor(c.ink),
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                        if (searchText.isNotEmpty()) {
                            Icon(
                                Icons.Rounded.Cancel,
                                "清除",
                                tint = c.tertiaryInk,
                                modifier = Modifier.size(17.dp).clickable { searchText = "" }
                            )
                        }
                    }
                }
            }

            // Quick Start Row
            item(key = "quickstart") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Surface(
                        onClick = { onOpenRoute(ChatRoute.NewChat) },
                        shape = RoundedCornerShape(16.dp),
                        color = c.surface,
                        border = BorderStroke(0.75.dp, c.separator),
                        modifier = Modifier.weight(1f)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp)
                        ) {
                            VeecoBrandBadge(size = 38.dp, cornerRadius = 11.dp, iconSize = 21.dp)
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text("开启新会话", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                Text("输入需求、附图或直接派工", color = c.secondaryInk, fontSize = 12.sp, maxLines = 1)
                            }
                            Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk, modifier = Modifier.size(18.dp))
                        }
                    }

                    Surface(
                        onClick = onOpenComposeSheet,
                        shape = RoundedCornerShape(16.dp),
                        color = c.surface,
                        border = BorderStroke(0.75.dp, c.separator),
                        modifier = Modifier.width(64.dp).height(62.dp)
                    ) {
                        Column(
                            modifier = Modifier.fillMaxSize(),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center
                        ) {
                            Icon(Icons.Rounded.Tune, null, tint = c.ink, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.height(3.dp))
                            Text("表单", color = c.secondaryInk, fontSize = 11.sp, fontWeight = FontWeight.Medium)
                        }
                    }
                }
            }

            // Running Sessions
            if (runningTasks.isNotEmpty()) {
                item(key = "running_hdr") {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Box(modifier = Modifier.size(7.dp).clip(CircleShape).background(c.info))
                        Text("正在推进", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                        Text("${runningTasks.size}", color = c.tertiaryInk, fontSize = 12.sp)
                    }
                }
                item(key = "running_group") {
                    GroupedSessionCard {
                        runningTasks.forEachIndexed { idx, task ->
                            TaskHubRow(task = task, lineName = ui.lineName(task.line)) {
                                onOpenRoute(ChatRoute.Task(task.id))
                            }
                            if (idx < runningTasks.lastIndex) HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 56.dp))
                        }
                    }
                }
            }

            // Recent Task Sessions
            if (recentTasks.isNotEmpty()) {
                item(key = "recent_hdr") {
                    Text("最近任务会话", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                }
                item(key = "recent_group") {
                    GroupedSessionCard {
                        val shown = recentTasks.take(24)
                        shown.forEachIndexed { idx, task ->
                            TaskHubRow(task = task, lineName = ui.lineName(task.line)) {
                                onOpenRoute(ChatRoute.Task(task.id))
                            }
                            if (idx < shown.lastIndex) HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 56.dp))
                        }
                    }
                }
            }

            // Assistant Threads
            if (threads.isNotEmpty()) {
                item(key = "threads_hdr") {
                    Text("对话助手记录", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                }
                item(key = "threads_group") {
                    GroupedSessionCard {
                        val shown = threads.take(16)
                        shown.forEachIndexed { idx, th ->
                            ThreadHubRow(thread = th, lineName = ui.lineName(th.line)) {
                                onOpenRoute(ChatRoute.Thread(th.id))
                            }
                            if (idx < shown.lastIndex) HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 56.dp))
                        }
                    }
                }
            }

            if (runningTasks.isEmpty() && recentTasks.isEmpty() && threads.isEmpty()) {
                item(key = "empty") {
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 36.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Icon(Icons.Rounded.Forum, null, tint = c.tertiaryInk, modifier = Modifier.size(36.dp))
                        Text(
                            if (searchText.isEmpty()) "还没有会话记录" else "没有匹配的会话",
                            color = c.ink,
                            fontSize = 15.5.sp,
                            fontWeight = FontWeight.SemiBold
                        )
                        Text(
                            if (searchText.isEmpty()) "点击上方「开启新会话」，直接发需求给 Mac 工作台执行。" else "换个关键词或切换项目筛选再试试。",
                            color = c.secondaryInk,
                            fontSize = 13.sp,
                            textAlign = TextAlign.Center
                        )
                    }
                }
            }

            item { Spacer(Modifier.height(12.dp)) }
        }
    }
}

@Composable
private fun GroupedSessionCard(content: @Composable ColumnScope.() -> Unit) {
    val c = VeecoTheme.colors
    Surface(
        shape = RoundedCornerShape(16.dp),
        color = c.surface,
        border = BorderStroke(0.75.dp, c.separator),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth(), content = content)
    }
}

@Composable
private fun TaskHubRow(task: TaskSummary, lineName: String, onClick: () -> Unit) {
    val c = VeecoTheme.colors
    val toneColor = c.toneColor(task.statusTone)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.Top
    ) {
        Box(
            modifier = Modifier
                .padding(top = 2.dp)
                .size(32.dp)
                .clip(CircleShape)
                .background(c.toneBackground(task.statusTone)),
            contentAlignment = Alignment.Center
        ) {
            Icon(
                imageVector = taskStatusIcon(task),
                contentDescription = null,
                tint = toneColor,
                modifier = Modifier.size(16.dp)
            )
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.Top
            ) {
                Text(
                    task.title,
                    color = c.ink,
                    fontSize = 14.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                if (task.sortTimestamp > 0) {
                    Text(
                        TextClean.relativeTime(task.sortTimestamp),
                        color = c.tertiaryInk,
                        fontSize = 11.5.sp,
                        maxLines = 1
                    )
                }
            }
            val preview = if (task.isRunning && task.liveSummary.isNotBlank()) task.liveSummary else task.cleanDeliveryPreview
            if (preview.isNotBlank()) {
                Text(preview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Row(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    lineName,
                    color = c.secondaryInk,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier
                        .clip(CircleShape)
                        .background(c.subtleFill)
                        .padding(horizontal = 7.dp, vertical = 2.dp)
                )
                Text(
                    task.statusDisplayText,
                    color = if (task.isRunning || task.needsDecision || task.isUnackedDelivery) toneColor else c.secondaryInk,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.Medium
                )
                if (task.artifactsCount > 0) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                        Icon(Icons.Rounded.FolderOpen, null, tint = c.tertiaryInk, modifier = Modifier.size(12.dp))
                        Text("${task.artifactsCount}", color = c.tertiaryInk, fontSize = 11.5.sp)
                    }
                }
            }
        }
    }
}

@Composable
private fun ThreadHubRow(thread: AgentThreadSummary, lineName: String, onClick: () -> Unit) {
    val c = VeecoTheme.colors
    val ts = maxOf(thread.updated, thread.created)
    val preview = remember(thread.lastExcerpt) { TextClean.markdownPreview(thread.lastExcerpt, 90) }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.Top
    ) {
        Box(
            modifier = Modifier
                .padding(top = 2.dp)
                .size(32.dp)
                .clip(CircleShape)
                .background(c.subtleFill),
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Rounded.ChatBubbleOutline, null, tint = c.secondaryInk, modifier = Modifier.size(15.dp))
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    thread.title,
                    color = c.ink,
                    fontSize = 14.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                if (ts > 0) {
                    Text(TextClean.relativeTime(ts), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
            if (preview.isNotBlank()) {
                Text(preview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                if (thread.line.isNotBlank()) {
                    Text(
                        lineName,
                        color = c.secondaryInk,
                        fontSize = 11.sp,
                        modifier = Modifier.clip(CircleShape).background(c.subtleFill).padding(horizontal = 7.dp, vertical = 2.dp)
                    )
                }
                if (thread.msgCount > 0) {
                    Text("${thread.msgCount} 条消息", color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
    }
}

fun taskStatusIcon(task: TaskSummary): ImageVector = when {
    task.isRunning -> Icons.Rounded.Sync
    task.isPlanConfirm -> Icons.Rounded.Checklist
    task.isQuestion -> Icons.AutoMirrored.Rounded.HelpOutline
    task.isBlocked -> Icons.Rounded.ErrorOutline
    task.isUnackedDelivery -> Icons.Rounded.CheckCircleOutline
    task.status == "done" -> Icons.Rounded.TaskAlt
    else -> Icons.Rounded.Schedule
}

// MARK: - Full-Screen Pushed Conversation (New Chat / Assistant Thread — Zero Bottom TabBar)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatConversationScreen(
    threadID: String?,
    store: WorkbenchStore,
    onBack: () -> Unit,
    onSwitchRoute: (ChatRoute) -> Unit,
    onOpenSwitcher: () -> Unit,
    onOpenComposeSheet: () -> Unit,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val keyboard = LocalSoftwareKeyboardController.current

    var draftText by remember { mutableStateOf("") }
    var selectedAgent by remember { mutableStateOf("auto") }
    var modelParams by remember { mutableStateOf(ModelParams()) }
    var execMode by remember { mutableStateOf(NewChatExecMode.TURBO) }
    var chatLineID by remember { mutableStateOf("") }
    var pendingAttachments by remember { mutableStateOf<List<UploadedAttachment>>(emptyList()) }
    var isUploading by remember { mutableStateOf(false) }
    var isDispatching by remember { mutableStateOf(false) }
    var isFocused by remember { mutableStateOf(false) }

    var showLineMenu by remember { mutableStateOf(false) }
    var showModeMenu by remember { mutableStateOf(false) }

    val effectiveLineID = chatLineID.ifBlank { ui.defaultLineID }
    val isInExistingThread = threadID != null || ui.activeThreadID != null
    val canSend = draftText.trim().isNotEmpty() || pendingAttachments.isNotEmpty()

    LaunchedEffect(selectedAgent, effectiveLineID) {
        modelParams = ui.defaultModelParams(selectedAgent, effectiveLineID)
    }
    LaunchedEffect(ui.state.providers, ui.state.lineLastExec) {
        if (modelParams.isEmpty) {
            modelParams = ui.defaultModelParams(selectedAgent, effectiveLineID)
        }
    }

    LaunchedEffect(threadID) {
        if (threadID != null) {
            store.loadThread(threadID)
        } else {
            store.startNewThreadDraft()
        }
    }

    val photoPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickMultipleVisualMedia(maxItems = TextClean.MAX_ATTACHMENTS)
    ) { uris: List<Uri> ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.launch {
            isUploading = true
            uploadPickedVisualMedia(
                context = context,
                store = store,
                line = effectiveLineID,
                uris = uris,
                currentCount = pendingAttachments.size,
                prefix = "chat"
            ) { att ->
                pendingAttachments = pendingAttachments + att
            }
            isUploading = false
        }
    }

    fun sendDraft() {
        val trimmed = draftText.trim()
        val atts = pendingAttachments
        if ((trimmed.isEmpty() && atts.isEmpty()) || ui.isSendingChat || isDispatching) return
        draftText = ""
        pendingAttachments = emptyList()
        keyboard?.hide()

        val willDispatchTask = !isInExistingThread && selectedAgent != "chat"
        if (willDispatchTask) {
            scope.launch {
                isDispatching = true
                val body = trimmed.ifEmpty { TextClean.defaultAttachmentPrompt(atts) }
                val firstLine = trimmed.lineSequence().firstOrNull()?.trim('#', '*', '-', ' ').orEmpty()
                val title = when {
                    firstLine.length > 36 -> firstLine.take(35) + "…"
                    firstLine.isEmpty() -> if (atts.any { it.isVideo }) "视频交办任务" else "图片交办任务"
                    else -> firstLine
                }
                val runImmediately = execMode != NewChatExecMode.REVIEW
                runCatching {
                    store.api.submitTask(
                        line = effectiveLineID,
                        title = title,
                        bodyText = body,
                        agent = selectedAgent,
                        execMode = if (execMode == NewChatExecMode.SANDBOX) "sandbox" else "full",
                        planMode = execMode == NewChatExecMode.PLAN,
                        priority = 1,
                        runImmediately = runImmediately,
                        attachmentIDs = atts.map { it.id },
                        modelParams = modelParams
                    )
                }.onSuccess { newID ->
                    if (runImmediately && !newID.isNullOrBlank()) {
                        onSwitchRoute(ChatRoute.Task(newID))
                    } else {
                        store.showToast("已加入任务待处理清单")
                    }
                    store.refresh(force = true)
                }.onFailure {
                    draftText = trimmed
                    pendingAttachments = atts
                    store.showToast(it.message ?: "派工失败", isError = true)
                }
                isDispatching = false
            }
        } else {
            scope.launch {
                store.sendChatMessage(trimmed, effectiveLineID, selectedAgent, atts, modelParams)
            }
        }
    }

    val listState = rememberLazyListState()
    val messages = ui.activeThread?.messages.orEmpty()
    val navTitle = ui.activeThread?.title?.takeIf { it.isNotBlank() } ?: "新会话"

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) {
            runCatching { listState.animateScrollToItem(messages.lastIndex) }
        }
    }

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
                    Row(
                        modifier = Modifier
                            .clip(CircleShape)
                            .clickable(onClick = onOpenSwitcher)
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        Text(
                            navTitle,
                            color = c.ink,
                            fontSize = 16.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.widthIn(max = 180.dp)
                        )
                        Icon(Icons.Rounded.KeyboardArrowDown, null, tint = c.secondaryInk, modifier = Modifier.size(16.dp))
                    }
                },
                actions = {
                    IconButton(onClick = onOpenComposeSheet) {
                        Icon(Icons.Rounded.Tune, "表单交办", tint = c.ink)
                    }
                }
            )
        },
        bottomBar = {
            VeecoComposerShell(isFocused = isFocused) {
                ComposerAttachmentsStrip(
                    attachments = pendingAttachments,
                    isUploading = isUploading,
                    store = store,
                    onRemove = { rid -> pendingAttachments = pendingAttachments.filterNot { it.id == rid } },
                    onPreview = onOpenGallery
                )

                ComposerInputField(
                    value = draftText,
                    onValueChange = { draftText = it },
                    placeholder = if (selectedAgent == "chat") "向对话助手提问或起草提案…" else "输入需求、交办任务或附带图片/视频…",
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
                        onClick = {
                            photoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                        },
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
                        modifier = Modifier
                            .weight(1f)
                            .horizontalScroll(rememberScrollState()),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Box {
                            ComposerInlineSelector(
                                icon = Icons.Rounded.FolderOpen,
                                label = ui.lineName(effectiveLineID),
                                maxLabelWidth = 68.dp,
                                onClick = { showLineMenu = true }
                            )
                            DropdownMenu(expanded = showLineMenu, onDismissRequest = { showLineMenu = false }) {
                                ui.state.lines.forEach { org ->
                                    DropdownMenuItem(
                                        text = { Text(org.name) },
                                        leadingIcon = {
                                            Icon(if (effectiveLineID == org.id) Icons.Rounded.Check else Icons.Rounded.Folder, null)
                                        },
                                        onClick = { chatLineID = org.id; showLineMenu = false }
                                    )
                                }
                            }
                        }

                        ComposerInlineDivider()

                        ComposerEngineModelSelector(
                            ui = ui,
                            activeAgent = selectedAgent,
                            engines = ui.availableEngines,
                            params = modelParams,
                            onSelectAgent = { eng -> selectedAgent = eng },
                            onChangeParams = { modelParams = it },
                            maxLabelWidth = 88.dp
                        )

                        if (!isInExistingThread && selectedAgent != "chat") {
                            ComposerInlineDivider()
                            Box {
                                ComposerInlineSelector(
                                    icon = execMode.icon,
                                    label = execMode.shortTitle,
                                    highlighted = execMode != NewChatExecMode.TURBO,
                                    onClick = { showModeMenu = true }
                                )
                                DropdownMenu(expanded = showModeMenu, onDismissRequest = { showModeMenu = false }) {
                                    NewChatExecMode.entries.forEach { m ->
                                        DropdownMenuItem(
                                            text = { Text(m.title) },
                                            leadingIcon = {
                                                Icon(if (execMode == m) Icons.Rounded.Check else m.icon, null)
                                            },
                                            onClick = { execMode = m; showModeMenu = false }
                                        )
                                    }
                                }
                            }
                        }
                    }

                    if (isFocused) {
                        IconButton(
                            onClick = { keyboard?.hide() },
                            modifier = Modifier.size(32.dp)
                        ) {
                            Icon(Icons.Rounded.KeyboardHide, "收起键盘", tint = c.secondaryInk, modifier = Modifier.size(18.dp))
                        }
                    }

                    ComposerActionCircle(
                        isLoading = ui.isSendingChat || isDispatching,
                        canSend = canSend && !isUploading,
                        onClick = { sendDraft() }
                    )
                }
            }
        }
    ) { padding ->
        if (messages.isEmpty() && !ui.isLoadingThread) {
            // Clean New Chat Welcome Canvas
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding)
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Spacer(Modifier.height(24.dp))
                VeecoBrandMark(size = 46.dp)
                Spacer(Modifier.height(14.dp))
                Text("新会话", color = c.ink, fontSize = 23.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(6.dp))
                Text(
                    "直接输入需求、图片或视频，发送即由 ${ui.agentDisplayName(selectedAgent)} 在 Mac 工作台执行并实时回传。",
                    color = c.secondaryInk,
                    fontSize = 13.5.sp,
                    textAlign = TextAlign.Center,
                    lineHeight = 20.sp,
                    modifier = Modifier.padding(horizontal = 16.dp)
                )
                Spacer(Modifier.height(24.dp))

                val starters = listOf(
                    Icons.Rounded.Checklist to "梳理本周待确认与待验收事项",
                    Icons.Rounded.Description to "帮我起草一项新任务并整理验收标准",
                    Icons.Rounded.Memory to "核对本机 Agent 引擎与工作台状态"
                )
                Column(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    starters.forEach { (icon, prompt) ->
                        Surface(
                            onClick = { draftText = prompt },
                            shape = RoundedCornerShape(14.dp),
                            color = c.surface,
                            border = BorderStroke(0.75.dp, c.separator),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 13.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(12.dp)
                            ) {
                                Icon(icon, null, tint = c.secondaryInk, modifier = Modifier.size(18.dp))
                                Text(prompt, color = c.ink, fontSize = 14.sp, modifier = Modifier.weight(1f))
                                Icon(Icons.Rounded.NorthEast, null, tint = c.tertiaryInk, modifier = Modifier.size(15.dp))
                            }
                        }
                    }
                }
                Spacer(Modifier.height(32.dp))
            }
        } else {
            val allImgs = remember(messages) {
                messages.flatMap { it.attachments }.filter { it.isImage }.map { GalleryImageItem(it.id, it.filename, it.resolvedPath) }
            }
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize().padding(padding),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                items(messages, key = { it.id }) { msg ->
                    ChatMessageItem(
                        msg = msg,
                        store = store,
                        ui = ui,
                        galleryImages = allImgs,
                        onOpenGallery = onOpenGallery,
                        onSwitchRoute = onSwitchRoute
                    )
                }
                if (ui.isSendingChat) {
                    item(key = "sending") {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp, color = c.info)
                            Text("正在思考与回复…", color = c.secondaryInk, fontSize = 13.sp)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ChatMessageItem(
    msg: AgentMessage,
    store: WorkbenchStore,
    ui: com.veeco.mobile.data.WorkbenchUiState,
    galleryImages: List<GalleryImageItem>,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit,
    onSwitchRoute: (ChatRoute) -> Unit
) {
    val c = VeecoTheme.colors
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    if (msg.role == "user") {
        val display = remember(msg.content, msg.attachments) {
            TextClean.cleanUserDisplayText(msg.content, msg.attachments.isNotEmpty())
        }
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.End,
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            if (msg.attachments.isNotEmpty()) {
                MessageAttachmentsView(
                    attachments = msg.attachments,
                    store = store,
                    alignEnd = true,
                    galleryImages = galleryImages,
                    onOpenGallery = onOpenGallery
                )
            }
            if (display.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(18.dp),
                    color = c.ink.copy(alpha = 0.08f)
                ) {
                    Text(
                        display,
                        color = c.ink,
                        fontSize = 15.sp,
                        lineHeight = 22.sp,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                    )
                }
            }
        }
    } else {
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            if (msg.content.isNotBlank()) {
                VeecoMarkdownText(markdown = msg.content)
            }
            msg.cards.forEach { card ->
                InlineDecisionCard(card, store, ui, onSwitchRoute)
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                val meta = listOfNotNull(
                    msg.model.ifBlank { msg.runtime }.takeIf { it.isNotBlank() },
                    if (msg.created > 0) TextClean.relativeTime(msg.created) else null
                ).joinToString(" · ")
                Text(meta, color = c.tertiaryInk, fontSize = 11.5.sp)
                Spacer(Modifier.weight(1f))
                if (msg.content.isNotBlank()) {
                    Icon(
                        Icons.Rounded.ContentCopy,
                        "复制",
                        tint = c.secondaryInk,
                        modifier = Modifier
                            .size(16.dp)
                            .clickable {
                                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                cm.setPrimaryClip(ClipData.newPlainText("Veeco", msg.content))
                                store.showToast("已复制回复内容")
                            }
                    )
                }
            }
        }
    }
}

@Composable
private fun InlineDecisionCard(
    card: AgentInlineCard,
    store: WorkbenchStore,
    ui: com.veeco.mobile.data.WorkbenchUiState,
    onSwitchRoute: (ChatRoute) -> Unit
) {
    val c = VeecoTheme.colors
    val scope = rememberCoroutineScope()
    val proposals = ui.state.agentProposals
    val proposal = proposals[card.effectiveProposalId]

    if (card.kind.contains("proposal")) {
        if (proposal?.isDismissed == true) {
            StatusPill("已取消该${proposal.kindBadgeTitle}提案", SemanticTone.NEUTRAL)
            return
        }
        val isConfirmed = proposal?.isConfirmed ?: (card.status == "confirmed" || card.status == "done")
        val title = proposal?.displayTitle?.takeIf { it.isNotBlank() } ?: card.title.ifBlank { "待确认提案" }
        val subtitle = proposal?.displaySubtitle?.takeIf { it.isNotBlank() } ?: card.effectiveSummary
        val line = proposal?.effectiveLine?.takeIf { it.isNotBlank() } ?: card.line
        VeecoCard(borderColor = if (isConfirmed) c.ok.copy(alpha = 0.32f) else c.info.copy(alpha = 0.32f)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                StatusPill(
                    text = if (isConfirmed) "已确认" else (proposal?.kindBadgeTitle ?: "待确认提案"),
                    tone = if (isConfirmed) SemanticTone.OK else SemanticTone.INFO,
                    showDot = !isConfirmed
                )
                if (line.isNotBlank()) Text(ui.lineName(line), color = c.secondaryInk, fontSize = 12.sp)
            }
            Spacer(Modifier.height(8.dp))
            Text(title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
            if (subtitle.isNotBlank()) {
                Spacer(Modifier.height(4.dp))
                Text(TextClean.markdownPreview(subtitle, 140), color = c.secondaryInk, fontSize = 13.sp, maxLines = 3)
            }
            if (!isConfirmed && card.effectiveProposalId.isNotBlank()) {
                Spacer(Modifier.height(10.dp))
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                    SecondaryCapsuleButton("取消") {
                        scope.launch { store.dismissProposal(card.effectiveProposalId) }
                    }
                    Spacer(Modifier.width(8.dp))
                    PrimaryCapsuleButton(proposal?.confirmButtonTitle ?: "确认并派工", Icons.Rounded.Check) {
                        scope.launch { store.confirmProposal(card.effectiveProposalId) }
                    }
                }
            }
        }
    } else if (card.kind in setOf("task", "deliverable", "exception", "candidate")) {
        val linkedTask = ui.state.tasks.firstOrNull { it.id == card.id || it.id == card.taskId }
        if (linkedTask != null) {
            VeecoCard(borderColor = c.toneColor(linkedTask.statusTone).copy(alpha = 0.3f), onClick = { onSwitchRoute(ChatRoute.Task(linkedTask.id)) }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            StatusPill(linkedTask.statusDisplayText, linkedTask.statusTone, showDot = true)
                            Text(ui.lineName(linkedTask.line), color = c.secondaryInk, fontSize = 12.sp)
                        }
                        Text(linkedTask.title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
                    }
                    Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk)
                }
            }
        }
    }
}

// MARK: - High-Contrast Opaque Session Switcher BottomSheet

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SessionSwitcherBottomSheet(
    activeRoute: ChatRoute?,
    store: WorkbenchStore,
    onSelect: (ChatRoute) -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    var query by remember { mutableStateOf("") }

    fun matches(vararg fields: String): Boolean {
        val q = query.trim()
        if (q.isEmpty()) return true
        return fields.any { it.contains(q, ignoreCase = true) }
    }

    val tasks = remember(ui.recentActiveTasks, query) {
        ui.recentActiveTasks.filter { matches(it.title, it.deliveryExcerpt, it.bodyExcerpt, ui.lineName(it.line)) }
    }
    val threads = remember(ui.scopedThreads, query) {
        ui.scopedThreads.filter { matches(it.title, it.lastExcerpt, ui.lineName(it.line)) }
            .sortedByDescending { maxOf(it.updated, it.created) }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = c.canvas,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = false)
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.82f)
                .padding(horizontal = 16.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("切换会话", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onDismiss) { Text("关闭", color = c.ink, fontWeight = FontWeight.SemiBold) }
            }

            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                placeholder = { Text("搜索任务会话或对话") },
                leadingIcon = { Icon(Icons.Rounded.Search, null) },
                singleLine = true,
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp)
            )

            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(bottom = 24.dp)
            ) {
                item(key = "new_chat") {
                    VeecoCard(onClick = { onSelect(ChatRoute.NewChat) }) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Box(
                                modifier = Modifier.size(32.dp).clip(RoundedCornerShape(9.dp)).background(c.ink),
                                contentAlignment = Alignment.Center
                            ) {
                                Icon(Icons.Rounded.Add, null, tint = c.onInk, modifier = Modifier.size(18.dp))
                            }
                            Column(modifier = Modifier.weight(1f)) {
                                Text("开启新会话", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                Text("发起新任务或开启空白对话", color = c.secondaryInk, fontSize = 12.sp)
                            }
                            if (activeRoute == ChatRoute.NewChat) {
                                Icon(Icons.Rounded.Check, null, tint = c.info, modifier = Modifier.size(18.dp))
                            }
                        }
                    }
                }

                if (tasks.isNotEmpty()) {
                    item(key = "sec_tasks") {
                        Text("最近任务会话", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                    item(key = "tasks_list") {
                        GroupedSessionCard {
                            val shown = tasks.take(24)
                            shown.forEachIndexed { idx, task ->
                                val isCur = activeRoute == ChatRoute.Task(task.id)
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { onSelect(ChatRoute.Task(task.id)) }
                                        .padding(horizontal = 14.dp, vertical = 11.dp),
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                    verticalAlignment = Alignment.Top
                                ) {
                                    Icon(
                                        taskStatusIcon(task),
                                        null,
                                        tint = c.toneColor(task.statusTone),
                                        modifier = Modifier.padding(top = 2.dp).size(18.dp)
                                    )
                                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                        Text(
                                            task.title,
                                            color = c.ink,
                                            fontSize = 14.sp,
                                            fontWeight = if (isCur) FontWeight.Bold else FontWeight.Medium,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                            Text(ui.lineName(task.line), color = c.secondaryInk, fontSize = 12.sp)
                                            Text("·", color = c.tertiaryInk, fontSize = 12.sp)
                                            Text(
                                                task.statusDisplayText,
                                                color = if (task.isRunning || task.needsDecision || task.isUnackedDelivery) c.toneColor(task.statusTone) else c.secondaryInk,
                                                fontSize = 12.sp
                                            )
                                            if (task.artifactsCount > 0) {
                                                Text("· 📁 ${task.artifactsCount}", color = c.secondaryInk, fontSize = 12.sp)
                                            }
                                            Spacer(Modifier.weight(1f))
                                            if (task.sortTimestamp > 0) {
                                                Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                                            }
                                        }
                                    }
                                    if (isCur) Icon(Icons.Rounded.Check, null, tint = c.info, modifier = Modifier.size(18.dp))
                                }
                                if (idx < shown.lastIndex) HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 42.dp))
                            }
                        }
                    }
                }

                if (threads.isNotEmpty()) {
                    item(key = "sec_threads") {
                        Text("对话助手记录", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                    item(key = "threads_list") {
                        GroupedSessionCard {
                            val shown = threads.take(16)
                            shown.forEachIndexed { idx, th ->
                                val isCur = activeRoute == ChatRoute.Thread(th.id)
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { onSelect(ChatRoute.Thread(th.id)) }
                                        .padding(horizontal = 14.dp, vertical = 11.dp),
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                    verticalAlignment = Alignment.Top
                                ) {
                                    Icon(Icons.Rounded.ChatBubbleOutline, null, tint = c.secondaryInk, modifier = Modifier.padding(top = 2.dp).size(16.dp))
                                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                        Text(th.title, color = c.ink, fontSize = 14.sp, fontWeight = if (isCur) FontWeight.Bold else FontWeight.Medium, maxLines = 2)
                                        Text("${ui.lineName(th.line)} · ${th.msgCount} 条消息", color = c.secondaryInk, fontSize = 12.sp)
                                    }
                                    if (isCur) Icon(Icons.Rounded.Check, null, tint = c.info, modifier = Modifier.size(18.dp))
                                }
                                if (idx < shown.lastIndex) HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 40.dp))
                            }
                        }
                    }
                }
            }
        }
    }
}

// MARK: - Structured Compose Task Sheet

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ComposeTaskBottomSheet(
    store: WorkbenchStore,
    onCreatedTask: (String) -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()
    var title by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var lineID by remember { mutableStateOf(ui.defaultLineID) }
    var agent by remember { mutableStateOf("auto") }
    var modelParams by remember { mutableStateOf(ModelParams()) }
    var planMode by remember { mutableStateOf(false) }
    var runNow by remember { mutableStateOf(true) }
    var isSubmitting by remember { mutableStateOf(false) }

    LaunchedEffect(agent, lineID) {
        modelParams = ui.defaultModelParams(agent, lineID)
    }

    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = c.surface) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("表单交办任务", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onDismiss) { Text("取消", color = c.secondaryInk) }
            }

            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                label = { Text("任务标题") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = body,
                onValueChange = { body = it },
                label = { Text("任务详情与要求") },
                minLines = 3,
                maxLines = 6,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                ui.state.lines.forEach { org ->
                    FilterChip(
                        selected = lineID == org.id,
                        onClick = { lineID = org.id },
                        label = { Text(org.name) }
                    )
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                ui.availableEngines.filter { it != "chat" }.forEach { eng ->
                    FilterChip(
                        selected = agent == eng,
                        onClick = { agent = eng },
                        label = { Text(ui.agentDisplayName(eng)) }
                    )
                }
            }

            val agentSpec = ui.agentModelSpec(agent)
            if (agentSpec != null && agentSpec.hasSelectableOptions) {
                if (agentSpec.supportsModelSelect && agentSpec.models.isNotEmpty()) {
                    val activeModel = modelParams.model.ifBlank { agentSpec.effectiveDefaultModel }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                        agentSpec.models.forEach { choice ->
                            FilterChip(
                                selected = activeModel == choice.id,
                                onClick = { modelParams = modelParams.copy(model = choice.id) },
                                label = { Text(choice.displayLabel) }
                            )
                        }
                    }
                }
                if (agentSpec.capabilities.efforts.size > 1 || agentSpec.capabilities.speeds.size > 1) {
                    val activeEffort = modelParams.effort.ifBlank { agentSpec.effectiveDefaultEffort }
                    val activeSpeed = modelParams.speed.ifBlank { agentSpec.effectiveDefaultSpeed }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                        agentSpec.capabilities.efforts.forEach { eff ->
                            FilterChip(
                                selected = activeEffort == eff,
                                onClick = { modelParams = modelParams.copy(effort = eff) },
                                label = { Text(TextClean.effortDisplayName(eff)) }
                            )
                        }
                        agentSpec.capabilities.speeds.forEach { spd ->
                            FilterChip(
                                selected = activeSpeed == spd,
                                onClick = { modelParams = modelParams.copy(speed = spd) },
                                label = { Text(TextClean.speedDisplayName(spd)) }
                            )
                        }
                    }
                }
            }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("先输出计划由我确认", color = c.ink, fontSize = 14.sp)
                Switch(checked = planMode, onCheckedChange = { planMode = it })
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("立即开始执行（否则先存待处理）", color = c.ink, fontSize = 14.sp)
                Switch(checked = runNow, onCheckedChange = { runNow = it })
            }

            Button(
                onClick = {
                    val cleanBody = body.trim().ifBlank { title.trim() }
                    val cleanTitle = title.trim().ifBlank { cleanBody.take(32) }
                    if (cleanTitle.isEmpty()) return@Button
                    scope.launch {
                        isSubmitting = true
                        runCatching {
                            store.api.submitTask(
                                line = lineID,
                                title = cleanTitle,
                                bodyText = cleanBody,
                                agent = agent,
                                execMode = "full",
                                planMode = planMode,
                                priority = 1,
                                runImmediately = runNow,
                                attachmentIDs = emptyList(),
                                modelParams = modelParams
                            )
                        }.onSuccess { newID ->
                            store.refresh(force = true)
                            onDismiss()
                            if (runNow && !newID.isNullOrBlank()) {
                                onCreatedTask(newID)
                            } else {
                                store.showToast("已加入任务待处理清单")
                            }
                        }.onFailure {
                            store.showToast(it.message ?: "提交失败", isError = true)
                        }
                        isSubmitting = false
                    }
                },
                enabled = !isSubmitting && (title.isNotBlank() || body.isNotBlank()),
                modifier = Modifier.fillMaxWidth().height(48.dp),
                shape = RoundedCornerShape(14.dp),
                colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk)
            ) {
                Text(if (runNow) "确认并派工" else "存入待确认清单", fontWeight = FontWeight.SemiBold)
            }
        }
    }
}
