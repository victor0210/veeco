package com.veeco.mobile.ui.screens

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Reply
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

enum class TaskSegment(val label: String) {
    ALL("全部"),
    DELIVERED("已完成"),
    PENDING("待确认"),
    ACTIVE("进行中"),
    GOALS("专项")
}

enum class DeliveredFilter(val label: String) {
    ALL("全部"),
    UNACKED("待验收"),
    WITH_ARTIFACTS("含产物")
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TasksScreen(
    store: WorkbenchStore,
    requestedSegment: TaskSegment? = null,
    onConsumedRequestedSegment: () -> Unit = {},
    onOpenTask: (String) -> Unit,
    onOpenComposeSheet: () -> Unit,
    onOpenArtifactsBrowser: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val conn by store.connection.state.collectAsState()
    val scope = rememberCoroutineScope()

    var selectedSegment by remember(ui.selectedLineID) { mutableStateOf(TaskSegment.ALL) }
    var deliveredFilter by remember(ui.selectedLineID) { mutableStateOf(DeliveredFilter.ALL) }
    var showSearch by remember(ui.selectedLineID) { mutableStateOf(false) }
    var searchText by remember(ui.selectedLineID) { mutableStateOf("") }
    var showLineMenu by remember { mutableStateOf(false) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var showArchivedSheet by remember { mutableStateOf(false) }

    LaunchedEffect(requestedSegment) {
        if (requestedSegment != null) {
            selectedSegment = requestedSegment
            onConsumedRequestedSegment()
        }
    }

    val query = searchText.trim()
    fun matches(line: String, vararg fields: String): Boolean =
        query.isEmpty() || ui.lineName(line).contains(query, ignoreCase = true) ||
            fields.any { it.contains(query, ignoreCase = true) }

    val matchingTasks = remember(ui.scopedTasks, ui.state.lines, query) {
        ui.scopedTasks.filter {
            !it.isArchived && matches(it.line, it.title, it.currentTitle, it.bodyExcerpt, it.deliveryExcerpt, it.liveSummary)
        }
    }
    val pendingCands = remember(ui.scopedCandidates, ui.state.lines, query) {
        ui.scopedCandidates
            .filter { it.archivedAt == 0L && matches(it.line, it.title, it.body) }
            .sortedWith(compareByDescending<CandidateItem> { it.pinnedAt > 0 }.thenByDescending { it.created })
    }
    val pendingGates = remember(ui.scopedWorkflowGates, ui.state.lines, query) {
        ui.scopedWorkflowGates.filter { matches(it.line, it.workflowName, it.nodeTitle, it.gatePrompt) }
            .sortedByDescending { it.startedAt }
    }
    val decisionTasks = remember(matchingTasks) {
        matchingTasks
            .filter { it.needsDecision }
            .sortedWith(compareByDescending<TaskSummary> { it.isPinned }.thenByDescending { it.sortTimestamp })
    }
    val activeTasks = remember(matchingTasks) {
        matchingTasks
            .filter { it.isRunning || it.status == "paused" }
            .sortedWith(compareByDescending<TaskSummary> { it.isRunning }
                .thenByDescending { it.isPinned }
                .thenByDescending { it.sortTimestamp })
    }
    val completed = remember(matchingTasks) {
        matchingTasks.filter { it.status == "done" }
            .sortedByDescending { if (it.deliveredAt > 0) it.deliveredAt else it.sortTimestamp }
    }
    val deliveredTasks = remember(completed, deliveredFilter) {
        completed
            .filter {
                when (deliveredFilter) {
                    DeliveredFilter.ALL -> true
                    DeliveredFilter.UNACKED -> it.isUnackedDelivery
                    DeliveredFilter.WITH_ARTIFACTS -> it.artifactsCount > 0
                }
            }
            .sortedWith(compareByDescending<TaskSummary> { it.isUnackedDelivery }.thenByDescending { it.sortTimestamp })
    }
    val scopedGoals = remember(ui.scopedGoals, ui.state.lines, query) {
        ui.scopedGoals.filter { it.status != "archived" && matches(it.line, it.title, it.summary) }.sortedWith(
            compareBy<GoalItem> { it.status == "done" || it.status == "completed" }
                .thenByDescending { it.updated }
        )
    }

    val pendingTotal = pendingGates.size + decisionTasks.size + pendingCands.size
    val segment = requestedSegment ?: selectedSegment
    val overview = segment == TaskSegment.ALL
    val listState = rememberLazyListState()
    LaunchedEffect(segment, ui.selectedLineID, deliveredFilter, query) {
        listState.scrollToItem(0)
    }

    var openTaskID by remember(segment, ui.selectedLineID, deliveredFilter, query) { mutableStateOf<String?>(null) }
    var deleteTarget by remember { mutableStateOf<TaskSummary?>(null) }

    @Composable
    fun SwipeTask(task: TaskSummary, compact: Boolean = false, content: @Composable () -> Unit) {
        SwipeTaskCard(task, openTaskID == task.id, compact,
            onOpenChange = { openTaskID = if (it) task.id else null },
            onComplete = { scope.launch { store.ackTask(task) } },
            onPin = { scope.launch { store.togglePin("task", task.id, task.isPinned) } },
            onArchive = { scope.launch { store.toggleArchive("task", task.id, false) } },
            onDelete = { deleteTarget = task },
            content = content
        )
    }

    deleteTarget?.let { task ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("确认删除任务？") },
            text = { Text("「${task.title}」删除后无法恢复。正在执行的任务将被中止。") },
            confirmButton = {
                TextButton(onClick = {
                    deleteTarget = null
                    scope.launch {
                        runCatching { store.api.deleteItem("task", task.id) }
                            .onSuccess { store.showToast("已删除任务"); store.refresh(force = true) }
                            .onFailure { store.showToast(it.message ?: "删除失败", isError = true) }
                    }
                }) { Text(if (task.isRunning) "中止并删除" else "确认删除", color = c.danger) }
            },
            dismissButton = { TextButton(onClick = { deleteTarget = null }) { Text("取消") } }
        )
    }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = {
                    Box {
                        Row(
                            modifier = Modifier.clickable(onClickLabel = "筛选项目") { showLineMenu = true }
                                .heightIn(min = 48.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(
                                ui.lineName(ui.selectedLineID),
                                modifier = Modifier.weight(1f, fill = false),
                                color = c.ink, fontWeight = FontWeight.Bold, fontSize = 20.sp,
                                maxLines = 1, overflow = TextOverflow.Ellipsis
                            )
                            Icon(Icons.Rounded.KeyboardArrowDown, null, tint = c.secondaryInk, modifier = Modifier.size(20.dp))
                        }
                        DropdownMenu(expanded = showLineMenu, onDismissRequest = { showLineMenu = false }) {
                            DropdownMenuItem(
                                text = { Text("全部项目") },
                                leadingIcon = {
                                    Icon(if (ui.selectedLineID.isEmpty()) Icons.Rounded.Check else Icons.Rounded.GridView, null)
                                },
                                onClick = { store.selectLine(""); showLineMenu = false }
                            )
                            ui.state.lines.forEach { org ->
                                DropdownMenuItem(
                                    text = { Text(org.name) },
                                    leadingIcon = {
                                        Icon(if (ui.selectedLineID == org.id) Icons.Rounded.Check else Icons.Rounded.Folder, null)
                                    },
                                    onClick = { store.selectLine(org.id); showLineMenu = false }
                                )
                            }
                            if (conn.savedHosts.size > 1) {
                                HorizontalDivider()
                                conn.savedHosts.forEach { host ->
                                    val isCur = conn.profile?.stableId == host.stableId
                                    DropdownMenuItem(
                                        text = { Text("电脑：${host.displayHostname}") },
                                        leadingIcon = {
                                            Icon(if (isCur) Icons.Rounded.CheckCircle else Icons.Rounded.LaptopMac, null)
                                        },
                                        onClick = {
                                            showLineMenu = false
                                            store.connection.switchHost(host.stableId)
                                        }
                                    )
                                }
                            }
                        }
                    }
                },
                actions = {
                    IconButton(onClick = {
                        showSearch = !showSearch
                        if (!showSearch) searchText = ""
                    }) {
                        Icon(if (showSearch) Icons.Rounded.Close else Icons.Rounded.Search,
                            if (showSearch) "关闭搜索" else "搜索看板", tint = c.ink)
                    }
                    IconButton(onClick = onOpenComposeSheet) {
                        Icon(Icons.Rounded.Add, "新建任务", tint = c.ink)
                    }
                    Box {
                        IconButton(onClick = { showMoreMenu = true }) {
                            Icon(Icons.Rounded.MoreHoriz, "更多", tint = c.ink)
                        }
                        DropdownMenu(expanded = showMoreMenu, onDismissRequest = { showMoreMenu = false }) {
                            DropdownMenuItem(
                                text = { Text("产物文件库") },
                                leadingIcon = { Icon(Icons.Rounded.FolderOpen, null) },
                                onClick = { showMoreMenu = false; onOpenArtifactsBrowser() }
                            )
                            DropdownMenuItem(
                                text = { Text("已归档任务") },
                                leadingIcon = { Icon(Icons.Rounded.Archive, null) },
                                onClick = { showMoreMenu = false; showArchivedSheet = true }
                            )
                            DropdownMenuItem(
                                text = { Text("刷新工作台") },
                                leadingIcon = { Icon(Icons.Rounded.Refresh, null) },
                                onClick = { showMoreMenu = false; scope.launch { store.refresh(force = true) } }
                            )
                        }
                    }
                }
            )
        }
    ) { padding ->
        Column(modifier = Modifier.fillMaxSize().padding(padding)) {
            if (showSearch) {
                val focus = remember { FocusRequester() }
                OutlinedTextField(
                    value = searchText,
                    onValueChange = { searchText = it },
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp).focusRequester(focus),
                    placeholder = { Text("搜索任务、交付或专项") },
                    singleLine = true,
                    shape = CircleShape,
                    trailingIcon = {
                        if (searchText.isNotEmpty()) {
                            IconButton(onClick = { searchText = "" }) { Icon(Icons.Rounded.Clear, "清除搜索") }
                        }
                    }
                )
                LaunchedEffect(Unit) { focus.requestFocus() }
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 6.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(c.subtleFill)
                    .padding(3.dp),
                horizontalArrangement = Arrangement.spacedBy(3.dp)
            ) {
                TaskSegment.entries.forEach { seg ->
                    val selected = segment == seg
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(35.dp)
                            .clip(RoundedCornerShape(9.dp))
                            .background(if (selected) c.surface else Color.Transparent)
                            .clickable { selectedSegment = seg },
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            seg.label,
                            color = if (selected) c.ink else c.secondaryInk,
                            fontSize = 13.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            maxLines = 1
                        )
                    }
                }
            }

            if (segment == TaskSegment.DELIVERED) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 16.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    DeliveredFilter.entries.forEach { f ->
                        val active = deliveredFilter == f
                        Surface(
                            onClick = {
                                selectedSegment = TaskSegment.DELIVERED
                                deliveredFilter = f
                            },
                            shape = CircleShape,
                            color = if (active) c.ink else c.surface,
                            border = BorderStroke(0.75.dp, if (active) c.ink else c.separator)
                        ) {
                            Text(
                                f.label,
                                color = if (active) c.onInk else c.ink,
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                            )
                        }
                    }
                }
            }

            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                if ((overview || segment == TaskSegment.PENDING) && query.isEmpty() && ui.crossHostAttention.isNotEmpty()) {
                    item(key = "cross_host_attn") {
                        SectionLabel("其他电脑待拍板 (${ui.crossHostAttention.size})")
                        Spacer(Modifier.height(6.dp))
                        VeecoCard(borderColor = c.warn.copy(alpha = 0.32f)) {
                            ui.crossHostAttention.take(6).forEachIndexed { idx, item ->
                                if (idx > 0) HorizontalDivider(color = c.separator)
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(vertical = 8.dp)
                                        .clickable { store.connection.switchHost(item.hostId) },
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                            Text(
                                                item.hostName,
                                                color = c.secondaryInk,
                                                fontSize = 11.sp,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                            Text(
                                                item.badge,
                                                color = c.warn,
                                                fontSize = 11.sp,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                        }
                                        Text(
                                            item.title,
                                            color = c.ink,
                                            fontSize = 14.5.sp,
                                            fontWeight = FontWeight.Medium,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                        if (item.subtitle.isNotBlank()) {
                                            Text(
                                                item.subtitle,
                                                color = c.secondaryInk,
                                                fontSize = 12.sp,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                        }
                                    }
                                    Text("切换", color = c.secondaryInk, fontSize = 12.sp, fontWeight = FontWeight.Medium)
                                    Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk, modifier = Modifier.size(16.dp))
                                }
                            }
                        }
                    }
                }
                if (overview && completed.isNotEmpty()) {
                    item(key = "recent") {
                        Row(
                            modifier = Modifier.fillMaxWidth().heightIn(min = 40.dp).clickable {
                                deliveredFilter = DeliveredFilter.ALL
                                selectedSegment = TaskSegment.DELIVERED
                            },
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            SectionLabel("近期完成")
                            SectionLabel("查看全部 ›")
                        }
                        VeecoCard {
                            (if (query.isEmpty()) completed.take(2) else completed).forEachIndexed { index, task ->
                                if (index > 0) HorizontalDivider(color = c.separator)
                                SwipeTask(task, compact = true) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { onOpenTask(task.id) },
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                        verticalAlignment = Alignment.CenterVertically
                                    ) {
                                        Text(task.title, modifier = Modifier.weight(1f), color = c.ink, fontSize = 15.sp,
                                            fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        if (openTaskID != task.id) {
                                            val timestamp = if (task.deliveredAt > 0) task.deliveredAt else task.sortTimestamp
                                            Text(if (task.isUnackedDelivery) "待验收" else TextClean.relativeTime(timestamp),
                                                color = if (task.isUnackedDelivery) c.ok else c.secondaryInk, fontSize = 12.sp)
                                            Icon(Icons.Rounded.ChevronRight, null, tint = c.tertiaryInk, modifier = Modifier.size(16.dp))
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                if (overview && completed.isEmpty() && pendingTotal == 0 && activeTasks.isEmpty() && scopedGoals.isEmpty()) {
                    item(key = "empty_all") {
                        if (query.isEmpty()) {
                            EmptyTasksNotice("暂无任务或专项", "点右上角新建任务，或向 Bot 交办。")
                        } else {
                            EmptyTasksNotice("没有匹配的内容", "换个关键词或切换项目再试试。", Icons.Rounded.Search)
                        }
                    }
                }
                if (overview || segment == TaskSegment.PENDING) {
                    if (pendingTotal > 0) item(key = "hdr_pending") { SectionLabel("待确认 ($pendingTotal)") }
                    if (pendingGates.isNotEmpty()) {
                        items(pendingGates, key = { "gate_${it.id}" }) { gate ->
                            VeecoCard(borderColor = c.warn.copy(alpha = 0.35f)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    StatusPill("流程门禁", SemanticTone.WARN, showDot = true)
                                    Text(ui.lineName(gate.line), color = c.secondaryInk, fontSize = 12.sp)
                                }
                                Spacer(Modifier.height(8.dp))
                                Text(
                                    "${gate.workflowName} · ${gate.nodeTitle}",
                                    color = c.ink,
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.SemiBold
                                )
                                Spacer(Modifier.height(4.dp))
                                Text(gate.gatePrompt, color = c.secondaryInk, fontSize = 13.sp)
                                if (gate.preview.isNotBlank()) {
                                    Spacer(Modifier.height(6.dp))
                                    Text(
                                        TextClean.markdownPreview(gate.preview, 120),
                                        color = c.tertiaryInk,
                                        fontSize = 12.5.sp,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                                Spacer(Modifier.height(10.dp))
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                    SecondaryCapsuleButton("驳回") {
                                        scope.launch { store.rejectWorkflowGate(gate) }
                                    }
                                    Spacer(Modifier.width(8.dp))
                                    PrimaryCapsuleButton("放行继续", Icons.Rounded.Check) {
                                        scope.launch { store.approveWorkflowGate(gate) }
                                    }
                                }
                            }
                        }
                    }

                    if (decisionTasks.isNotEmpty()) {
                        items(decisionTasks, key = { "dec_${it.id}" }) { task ->
                            SwipeTask(task) {
                                DecisionActionCardItem(
                                    task = task,
                                    lineName = ui.lineName(task.line),
                                    store = store,
                                    onOpenTask = { onOpenTask(task.id) }
                                )
                            }
                        }
                    }

                    if (pendingCands.isNotEmpty()) {
                        items(pendingCands, key = { "cand_${it.id}" }) { cand ->
                            VeecoCard(borderColor = c.separator) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    StatusPill("待手动确认", SemanticTone.INFO, showDot = true)
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                        Text(ui.lineName(cand.line), color = c.secondaryInk, fontSize = 12.sp)
                                        if (cand.created > 0) {
                                            Text(TextClean.relativeTime(cand.created), color = c.tertiaryInk, fontSize = 11.5.sp)
                                        }
                                    }
                                }
                                Spacer(Modifier.height(8.dp))
                                Text(cand.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                if (cand.body.isNotBlank()) {
                                    Spacer(Modifier.height(4.dp))
                                    Text(
                                        TextClean.markdownPreview(cand.body, 120),
                                        color = c.secondaryInk,
                                        fontSize = 13.sp,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                                Spacer(Modifier.height(10.dp))
                                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                    SecondaryCapsuleButton("忽略") {
                                        scope.launch { store.ignoreCandidate(cand) }
                                    }
                                    Spacer(Modifier.width(8.dp))
                                    PrimaryCapsuleButton("确认并派工", Icons.Rounded.PlayArrow) {
                                        scope.launch { store.confirmCandidate(cand) }
                                    }
                                }
                            }
                        }
                    }

                    if (!overview && pendingTotal == 0) {
                        item(key = "empty_pending") {
                            EmptyTasksNotice(
                                title = "暂无待确认任务",
                                subtitle = "所有候选任务、Agent 提问与流程审批都已清空，可切到「Bot」随时下达新指令。",
                                icon = Icons.Rounded.TaskAlt
                            )
                        }
                    }
                }

                if (overview || segment == TaskSegment.ACTIVE) {
                    if (!overview && activeTasks.isEmpty()) {
                        item(key = "empty_active") {
                            EmptyTasksNotice(
                                title = "暂无进行中任务",
                                subtitle = "派工确认后，可在这里实时查看各执行引擎的推进摘要。",
                                icon = Icons.Rounded.Autorenew
                            )
                        }
                    } else {
                        activeTasks.groupBy { if (it.isRunning) "进行中" else "已暂停" }.forEach { (label, tasks) ->
                            item(key = "hdr_$label") { SectionLabel("$label (${tasks.size})") }
                            items(tasks, key = { "act_${it.id}" }) { task ->
                                SwipeTask(task) {
                                    ActiveTaskCardItem(
                                        task = task,
                                        lineName = ui.lineName(task.line),
                                        agentLabel = ui.agentDisplayName(task.agent),
                                        onOpenTask = onOpenTask
                                    )
                                }
                            }
                        }
                    }
                }

                if (segment == TaskSegment.DELIVERED) {
                    if (deliveredTasks.isEmpty()) {
                        item(key = "empty_delivered") {
                            EmptyTasksNotice(
                                title = "暂无新交付成果",
                                subtitle = "任务执行完成后会在此汇总交付摘要与产物，支持一键验收通过。",
                                icon = Icons.Rounded.Inventory2
                            )
                        }
                    } else {
                        items(deliveredTasks, key = { "del_${it.id}" }) { task ->
                            SwipeTask(task) {
                                DeliveryCardItem(
                                    task = task,
                                    lineName = ui.lineName(task.line),
                                    onOpen = { onOpenTask(task.id) },
                                    onAck = { scope.launch { store.ackTask(task) } }
                                )
                            }
                        }
                    }
                }

                if (overview || segment == TaskSegment.GOALS) {
                    if (!overview && scopedGoals.isEmpty()) {
                        item(key = "empty_goals") {
                            EmptyTasksNotice(
                                title = "暂无专项",
                                subtitle = "在「Bot」中发起跨阶段专项与里程碑，确认立项后会自动沉淀至此。",
                                icon = Icons.Rounded.AccountTree
                            )
                        }
                    } else {
                        if (overview && scopedGoals.isNotEmpty()) item(key = "hdr_goals") { SectionLabel("专项 (${scopedGoals.size})") }
                        items(scopedGoals, key = { "goal_${it.id}" }) { goal ->
                            GoalTreeCardItem(goal = goal, lineName = ui.lineName(goal.line))
                        }
                    }
                }
            }
        }
    }

    if (showArchivedSheet) {
        val archived = ui.scopedTasks.filter { it.isArchived }
        ModalBottomSheet(onDismissRequest = { showArchivedSheet = false }, containerColor = c.canvas) {
            Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 24.dp)) {
                Text(
                    "已归档任务 (${archived.size})",
                    color = c.ink,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(bottom = 12.dp)
                )
                if (archived.isEmpty()) {
                    Text("暂无已归档任务", color = c.secondaryInk, fontSize = 14.sp, modifier = Modifier.padding(vertical = 24.dp))
                } else {
                    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.heightIn(max = 420.dp)) {
                        items(archived, key = { it.id }) { task ->
                            VeecoCard(onClick = { showArchivedSheet = false; onOpenTask(task.id) }) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(task.title, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
                                        Text(ui.lineName(task.line), color = c.secondaryInk, fontSize = 12.sp)
                                    }
                                    SecondaryCapsuleButton("恢复") {
                                        scope.launch { store.toggleArchive("task", task.id, currentlyArchived = true) }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionLabel(text: String) {
    Text(text, color = VeecoTheme.colors.secondaryInk, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
}

@Composable
private fun DecisionActionCardItem(
    task: TaskSummary,
    lineName: String,
    store: WorkbenchStore,
    onOpenTask: () -> Unit
) {
    val c = VeecoTheme.colors
    val scope = rememberCoroutineScope()
    var isSubmitting by remember(task.id, task.revision) { mutableStateOf(false) }
    val question = task.pendingQuestion

    VeecoCard(
        borderColor = c.toneColor(task.statusTone).copy(alpha = 0.35f),
        onClick = onOpenTask
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            StatusPill(task.statusDisplayText, task.statusTone, showDot = true)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
                if (task.sortTimestamp > 0) {
                    Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(
            task.title,
            color = c.ink,
            fontSize = 15.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )

        if (task.isQuestion && question != null && question.effectivePrompt.isNotBlank()) {
            Spacer(Modifier.height(6.dp))
            Surface(
                shape = RoundedCornerShape(11.dp),
                color = c.elevated,
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        question.effectivePrompt,
                        color = c.ink,
                        fontSize = 13.sp,
                        lineHeight = 18.5.sp,
                        maxLines = 3,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (question.options.isNotEmpty()) {
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            question.options.take(4).forEachIndexed { idx, opt ->
                                Surface(
                                    onClick = {
                                        if (isSubmitting) return@Surface
                                        scope.launch {
                                            isSubmitting = true
                                            runCatching { store.api.answerQuestion(task.id, opt, idx, task.revision) }
                                                .onSuccess {
                                                    store.showToast("已回复并继续执行")
                                                    store.refresh(force = true)
                                                }
                                                .onFailure { store.showToast(it.message ?: "回复失败", isError = true) }
                                            isSubmitting = false
                                        }
                                    },
                                    shape = CircleShape,
                                    color = c.surface,
                                    border = BorderStroke(0.75.dp, c.separator)
                                ) {
                                    Text(
                                        opt,
                                        color = c.ink,
                                        fontSize = 12.sp,
                                        fontWeight = FontWeight.Medium,
                                        maxLines = 1,
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        } else if (task.isPlanConfirm) {
            val planText = task.plan?.summary?.takeIf { it.isNotBlank() }
                ?: task.plan?.steps?.take(2)?.joinToString(" · ").orEmpty()
                .ifBlank { task.cleanDeliveryPreview }
            if (planText.isNotBlank()) {
                Spacer(Modifier.height(5.dp))
                Text(planText, color = c.secondaryInk, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        } else if (task.cleanDeliveryPreview.isNotBlank()) {
            Spacer(Modifier.height(5.dp))
            Text(task.cleanDeliveryPreview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }

        Spacer(Modifier.height(10.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            SecondaryCapsuleButton("查看详情", onClick = onOpenTask)
            if (task.isPlanConfirm) {
                Spacer(Modifier.width(8.dp))
                PrimaryCapsuleButton("批准执行", Icons.Rounded.Check, isBusy = isSubmitting) {
                    scope.launch {
                        isSubmitting = true
                        runCatching { store.api.confirmPlan(task.id, "approve", task.revision) }
                            .onSuccess {
                                store.showToast("已批准计划并继续执行")
                                store.refresh(force = true)
                            }
                            .onFailure { store.showToast(it.message ?: "确认失败", isError = true) }
                        isSubmitting = false
                    }
                }
            } else if (task.isQuestion) {
                Spacer(Modifier.width(8.dp))
                PrimaryCapsuleButton("前往回复", Icons.AutoMirrored.Rounded.Reply, onClick = onOpenTask)
            }
        }
    }
}

@Composable
private fun ActiveTaskCardItem(
    task: TaskSummary,
    lineName: String,
    agentLabel: String,
    onOpenTask: (String) -> Unit
) {
    val c = VeecoTheme.colors
    val liveText = task.liveSummary.trim().ifBlank { task.cleanDeliveryPreview }
    VeecoCard(onClick = { onOpenTask(task.id) }) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                StatusPill(task.statusDisplayText, task.statusTone, showDot = true)
                if (task.agent.isNotBlank() && task.agent != "auto") {
                    Surface(shape = CircleShape, color = c.subtleFill) {
                        Row(
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            AgentVendorIcon(agent = task.agent, hint = agentLabel, size = 12.dp)
                            Text(agentLabel, color = c.secondaryInk, fontSize = 11.sp, fontWeight = FontWeight.Medium)
                        }
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
                if (task.sortTimestamp > 0) {
                    Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(
            task.title,
            color = c.ink,
            fontSize = 15.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )
        if (liveText.isNotBlank()) {
            Spacer(Modifier.height(6.dp))
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = c.elevated,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(7.dp)
                ) {
                    if (task.isRunning) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(12.dp),
                            strokeWidth = 1.6.dp,
                            color = c.info
                        )
                    }
                    Text(
                        liveText,
                        color = c.secondaryInk,
                        fontSize = 12.5.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f)
                    )
                }
            }
        }
    }
}

@Composable
private fun DeliveryCardItem(task: TaskSummary, lineName: String, onOpen: () -> Unit, onAck: () -> Unit) {
    val c = VeecoTheme.colors
    VeecoCard(
        borderColor = if (task.isUnackedDelivery) c.ok.copy(alpha = 0.32f) else c.separator,
        onClick = onOpen
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            StatusPill(
                text = if (task.isUnackedDelivery) "待验收" else "已验收",
                tone = if (task.isUnackedDelivery) SemanticTone.OK else SemanticTone.NEUTRAL,
                showDot = task.isUnackedDelivery
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
                if (task.sortTimestamp > 0) {
                    Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(task.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (task.cleanDeliveryPreview.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(task.cleanDeliveryPreview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 3, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.height(10.dp))
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            if (task.artifactsCount > 0) {
                Surface(shape = CircleShape, color = c.subtleFill) {
                    Row(
                        modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        Icon(Icons.Rounded.FolderOpen, null, tint = c.secondaryInk, modifier = Modifier.size(13.dp))
                        Text("${task.artifactsCount} 个产物", color = c.ink, fontSize = 11.5.sp, fontWeight = FontWeight.Medium)
                    }
                }
            }
            Spacer(Modifier.weight(1f))
            SecondaryCapsuleButton("阅读全文", onClick = onOpen)
            if (task.isUnackedDelivery) {
                Spacer(Modifier.width(8.dp))
                PrimaryCapsuleButton("验收通过", Icons.Rounded.Check, onClick = onAck)
            }
        }
    }
}

@Composable
private fun GoalTreeCardItem(goal: GoalItem, lineName: String) {
    val c = VeecoTheme.colors
    val pct = goal.effectiveProgress
    VeecoCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                StatusPill(
                    text = goal.statusDisplayText,
                    tone = goal.statusTone,
                    showDot = goal.statusTone == SemanticTone.INFO
                )
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
            }
            if (goal.updated > 0) {
                Text(TextClean.relativeTime(goal.updated), color = c.tertiaryInk, fontSize = 11.5.sp)
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(
            goal.title,
            color = c.ink,
            fontSize = 15.5.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )
        if (goal.summary.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(
                TextClean.markdownPreview(goal.summary, 140),
                color = c.secondaryInk,
                fontSize = 13.sp,
                lineHeight = 19.sp,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis
            )
        }
        Spacer(Modifier.height(12.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = if (goal.totalTasks > 0) "里程碑任务 ${goal.doneTasks}/${goal.totalTasks}" else "完成进度",
                color = c.secondaryInk,
                fontSize = 12.sp,
                fontWeight = FontWeight.Medium
            )
            Text(
                text = "$pct%",
                color = c.ink,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Bold
            )
        }
        Spacer(Modifier.height(6.dp))
        LinearProgressIndicator(
            progress = { (pct / 100f).coerceIn(0f, 1f) },
            modifier = Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(CircleShape),
            color = c.ink,
            trackColor = c.subtleFill
        )
    }
}

@Composable
private fun EmptyTasksNotice(title: String, subtitle: String, icon: ImageVector = Icons.Rounded.TaskAlt) {
    val c = VeecoTheme.colors
    Column(
        modifier = Modifier.fillMaxWidth().padding(vertical = 44.dp, horizontal = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Icon(icon, null, tint = c.tertiaryInk, modifier = Modifier.size(36.dp))
        Text(title, color = c.ink, fontSize = 15.5.sp, fontWeight = FontWeight.SemiBold)
        Text(subtitle, color = c.secondaryInk, fontSize = 13.sp, textAlign = TextAlign.Center, lineHeight = 19.sp)
    }
}

@Composable
private fun SwipeTaskCard(
    task: TaskSummary, open: Boolean, compact: Boolean, onOpenChange: (Boolean) -> Unit,
    onComplete: () -> Unit, onPin: () -> Unit, onArchive: () -> Unit, onDelete: () -> Unit,
    content: @Composable () -> Unit
) {
    val c = VeecoTheme.colors
    val canArchive = !task.isRunning && task.status != "remote"
    val count = 2 + (if (canArchive) 1 else 0) + (if (task.isUnackedDelivery) 1 else 0)
    val width = with(LocalDensity.current) { (56 * count).dp.toPx() }
    var drag by remember(task.id) { mutableFloatStateOf(0f) }
    val shift by animateFloatAsState(
        targetValue = ((if (open) -width else 0f) + drag).coerceIn(-width, 0f),
        animationSpec = if (drag == 0f) tween(180) else snap(), label = "taskSwipe"
    )
    @Composable
    fun Action(title: String, icon: ImageVector, color: Color = c.ink, action: () -> Unit) {
        Column(
            Modifier.width(56.dp).padding(horizontal = 2.dp).height(48.dp)
                .clip(RoundedCornerShape(12.dp)).background(color.copy(alpha = 0.08f))
                .clickable(enabled = open) { onOpenChange(false); action() },
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Icon(icon, null, tint = color, modifier = Modifier.size(17.dp))
            Text(title, color = color, fontSize = 12.sp, maxLines = 1)
        }
    }
    Box(
        Modifier.fillMaxWidth().clipToBounds()
            .horizontalSwipe(task.id, 36.dp, { drag = it }, { onOpenChange(it < 0) })
    ) {
        Box(if (compact) Modifier.padding(end = with(LocalDensity.current) { (-shift).toDp() })
            else Modifier.offset { IntOffset(shift.roundToInt(), 0) }) {
            content()
            if (open) Box(Modifier.matchParentSize().clickable(onClickLabel = "收起操作") { onOpenChange(false) })
        }
        if (open || shift < 0) {
            Row(Modifier.align(Alignment.CenterEnd).offset { IntOffset((width + shift).roundToInt(), 0) }) {
                if (task.isUnackedDelivery) Action("完成", Icons.Rounded.Check, action = onComplete)
                Action(if (task.isPinned) "取消置顶" else "置顶", Icons.Rounded.PushPin, action = onPin)
                if (canArchive) Action("归档", Icons.Rounded.Archive, action = onArchive)
                Action("删除", Icons.Rounded.DeleteOutline, c.danger, onDelete)
            }
        }
    }
}
