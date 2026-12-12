package com.veeco.mobile.ui.screens

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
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
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.data.WorkbenchUiState
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlin.math.abs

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

fun taskStatusIcon(task: TaskSummary): ImageVector = when {
    task.isRunning -> Icons.Rounded.Sync
    task.isPlanConfirm -> Icons.Rounded.Checklist
    task.isQuestion -> Icons.AutoMirrored.Rounded.HelpOutline
    task.isBlocked -> Icons.Rounded.ErrorOutline
    task.isUnackedDelivery -> Icons.Rounded.CheckCircleOutline
    task.status == "done" -> Icons.Rounded.TaskAlt
    else -> Icons.Rounded.Schedule
}

// MARK: - Grok-Style Full-Screen Immersive Bot Screen (Tab 2 Root)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GrokBotScreen(
    store: WorkbenchStore,
    onBackToBoard: () -> Unit,
    onGoToPendingBoard: () -> Unit,
    onOpenRoute: (ChatRoute) -> Unit,
    onOpenBotSwitcher: () -> Unit,
    onOpenComposeSheet: () -> Unit,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val conn by store.connection.state.collectAsState()
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val keyboard = LocalSoftwareKeyboardController.current

    val activeBot = ui.activeBot
    val effectiveLineID = activeBot.line.ifBlank { ui.defaultLineID }

    var draftText by remember { mutableStateOf("") }
    var selectedAgent by remember { mutableStateOf("auto") }
    var modelParams by remember { mutableStateOf(ModelParams()) }
    var pendingAttachments by remember { mutableStateOf<List<UploadedAttachment>>(emptyList()) }
    var isUploading by remember { mutableStateOf(false) }
    var isFocused by remember { mutableStateOf(false) }

    var showMoreMenu by remember { mutableStateOf(false) }
    var showPlusSheet by remember { mutableStateOf(false) }
    var showHistorySheet by remember { mutableStateOf(false) }
    var pendingCameraFile by remember { mutableStateOf<File?>(null) }

    LaunchedEffect(activeBot.id, conn.isConnectedAndPaired) {
        if (conn.isConnectedAndPaired) {
            store.loadActiveBotThread()
        }
    }

    LaunchedEffect(selectedAgent, effectiveLineID) {
        modelParams = ui.defaultModelParams(selectedAgent, effectiveLineID)
    }

    val agentSpec = ui.agentModelSpec(selectedAgent)
    val hasNonDefaultOverride = remember(selectedAgent, modelParams, agentSpec) {
        val customAgent = selectedAgent.isNotBlank() && selectedAgent != "auto"
        val customModel = agentSpec != null && (
            (modelParams.model.isNotBlank() && modelParams.model != agentSpec.effectiveDefaultModel) ||
                (modelParams.effort.isNotBlank() && modelParams.effort != agentSpec.effectiveDefaultEffort) ||
                (modelParams.speed.isNotBlank() && modelParams.speed != agentSpec.effectiveDefaultSpeed)
            )
        customAgent || customModel
    }

    // Media & Camera Launchers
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
                prefix = "bot"
            ) { att ->
                pendingAttachments = pendingAttachments + att
            }
            isUploading = false
        }
    }

    val filePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments()
    ) { uris: List<Uri> ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.launch {
            isUploading = true
            uploadPickedDocuments(
                context = context,
                store = store,
                line = effectiveLineID,
                uris = uris,
                currentCount = pendingAttachments.size,
                prefix = "bot_file"
            ) { att ->
                pendingAttachments = pendingAttachments + att
            }
            isUploading = false
        }
    }

    val takePictureLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.TakePicture()
    ) { ok: Boolean ->
        val file = pendingCameraFile
        pendingCameraFile = null
        if (!ok || file == null || !file.exists()) {
            file?.delete()
            return@rememberLauncherForActivityResult
        }
        scope.launch {
            isUploading = true
            val bytes = withContext(Dispatchers.IO) {
                runCatching { file.readBytes() }.getOrNull()
            }
            file.delete()
            if (bytes != null && bytes.isNotEmpty()) {
                runCatching {
                    store.api.uploadImage(effectiveLineID, "camera_${System.currentTimeMillis()}.jpg", bytes)
                }.onSuccess { att ->
                    pendingAttachments = pendingAttachments + att
                }.onFailure { err ->
                    store.showToast(err.message ?: "拍照上传失败", isError = true)
                }
            }
            isUploading = false
        }
    }

    fun launchCameraCapture() {
        runCatching {
            val dir = File(context.cacheDir, "shared").apply { mkdirs() }
            val photoFile = File(dir, "veeco_cam_${System.currentTimeMillis()}.jpg")
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", photoFile)
            pendingCameraFile = photoFile
            takePictureLauncher.launch(uri)
        }.onFailure {
            store.showToast("无法启动相机", isError = true)
        }
    }

    val cameraPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted: Boolean ->
        if (granted) {
            launchCameraCapture()
        } else {
            store.showToast("需要相机权限以拍照上传", isError = true)
        }
    }

    fun requestOrLaunchCamera() {
        val hasPerm = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        if (hasPerm) {
            launchCameraCapture()
        } else {
            cameraPermLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    fun sendBotPrompt(rawText: String, attachments: List<UploadedAttachment> = emptyList()) {
        val trimmed = rawText.trim()
        if ((trimmed.isEmpty() && attachments.isEmpty()) || ui.isSendingChat) return
        keyboard?.hide()
        scope.launch {
            store.sendBotMessage(
                text = trimmed,
                agent = selectedAgent,
                attachments = attachments,
                modelParams = modelParams
            )
        }
    }

    fun sendDraft() {
        val trimmed = draftText.trim()
        val atts = pendingAttachments
        if ((trimmed.isEmpty() && atts.isEmpty()) || ui.isSendingChat) return
        draftText = ""
        pendingAttachments = emptyList()
        sendBotPrompt(trimmed, atts)
    }

    val messages = ui.activeBotThread?.messages.orEmpty()
    val canSend = draftText.trim().isNotEmpty() || pendingAttachments.isNotEmpty()
    val listState = rememberLazyListState()

    LaunchedEffect(messages.size, activeBot.id) {
        if (messages.isNotEmpty()) {
            runCatching { listState.animateScrollToItem(messages.lastIndex) }
        }
    }

    val allImgs = remember(messages) {
        messages.flatMap { it.attachments }
            .filter { it.isImage }
            .map { GalleryImageItem(it.id, it.filename, it.resolvedPath) }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(c.background)
    ) {
        // 1. Main Full-Screen Content Stream
        if (messages.isEmpty() && !ui.isLoadingBotThread) {
            GrokBotWelcomeView(
                activeBot = activeBot,
                lineName = if (activeBot.isMaster || activeBot.line.isBlank()) "跨工作线全局调度" else ui.lineName(activeBot.line),
                isOffline = conn.shouldShowOfflineBanner,
                onTapPulse = { pulse ->
                    if (conn.isConnectedAndPaired && !ui.isSendingChat) {
                        sendBotPrompt(pulse)
                    } else {
                        draftText = pulse
                    }
                }
            )
        } else {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(
                    start = 16.dp,
                    end = 16.dp,
                    top = 112.dp,
                    bottom = if (pendingAttachments.isNotEmpty() || isUploading) 168.dp else 112.dp
                ),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                if (ui.isLoadingBotThread && messages.isEmpty()) {
                    item(key = "loading_thread") {
                        Box(
                            modifier = Modifier.fillMaxWidth().padding(vertical = 48.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.dp, color = c.secondaryInk)
                        }
                    }
                }

                itemsIndexed(messages, key = { idx, m -> "${m.id}_$idx" }) { idx, msg ->
                    val prevCreated = if (idx > 0) messages[idx - 1].created else 0L
                    val showTimestamp = msg.created > 0L && (prevCreated <= 0L || abs(msg.created - prevCreated) >= 600L)
                    if (showTimestamp) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(top = if (idx == 0) 0.dp else 6.dp, bottom = 8.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                text = formatGrokTimestamp(msg.created),
                                color = c.tertiaryInk,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.Normal
                            )
                        }
                    }

                    GrokCardStreamMessageItem(
                        msg = msg,
                        store = store,
                        ui = ui,
                        galleryImages = allImgs,
                        onOpenGallery = onOpenGallery,
                        onSwitchRoute = onOpenRoute
                    )
                }

                if (ui.isSendingChat) {
                    item(key = "bot_thinking") {
                        val cardBg = if (c.isDark) Color(0xFF1A1A1F) else Color(0xFFF4F4F6)
                        val cardBorder = if (c.isDark) BorderStroke(0.75.dp, Color.White.copy(alpha = 0.06f)) else null
                        Surface(
                            shape = RoundedCornerShape(18.dp),
                            color = cardBg,
                            border = cardBorder,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(14.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp)
                            ) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(14.dp),
                                    strokeWidth = 2.dp,
                                    color = c.ink
                                )
                                Text(
                                    "${activeBot.shortName} 正在思考与整理…",
                                    color = c.secondaryInk,
                                    fontSize = 13.5.sp
                                )
                            }
                        }
                    }
                }
            }
        }

        // 2. Grok 3-Point Floating Translucent Top Header (No harsh solid divider line)
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .align(Alignment.TopCenter)
                .background(
                    Brush.verticalGradient(
                        colors = listOf(
                            c.background.copy(alpha = 0.96f),
                            c.background.copy(alpha = 0.86f),
                            Color.Transparent
                        )
                    )
                )
                .statusBarsPadding()
                .padding(horizontal = 14.dp, vertical = 8.dp)
        ) {
            // Top-Left: 40.dp circular `<` back to 看板
            FloatingHeaderCircleButton(
                icon = Icons.Rounded.ChevronLeft,
                contentDescription = "返回看板",
                modifier = Modifier.align(Alignment.TopStart),
                onClick = onBackToBoard
            )

            // Top-Center: Grok Bot Identity Hero (46.dp circular Bot avatar + overlapping translucent pill)
            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .clip(RoundedCornerShape(26.dp))
                    .clickable(onClick = onOpenBotSwitcher)
                    .padding(horizontal = 10.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                BotAvatarCircle(member = activeBot, size = 46.dp)
                Surface(
                    shape = CircleShape,
                    color = c.surface.copy(alpha = 0.94f),
                    border = BorderStroke(0.75.dp, c.separator.copy(alpha = 0.85f)),
                    shadowElevation = if (c.isDark) 0.dp else 1.5.dp,
                    modifier = Modifier.offset(y = (-8).dp)
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        if (ui.otherBotsHaveActiveOrUrgent) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(c.info)
                            )
                        }
                        Text(
                            text = "${activeBot.shortName} ▾",
                            color = c.ink,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1
                        )
                    }
                }
            }

            // Top-Right: 40.dp circular `•••` quick actions button
            Box(modifier = Modifier.align(Alignment.TopEnd)) {
                FloatingHeaderCircleButton(
                    icon = Icons.Rounded.MoreHoriz,
                    contentDescription = "快捷操作",
                    onClick = { showMoreMenu = true }
                )
                DropdownMenu(
                    expanded = showMoreMenu,
                    onDismissRequest = { showMoreMenu = false }
                ) {
                    DropdownMenuItem(
                        text = { Text("开启新会话") },
                        leadingIcon = { Icon(Icons.Rounded.AddComment, null) },
                        onClick = {
                            showMoreMenu = false
                            scope.launch { store.resetActiveBotThread() }
                        }
                    )
                    DropdownMenuItem(
                        text = {
                            val badge = ui.decisionCount
                            Text(if (badge > 0) "前往待拍板看板 ($badge)" else "前往待拍板看板")
                        },
                        leadingIcon = { Icon(Icons.Rounded.Checklist, null) },
                        onClick = {
                            showMoreMenu = false
                            onGoToPendingBoard()
                        }
                    )
                    DropdownMenuItem(
                        text = { Text("历史会话") },
                        leadingIcon = { Icon(Icons.Rounded.History, null) },
                        onClick = {
                            showMoreMenu = false
                            showHistorySheet = true
                        }
                    )
                    HorizontalDivider()
                    DropdownMenuItem(
                        text = { Text("表单交办任务") },
                        leadingIcon = { Icon(Icons.Rounded.Tune, null) },
                        onClick = {
                            showMoreMenu = false
                            onOpenComposeSheet()
                        }
                    )
                }
            }
        }

        // 3. Grok Spacious Floating Bottom Capsule Composer
        GrokFloatingCapsuleComposer(
            placeholder = "向 ${activeBot.shortName} 提问…",
            value = draftText,
            onValueChange = { draftText = it },
            isFocused = isFocused,
            onFocusChange = { isFocused = it },
            hasEngineOverrideDot = hasNonDefaultOverride,
            attachments = pendingAttachments,
            isUploading = isUploading,
            isSending = ui.isSendingChat,
            canSend = canSend && !isUploading,
            store = store,
            onTapPlus = {
                keyboard?.hide()
                showPlusSheet = true
            },
            onRemoveAttachment = { rid ->
                pendingAttachments = pendingAttachments.filterNot { it.id == rid }
            },
            onPreviewGallery = onOpenGallery,
            onSend = { sendDraft() },
            modifier = Modifier.align(Alignment.BottomCenter)
        )
    }

    // Unified `+` Attachment & Execution Engine Bottom Sheet
    if (showPlusSheet) {
        BotPlusAttachmentEngineSheet(
            ui = ui,
            activeAgent = selectedAgent,
            params = modelParams,
            hasOverride = hasNonDefaultOverride,
            canAddMoreAttachments = pendingAttachments.size < TextClean.MAX_ATTACHMENTS && !isUploading,
            onPickCamera = {
                showPlusSheet = false
                requestOrLaunchCamera()
            },
            onPickPhotos = {
                showPlusSheet = false
                photoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
            },
            onPickFiles = {
                showPlusSheet = false
                filePicker.launch(arrayOf("*/*"))
            },
            onSelectAgent = { eng -> selectedAgent = eng },
            onChangeParams = { modelParams = it },
            onResetDefault = {
                selectedAgent = "auto"
                modelParams = ui.defaultModelParams("auto", effectiveLineID)
            },
            onDismiss = { showPlusSheet = false }
        )
    }

    // History Threads Bottom Sheet (`历史会话`)
    if (showHistorySheet) {
        BotHistoryBottomSheet(
            store = store,
            onSelectThread = { tid ->
                showHistorySheet = false
                onOpenRoute(ChatRoute.Thread(tid))
            },
            onSelectTask = { taskId ->
                showHistorySheet = false
                onOpenRoute(ChatRoute.Task(taskId))
            },
            onStartNew = {
                showHistorySheet = false
                scope.launch { store.resetActiveBotThread() }
            },
            onDismiss = { showHistorySheet = false }
        )
    }
}

@Composable
private fun FloatingHeaderCircleButton(
    icon: ImageVector,
    contentDescription: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    Surface(
        onClick = onClick,
        modifier = modifier.size(40.dp),
        shape = CircleShape,
        color = c.surface.copy(alpha = 0.92f),
        border = BorderStroke(0.75.dp, c.separator.copy(alpha = 0.85f)),
        shadowElevation = if (c.isDark) 0.dp else 1.5.dp
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = icon,
                contentDescription = contentDescription,
                tint = c.ink,
                modifier = Modifier.size(21.dp)
            )
        }
    }
}

@Composable
fun BotAvatarCircle(
    member: BotGroupMember,
    size: Dp = 46.dp,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val isMaster = member.isMaster || member.id == "master"
    val bgColor = if (isMaster) {
        if (c.isDark) Color(0xFF1A1A1F) else Color(0xFFF4F4F6)
    } else {
        if (c.isDark) Color(0xFF202026) else Color(0xFFEFEFF3)
    }
    val borderColor = if (c.isDark) Color.White.copy(alpha = 0.12f) else Color.Black.copy(alpha = 0.08f)

    Surface(
        modifier = modifier.size(size),
        shape = CircleShape,
        color = bgColor,
        border = BorderStroke(0.85.dp, borderColor),
        shadowElevation = if (c.isDark) 0.dp else 2.dp
    ) {
        Box(contentAlignment = Alignment.Center) {
            if (isMaster) {
                VeecoBrandMark(size = (size.value * 0.52f).dp, color = c.ink)
            } else {
                val icon = when (member.shape.lowercase(Locale.ROOT)) {
                    "code", "terminal", "dev" -> Icons.Rounded.Terminal
                    "shield", "security", "audit" -> Icons.Rounded.Shield
                    "owl", "book", "research" -> Icons.Rounded.AutoStories
                    "spark", "star" -> Icons.Rounded.AutoAwesome
                    else -> Icons.Rounded.SmartToy
                }
                Icon(
                    imageVector = icon,
                    contentDescription = member.name,
                    tint = c.ink,
                    modifier = Modifier.size((size.value * 0.48f).dp)
                )
            }
        }
    }
}

@Composable
private fun GrokBotWelcomeView(
    activeBot: BotGroupMember,
    lineName: String,
    isOffline: Boolean,
    onTapPulse: (String) -> Unit
) {
    val c = VeecoTheme.colors
    val cardBg = if (c.isDark) Color(0xFF1A1A1F) else Color(0xFFF4F4F6)
    val cardBorder = if (c.isDark) BorderStroke(0.75.dp, Color.White.copy(alpha = 0.06f)) else null
    val pulses = remember {
        listOf(
            "专项进展与今日待办",
            "各项目盘点",
            "看看我的定时任务"
        )
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp)
            .padding(top = 118.dp, bottom = 120.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Surface(
            shape = RoundedCornerShape(20.dp),
            color = cardBg,
            border = cardBorder,
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 18.dp, vertical = 20.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = activeBot.name,
                        color = c.ink,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold
                    )
                    StatusPill(
                        text = lineName,
                        tone = SemanticTone.NEUTRAL
                    )
                }
                Text(
                    text = activeBot.role.ifBlank {
                        if (activeBot.isMaster) "统一调度你的多条工作线、推进专项与待拍板任务。"
                        else "围绕所属工作线持续追踪上下文并推进专职任务。"
                    },
                    color = c.secondaryInk,
                    fontSize = 13.5.sp,
                    lineHeight = 20.sp
                )
                if (isOffline) {
                    Text(
                        text = "当前与 Mac 工作台连接中断，恢复连接后即可实时同步与对话。",
                        color = c.warn,
                        fontSize = 12.sp
                    )
                }
            }
        }

        Spacer(Modifier.height(14.dp))

        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(9.dp)
        ) {
            pulses.forEach { prompt ->
                Surface(
                    onClick = { onTapPulse(prompt) },
                    shape = CircleShape,
                    color = c.surface,
                    border = BorderStroke(0.75.dp, c.separator),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(
                            text = prompt,
                            color = c.ink,
                            fontSize = 14.sp,
                            fontWeight = FontWeight.Medium
                        )
                        Icon(
                            imageVector = Icons.Rounded.NorthEast,
                            contentDescription = null,
                            tint = c.tertiaryInk,
                            modifier = Modifier.size(16.dp)
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun GrokCardStreamMessageItem(
    msg: AgentMessage,
    store: WorkbenchStore,
    ui: WorkbenchUiState,
    galleryImages: List<GalleryImageItem>,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit,
    onSwitchRoute: (ChatRoute) -> Unit
) {
    val c = VeecoTheme.colors
    val context = LocalContext.current

    if (msg.role == "user") {
        val display = remember(msg.content, msg.attachments) {
            TextClean.cleanUserDisplayText(msg.content, msg.attachments.isNotEmpty())
        }
        val pillBg = if (c.isDark) Color(0xFFECECF0) else Color(0xFF141519)
        val pillFg = if (c.isDark) Color(0xFF111215) else Color(0xFFFFFFFF)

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
                    shape = RoundedCornerShape(20.dp),
                    color = pillBg,
                    modifier = Modifier.widthIn(max = 304.dp)
                ) {
                    Text(
                        text = display,
                        color = pillFg,
                        fontSize = 15.sp,
                        lineHeight = 22.sp,
                        modifier = Modifier.padding(horizontal = 15.dp, vertical = 10.dp)
                    )
                }
            }
        }
    } else {
        // Grok Assistant Full-Width Soft-Neutral Card (No repeated avatar + bot name header!)
        val cardBg = if (c.isDark) Color(0xFF1A1A1F) else Color(0xFFF4F4F6)
        val cardBorder = if (c.isDark) BorderStroke(0.75.dp, Color.White.copy(alpha = 0.06f)) else null

        Surface(
            shape = RoundedCornerShape(18.dp),
            color = cardBg,
            border = cardBorder,
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                if (msg.attachments.isNotEmpty()) {
                    MessageAttachmentsView(
                        attachments = msg.attachments,
                        store = store,
                        alignEnd = false,
                        galleryImages = galleryImages,
                        onOpenGallery = onOpenGallery
                    )
                }
                if (msg.content.isNotBlank()) {
                    VeecoMarkdownText(markdown = msg.content)
                }
                msg.cards.forEach { card ->
                    InlineDecisionCard(card, store, ui, onSwitchRoute)
                }
                if (msg.content.isNotBlank() || msg.model.isNotBlank()) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        val modelLabel = msg.model.ifBlank { msg.runtime }.trim()
                        if (modelLabel.isNotEmpty()) {
                            Text(
                                text = TextClean.compactModelDisplayName(modelLabel, maxLength = 22),
                                color = c.tertiaryInk,
                                fontSize = 11.sp
                            )
                        }
                        Spacer(Modifier.weight(1f))
                        if (msg.content.isNotBlank()) {
                            Icon(
                                imageVector = Icons.Rounded.ContentCopy,
                                contentDescription = "复制",
                                tint = c.tertiaryInk,
                                modifier = Modifier
                                    .size(15.dp)
                                    .clickable {
                                        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                        cm.setPrimaryClip(ClipData.newPlainText("Veeco Bot", msg.content))
                                        store.showToast("已复制回复内容")
                                    }
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun GrokFloatingCapsuleComposer(
    placeholder: String,
    value: String,
    onValueChange: (String) -> Unit,
    isFocused: Boolean,
    onFocusChange: (Boolean) -> Unit,
    hasEngineOverrideDot: Boolean,
    attachments: List<UploadedAttachment>,
    isUploading: Boolean,
    isSending: Boolean,
    canSend: Boolean,
    store: WorkbenchStore,
    onTapPlus: () -> Unit,
    onRemoveAttachment: (String) -> Unit,
    onPreviewGallery: (List<GalleryImageItem>, String) -> Unit,
    onSend: () -> Unit,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val hasAttachments = attachments.isNotEmpty() || isUploading
    val capsuleShape = if (hasAttachments) RoundedCornerShape(24.dp) else RoundedCornerShape(28.dp)
    val borderColor by animateColorAsState(
        targetValue = if (isFocused) c.composerFocusedBorder else c.composerBorder,
        label = "grokComposerBorder"
    )

    Column(
        modifier = modifier
            .fillMaxWidth()
            .imePadding()
            .navigationBarsPadding()
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(16.dp)
                .background(
                    Brush.verticalGradient(
                        listOf(Color.Transparent, c.background.copy(alpha = 0.92f))
                    )
                )
        )
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .background(c.background.copy(alpha = 0.96f))
                .padding(horizontal = 14.dp)
                .padding(top = 2.dp, bottom = 10.dp)
        ) {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .shadow(
                        elevation = if (c.isDark) 6.dp else if (isFocused) 10.dp else 6.dp,
                        shape = capsuleShape,
                        ambientColor = Color.Black.copy(alpha = if (c.isDark) 0.45f else 0.12f),
                        spotColor = Color.Black.copy(alpha = if (c.isDark) 0.45f else 0.10f)
                    ),
                shape = capsuleShape,
                color = c.composerSurface,
                border = BorderStroke(if (isFocused) 1.dp else 0.75.dp, borderColor)
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    ComposerAttachmentsStrip(
                        attachments = attachments,
                        isUploading = isUploading,
                        store = store,
                        onRemove = onRemoveAttachment,
                        onPreview = onPreviewGallery
                    )

                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 8.dp, vertical = 7.dp),
                        verticalAlignment = Alignment.Bottom,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        // Left `+` circular button (34.dp) + 6.dp dot when non-default engine/model override is active
                        Box(modifier = Modifier.size(34.dp)) {
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .clip(CircleShape)
                                    .background(c.subtleFill)
                                    .clickable(onClick = onTapPlus),
                                contentAlignment = Alignment.Center
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.Add,
                                    contentDescription = "附件与执行引擎",
                                    tint = c.ink,
                                    modifier = Modifier.size(20.dp)
                                )
                            }
                            if (hasEngineOverrideDot) {
                                Box(
                                    modifier = Modifier
                                        .align(Alignment.TopEnd)
                                        .offset(x = (-1).dp, y = 1.dp)
                                        .size(6.dp)
                                        .clip(CircleShape)
                                        .background(c.info)
                                )
                            }
                        }

                        // Spacious Center Input Field
                        Box(
                            modifier = Modifier
                                .weight(1f)
                                .padding(horizontal = 4.dp, vertical = 6.dp),
                            contentAlignment = Alignment.CenterStart
                        ) {
                            if (value.isEmpty()) {
                                Text(
                                    text = placeholder,
                                    color = c.tertiaryInk,
                                    fontSize = 15.5.sp,
                                    lineHeight = 22.sp,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                            BasicTextField(
                                value = value,
                                onValueChange = onValueChange,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .onFocusChanged { onFocusChange(it.isFocused) },
                                textStyle = TextStyle(
                                    color = c.ink,
                                    fontSize = 15.5.sp,
                                    lineHeight = 22.sp
                                ),
                                maxLines = 5,
                                cursorBrush = SolidColor(c.ink)
                            )
                        }

                        // Right Send circular button (34.dp)
                        ComposerActionCircle(
                            isLoading = isSending,
                            canSend = canSend,
                            onClick = onSend
                        )
                    }
                }
            }
        }
    }
}

private fun formatGrokTimestamp(unixSeconds: Long): String {
    if (unixSeconds <= 0L) return ""
    val date = Date(unixSeconds * 1000L)
    val nowCal = Calendar.getInstance()
    val msgCal = Calendar.getInstance().apply { time = date }
    val sameDay = nowCal.get(Calendar.YEAR) == msgCal.get(Calendar.YEAR) &&
        nowCal.get(Calendar.DAY_OF_YEAR) == msgCal.get(Calendar.DAY_OF_YEAR)
    val sameYear = nowCal.get(Calendar.YEAR) == msgCal.get(Calendar.YEAR)
    val pattern = when {
        sameDay -> "HH:mm"
        sameYear -> "M月d日 HH:mm"
        else -> "yyyy年M月d日 HH:mm"
    }
    return SimpleDateFormat(pattern, Locale.CHINA).format(date)
}

// MARK: - Unified `+` Attachment & Execution Engine Bottom Sheet

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun BotPlusAttachmentEngineSheet(
    ui: WorkbenchUiState,
    activeAgent: String,
    params: ModelParams,
    hasOverride: Boolean,
    canAddMoreAttachments: Boolean,
    onPickCamera: () -> Unit,
    onPickPhotos: () -> Unit,
    onPickFiles: () -> Unit,
    onSelectAgent: (String) -> Unit,
    onChangeParams: (ModelParams) -> Unit,
    onResetDefault: () -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val spec = ui.agentModelSpec(activeAgent)
    val activeModel = params.model.ifBlank { spec?.effectiveDefaultModel.orEmpty() }
    val activeEffort = params.effort.ifBlank { spec?.effectiveDefaultEffort.orEmpty() }
    val activeSpeed = params.speed.ifBlank { spec?.effectiveDefaultSpeed.orEmpty() }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = c.canvas
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 18.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("附件与执行引擎", color = c.ink, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                if (hasOverride) {
                    TextButton(onClick = onResetDefault) {
                        Text("恢复默认", color = c.secondaryInk, fontSize = 13.sp)
                    }
                }
            }

            // Attachment Tiles (Camera / Photo & Video / Local File)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                PlusAttachmentTile(
                    icon = Icons.Rounded.PhotoCamera,
                    label = "拍照",
                    enabled = canAddMoreAttachments,
                    modifier = Modifier.weight(1f),
                    onClick = onPickCamera
                )
                PlusAttachmentTile(
                    icon = Icons.Rounded.PhotoLibrary,
                    label = "相册媒体",
                    enabled = canAddMoreAttachments,
                    modifier = Modifier.weight(1f),
                    onClick = onPickPhotos
                )
                PlusAttachmentTile(
                    icon = Icons.Rounded.AttachFile,
                    label = "本地文件",
                    enabled = canAddMoreAttachments,
                    modifier = Modifier.weight(1f),
                    onClick = onPickFiles
                )
            }

            HorizontalDivider(color = c.separator, thickness = 0.6.dp)

            // Engine Selector
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("执行引擎", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    ui.availableEngines.filter { it != "local" }.forEach { eng ->
                        val selected = activeAgent == eng
                        val label = ui.agentDisplayName(eng)
                        Surface(
                            onClick = { onSelectAgent(eng) },
                            shape = CircleShape,
                            color = if (selected) c.ink else c.surface,
                            border = BorderStroke(0.75.dp, if (selected) c.ink else c.separator)
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                AgentVendorIcon(
                                    agent = eng,
                                    hint = label,
                                    size = 15.dp,
                                    monochromeTint = if (selected) c.onInk else c.ink
                                )
                                Text(
                                    text = label,
                                    color = if (selected) c.onInk else c.ink,
                                    fontSize = 13.sp,
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium
                                )
                            }
                        }
                    }
                }
            }

            // Model Selector (when supported by selected engine)
            if (spec != null && spec.supportsModelSelect && spec.models.isNotEmpty()) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("模型选择", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        val isDefault = params.model.isBlank()
                        ChoicePill(
                            label = "默认模型",
                            selected = isDefault,
                            onClick = { onChangeParams(params.copy(model = "")) }
                        )
                        spec.models.forEach { choice ->
                            ChoicePill(
                                label = choice.displayLabel,
                                selected = !isDefault && activeModel == choice.id,
                                onClick = { onChangeParams(params.copy(model = choice.id)) }
                            )
                        }
                    }
                }
            }

            // Reasoning Effort Selector
            if (spec != null && spec.capabilities.efforts.size > 1) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("思考深度", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        spec.capabilities.efforts.forEach { eff ->
                            ChoicePill(
                                label = TextClean.effortDisplayName(eff),
                                selected = activeEffort == eff,
                                onClick = { onChangeParams(params.copy(effort = eff)) }
                            )
                        }
                    }
                }
            }

            // Speed Selector
            if (spec != null && spec.capabilities.speeds.size > 1) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("推理速度", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        spec.capabilities.speeds.forEach { spd ->
                            ChoicePill(
                                label = TextClean.speedDisplayName(spd),
                                selected = activeSpeed == spd,
                                onClick = { onChangeParams(params.copy(speed = spd)) }
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun PlusAttachmentTile(
    icon: ImageVector,
    label: String,
    enabled: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        shape = RoundedCornerShape(16.dp),
        color = c.surface,
        border = BorderStroke(0.75.dp, c.separator),
        modifier = modifier.height(78.dp)
    ) {
        Column(
            modifier = Modifier.fillMaxSize(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Icon(
                imageVector = icon,
                contentDescription = label,
                tint = if (enabled) c.ink else c.tertiaryInk,
                modifier = Modifier.size(23.dp)
            )
            Spacer(Modifier.height(6.dp))
            Text(
                text = label,
                color = if (enabled) c.ink else c.tertiaryInk,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Medium
            )
        }
    }
}

@Composable
private fun ChoicePill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) c.ink else c.surface,
        border = BorderStroke(0.75.dp, if (selected) c.ink else c.separator)
    ) {
        Text(
            text = label,
            color = if (selected) c.onInk else c.ink,
            fontSize = 12.5.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
            modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp)
        )
    }
}

// MARK: - Bot History Bottom Sheet (`历史会话`)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun BotHistoryBottomSheet(
    store: WorkbenchStore,
    onSelectThread: (String) -> Unit,
    onSelectTask: (String) -> Unit,
    onStartNew: () -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val threads = remember(ui.scopedThreads) {
        ui.scopedThreads.sortedByDescending { maxOf(it.updated, it.created) }
    }
    val recentTasks = remember(ui.recentActiveTasks) {
        ui.recentActiveTasks.take(16)
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = c.canvas
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.78f)
                .padding(horizontal = 16.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("历史会话", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onStartNew) {
                    Text("开启新会话", color = c.ink, fontWeight = FontWeight.SemiBold)
                }
            }

            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(bottom = 24.dp)
            ) {
                if (threads.isNotEmpty()) {
                    item(key = "hist_threads_hdr") {
                        Text("Bot 与助手对话记录", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                    item(key = "hist_threads_card") {
                        GroupedSessionCard {
                            val shown = threads.take(20)
                            shown.forEachIndexed { idx, th ->
                                ThreadHubRow(thread = th, lineName = ui.lineName(th.line)) {
                                    onSelectThread(th.id)
                                }
                                if (idx < shown.lastIndex) {
                                    HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 56.dp))
                                }
                            }
                        }
                    }
                }

                if (recentTasks.isNotEmpty()) {
                    item(key = "hist_tasks_hdr") {
                        Text("最近任务会话", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                    item(key = "hist_tasks_card") {
                        GroupedSessionCard {
                            recentTasks.forEachIndexed { idx, task ->
                                TaskHubRow(task = task, lineName = ui.lineName(task.line)) {
                                    onSelectTask(task.id)
                                }
                                if (idx < recentTasks.lastIndex) {
                                    HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 56.dp))
                                }
                            }
                        }
                    }
                }

                if (threads.isEmpty() && recentTasks.isEmpty()) {
                    item(key = "hist_empty") {
                        Box(
                            modifier = Modifier.fillMaxWidth().padding(vertical = 36.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text("暂无历史会话记录", color = c.secondaryInk, fontSize = 14.sp)
                        }
                    }
                }
            }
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

// MARK: - Full-Screen Historical Thread Conversation (Drill-down from 历史会话)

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
    var pendingAttachments by remember { mutableStateOf<List<UploadedAttachment>>(emptyList()) }
    var isUploading by remember { mutableStateOf(false) }
    var isFocused by remember { mutableStateOf(false) }

    val effectiveLineID = ui.activeThread?.line?.takeIf { it.isNotBlank() } ?: ui.defaultLineID
    val canSend = draftText.trim().isNotEmpty() || pendingAttachments.isNotEmpty()

    LaunchedEffect(selectedAgent, effectiveLineID) {
        modelParams = ui.defaultModelParams(selectedAgent, effectiveLineID)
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
        if ((trimmed.isEmpty() && atts.isEmpty()) || ui.isSendingChat) return
        draftText = ""
        pendingAttachments = emptyList()
        keyboard?.hide()
        scope.launch {
            store.sendChatMessage(trimmed, effectiveLineID, selectedAgent, atts, modelParams)
        }
    }

    val listState = rememberLazyListState()
    val messages = ui.activeThread?.messages.orEmpty()
    val navTitle = ui.activeThread?.title?.takeIf { it.isNotBlank() } ?: "历史对话"

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) {
            runCatching { listState.animateScrollToItem(messages.lastIndex) }
        }
    }

    val allImgs = remember(messages) {
        messages.flatMap { it.attachments }.filter { it.isImage }.map { GalleryImageItem(it.id, it.filename, it.resolvedPath) }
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
                            modifier = Modifier.widthIn(max = 190.dp)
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
            GrokFloatingCapsuleComposer(
                placeholder = "继续在当前会话中追问…",
                value = draftText,
                onValueChange = { draftText = it },
                isFocused = isFocused,
                onFocusChange = { isFocused = it },
                hasEngineOverrideDot = false,
                attachments = pendingAttachments,
                isUploading = isUploading,
                isSending = ui.isSendingChat,
                canSend = canSend && !isUploading,
                store = store,
                onTapPlus = {
                    photoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                },
                onRemoveAttachment = { rid -> pendingAttachments = pendingAttachments.filterNot { it.id == rid } },
                onPreviewGallery = onOpenGallery,
                onSend = { sendDraft() }
            )
        }
    ) { padding ->
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            itemsIndexed(messages, key = { idx, m -> "${m.id}_$idx" }) { idx, msg ->
                val prevCreated = if (idx > 0) messages[idx - 1].created else 0L
                if (msg.created > 0L && (prevCreated <= 0L || abs(msg.created - prevCreated) >= 600L)) {
                    Box(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(formatGrokTimestamp(msg.created), color = c.tertiaryInk, fontSize = 11.5.sp)
                    }
                }
                GrokCardStreamMessageItem(
                    msg = msg,
                    store = store,
                    ui = ui,
                    galleryImages = allImgs,
                    onOpenGallery = onOpenGallery,
                    onSwitchRoute = onSwitchRoute
                )
            }
        }
    }
}

@Composable
private fun InlineDecisionCard(
    card: AgentInlineCard,
    store: WorkbenchStore,
    ui: WorkbenchUiState,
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
        VeecoCard(borderColor = if (isConfirmed) c.ok.copy(alpha = 0.32f) else c.separator) {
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
    } else if (card.kind == "goal") {
        val linkedGoal = ui.state.goals.firstOrNull { it.id == card.id }
        val title = linkedGoal?.title ?: card.title.ifBlank { "专项" }
        val summary = linkedGoal?.summary?.takeIf { it.isNotBlank() } ?: card.effectiveSummary
        val pct = linkedGoal?.effectiveProgress
        VeecoCard {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                StatusPill(linkedGoal?.statusDisplayText ?: "专项节点", linkedGoal?.statusTone ?: SemanticTone.INFO)
                if (pct != null) {
                    Text("$pct%", color = c.ink, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
            Spacer(Modifier.height(6.dp))
            Text(title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
            if (summary.isNotBlank()) {
                Spacer(Modifier.height(4.dp))
                Text(TextClean.markdownPreview(summary, 120), color = c.secondaryInk, fontSize = 12.5.sp, maxLines = 2)
            }
        }
    } else if (card.kind in setOf("task", "deliverable", "exception", "candidate") || card.taskId.isNotBlank()) {
        val targetTaskId = card.taskId.ifBlank { card.id }
        val linkedTask = ui.state.tasks.firstOrNull { it.id == targetTaskId || it.id == card.id }
        if (linkedTask != null) {
            VeecoCard(
                borderColor = c.toneColor(linkedTask.statusTone).copy(alpha = 0.3f),
                onClick = { onSwitchRoute(ChatRoute.Task(linkedTask.id)) }
            ) {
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
        } else if (card.title.isNotBlank()) {
            VeecoCard(
                onClick = if (targetTaskId.isNotBlank() && card.kind != "candidate") {
                    { onSwitchRoute(ChatRoute.Task(targetTaskId)) }
                } else null
            ) {
                Text(card.title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                if (card.effectiveSummary.isNotBlank()) {
                    Spacer(Modifier.height(4.dp))
                    Text(TextClean.markdownPreview(card.effectiveSummary, 120), color = c.secondaryInk, fontSize = 12.5.sp, maxLines = 2)
                }
            }
        }
    }
}

// MARK: - Multi-Bot & Session Switcher ModalBottomSheet

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SessionSwitcherBottomSheet(
    activeRoute: ChatRoute?,
    store: WorkbenchStore,
    onSelectBot: (String) -> Unit = { store.selectBotMember(it) },
    onSelect: (ChatRoute) -> Unit,
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()

    var showCreateForm by remember { mutableStateOf(false) }
    var newBotName by remember { mutableStateOf("") }
    var newBotRole by remember { mutableStateOf("") }
    var newBotLine by remember { mutableStateOf(ui.defaultLineID) }
    var newBotShape by remember { mutableStateOf("closeup-fox") }
    var isCreatingBot by remember { mutableStateOf(false) }

    val tasks = remember(ui.recentActiveTasks) { ui.recentActiveTasks.take(16) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = c.canvas,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.84f)
                .padding(horizontal = 16.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("切换 Bot 与会话", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onDismiss) {
                    Text("完成", color = c.ink, fontWeight = FontWeight.SemiBold)
                }
            }

            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(bottom = 28.dp)
            ) {
                // 1. Multi-Bot Team Section
                item(key = "bots_hdr") {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("Bot 协作团队", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                        Text(
                            text = if (showCreateForm) "收起" else "+ 新建专职 Bot",
                            color = c.ink,
                            fontSize = 12.5.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier
                                .clip(CircleShape)
                                .clickable { showCreateForm = !showCreateForm }
                                .padding(horizontal = 8.dp, vertical = 4.dp)
                        )
                    }
                }

                // Inline `+ 新建专职 Bot` Quick Creation Form
                if (showCreateForm) {
                    item(key = "create_bot_form") {
                        VeecoCard {
                            Text("新建专职 Bot", color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.height(10.dp))
                            OutlinedTextField(
                                value = newBotName,
                                onValueChange = { newBotName = it },
                                label = { Text("Bot 名称（如：研发巡检 Bot）") },
                                singleLine = true,
                                shape = RoundedCornerShape(12.dp),
                                modifier = Modifier.fillMaxWidth()
                            )
                            Spacer(Modifier.height(8.dp))
                            OutlinedTextField(
                                value = newBotRole,
                                onValueChange = { newBotRole = it },
                                label = { Text("职责定位（如：负责构建排障与代码审查）") },
                                singleLine = true,
                                shape = RoundedCornerShape(12.dp),
                                modifier = Modifier.fillMaxWidth()
                            )
                            if (ui.state.lines.isNotEmpty()) {
                                Spacer(Modifier.height(10.dp))
                                Text("绑定工作线", color = c.secondaryInk, fontSize = 12.sp)
                                Spacer(Modifier.height(4.dp))
                                Row(
                                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                                ) {
                                    ui.state.lines.forEach { org ->
                                        ChoicePill(
                                            label = org.name,
                                            selected = newBotLine == org.id,
                                            onClick = { newBotLine = org.id }
                                        )
                                    }
                                }
                            }
                            Spacer(Modifier.height(10.dp))
                            Row(
                                modifier = Modifier.horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                val shapes = listOf(
                                    "closeup-fox" to "敏捷助理",
                                    "code" to "工程研发",
                                    "owl" to "研究分析",
                                    "shield" to "质量巡检"
                                )
                                shapes.forEach { (sh, label) ->
                                    ChoicePill(
                                        label = label,
                                        selected = newBotShape == sh,
                                        onClick = { newBotShape = sh }
                                    )
                                }
                            }
                            Spacer(Modifier.height(12.dp))
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                SecondaryCapsuleButton("取消") { showCreateForm = false }
                                Spacer(Modifier.width(8.dp))
                                PrimaryCapsuleButton(
                                    title = "创建并切换",
                                    icon = Icons.Rounded.Check,
                                    isBusy = isCreatingBot,
                                    enabled = newBotName.trim().isNotEmpty()
                                ) {
                                    scope.launch {
                                        isCreatingBot = true
                                        val created = store.createSpecialistBot(
                                            name = newBotName,
                                            role = newBotRole,
                                            line = newBotLine,
                                            shape = newBotShape
                                        )
                                        isCreatingBot = false
                                        if (created != null) {
                                            newBotName = ""
                                            newBotRole = ""
                                            showCreateForm = false
                                            onSelectBot(created.id)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // Master Bot + Specialist Bots List
                items(ui.botMembers, key = { "bot_${it.id}" }) { member ->
                    val isSelected = activeRoute == null && ui.activeBot.id == member.id
                    VeecoCard(
                        borderColor = if (isSelected) c.ink.copy(alpha = 0.45f) else c.separator,
                        onClick = { onSelectBot(member.id) }
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp)
                        ) {
                            BotAvatarCircle(member = member, size = 42.dp)
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                                ) {
                                    Text(
                                        text = member.name,
                                        color = c.ink,
                                        fontSize = 15.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    StatusPill(
                                        text = member.effectiveStatusLabel,
                                        tone = member.statusTone,
                                        showDot = member.isBusyOrUrgent
                                    )
                                }
                                val subtitle = buildList {
                                    if (!member.isMaster && member.line.isNotBlank()) {
                                        add(member.lineName.ifBlank { ui.lineName(member.line) })
                                    }
                                    val detail = member.focusTitle.ifBlank { member.progressText }.ifBlank { member.role }
                                    if (detail.isNotBlank()) add(detail)
                                }.joinToString(" · ")
                                if (subtitle.isNotBlank()) {
                                    Text(
                                        text = subtitle,
                                        color = c.secondaryInk,
                                        fontSize = 12.5.sp,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                            if (isSelected) {
                                Icon(Icons.Rounded.CheckCircle, null, tint = c.ink, modifier = Modifier.size(20.dp))
                            }
                        }
                    }
                }

                if (!showCreateForm) {
                    item(key = "quick_add_bot_btn") {
                        Surface(
                            onClick = { showCreateForm = true },
                            shape = RoundedCornerShape(14.dp),
                            color = c.surface,
                            border = BorderStroke(0.75.dp, c.separator),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.Center
                            ) {
                                Icon(Icons.Rounded.Add, null, tint = c.ink, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("新建专职 Bot", color = c.ink, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                }

                // 2. Recent Task Sessions
                if (tasks.isNotEmpty()) {
                    item(key = "sec_tasks") {
                        Spacer(Modifier.height(4.dp))
                        Text("最近任务会话", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                    }
                    item(key = "tasks_list") {
                        GroupedSessionCard {
                            tasks.forEachIndexed { idx, task ->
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
                                            Spacer(Modifier.weight(1f))
                                            if (task.sortTimestamp > 0) {
                                                Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                                            }
                                        }
                                    }
                                    if (isCur) Icon(Icons.Rounded.Check, null, tint = c.ink, modifier = Modifier.size(18.dp))
                                }
                                if (idx < tasks.lastIndex) {
                                    HorizontalDivider(color = c.separator, thickness = 0.6.dp, modifier = Modifier.padding(start = 42.dp))
                                }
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
                Text("立即开始执行（否则先存待拍板）", color = c.ink, fontSize = 14.sp)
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
                                store.showToast("已加入待拍板清单")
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
                Text(if (runNow) "确认并派工" else "存入待拍板清单", fontWeight = FontWeight.SemiBold)
            }
        }
    }
}
