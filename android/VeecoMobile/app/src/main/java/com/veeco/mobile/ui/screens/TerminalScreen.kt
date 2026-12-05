package com.veeco.mobile.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch

enum class TerminalSubPage(val title: String) {
    WORKFLOWS("我的流程"),
    GOALS("长期目标"),
    SCHEDULES("定时任务"),
    KNOWLEDGE("知识库与经验"),
    ARTIFACTS("产物文件库"),
    DEVICES("已配对设备")
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TerminalScreen(
    store: WorkbenchStore,
    onOpenManualConfig: () -> Unit,
    onOpenSubPage: (TerminalSubPage) -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val conn by store.connection.state.collectAsState()
    val scope = rememberCoroutineScope()
    val launchScan = rememberQrScannerLauncher { raw -> store.connection.applyPairInput(raw) }
    var showUnbindDialog by remember { mutableStateOf(false) }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = { Text("终端", color = c.ink, fontWeight = FontWeight.Bold, fontSize = 22.sp) },
                actions = {
                    IconButton(onClick = { scope.launch { store.connection.resolveEndpoint(true); store.refresh(true) } }) {
                        Icon(Icons.Rounded.Refresh, "重新探测", tint = c.ink)
                    }
                }
            )
        }
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Host Connection Card
            item(key = "host_card") {
                val term = ui.state.terminal
                VeecoCard {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Box(
                                modifier = Modifier.size(40.dp).clip(RoundedCornerShape(12.dp)).background(c.subtleFill),
                                contentAlignment = Alignment.Center
                            ) {
                                Icon(Icons.Rounded.LaptopMac, null, tint = c.ink, modifier = Modifier.size(22.dp))
                            }
                            Column {
                                Text(
                                    term?.hostname?.ifBlank { conn.profile?.hostname } ?: conn.profile?.hostname ?: "Veeco Mac",
                                    color = c.ink,
                                    fontSize = 16.sp,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    conn.activeURL ?: "等待连接",
                                    color = c.secondaryInk,
                                    fontSize = 11.5.sp,
                                    fontFamily = FontFamily.Monospace,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                        StatusPill(
                            text = conn.activeChannel.displayLabel,
                            tone = if (conn.activeChannel.isOnline) SemanticTone.OK else SemanticTone.WARN,
                            showDot = true
                        )
                    }

                    Spacer(Modifier.height(12.dp))

                    // Channel Preference Segmented Picker
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(10.dp))
                            .background(c.subtleFill)
                            .padding(3.dp),
                        horizontalArrangement = Arrangement.spacedBy(3.dp)
                    ) {
                        val currentPref = conn.profile?.preference ?: EndpointPreference.AUTO
                        EndpointPreference.entries.forEach { pref ->
                            val sel = currentPref == pref
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .height(32.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(if (sel) c.surface else androidx.compose.ui.graphics.Color.Transparent)
                                    .clickable { store.connection.switchPreference(pref) },
                                contentAlignment = Alignment.Center
                            ) {
                                Text(
                                    pref.label,
                                    color = if (sel) c.ink else c.secondaryInk,
                                    fontSize = 12.5.sp,
                                    fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Medium
                                )
                            }
                        }
                    }

                    if (conn.isCertPinned) {
                        Spacer(Modifier.height(10.dp))
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                            Icon(Icons.Rounded.VerifiedUser, null, tint = c.ok, modifier = Modifier.size(14.dp))
                            Text("已锁定局域网 TLS 证书指纹", color = c.secondaryInk, fontSize = 12.sp)
                        }
                    }
                }
            }

            // Workbench Modules
            item(key = "modules_hdr") {
                Text("工作台能力", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
            }
            item(key = "modules_card") {
                VeecoCard {
                    TerminalNavRow(Icons.Rounded.AccountTree, "我的流程", "${ui.state.myWorkflows.size}") { onOpenSubPage(TerminalSubPage.WORKFLOWS) }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Flag, "长期目标", "${ui.state.goals.size}") { onOpenSubPage(TerminalSubPage.GOALS) }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Schedule, "定时任务", "${ui.state.schedules.size}") { onOpenSubPage(TerminalSubPage.SCHEDULES) }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.AutoStories, "知识库与经验", "${ui.state.knowledgeSources.size}") { onOpenSubPage(TerminalSubPage.KNOWLEDGE) }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.FolderOpen, "产物文件库", "") { onOpenSubPage(TerminalSubPage.ARTIFACTS) }
                }
            }

            // Appearance & Device Management
            item(key = "settings_hdr") {
                Text("外观与设备", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
            }
            item(key = "appearance_card") {
                VeecoCard {
                    Text("界面外观", color = c.ink, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(10.dp))
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(10.dp))
                            .background(c.subtleFill)
                            .padding(3.dp),
                        horizontalArrangement = Arrangement.spacedBy(3.dp)
                    ) {
                        AppAppearance.entries.forEach { ap ->
                            val sel = conn.appearance == ap
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .height(32.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(if (sel) c.surface else androidx.compose.ui.graphics.Color.Transparent)
                                    .clickable { store.connection.setAppearance(ap) },
                                contentAlignment = Alignment.Center
                            ) {
                                Text(ap.label, color = if (sel) c.ink else c.secondaryInk, fontSize = 12.5.sp, fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Medium)
                            }
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Devices, "已配对设备与配对码", "${ui.state.devices.size}") { onOpenSubPage(TerminalSubPage.DEVICES) }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.QrCodeScanner, "重新扫码绑定", "") { launchScan() }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Link, "编辑连接地址", "") { onOpenManualConfig() }
                }
            }

            item(key = "unbind") {
                OutlinedButton(
                    onClick = { showUnbindDialog = true },
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(0.8.dp, c.danger.copy(alpha = 0.4f)),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = c.danger)
                ) {
                    Text("解绑当前 Mac 工作台", fontWeight = FontWeight.Medium)
                }
            }

            item { Spacer(Modifier.height(16.dp)) }
        }
    }

    if (showUnbindDialog) {
        AlertDialog(
            onDismissRequest = { showUnbindDialog = false },
            title = { Text("解绑 Mac 工作台？") },
            text = { Text("将清除本机保存的终端地址与设备会话，不会影响 Mac 上的任何任务数据。") },
            confirmButton = {
                TextButton(onClick = { showUnbindDialog = false; store.connection.unbindProfile() }) {
                    Text("解绑", color = c.danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { showUnbindDialog = false }) { Text("取消") }
            }
        )
    }
}

@Composable
private fun TerminalNavRow(icon: ImageVector, title: String, count: String, onClick: () -> Unit) {
    val c = VeecoTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Icon(icon, null, tint = c.secondaryInk, modifier = Modifier.size(19.dp))
        Text(title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
        if (count.isNotBlank()) {
            Text(count, color = c.tertiaryInk, fontSize = 13.sp)
        }
        Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk, modifier = Modifier.size(18.dp))
    }
}

// MARK: - Terminal Sub-Pages (Workflows / Goals / Schedules / Knowledge / Global Artifacts / Devices)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TerminalSubPageScreen(
    page: TerminalSubPage,
    store: WorkbenchStore,
    onBack: () -> Unit,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    var artifacts by remember { mutableStateOf<List<ArtifactItem>>(emptyList()) }
    var artQuery by remember { mutableStateOf("") }
    var artLoading by remember { mutableStateOf(false) }
    var previewArtifact by remember { mutableStateOf<ArtifactItem?>(null) }
    var generatedPair by remember { mutableStateOf<PairCodeResponse?>(null) }

    LaunchedEffect(page, artQuery) {
        if (page == TerminalSubPage.ARTIFACTS) {
            artLoading = true
            runCatching { store.api.fetchArtifacts(line = ui.selectedLineID, query = artQuery) }
                .onSuccess { artifacts = it }
            artLoading = false
        }
    }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                navigationIcon = {
                    IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "返回", tint = c.ink) }
                },
                title = { Text(page.title, color = c.ink, fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            )
        }
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            when (page) {
                TerminalSubPage.WORKFLOWS -> {
                    if (ui.state.myWorkflows.isEmpty()) {
                        item { Text("暂无已配置的工作流", color = c.secondaryInk) }
                    } else {
                        items(ui.state.myWorkflows, key = { it.id }) { wf ->
                            VeecoCard {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(wf.name, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                        if (wf.description.isNotBlank()) {
                                            Text(wf.description, color = c.secondaryInk, fontSize = 13.sp, maxLines = 2)
                                        }
                                        Text("${wf.nodeCount} 节点 · ${ui.lineName(wf.line)}", color = c.tertiaryInk, fontSize = 12.sp)
                                    }
                                    PrimaryCapsuleButton("运行", Icons.Rounded.PlayArrow) {
                                        scope.launch {
                                            runCatching { store.api.runWorkflow(wf.id, "") }
                                                .onSuccess { store.showToast("已触发工作流：${wf.name}"); store.refresh(true) }
                                                .onFailure { store.showToast(it.message ?: "触发失败", isError = true) }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                TerminalSubPage.GOALS -> {
                    if (ui.state.goals.isEmpty()) {
                        item { Text("暂无长期目标", color = c.secondaryInk) }
                    } else {
                        items(ui.state.goals, key = { it.id }) { g ->
                            VeecoCard {
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(g.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                    StatusPill("${g.progress}%", SemanticTone.INFO)
                                }
                                if (g.summary.isNotBlank()) {
                                    Spacer(Modifier.height(4.dp))
                                    Text(g.summary, color = c.secondaryInk, fontSize = 13.sp, maxLines = 3)
                                }
                                Spacer(Modifier.height(6.dp))
                                LinearProgressIndicator(
                                    progress = { (g.progress / 100f).coerceIn(0f, 1f) },
                                    modifier = Modifier.fillMaxWidth().height(5.dp).clip(CircleShape),
                                    color = c.ink,
                                    trackColor = c.subtleFill
                                )
                            }
                        }
                    }
                }

                TerminalSubPage.SCHEDULES -> {
                    if (ui.state.schedules.isEmpty()) {
                        item { Text("暂无定时任务", color = c.secondaryInk) }
                    } else {
                        items(ui.state.schedules, key = { it.id }) { s ->
                            VeecoCard {
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(s.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                    StatusPill(if (s.enabled) "已启用" else "已暂停", if (s.enabled) SemanticTone.OK else SemanticTone.NEUTRAL)
                                }
                                if (s.effectiveCron.isNotBlank()) {
                                    Spacer(Modifier.height(4.dp))
                                    Text(s.effectiveCron, color = c.secondaryInk, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                                }
                            }
                        }
                    }
                }

                TerminalSubPage.KNOWLEDGE -> {
                    if (ui.state.knowledgeSources.isEmpty() && ui.state.tips.isEmpty()) {
                        item { Text("暂无已接入的知识源与经验", color = c.secondaryInk) }
                    } else {
                        items(ui.state.knowledgeSources, key = { it.id }) { src ->
                            VeecoCard {
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(src.name, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                    Text("${src.docCount} 篇", color = c.secondaryInk, fontSize = 12.5.sp)
                                }
                                Text("${src.kind} · ${src.status}", color = c.tertiaryInk, fontSize = 12.sp)
                            }
                        }
                    }
                }

                TerminalSubPage.ARTIFACTS -> {
                    item(key = "art_search") {
                        OutlinedTextField(
                            value = artQuery,
                            onValueChange = { artQuery = it },
                            placeholder = { Text("搜索产物文件名…") },
                            leadingIcon = { Icon(Icons.Rounded.Search, null) },
                            singleLine = true,
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                    if (artLoading) {
                        item { Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = c.ink) } }
                    } else if (artifacts.isEmpty()) {
                        item { Text("暂无产物文件", color = c.secondaryInk) }
                    } else {
                        val imageItems = artifacts.filter { it.isImage }.map { GalleryImageItem(it.id, it.name, it.resolvedRawUrl, it.formattedSize) }
                        items(artifacts, key = { it.id }) { art ->
                            VeecoCard(onClick = {
                                if (art.isImage) onOpenGallery(imageItems, art.id)
                                else previewArtifact = art
                            }) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                    if (art.isImage) {
                                        AuthenticatedRemoteImage(
                                            path = art.resolvedRawUrl,
                                            store = store,
                                            modifier = Modifier.size(46.dp).clip(RoundedCornerShape(8.dp))
                                        )
                                    } else {
                                        Icon(if (art.isHTML) Icons.Rounded.Code else Icons.Rounded.Description, null, tint = c.secondaryInk)
                                    }
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(art.name, color = c.ink, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text("${art.formattedSize} · ${ui.lineName(art.line)}", color = c.tertiaryInk, fontSize = 12.sp)
                                    }
                                    Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk)
                                }
                            }
                        }
                    }
                }

                TerminalSubPage.DEVICES -> {
                    item(key = "gen_pair") {
                        PrimaryCapsuleButton("生成新设备一次性配对码", Icons.Rounded.Key, modifier = Modifier.fillMaxWidth()) {
                            scope.launch {
                                runCatching { store.api.createPairCode() }
                                    .onSuccess { generatedPair = it }
                                    .onFailure { store.showToast(it.message ?: "生成失败", isError = true) }
                            }
                        }
                    }
                    generatedPair?.let { pair ->
                        item(key = "pair_box") {
                            VeecoCard(borderColor = c.ok.copy(alpha = 0.4f)) {
                                Text("15 分钟有效配对码", color = c.secondaryInk, fontSize = 12.sp)
                                Spacer(Modifier.height(4.dp))
                                Text(pair.code, color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                                Spacer(Modifier.height(8.dp))
                                SecondaryCapsuleButton("复制配对码") {
                                    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                    cm.setPrimaryClip(ClipData.newPlainText("Veeco Pair", pair.code))
                                    store.showToast("已复制配对码")
                                }
                            }
                        }
                    }
                    items(ui.state.devices, key = { it.id }) { dev ->
                        VeecoCard {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                        Text(dev.name, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                        if (dev.current) StatusPill("当前设备", SemanticTone.OK)
                                    }
                                    if (dev.until > 0) {
                                        Text("会话有效", color = c.tertiaryInk, fontSize = 12.sp)
                                    }
                                }
                                if (!dev.current) {
                                    TextButton(onClick = {
                                        scope.launch {
                                            runCatching { store.api.revokeDevice(dev.id) }
                                                .onSuccess { store.showToast("已断开该设备"); store.refresh(true) }
                                        }
                                    }) { Text("断开", color = c.danger) }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    previewArtifact?.let { art ->
        ArtifactDocumentPreviewSheet(art, store) { previewArtifact = null }
    }
}
