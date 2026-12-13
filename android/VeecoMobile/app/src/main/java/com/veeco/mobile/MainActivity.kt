package com.veeco.mobile

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.lifecycleScope
import com.veeco.mobile.data.ConnectionManager
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.AppAppearance
import com.veeco.mobile.model.GalleryImageItem
import com.veeco.mobile.ui.components.ImageGalleryLightbox
import com.veeco.mobile.ui.components.ToastBanner
import com.veeco.mobile.ui.screens.*
import com.veeco.mobile.ui.theme.VeecoMobileTheme
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch

private val tabIconInk = SolidColor(Color.Black)

private val boardTabIcon = ImageVector.Builder("BoardTab", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M10.1 2.6H13.9C14.78 2.6 15.5 3.32 15.5 4.2C15.5 5.08 14.78 5.8 13.9 5.8" +
                "H10.1C9.22 5.8 8.5 5.08 8.5 4.2C8.5 3.32 9.22 2.6 10.1 2.6Z" +
                "M8.5 4.4H7.2C5.2 4.4 3.8 5.8 3.8 7.8V17.2C3.8 19.4 5.4 21.0 7.6 21.0H16.4" +
                "C18.6 21.0 20.2 19.4 20.2 17.2V7.8C20.2 5.8 18.8 4.4 16.8 4.4H15.5"
        ),
        stroke = tabIconInk,
        strokeLineWidth = 1.9f,
        strokeLineCap = StrokeCap.Round,
        strokeLineJoin = StrokeJoin.Round
    )
    addPath(
        pathData = addPathNodes("M8.8 13.8L11.1 16.0L15.4 11.5"),
        stroke = tabIconInk,
        strokeLineWidth = 2.0f,
        strokeLineCap = StrokeCap.Round,
        strokeLineJoin = StrokeJoin.Round
    )
}.build()

private val boardTabSelectedIcon = ImageVector.Builder("BoardTabSelected", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M10.00 2.20H14.00C14.99 2.20 15.80 3.01 15.80 4.00C15.80 4.99 14.99 5.80 14.00 5.80" +
                "H10.00C9.01 5.80 8.20 4.99 8.20 4.00C8.20 3.01 9.01 2.20 10.00 2.20Z"
        ),
        fill = tabIconInk
    )
    addPath(
        pathData = addPathNodes(
            "M7.6 4.4H6.8C4.7 4.4 3.4 5.7 3.4 7.8V17.4C3.4 19.8 5.0 21.4 7.4 21.4H16.6" +
                "C19.0 21.4 20.6 19.8 20.6 17.4V7.8C20.6 5.7 19.3 4.4 17.2 4.4H16.4V5.1" +
                "C16.4 6.5 15.3 7.5 13.9 7.5H10.1C8.7 7.5 7.6 6.5 7.6 5.1V4.4Z" +
                "M16.05 11.45C16.48 11.84 16.51 12.51 16.12 12.94L11.98 17.46" +
                "C11.58 17.90 10.90 17.92 10.48 17.51L8.15 15.25" +
                "C7.73 14.84 7.72 14.17 8.13 13.75C8.54 13.33 9.21 13.32 9.63 13.73" +
                "L11.18 15.23L14.56 11.52C14.95 11.09 15.62 11.06 16.05 11.45Z"
        ),
        pathFillType = PathFillType.EvenOdd,
        fill = tabIconInk
    )
}.build()

private val botTabIcon = ImageVector.Builder("BotTab", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M11.25 5.4C11.25 4.98 11.58 4.65 12.0 4.65C12.42 4.65 12.75 4.98 12.75 5.4V7.8H11.25V5.4Z" +
                "M12.0 5.9C12.2 3.6 14.2 2.2 16.9 2.5C16.6 4.9 14.7 6.3 12.2 6.1Z" +
                "M11.8 6.1C11.1 4.3 9.5 3.3 7.5 3.7C8.0 5.4 9.6 6.4 11.6 6.2Z" +
                "M9.00 12.52C9.65 12.52 10.18 13.18 10.18 14.00C10.18 14.82 9.65 15.48 9.00 15.48" +
                "C8.35 15.48 7.82 14.82 7.82 14.00C7.82 13.18 8.35 12.52 9.00 12.52Z" +
                "M15.00 12.52C15.65 12.52 16.18 13.18 16.18 14.00C16.18 14.82 15.65 15.48 15.00 15.48" +
                "C14.35 15.48 13.82 14.82 13.82 14.00C13.82 13.18 14.35 12.52 15.00 12.52Z"
        ),
        fill = tabIconInk
    )
    addPath(
        pathData = addPathNodes(
            "M3.8 14.8C3.8 10.4 7.2 7.6 12.0 7.6C16.8 7.6 20.2 10.4 20.2 14.8" +
                "C20.2 18.7 17.0 20.7 12.0 20.7C7.0 20.7 3.8 18.7 3.8 14.8Z"
        ),
        stroke = tabIconInk,
        strokeLineWidth = 1.9f,
        strokeLineJoin = StrokeJoin.Round
    )
    addPath(
        pathData = addPathNodes("M10.45 16.45C11.2 17.3 12.8 17.3 13.55 16.45"),
        stroke = tabIconInk,
        strokeLineWidth = 1.55f,
        strokeLineCap = StrokeCap.Round
    )
}.build()

private val botTabSelectedIcon = ImageVector.Builder("BotTabSelected", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M11.2 5.4C11.2 4.96 11.56 4.6 12.0 4.6C12.44 4.6 12.8 4.96 12.8 5.4V7.6H11.2V5.4Z" +
                "M12.0 5.9C12.2 3.5 14.3 2.1 17.1 2.4C16.8 4.9 14.8 6.4 12.2 6.2Z" +
                "M11.8 6.1C11.1 4.2 9.4 3.2 7.3 3.6C7.8 5.4 9.5 6.5 11.6 6.3Z"
        ),
        fill = tabIconInk
    )
    addPath(
        pathData = addPathNodes(
            "M3.4 14.8C3.4 10.1 7.0 7.2 12.0 7.2C17.0 7.2 20.6 10.1 20.6 14.8" +
                "C20.6 19.0 17.2 21.1 12.0 21.1C6.8 21.1 3.4 19.0 3.4 14.8Z" +
                "M8.90 12.35C9.59 12.35 10.15 13.04 10.15 13.90C10.15 14.76 9.59 15.45 8.90 15.45" +
                "C8.21 15.45 7.65 14.76 7.65 13.90C7.65 13.04 8.21 12.35 8.90 12.35Z" +
                "M15.10 12.35C15.79 12.35 16.35 13.04 16.35 13.90C16.35 14.76 15.79 15.45 15.10 15.45" +
                "C14.41 15.45 13.85 14.76 13.85 13.90C13.85 13.04 14.41 12.35 15.10 12.35Z" +
                "M9.90 17.02C11.30 18.09 12.70 18.09 14.10 17.02C14.41 16.77 14.46 16.32 14.22 16.00" +
                "C13.97 15.69 13.52 15.64 13.20 15.88C12.40 16.55 11.60 16.55 10.80 15.88" +
                "C10.48 15.64 10.03 15.69 9.78 16.00C9.54 16.32 9.59 16.77 9.90 17.02Z"
        ),
        pathFillType = PathFillType.EvenOdd,
        fill = tabIconInk
    )
}.build()

private val workbenchTabIcon = ImageVector.Builder("WorkbenchTab", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M7.8 4.2H16.2C18.74 4.2 20.8 6.26 20.8 8.8V15.2C20.8 17.74 18.74 19.8 16.2 19.8" +
                "H7.8C5.26 19.8 3.2 17.74 3.2 15.2V8.8C3.2 6.26 5.26 4.2 7.8 4.2Z"
        ),
        stroke = tabIconInk,
        strokeLineWidth = 1.9f,
        strokeLineJoin = StrokeJoin.Round
    )
    addPath(
        pathData = addPathNodes("M7.0 9.6H12.2M11.8 14.4H17.0"),
        stroke = tabIconInk,
        strokeLineWidth = 2.0f,
        strokeLineCap = StrokeCap.Round
    )
    addPath(
        pathData = addPathNodes(
            "M15.80 8.05C16.66 8.05 17.35 8.74 17.35 9.60C17.35 10.46 16.66 11.15 15.80 11.15" +
                "C14.94 11.15 14.25 10.46 14.25 9.60C14.25 8.74 14.94 8.05 15.80 8.05Z" +
                "M8.20 12.85C9.06 12.85 9.75 13.54 9.75 14.40C9.75 15.26 9.06 15.95 8.20 15.95" +
                "C7.34 15.95 6.65 15.26 6.65 14.40C6.65 13.54 7.34 12.85 8.20 12.85Z"
        ),
        fill = tabIconInk
    )
}.build()

private val workbenchTabSelectedIcon = ImageVector.Builder("WorkbenchTabSelected", 24.dp, 24.dp, 24f, 24f).apply {
    addPath(
        pathData = addPathNodes(
            "M7.40 3.80H16.60C19.14 3.80 21.20 5.86 21.20 8.40V15.60C21.20 18.14 19.14 20.20 16.60 20.20" +
                "H7.40C4.86 20.20 2.80 18.14 2.80 15.60V8.40C2.80 5.86 4.86 3.80 7.40 3.80Z" +
                "M7.40 8.40H11.60C12.26 8.40 12.80 8.94 12.80 9.60C12.80 10.26 12.26 10.80 11.60 10.80" +
                "H7.40C6.74 10.80 6.20 10.26 6.20 9.60C6.20 8.94 6.74 8.40 7.40 8.40Z" +
                "M16.00 7.85C16.97 7.85 17.75 8.63 17.75 9.60C17.75 10.57 16.97 11.35 16.00 11.35" +
                "C15.03 11.35 14.25 10.57 14.25 9.60C14.25 8.63 15.03 7.85 16.00 7.85Z" +
                "M8.00 12.65C8.97 12.65 9.75 13.43 9.75 14.40C9.75 15.37 8.97 16.15 8.00 16.15" +
                "C7.03 16.15 6.25 15.37 6.25 14.40C6.25 13.43 7.03 12.65 8.00 12.65Z" +
                "M12.40 13.20H16.60C17.26 13.20 17.80 13.74 17.80 14.40C17.80 15.06 17.26 15.60 16.60 15.60" +
                "H12.40C11.74 15.60 11.20 15.06 11.20 14.40C11.20 13.74 11.74 13.20 12.40 13.20Z"
        ),
        pathFillType = PathFillType.EvenOdd,
        fill = tabIconInk
    )
}.build()

enum class MainTab(val label: String, val icon: ImageVector, val selectedIcon: ImageVector) {
    TASKS("看板", boardTabIcon, boardTabSelectedIcon),
    CHAT("Bot", botTabIcon, botTabSelectedIcon),
    TERMINAL("工作台", workbenchTabIcon, workbenchTabSelectedIcon)
}

data class GalleryPresentation(val items: List<GalleryImageItem>, val initialID: String)

class MainActivity : ComponentActivity() {
    private lateinit var connection: ConnectionManager
    private lateinit var store: WorkbenchStore

    private val initialTabState = mutableStateOf(MainTab.TASKS)
    private val initialChatRouteState = mutableStateOf<ChatRoute?>(null)
    private val initialShowSwitcherState = mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        connection = ConnectionManager(applicationContext, lifecycleScope)
        store = WorkbenchStore(connection, lifecycleScope)

        handleIncomingIntent(intent)

        setContent {
            val connState by connection.state.collectAsState()
            VeecoMobileTheme(appearance = connState.appearance) {
                VeecoAppRoot(
                    store = store,
                    connection = connection,
                    initialTab = initialTabState.value,
                    initialChatRoute = initialChatRouteState.value,
                    initialShowSwitcher = initialShowSwitcherState.value
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIncomingIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        store.startPolling()
        if (connection.state.value.profile != null) {
            lifecycleScope.launch {
                connection.resolveEndpoint(forceReconnect = false)
                store.refresh(force = false)
            }
        }
    }

    override fun onPause() {
        super.onPause()
        store.stopPolling()
    }

    override fun onDestroy() {
        super.onDestroy()
        connection.cleanup()
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        // Deep-link pairing: veeco://pair?...
        intent.dataString?.takeIf { it.startsWith("veeco://", ignoreCase = true) }?.let { uri ->
            connection.applyPairInput(uri)
        }
        // Debug / QA automation launch extras (only active in debuggable builds)
        if (BuildConfig.DEBUG) {
            val dbgUrl = intent.getStringExtra("veeco_url")
            val dbgCode = intent.getStringExtra("veeco_code")
            val dbgHost = intent.getStringExtra("veeco_host") ?: "MacBook Pro"
            if (!dbgUrl.isNullOrBlank() || !dbgCode.isNullOrBlank()) {
                connection.applyDebugOverride(dbgUrl, dbgCode, dbgHost)
            }
            when (intent.getStringExtra("veeco_theme")?.lowercase()) {
                "light" -> connection.setAppearance(AppAppearance.LIGHT)
                "dark" -> connection.setAppearance(AppAppearance.DARK)
                "system" -> connection.setAppearance(AppAppearance.SYSTEM)
            }
            when (intent.getStringExtra("veeco_tab")?.lowercase()) {
                "tasks", "board" -> initialTabState.value = MainTab.TASKS
                "chat", "bot" -> initialTabState.value = MainTab.CHAT
                "terminal", "workbench" -> initialTabState.value = MainTab.TERMINAL
            }
            if (intent.getBooleanExtra("veeco_newchat", false)) {
                initialTabState.value = MainTab.CHAT
                initialChatRouteState.value = null
            }
            intent.getStringExtra("veeco_task")?.takeIf { it.isNotBlank() }?.let { tid ->
                initialTabState.value = MainTab.CHAT
                initialChatRouteState.value = ChatRoute.Task(tid)
            }
            if (intent.getBooleanExtra("veeco_switcher", false)) {
                initialTabState.value = MainTab.CHAT
                initialShowSwitcherState.value = true
            }
        }
    }
}

@Composable
private fun VeecoAppRoot(
    store: WorkbenchStore,
    connection: ConnectionManager,
    initialTab: MainTab,
    initialChatRoute: ChatRoute?,
    initialShowSwitcher: Boolean
) {
    val c = VeecoTheme.colors
    val connState by connection.state.collectAsState()
    val ui by store.ui.collectAsState()
    val scope = rememberCoroutineScope()

    var selectedTab by remember(initialTab) { mutableStateOf(initialTab) }
    var pushedChatRoute by remember(initialChatRoute) { mutableStateOf<ChatRoute?>(initialChatRoute) }
    var pushedTaskFromTasksTab by remember { mutableStateOf<String?>(null) }
    var pushedTerminalSub by remember { mutableStateOf<TerminalSubPage?>(null) }
    var boardRequestedSegment by remember { mutableStateOf<TaskSegment?>(null) }

    var showManualSheet by remember { mutableStateOf(false) }
    var manualPrefillLan by remember { mutableStateOf("") }
    var manualPrefillHost by remember { mutableStateOf("") }
    var showComposeSheet by remember { mutableStateOf(false) }
    var showSessionSwitcher by remember(initialShowSwitcher) { mutableStateOf(initialShowSwitcher) }
    var gallery by remember { mutableStateOf<GalleryPresentation?>(null) }

    // System back button handling for pushed full-screen routes & Grok Full-Screen Bot tab
    val hasPushedDetail = pushedChatRoute != null || pushedTaskFromTasksTab != null || pushedTerminalSub != null
    BackHandler(enabled = hasPushedDetail || selectedTab == MainTab.CHAT) {
        when {
            pushedChatRoute != null -> pushedChatRoute = null
            pushedTaskFromTasksTab != null -> pushedTaskFromTasksTab = null
            pushedTerminalSub != null -> pushedTerminalSub = null
            selectedTab == MainTab.CHAT -> selectedTab = MainTab.TASKS
        }
    }

    Box(modifier = Modifier.fillMaxSize().background(c.background)) {
        when {
            connState.profile == null -> {
                OnboardingScreen(
                    connection = connection,
                    onOpenManual = { lan, host ->
                        manualPrefillLan = lan
                        manualPrefillHost = host
                        showManualSheet = true
                    }
                )
            }

            connState.requiresPairing || connState.sessionToken.isNullOrBlank() -> {
                PairAuthorizationScreen(
                    connection = connection,
                    onOpenManual = {
                        manualPrefillLan = ""
                        manualPrefillHost = ""
                        showManualSheet = true
                    }
                )
            }

            // Full-screen pushed screens (NavigationBar cleanly hidden — zero bottom stacking!)
            pushedChatRoute != null -> {
                when (val route = pushedChatRoute!!) {
                    ChatRoute.NewChat -> GrokBotScreen(
                        store = store,
                        onBackToBoard = {
                            pushedChatRoute = null
                            selectedTab = MainTab.TASKS
                        },
                        onGoToPendingBoard = {
                            pushedChatRoute = null
                            boardRequestedSegment = TaskSegment.PENDING
                            selectedTab = MainTab.TASKS
                        },
                        onOpenRoute = { next ->
                            pushedChatRoute = if (next == ChatRoute.NewChat) null else next
                        },
                        onOpenBotSwitcher = { showSessionSwitcher = true },
                        onOpenComposeSheet = { showComposeSheet = true },
                        onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                    )
                    is ChatRoute.Thread -> ChatConversationScreen(
                        threadID = route.id,
                        store = store,
                        onBack = { pushedChatRoute = null },
                        onSwitchRoute = { next ->
                            pushedChatRoute = if (next == ChatRoute.NewChat) null else next
                        },
                        onOpenSwitcher = { showSessionSwitcher = true },
                        onOpenComposeSheet = { showComposeSheet = true },
                        onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                    )
                    is ChatRoute.Task -> TaskDetailScreen(
                        taskID = route.id,
                        embeddedInChat = true,
                        store = store,
                        onBack = { pushedChatRoute = null },
                        onOpenSessionSwitcher = { showSessionSwitcher = true },
                        onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                    )
                }
            }

            pushedTaskFromTasksTab != null -> {
                TaskDetailScreen(
                    taskID = pushedTaskFromTasksTab!!,
                    embeddedInChat = false,
                    store = store,
                    onBack = { pushedTaskFromTasksTab = null },
                    onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                )
            }

            pushedTerminalSub != null -> {
                TerminalSubPageScreen(
                    page = pushedTerminalSub!!,
                    store = store,
                    onBack = { pushedTerminalSub = null },
                    onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                )
            }

            // Grok Full-Screen Bot Mode (NavigationBar auto-hidden whenever selectedTab == MainTab.CHAT)
            selectedTab == MainTab.CHAT -> {
                GrokBotScreen(
                    store = store,
                    onBackToBoard = { selectedTab = MainTab.TASKS },
                    onGoToPendingBoard = {
                        boardRequestedSegment = TaskSegment.PENDING
                        selectedTab = MainTab.TASKS
                    },
                    onOpenRoute = { next ->
                        pushedChatRoute = if (next == ChatRoute.NewChat) null else next
                    },
                    onOpenBotSwitcher = { showSessionSwitcher = true },
                    onOpenComposeSheet = { showComposeSheet = true },
                    onOpenGallery = { items, id -> gallery = GalleryPresentation(items, id) }
                )
            }

            // 3-Tab Root Shell (看板 | Bot | 工作台)
            else -> {
                Scaffold(
                    containerColor = c.canvas,
                    bottomBar = {
                        NavigationBar(
                            containerColor = c.surface,
                            tonalElevation = 0.dp
                        ) {
                            MainTab.entries.forEach { tab ->
                                val selected = selectedTab == tab
                                NavigationBarItem(
                                    selected = selected,
                                    onClick = { selectedTab = tab },
                                    icon = {
                                        val tabIcon = if (selected) tab.selectedIcon else tab.icon
                                        if (tab == MainTab.TASKS && ui.actionableTasksCount > 0) {
                                            BadgedBox(badge = {
                                                Badge(containerColor = c.danger, contentColor = androidx.compose.ui.graphics.Color.White) {
                                                    Text("${ui.actionableTasksCount}")
                                                }
                                            }) {
                                                Icon(tabIcon, tab.label)
                                            }
                                        } else {
                                            Icon(tabIcon, tab.label)
                                        }
                                    },
                                    label = {
                                        Text(tab.label, fontSize = 11.5.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
                                    },
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = c.ink,
                                        selectedTextColor = c.ink,
                                        indicatorColor = c.subtleFill,
                                        unselectedIconColor = c.secondaryInk,
                                        unselectedTextColor = c.secondaryInk
                                    )
                                )
                            }
                        }
                    }
                ) { padding ->
                    Column(modifier = Modifier.fillMaxSize().padding(bottom = padding.calculateBottomPadding())) {
                        if (connState.shouldShowOfflineBanner) {
                            Surface(color = c.surface, shadowElevation = 1.dp) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .statusBarsPadding()
                                        .padding(horizontal = 14.dp, vertical = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                                ) {
                                    Icon(Icons.Rounded.WifiOff, null, tint = c.warn, modifier = Modifier.size(18.dp))
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text("连接已中断", color = c.ink, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                                        Text(
                                            connState.statusMessage.ifBlank { "请确认 Mac 开机联网不休眠" },
                                            color = c.secondaryInk,
                                            fontSize = 11.sp,
                                            maxLines = 1
                                        )
                                    }
                                    TextButton(onClick = { scope.launch { connection.resolveEndpoint(true) } }) {
                                        Text("重连", color = c.ink, fontWeight = FontWeight.SemiBold)
                                    }
                                }
                            }
                        }

                        Box(modifier = Modifier.weight(1f)) {
                            when (selectedTab) {
                                MainTab.TASKS -> TasksScreen(
                                    store = store,
                                    requestedSegment = boardRequestedSegment,
                                    onConsumedRequestedSegment = { boardRequestedSegment = null },
                                    onOpenTask = { pushedTaskFromTasksTab = it },
                                    onOpenComposeSheet = { showComposeSheet = true },
                                    onOpenArtifactsBrowser = { pushedTerminalSub = TerminalSubPage.ARTIFACTS }
                                )
                                MainTab.TERMINAL -> TerminalScreen(
                                    store = store,
                                    onOpenManualConfig = {
                                        manualPrefillLan = ""
                                        manualPrefillHost = ""
                                        showManualSheet = true
                                    },
                                    onOpenSubPage = { pushedTerminalSub = it }
                                )
                                MainTab.CHAT -> Unit
                            }
                        }
                    }
                }
            }
        }

        // Top Toast Banner
        AnimatedVisibility(
            visible = ui.toast != null,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .statusBarsPadding()
                .padding(top = 10.dp, start = 20.dp, end = 20.dp)
        ) {
            ui.toast?.let { ToastBanner(it) }
        }
    }

    if (showManualSheet) {
        ManualConfigSheet(
            connection = connection,
            initialLan = manualPrefillLan,
            initialHost = manualPrefillHost,
            onDismiss = { showManualSheet = false }
        )
    }

    if (showComposeSheet) {
        ComposeTaskBottomSheet(
            store = store,
            onCreatedTask = { newID ->
                selectedTab = MainTab.CHAT
                pushedChatRoute = ChatRoute.Task(newID)
            },
            onDismiss = { showComposeSheet = false }
        )
    }

    if (showSessionSwitcher) {
        SessionSwitcherBottomSheet(
            activeRoute = pushedChatRoute,
            store = store,
            onSelectBot = { memberId ->
                showSessionSwitcher = false
                pushedChatRoute = null
                selectedTab = MainTab.CHAT
                store.selectBotMember(memberId)
            },
            onSelect = { next ->
                showSessionSwitcher = false
                selectedTab = MainTab.CHAT
                pushedChatRoute = if (next == ChatRoute.NewChat) null else next
            },
            onDismiss = { showSessionSwitcher = false }
        )
    }

    gallery?.let { g ->
        ImageGalleryLightbox(
            items = g.items,
            initialID = g.initialID,
            store = store,
            onDismiss = { gallery = null }
        )
    }
}
