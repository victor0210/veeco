package com.veeco.mobile.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch

enum class TaskSegment(val label: String) {
    PENDING("待处理"),
    RUNNING("进行中"),
    DELIVERED("已交付"),
    ALL("全部")
}

enum class DeliveredFilter(val label: String) {
    ALL("全部"),
    UNACKED("待验收"),
    WITH_ARTIFACTS("仅看含产物")
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TasksScreen(
    store: WorkbenchStore,
    onOpenTask: (String) -> Unit,
    onOpenComposeSheet: () -> Unit,
    onOpenArtifactsBrowser: () -> Unit
) {
    val c = VeecoTheme.colors
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()

    var segment by remember { mutableStateOf(TaskSegment.PENDING) }
    var deliveredFilter by remember { mutableStateOf(DeliveredFilter.ALL) }
    var searchText by remember { mutableStateOf("") }
    var showLineMenu by remember { mutableStateOf(false) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var showArchivedSheet by remember { mutableStateOf(false) }

    fun matches(vararg fields: String): Boolean {
        val q = searchText.trim()
        if (q.isEmpty()) return true
        return fields.any { it.contains(q, ignoreCase = true) }
    }

    val pendingCands = remember(ui.scopedCandidates, searchText) {
        ui.scopedCandidates.filter { it.archivedAt == 0L && matches(it.title, it.body) }
    }
    val pendingGates = remember(ui.scopedWorkflowGates, searchText) {
        ui.scopedWorkflowGates.filter { matches(it.workflowName, it.nodeTitle, it.gatePrompt) }
    }
    val decisionTasks = remember(ui.scopedTasks, searchText) {
        ui.scopedTasks.filter { it.needsDecision && matches(it.title, it.bodyExcerpt) }
    }
    val unackedDeliveries = remember(ui.scopedTasks, searchText) {
        ui.scopedTasks.filter { it.isUnackedDelivery && matches(it.title, it.deliveryExcerpt) }
            .sortedByDescending { it.sortTimestamp }
    }
    val runningTasks = remember(ui.scopedTasks, searchText) {
        ui.scopedTasks.filter { !it.isArchived && it.isRunning && matches(it.title, it.liveSummary) }
            .sortedByDescending { it.sortTimestamp }
    }
    val deliveredTasks = remember(ui.scopedTasks, deliveredFilter, searchText) {
        ui.scopedTasks.filter { !it.isArchived && it.status == "done" && matches(it.title, it.deliveryExcerpt, it.bodyExcerpt) }
            .filter {
                when (deliveredFilter) {
                    DeliveredFilter.ALL -> true
                    DeliveredFilter.UNACKED -> it.isUnackedDelivery
                    DeliveredFilter.WITH_ARTIFACTS -> it.artifactsCount > 0
                }
            }
            .sortedWith(compareByDescending<TaskSummary> { it.isUnackedDelivery }.thenByDescending { it.sortTimestamp })
    }
    val allTasks = remember(ui.recentActiveTasks, searchText) {
        ui.recentActiveTasks.filter { matches(it.title, it.deliveryExcerpt, it.bodyExcerpt) }
    }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = { Text("任务", color = c.ink, fontWeight = FontWeight.Bold, fontSize = 22.sp) },
                navigationIcon = {
                    Box(modifier = Modifier.padding(start = 10.dp)) {
                        Surface(onClick = { showLineMenu = true }, shape = CircleShape, color = c.subtleFill) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Text(ui.lineName(ui.selectedLineID), color = c.ink, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                                Icon(Icons.Rounded.KeyboardArrowDown, null, tint = c.secondaryInk, modifier = Modifier.size(15.dp))
                            }
                        }
                        DropdownMenu(expanded = showLineMenu, onDismissRequest = { showLineMenu = false }) {
                            DropdownMenuItem(text = { Text("全部项目") }, onClick = { store.selectLine(""); showLineMenu = false })
                            ui.state.lines.forEach { org ->
                                DropdownMenuItem(text = { Text(org.name) }, onClick = { store.selectLine(org.id); showLineMenu = false })
                            }
                        }
                    }
                },
                actions = {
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
                        }
                    }
                }
            )
        }
    ) { padding ->
        Column(modifier = Modifier.fillMaxSize().padding(padding)) {
            // 4-Segment Control (待处理 | 进行中 | 已交付 | 全部)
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
                            .height(34.dp)
                            .clip(RoundedCornerShape(9.dp))
                            .background(if (selected) c.surface else androidx.compose.ui.graphics.Color.Transparent)
                            .clickable { segment = seg },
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
                            onClick = { deliveredFilter = f },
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

            if (segment == TaskSegment.ALL) {
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = c.surface,
                    border = BorderStroke(0.75.dp, c.separator),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(Icons.Rounded.Search, null, tint = c.tertiaryInk, modifier = Modifier.size(18.dp))
                        Box(modifier = Modifier.weight(1f)) {
                            if (searchText.isEmpty()) Text("搜索任务、审批或交付", color = c.tertiaryInk, fontSize = 14.sp)
                            androidx.compose.foundation.text.BasicTextField(
                                value = searchText,
                                onValueChange = { searchText = it },
                                singleLine = true,
                                textStyle = LocalTextStyle.current.copy(color = c.ink, fontSize = 14.sp),
                                cursorBrush = androidx.compose.ui.graphics.SolidColor(c.ink),
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                    }
                }
            }

            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                when (segment) {
                    TaskSegment.PENDING -> {
                        if (pendingGates.isNotEmpty() || decisionTasks.isNotEmpty() || pendingCands.isNotEmpty()) {
                            item { SectionLabel("待你拍板") }
                            items(pendingGates, key = { "gate_${it.id}" }) { gate ->
                                VeecoCard(borderColor = c.warn.copy(alpha = 0.35f)) {
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        StatusPill("流程门禁", SemanticTone.WARN, showDot = true)
                                        Text(ui.lineName(gate.line), color = c.secondaryInk, fontSize = 12.sp)
                                    }
                                    Spacer(Modifier.height(8.dp))
                                    Text("${gate.workflowName} · ${gate.nodeTitle}", color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                    Spacer(Modifier.height(4.dp))
                                    Text(gate.gatePrompt, color = c.secondaryInk, fontSize = 13.sp)
                                    Spacer(Modifier.height(10.dp))
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                        SecondaryCapsuleButton("驳回") { scope.launch { store.rejectWorkflowGate(gate) } }
                                        Spacer(Modifier.width(8.dp))
                                        PrimaryCapsuleButton("放行继续", Icons.Rounded.Check) { scope.launch { store.approveWorkflowGate(gate) } }
                                    }
                                }
                            }
                            items(decisionTasks, key = { "dec_${it.id}" }) { task ->
                                TaskCardItem(task, ui.lineName(task.line), onOpenTask = onOpenTask)
                            }
                            items(pendingCands, key = { "cand_${it.id}" }) { cand ->
                                VeecoCard(borderColor = c.info.copy(alpha = 0.32f)) {
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        StatusPill("待确认任务", SemanticTone.INFO, showDot = true)
                                        Text(ui.lineName(cand.line), color = c.secondaryInk, fontSize = 12.sp)
                                    }
                                    Spacer(Modifier.height(8.dp))
                                    Text(cand.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                    if (cand.body.isNotBlank()) {
                                        Spacer(Modifier.height(4.dp))
                                        Text(TextClean.markdownPreview(cand.body, 110), color = c.secondaryInk, fontSize = 13.sp, maxLines = 2)
                                    }
                                    Spacer(Modifier.height(10.dp))
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                        SecondaryCapsuleButton("忽略") { scope.launch { store.ignoreCandidate(cand) } }
                                        Spacer(Modifier.width(8.dp))
                                        PrimaryCapsuleButton("确认并派工", Icons.Rounded.PlayArrow) { scope.launch { store.confirmCandidate(cand) } }
                                    }
                                }
                            }
                        }

                        if (unackedDeliveries.isNotEmpty()) {
                            item { SectionLabel("待验收交付 (${unackedDeliveries.size})") }
                            items(unackedDeliveries, key = { "unack_${it.id}" }) { task ->
                                DeliveryCardItem(task, ui.lineName(task.line), onOpen = { onOpenTask(task.id) }) {
                                    scope.launch { store.ackTask(task) }
                                }
                            }
                        }

                        if (runningTasks.isNotEmpty()) {
                            item { SectionLabel("正在推进 (${runningTasks.size})") }
                            items(runningTasks, key = { "run_${it.id}" }) { task ->
                                TaskCardItem(task, ui.lineName(task.line), onOpenTask = onOpenTask)
                            }
                        }

                        if (pendingGates.isEmpty() && decisionTasks.isEmpty() && pendingCands.isEmpty() && unackedDeliveries.isEmpty() && runningTasks.isEmpty()) {
                            item { EmptyTasksNotice("当前没有待处理事项", "所有审批和交付都已清空，去「对话」发一个新指令吧。") }
                        }
                    }

                    TaskSegment.RUNNING -> {
                        if (runningTasks.isEmpty()) {
                            item { EmptyTasksNotice("暂无进行中任务", "派工后可在这里实时追踪各引擎的推进状态。") }
                        } else {
                            items(runningTasks, key = { "r_${it.id}" }) { task ->
                                TaskCardItem(task, ui.lineName(task.line), onOpenTask = onOpenTask)
                            }
                        }
                    }

                    TaskSegment.DELIVERED -> {
                        if (deliveredTasks.isEmpty()) {
                            item { EmptyTasksNotice("暂无符合条件的已交付成果", "切换上方筛选条件或等待当前任务交付。") }
                        } else {
                            items(deliveredTasks, key = { "d_${it.id}" }) { task ->
                                DeliveryCardItem(task, ui.lineName(task.line), onOpen = { onOpenTask(task.id) }) {
                                    scope.launch { store.ackTask(task) }
                                }
                            }
                        }
                    }

                    TaskSegment.ALL -> {
                        if (allTasks.isEmpty()) {
                            item { EmptyTasksNotice("没有匹配的任务", "换个关键词或项目筛选再试试。") }
                        } else {
                            items(allTasks.take(60), key = { "a_${it.id}" }) { task ->
                                TaskCardItem(task, ui.lineName(task.line), onOpenTask = onOpenTask)
                            }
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
                Text("已归档任务 (${archived.size})", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 12.dp))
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
private fun TaskCardItem(task: TaskSummary, lineName: String, onOpenTask: (String) -> Unit) {
    val c = VeecoTheme.colors
    VeecoCard(
        borderColor = if (task.needsDecision) c.toneColor(task.statusTone).copy(alpha = 0.35f) else c.separator,
        onClick = { onOpenTask(task.id) }
    ) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            StatusPill(task.statusDisplayText, task.statusTone, showDot = true)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
                if (task.sortTimestamp > 0) {
                    Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(task.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
        val preview = if (task.isRunning && task.liveSummary.isNotBlank()) task.liveSummary else task.cleanDeliveryPreview
        if (preview.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(preview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        if (task.artifactsCount > 0 || task.turnsCount > 1) {
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                if (task.artifactsCount > 0) {
                    Text("📁 ${task.artifactsCount} 产物", color = c.secondaryInk, fontSize = 12.sp)
                }
                if (task.turnsCount > 1) {
                    Text("${task.turnsCount} 轮对话", color = c.tertiaryInk, fontSize = 12.sp)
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
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            StatusPill(
                text = if (task.isUnackedDelivery) "待验收" else "已验收",
                tone = if (task.isUnackedDelivery) SemanticTone.OK else SemanticTone.NEUTRAL,
                showDot = task.isUnackedDelivery
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(lineName, color = c.secondaryInk, fontSize = 12.sp)
                if (task.sortTimestamp > 0) {
                    Text(TextClean.relativeTime(task.sortTimestamp), color = c.tertiaryInk, fontSize = 11.5.sp)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(task.title, color = c.ink, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
        if (task.cleanDeliveryPreview.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(task.cleanDeliveryPreview, color = c.secondaryInk, fontSize = 13.sp, maxLines = 3, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.height(10.dp))
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            if (task.artifactsCount > 0) {
                Text("📁 ${task.artifactsCount} 个产物", color = c.secondaryInk, fontSize = 12.sp)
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
private fun EmptyTasksNotice(title: String, subtitle: String) {
    val c = VeecoTheme.colors
    Column(
        modifier = Modifier.fillMaxWidth().padding(vertical = 42.dp, horizontal = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Icon(Icons.Rounded.TaskAlt, null, tint = c.tertiaryInk, modifier = Modifier.size(36.dp))
        Text(title, color = c.ink, fontSize = 15.5.sp, fontWeight = FontWeight.SemiBold)
        Text(subtitle, color = c.secondaryInk, fontSize = 13.sp)
    }
}
