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
import androidx.compose.ui.graphics.Color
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
import java.util.Locale

enum class TerminalSubPage(val title: String) {
    SCHEDULES("定时任务"),
    GOALS("专项与里程碑"),
    ARTIFACTS("产物文件库"),
    WORKFLOWS("我的流程"),
    KNOWLEDGE("上下文与知识库"),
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

    val usageTokens = ui.state.usageSummary?.totalTokens ?: 0L
    val usageCost = ui.state.usageSummary?.totalCostUSD ?: 0.0
    val readyEngines = ui.readyEnginesCount
    val contextCount = ui.state.knowledgeSources.size + ui.state.tips.count { it.enabled }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = { Text("工作台", color = c.ink, fontWeight = FontWeight.Bold, fontSize = 22.sp) },
                actions = {
                    IconButton(onClick = { scope.launch { store.connection.resolveEndpoint(true); store.refresh(true) } }) {
                        Icon(Icons.Rounded.Refresh, "刷新与重连探测", tint = c.ink)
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
            // 1. Mac Terminal Dual-Channel Status Card
            item(key = "host_card") {
                val term = ui.state.terminal
                VeecoCard {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            modifier = Modifier.weight(1f)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(40.dp)
                                    .clip(RoundedCornerShape(12.dp))
                                    .background(c.subtleFill),
                                contentAlignment = Alignment.Center
                            ) {
                                Icon(Icons.Rounded.LaptopMac, null, tint = c.ink, modifier = Modifier.size(22.dp))
                            }
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    term?.hostname?.ifBlank { conn.profile?.displayHostname } ?: conn.profile?.displayHostname ?: "Veeco Mac",
                                    color = c.ink,
                                    fontSize = 16.sp,
                                    fontWeight = FontWeight.Bold,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                                Text(
                                    conn.activeURL?.let { RelayEndpoint.region(it) ?: it } ?: "等待连接",
                                    color = c.secondaryInk,
                                    fontSize = 11.5.sp,
                                    fontFamily = FontFamily.Monospace,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                        Spacer(Modifier.width(8.dp))
                        StatusPill(
                            text = conn.activeChannel.displayLabel,
                            tone = if (conn.activeChannel.isOnline) SemanticTone.OK else SemanticTone.WARN,
                            showDot = true
                        )
                    }

                    Spacer(Modifier.height(12.dp))

                    // Dual-Channel Preference Segmented Picker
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
                                    .background(if (sel) c.surface else Color.Transparent)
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

            if (conn.savedHosts.size > 1) {
                item(key = "multi_hosts_hdr") {
                    Text("多台电脑快速切换 (${conn.savedHosts.size})", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                }
                item(key = "multi_hosts_card") {
                    VeecoCard {
                        conn.savedHosts.forEachIndexed { idx, host ->
                            if (idx > 0) HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                            val isCur = conn.profile?.stableId == host.stableId
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 8.dp)
                                    .clickable { store.connection.switchHost(host.stableId) },
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        host.displayHostname,
                                        color = c.ink,
                                        fontSize = 14.5.sp,
                                        fontWeight = if (isCur) FontWeight.Bold else FontWeight.Medium,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Text(
                                        host.lanURL.ifBlank { RelayEndpoint.region(host.tailscaleURL) ?: host.tailscaleURL },
                                        color = c.secondaryInk,
                                        fontSize = 11.5.sp,
                                        fontFamily = FontFamily.Monospace,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                                if (isCur) {
                                    StatusPill(text = "当前", tone = SemanticTone.OK, showDot = true)
                                } else {
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Text("切换", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                                        IconButton(
                                            onClick = { store.connection.removeHost(host.stableId) },
                                            modifier = Modifier.size(28.dp)
                                        ) {
                                            Icon(Icons.Rounded.DeleteOutline, "移除该电脑", tint = c.tertiaryInk, modifier = Modifier.size(17.dp))
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 2. Core Workbench Modules (定时任务 / 目标与里程碑 / 产物文件库 / 我的流程)
            item(key = "modules_hdr") {
                Text("核心能力", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
            }
            item(key = "modules_card") {
                VeecoCard {
                    TerminalNavRow(Icons.Rounded.Schedule, "定时任务", "${ui.state.schedules.size}") {
                        onOpenSubPage(TerminalSubPage.SCHEDULES)
                    }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Flag, "专项与里程碑", "${ui.state.goals.size}") {
                        onOpenSubPage(TerminalSubPage.GOALS)
                    }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.FolderOpen, "产物文件库", "") {
                        onOpenSubPage(TerminalSubPage.ARTIFACTS)
                    }
                    if (ui.state.myWorkflows.isNotEmpty()) {
                        HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                        TerminalNavRow(Icons.Rounded.AccountTree, "我的流程", "${ui.state.myWorkflows.size}") {
                            onOpenSubPage(TerminalSubPage.WORKFLOWS)
                        }
                    }
                }
            }

            // 3. Embedded Codex-Style Quick Settings Card
            item(key = "quick_settings_hdr") {
                Text("快捷设置与连接", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
            }
            item(key = "codex_quick_settings_card") {
                VeecoCard {
                    // In-place 外观主题 (浅色 / 暗色 / 系统)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Icon(Icons.Rounded.Contrast, null, tint = c.secondaryInk, modifier = Modifier.size(19.dp))
                            Text("外观主题", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        }
                        Row(
                            modifier = Modifier
                                .clip(RoundedCornerShape(9.dp))
                                .background(c.subtleFill)
                                .padding(2.5.dp),
                            horizontalArrangement = Arrangement.spacedBy(2.dp)
                        ) {
                            val themeOptions = listOf(
                                AppAppearance.LIGHT to "浅色",
                                AppAppearance.DARK to "暗色",
                                AppAppearance.SYSTEM to "系统"
                            )
                            themeOptions.forEach { (ap, shortLabel) ->
                                val sel = conn.appearance == ap
                                Box(
                                    modifier = Modifier
                                        .height(28.dp)
                                        .clip(RoundedCornerShape(7.dp))
                                        .background(if (sel) c.surface else Color.Transparent)
                                        .clickable { store.connection.setAppearance(ap) }
                                        .padding(horizontal = 11.dp),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        text = shortLabel,
                                        color = if (sel) c.ink else c.secondaryInk,
                                        fontSize = 12.sp,
                                        fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Medium
                                    )
                                }
                            }
                        }
                    }

                    Spacer(Modifier.height(12.dp))
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)

                    // 上下文与知识库
                    TerminalNavRow(
                        icon = Icons.Rounded.AutoStories,
                        title = "上下文与知识库",
                        count = if (contextCount > 0) "$contextCount 项" else ""
                    ) {
                        onOpenSubPage(TerminalSubPage.KNOWLEDGE)
                    }

                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)

                    // 近 30 天用量与就绪引擎 summary
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            Icon(Icons.Rounded.Speed, null, tint = c.secondaryInk, modifier = Modifier.size(19.dp))
                            Text("近 30 天用量与就绪引擎", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Surface(
                                shape = RoundedCornerShape(11.dp),
                                color = c.elevated,
                                modifier = Modifier.weight(1f)
                            ) {
                                Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp)) {
                                    Text("近 30 天 Tokens", color = c.secondaryInk, fontSize = 11.sp)
                                    Spacer(Modifier.height(2.dp))
                                    val costPart = if (usageCost > 0.005) String.format(Locale.US, " · $%.2f", usageCost) else ""
                                    Text(
                                        text = "${formatTokenCount(usageTokens)}$costPart",
                                        color = c.ink,
                                        fontSize = 14.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                            Surface(
                                shape = RoundedCornerShape(11.dp),
                                color = c.elevated,
                                modifier = Modifier.weight(1f)
                            ) {
                                Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp)) {
                                    Text("就绪执行引擎", color = c.secondaryInk, fontSize = 11.sp)
                                    Spacer(Modifier.height(2.dp))
                                    Text(
                                        text = "$readyEngines 个引擎在线",
                                        color = c.ink,
                                        fontSize = 14.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1
                                    )
                                }
                            }
                        }
                    }

                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)

                    // Device & Connection Actions
                    TerminalNavRow(Icons.Rounded.Devices, "已配对设备与配对码", "${ui.state.devices.size}") {
                        onOpenSubPage(TerminalSubPage.DEVICES)
                    }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.QrCodeScanner, "扫码添加或切换电脑（保留已绑定）", "") { launchScan() }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                    TerminalNavRow(Icons.Rounded.Link, "编辑连接地址", "") { onOpenManualConfig() }
                    HorizontalDivider(color = c.separator, thickness = 0.6.dp)

                    // Version Info (v0.1.2)
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 12.dp, bottom = 2.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Icon(Icons.Rounded.Info, null, tint = c.secondaryInk, modifier = Modifier.size(19.dp))
                            Text("应用版本", color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        }
                        Text(
                            text = "Veeco Mobile v0.5.0",
                            color = c.tertiaryInk,
                            fontSize = 12.5.sp,
                            fontFamily = FontFamily.Monospace
                        )
                    }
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

private fun formatTokenCount(tokens: Long): String {
    val clean = tokens.coerceAtLeast(0L)
    return when {
        clean < 1_000L -> "$clean"
        clean < 1_000_000L -> String.format(Locale.US, "%.1fK", clean / 1_000.0)
        clean < 1_000_000_000L -> String.format(Locale.US, "%.2fM", clean / 1_000_000.0)
        else -> String.format(Locale.US, "%.2fB", clean / 1_000_000_000.0)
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

// MARK: - Workbench Sub-Pages (Schedules / Goals / Artifacts / Workflows / Context & Knowledge / Devices)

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
                        item { Text("暂无专项与里程碑", color = c.secondaryInk) }
                    } else {
                        items(ui.state.goals, key = { it.id }) { g ->
                            val pct = g.effectiveProgress
                            VeecoCard {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Text(g.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                    Spacer(Modifier.width(8.dp))
                                    StatusPill("${g.statusDisplayText} · $pct%", g.statusTone)
                                }
                                if (g.summary.isNotBlank()) {
                                    Spacer(Modifier.height(4.dp))
                                    Text(g.summary, color = c.secondaryInk, fontSize = 13.sp, maxLines = 3)
                                }
                                if (g.totalTasks > 0) {
                                    Spacer(Modifier.height(4.dp))
                                    Text("里程碑任务 ${g.doneTasks}/${g.totalTasks} · ${ui.lineName(g.line)}", color = c.tertiaryInk, fontSize = 12.sp)
                                }
                                Spacer(Modifier.height(8.dp))
                                LinearProgressIndicator(
                                    progress = { (pct / 100f).coerceIn(0f, 1f) },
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
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                                    Text(s.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                    StatusPill(if (s.enabled) "已启用" else "已暂停", if (s.enabled) SemanticTone.OK else SemanticTone.NEUTRAL)
                                }
                                if (s.effectiveCron.isNotBlank()) {
                                    Spacer(Modifier.height(4.dp))
                                    Text(s.effectiveCron, color = c.secondaryInk, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                                }
                                Text(ui.lineName(s.line), color = c.tertiaryInk, fontSize = 12.sp, modifier = Modifier.padding(top = 2.dp))
                            }
                        }
                    }
                }

                TerminalSubPage.KNOWLEDGE -> {
                    val activeTips = ui.state.tips.filter { it.body.isNotBlank() }
                    if (ui.state.knowledgeSources.isEmpty() && activeTips.isEmpty()) {
                        item { Text("暂无已接入的上下文与知识库", color = c.secondaryInk) }
                    } else {
                        if (ui.state.knowledgeSources.isNotEmpty()) {
                            item(key = "ks_hdr") {
                                Text("知识源 (${ui.state.knowledgeSources.size})", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                            }
                            items(ui.state.knowledgeSources, key = { "ks_${it.id}" }) { src ->
                                VeecoCard {
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        Text(src.name, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                        Text("${src.docCount} 篇", color = c.secondaryInk, fontSize = 12.5.sp)
                                    }
                                    Text("${src.effectiveKind} · ${src.effectiveStatus}", color = c.tertiaryInk, fontSize = 12.sp)
                                    if (src.locator.isNotBlank()) {
                                        Text(src.locator, color = c.tertiaryInk, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    }
                                }
                            }
                        }
                        if (activeTips.isNotEmpty()) {
                            item(key = "tips_hdr") {
                                Spacer(Modifier.height(4.dp))
                                Text("项目经验与上下文偏好 (${activeTips.size})", color = c.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                            }
                            items(activeTips, key = { "tip_${it.id}" }) { tip ->
                                VeecoCard {
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically
                                    ) {
                                        Text(ui.lineName(tip.line), color = c.secondaryInk, fontSize = 12.sp)
                                        StatusPill(
                                            text = if (tip.enabled) "生效中" else "已停用",
                                            tone = if (tip.enabled) SemanticTone.OK else SemanticTone.NEUTRAL
                                        )
                                    }
                                    Spacer(Modifier.height(6.dp))
                                    Text(tip.body, color = c.ink, fontSize = 13.5.sp, lineHeight = 19.sp)
                                }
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
