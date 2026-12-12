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
import androidx.compose.material.icons.automirrored.rounded.Reply
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.*
import com.veeco.mobile.ui.components.*
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch

enum class TaskSegment(val label: String) {
    PENDING("待拍板"),
    ACTIVE("推进中"),
    DELIVERED("新交付"),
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
    val scope = rememberCoroutineScope()

    var segment by remember { mutableStateOf(TaskSegment.PENDING) }
    var deliveredFilter by remember { mutableStateOf(DeliveredFilter.ALL) }
    var showLineMenu by remember { mutableStateOf(false) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var showArchivedSheet by remember { mutableStateOf(false) }

    LaunchedEffect(requestedSegment) {
        if (requestedSegment != null) {
            segment = requestedSegment
            onConsumedRequestedSegment()
        }
    }

    val pendingCands = remember(ui.scopedCandidates) {
        ui.scopedCandidates
            .filter { it.archivedAt == 0L }
            .sortedWith(compareByDescending<CandidateItem> { it.pinnedAt > 0 }.thenByDescending { it.created })
    }
    val pendingGates = remember(ui.scopedWorkflowGates) {
        ui.scopedWorkflowGates.sortedByDescending { it.startedAt }
    }
    val decisionTasks = remember(ui.scopedTasks) {
        ui.scopedTasks
            .filter { it.needsDecision }
            .sortedWith(compareByDescending<TaskSummary> { it.isPinned }.thenByDescending { it.sortTimestamp })
    }
    val activeTasks = remember(ui.scopedTasks) {
        ui.scopedTasks
            .filter { !it.isArchived && it.isRunning }
            .sortedWith(compareByDescending<TaskSummary> { it.isPinned }.thenByDescending { it.sortTimestamp })
    }
    val unackedCount = remember(ui.scopedTasks) {
        ui.scopedTasks.count { it.isUnackedDelivery }
    }
    val deliveredTasks = remember(ui.scopedTasks, deliveredFilter) {
        ui.scopedTasks
            .filter { !it.isArchived && it.status == "done" }
            .filter {
                when (deliveredFilter) {
                    DeliveredFilter.ALL -> true
                    DeliveredFilter.UNACKED -> it.isUnackedDelivery
                    DeliveredFilter.WITH_ARTIFACTS -> it.artifactsCount > 0
                }
            }
            .sortedWith(compareByDescending<TaskSummary> { it.isUnackedDelivery }.thenByDescending { it.sortTimestamp })
    }
    val scopedGoals = remember(ui.scopedGoals) {
        ui.scopedGoals.sortedWith(
            compareBy<GoalItem> { it.status == "done" || it.status == "completed" }
                .thenByDescending { it.updated }
        )
    }

    val pendingTotal = pendingGates.size + decisionTasks.size + pendingCands.size

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                title = { Text("看板", color = c.ink, fontWeight = FontWeight.Bold, fontSize = 22.sp) },
                navigationIcon = {
                    Box(modifier = Modifier.padding(start = 10.dp)) {
                        Surface(onClick = { showLineMenu = true }, shape = CircleShape, color = c.subtleFill) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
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
            // 4-Segment v0.3 Control (待拍板 | 推进中 | 新交付 | 目标树)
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
                    val badgeCount = when (seg) {
                        TaskSegment.PENDING -> pendingTotal
                        TaskSegment.ACTIVE -> activeTasks.size
                        TaskSegment.DELIVERED -> unackedCount
                        TaskSegment.GOALS -> 0
                    }
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(35.dp)
                            .clip(RoundedCornerShape(9.dp))
                            .background(if (selected) c.surface else Color.Transparent)
                            .clickable { segment = seg },
                        contentAlignment = Alignment.Center
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(
                                seg.label,
                                color = if (selected) c.ink else c.secondaryInk,
                                fontSize = 12.5.sp,
                                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                maxLines = 1
                            )
                            if (badgeCount > 0) {
                                Box(
                                    modifier = Modifier
                                        .clip(CircleShape)
                                        .background(if (selected) c.ink else c.ink.copy(alpha = 0.10f))
                                        .padding(horizontal = 5.dp, vertical = 1.dp),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        text = if (badgeCount > 99) "99+" else "$badgeCount",
                                        color = if (selected) c.onInk else c.ink,
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1
                                    )
                                }
                            }
                        }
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

            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                when (segment) {
                    TaskSegment.PENDING -> {
                        if (pendingGates.isNotEmpty()) {
                            item(key = "hdr_gates") { SectionLabel("流程审批门禁 (${pendingGates.size})") }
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
                            item(key = "hdr_decisions") { SectionLabel("待回复提问与确认 (${decisionTasks.size})") }
                            items(decisionTasks, key = { "dec_${it.id}" }) { task ->
                                DecisionActionCardItem(
                                    task = task,
                                    lineName = ui.lineName(task.line),
                                    store = store,
                                    onOpenTask = { onOpenTask(task.id) }
                                )
                            }
                        }

                        if (pendingCands.isNotEmpty()) {
                            item(key = "hdr_cands") { SectionLabel("待确认候选任务 (${pendingCands.size})") }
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

                        if (pendingGates.isEmpty() && decisionTasks.isEmpty() && pendingCands.isEmpty()) {
                            item(key = "empty_pending") {
                                EmptyTasksNotice(
                                    title = "当前没有待拍板任务",
                                    subtitle = "所有候选任务、Agent 提问与流程审批都已清空，可切到「Bot」随时下达新指令。",
                                    icon = Icons.Rounded.TaskAlt
                                )
                            }
                        }
                    }

                    TaskSegment.ACTIVE -> {
                        if (activeTasks.isEmpty()) {
                            item(key = "empty_active") {
                                EmptyTasksNotice(
                                    title = "暂无推进中任务",
                                    subtitle = "派工确认后，可在这里实时查看各执行引擎的推进摘要。",
                                    icon = Icons.Rounded.Autorenew
                                )
                            }
                        } else {
                            items(activeTasks, key = { "act_${it.id}" }) { task ->
                                ActiveTaskCardItem(
                                    task = task,
                                    lineName = ui.lineName(task.line),
                                    agentLabel = ui.agentDisplayName(task.agent),
                                    onOpenTask = onOpenTask
                                )
                            }
                        }
                    }

                    TaskSegment.DELIVERED -> {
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
                                DeliveryCardItem(
                                    task = task,
                                    lineName = ui.lineName(task.line),
                                    onOpen = { onOpenTask(task.id) },
                                    onAck = { scope.launch { store.ackTask(task) } }
                                )
                            }
                        }
                    }

                    TaskSegment.GOALS -> {
                        if (scopedGoals.isEmpty()) {
                            item(key = "empty_goals") {
                                EmptyTasksNotice(
                                    title = "暂无专项",
                                    subtitle = "在「Bot」中发起跨阶段专项与里程碑，确认立项后会自动沉淀至此。",
                                    icon = Icons.Rounded.AccountTree
                                )
                            }
                        } else {
                            items(scopedGoals, key = { "goal_${it.id}" }) { goal ->
                                GoalTreeCardItem(goal = goal, lineName = ui.lineName(goal.line))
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
                    CircularProgressIndicator(
                        modifier = Modifier.size(12.dp),
                        strokeWidth = 1.6.dp,
                        color = c.info
                    )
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
