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
import androidx.compose.ui.graphics.vector.ImageVector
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

enum class MainTab(val label: String, val icon: ImageVector) {
    TASKS("看板", Icons.Rounded.Checklist),
    CHAT("Bot", Icons.Rounded.AutoAwesome),
    TERMINAL("工作台", Icons.Rounded.Tune)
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
                                        if (tab == MainTab.TASKS && ui.actionableTasksCount > 0) {
                                            BadgedBox(badge = {
                                                Badge(containerColor = c.danger, contentColor = androidx.compose.ui.graphics.Color.White) {
                                                    Text("${ui.actionableTasksCount}")
                                                }
                                            }) {
                                                Icon(tab.icon, tab.label)
                                            }
                                        } else {
                                            Icon(tab.icon, tab.label)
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
