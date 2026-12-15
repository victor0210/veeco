package com.veeco.mobile.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import com.veeco.mobile.model.*
import com.veeco.mobile.net.CertificatePinning
import com.veeco.mobile.net.VeecoAPIClient
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import okhttp3.OkHttpClient
import okhttp3.Request
import java.net.SocketTimeoutException
import java.util.concurrent.TimeUnit

data class ConnectionUiState(
    val profile: HostProfile? = null,
    val savedHosts: List<HostProfile> = emptyList(),
    val activeHostId: String = "",
    val activeURL: String? = null,
    val activeChannel: ActiveChannel = ActiveChannel.OFFLINE,
    val isProbing: Boolean = false,
    val hasCompletedInitialProbe: Boolean = false,
    val statusMessage: String = "",
    val discoveredHosts: List<DiscoveredLanHost> = emptyList(),
    val pendingPairCode: String? = null,
    val sessionToken: String? = null,
    val requiresPairing: Boolean = false,
    val isPairing: Boolean = false,
    val needsRelayAddress: Boolean = false,
    val appearance: AppAppearance = AppAppearance.SYSTEM
) {
    val isCertPinned: Boolean get() = (profile?.normalizedFingerprint?.length ?: 0) == 64
    val isConnectedAndPaired: Boolean
        get() = profile != null && activeChannel.isOnline && !activeURL.isNullOrBlank() && !sessionToken.isNullOrBlank() && !requiresPairing
    val shouldShowOfflineBanner: Boolean
        get() = profile != null && !activeChannel.isOnline && !isProbing && hasCompletedInitialProbe
}

class ConnectionManager(
    context: Context,
    private val scope: CoroutineScope
) {
    private val appContext = context.applicationContext
    private val store = ProfileStore(appContext)
    private val clientsByHostId = java.util.concurrent.ConcurrentHashMap<String, VeecoAPIClient>()
    private val fallbackClient: VeecoAPIClient by lazy { makeScopedAPIClient("__fallback__") }
    private val _state = MutableStateFlow(
        store.loadHostsRoster().let { (hosts, activeId) ->
            val activeProf = hosts.firstOrNull { it.stableId == activeId } ?: hosts.firstOrNull()
            val hid = activeProf?.stableId.orEmpty()
            val tok = if (hid.isNotEmpty()) (store.loadSessionTokenForHost(hid) ?: store.loadSessionToken()) else store.loadSessionToken()
            ConnectionUiState(
                profile = activeProf,
                savedHosts = hosts,
                activeHostId = hid,
                sessionToken = tok,
                appearance = store.loadAppearance(),
                isProbing = activeProf != null,
                hasCompletedInitialProbe = activeProf == null
            )
        }
    )
    val state: StateFlow<ConnectionUiState> = _state.asStateFlow()

    var onReadyForSync: (suspend () -> Unit)? = null
    var onHostSwitched: (() -> Unit)? = null

    private var probeRevision = 0
    private var isOnCellularOnly = false
    private var nsdManager: NsdManager? = null
    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    init {
        startNetworkMonitor()
        startMdnsDiscovery()
        if (_state.value.profile != null) {
            scope.launch { resolveEndpoint(forceReconnect = true) }
        }
    }

    fun activeAPIClient(): VeecoAPIClient {
        val hid = _state.value.profile?.stableId.orEmpty()
        if (hid.isEmpty()) return fallbackClient
        return clientsByHostId.getOrPut(hid) { makeScopedAPIClient(hid) }
    }

    fun makeAPIClient(): VeecoAPIClient = activeAPIClient()

    private fun hostProfileFor(hostId: String): HostProfile? {
        val s = _state.value
        if (s.profile?.stableId == hostId) return s.profile
        return s.savedHosts.firstOrNull { it.stableId == hostId }
    }

    private fun makeScopedAPIClient(fixedHostId: String, fixedBaseURL: String? = null): VeecoAPIClient = VeecoAPIClient(
        baseURLProvider = {
            if (!fixedBaseURL.isNullOrBlank()) fixedBaseURL
            else if (_state.value.profile?.stableId == fixedHostId) _state.value.activeURL
            else null
        },
        pinProvider = { hostProfileFor(fixedHostId)?.normalizedFingerprint.orEmpty() },
        tokenProvider = {
            if (_state.value.profile?.stableId == fixedHostId) _state.value.sessionToken
            else store.loadSessionTokenForHost(fixedHostId)
        },
        onTokenCaptured = { token ->
            store.saveSessionTokenForHost(fixedHostId, token)
            if (_state.value.profile?.stableId == fixedHostId) {
                store.saveSessionToken(token)
                _state.update { it.copy(sessionToken = token, requiresPairing = false) }
            }
        },
        onUnauthorized = {
            store.clearSessionTokenForHost(fixedHostId)
            if (_state.value.profile?.stableId == fixedHostId) {
                store.clearSessionToken()
                _state.update { it.copy(sessionToken = null, requiresPairing = true) }
            }
        }
    )

    private fun upsertHostInRoster(host: HostProfile): Pair<HostProfile, List<HostProfile>> {
        val curList = _state.value.savedHosts.toMutableList()
        val idx = curList.indexOfFirst { existing ->
            if (existing.stableId == host.stableId) true
            else if (existing.normalizedFingerprint.isNotEmpty() && host.normalizedFingerprint.isNotEmpty()) {
                existing.normalizedFingerprint == host.normalizedFingerprint
            } else {
                (existing.lanURL.isNotEmpty() && existing.lanURL.equals(host.lanURL, ignoreCase = true)) ||
                    (existing.tailscaleURL.isNotEmpty() && existing.tailscaleURL.equals(host.tailscaleURL, ignoreCase = true))
            }
        }
        val resolved = if (idx >= 0) {
            val keptId = curList[idx].stableId
            val updated = host.copy(hostId = keptId)
            curList[idx] = updated
            updated
        } else {
            val added = host.copy(hostId = host.stableId)
            curList.add(added)
            added
        }
        store.saveHosts(curList)
        store.saveActiveHostId(resolved.stableId)
        store.saveProfile(resolved)
        return resolved to curList
    }

    fun switchHost(hostId: String) {
        val target = _state.value.savedHosts.firstOrNull { it.stableId == hostId } ?: return
        if (_state.value.profile?.stableId == target.stableId) return
        probeRevision += 1
        val savedTok = store.loadSessionTokenForHost(target.stableId)
        store.saveActiveHostId(target.stableId)
        store.saveProfile(target)
        if (!savedTok.isNullOrBlank()) store.saveSessionToken(savedTok) else store.clearSessionToken()
        _state.update {
            it.copy(
                profile = target,
                activeHostId = target.stableId,
                activeURL = null,
                activeChannel = ActiveChannel.OFFLINE,
                isProbing = true,
                needsRelayAddress = false,
                pendingPairCode = null,
                sessionToken = savedTok,
                requiresPairing = savedTok.isNullOrBlank(),
                statusMessage = "正在切换至 ${target.displayHostname}…"
            )
        }
        onHostSwitched?.invoke()
        scope.launch { resolveEndpoint(forceReconnect = true) }
    }

    fun removeHost(hostId: String) {
        val remaining = _state.value.savedHosts.filterNot { it.stableId == hostId }
        clientsByHostId.remove(hostId)
        store.clearSessionTokenForHost(hostId)
        store.saveHosts(remaining)
        if (_state.value.profile?.stableId == hostId) {
            val next = remaining.firstOrNull()
            if (next != null) {
                _state.update { it.copy(savedHosts = remaining) }
                switchHost(next.stableId)
            } else {
                unbindProfile()
            }
        } else {
            _state.update { it.copy(savedHosts = remaining) }
        }
    }

    suspend fun pollOtherHostsAttention(): List<CrossHostAttentionItem> = coroutineScope {
        val s = _state.value
        val currentId = s.profile?.stableId.orEmpty()
        val others = s.savedHosts.filter { it.stableId != currentId && it.hasAnyEndpoint }
        if (others.isEmpty()) return@coroutineScope emptyList()
        others.map { host ->
            async(Dispatchers.IO) {
                val hid = host.stableId
                val tok = store.loadSessionTokenForHost(hid)
                if (tok.isNullOrBlank()) return@async emptyList()
                val probe = selectEndpoint(buildCandidates(host), host)
                if (probe.health != EndpointHealth.READY || probe.base.isBlank()) return@async emptyList()
                val tempClient = makeScopedAPIClient(hid, fixedBaseURL = probe.base)
                val st = runCatching { tempClient.fetchState(etag = null) }.getOrNull()?.state ?: return@async emptyList()
                val hostLabel = st.terminal?.hostname?.ifBlank { host.displayHostname } ?: host.displayHostname
                val items = mutableListOf<CrossHostAttentionItem>()
                for (t in st.tasks) {
                    if (!t.isArchived && t.needsDecision) {
                        val badge = when {
                            t.reason == "plan_confirm" -> "方案待批"
                            t.status == "blocked" -> "需接管"
                            else -> "待回答"
                        }
                        items += CrossHostAttentionItem(
                            hostId = hid,
                            hostName = hostLabel,
                            kind = "task",
                            itemId = t.id,
                            title = t.title,
                            subtitle = t.pendingQuestion?.effectivePrompt ?: t.bodyExcerpt,
                            badge = badge,
                            updatedAt = t.sortTimestamp
                        )
                    }
                }
                for (c in st.candidates) {
                    if (c.archivedAt == 0L) {
                        items += CrossHostAttentionItem(
                            hostId = hid,
                            hostName = hostLabel,
                            kind = "candidate",
                            itemId = c.id,
                            title = c.title,
                            subtitle = c.body,
                            badge = "待拍板",
                            updatedAt = c.created
                        )
                    }
                }
                items
            }
        }.awaitAll().flatten().sortedByDescending { it.updatedAt }
    }

    fun setAppearance(appearance: AppAppearance) {
        store.saveAppearance(appearance)
        _state.update { it.copy(appearance = appearance) }
    }

    fun applyDebugOverride(url: String?, code: String?, host: String = "MacBook Pro", remote: String = "") {
        val clean = PairPayload.normalizeBaseURL(url.orEmpty())
        if (clean.isNotEmpty()) {
            val next = HostProfile(
                hostname = host,
                lanURL = clean,
                tailscaleURL = PairPayload.normalizeBaseURL(remote),
                certSHA256 = "",
                preference = EndpointPreference.AUTO
            )
            store.saveProfile(next)
            _state.update { it.copy(profile = next) }
        }
        if (!code.isNullOrBlank()) {
            store.clearSessionToken()
            _state.update { it.copy(pendingPairCode = code, sessionToken = null, requiresPairing = false) }
        }
        if (clean.isNotEmpty() || !code.isNullOrBlank()) {
            scope.launch { resolveEndpoint(forceReconnect = true) }
        }
    }

    fun applyPairInput(raw: String): Boolean {
        val parsed = PairPayload.parse(raw) ?: run {
            _state.update { it.copy(statusMessage = "无法识别配对二维码或链接") }
            return false
        }
        // A new link describes its own target. Do not race a previous Mac for this code.
        val next = HostProfile(
            hostname = parsed.hostname.ifBlank { "Veeco Mac" },
            lanURL = parsed.lanURL,
            tailscaleURL = parsed.tailscaleURL,
            certSHA256 = parsed.certSHA256,
            preference = _state.value.profile?.preference ?: EndpointPreference.AUTO
        )
        return configure(next, parsed.code)
    }

    private fun configure(next: HostProfile, code: String): Boolean {
        if (RelayEndpoint.isInvalid(next.lanURL) || RelayEndpoint.isInvalid(next.tailscaleURL)) {
            _state.update { it.copy(statusMessage = RelayEndpoint.ADDRESS_HELP) }
            return false
        }
        if (_state.value.isPairing) {
            _state.update { it.copy(statusMessage = "正在配对，请稍候") }
            return false
        }
        probeRevision += 1
        val prevHostId = _state.value.profile?.stableId
        val (saved, updatedRoster) = upsertHostInRoster(next)
        val clean = code.trim()
        val existingTok = if (clean.isEmpty()) store.loadSessionTokenForHost(saved.stableId) else null
        _state.update {
            it.copy(
                profile = saved,
                savedHosts = updatedRoster,
                activeHostId = saved.stableId,
                activeURL = null,
                activeChannel = ActiveChannel.OFFLINE,
                needsRelayAddress = false,
                sessionToken = existingTok,
                pendingPairCode = clean.ifEmpty { null },
                requiresPairing = clean.isNotEmpty() || existingTok.isNullOrBlank(),
                statusMessage = "正在连接 ${saved.displayHostname}…"
            )
        }
        if (prevHostId != null && prevHostId != saved.stableId) {
            onHostSwitched?.invoke()
        }
        scope.launch { resolveEndpoint(forceReconnect = true) }
        return true
    }

    fun saveManualConfig(
        hostname: String,
        lanURL: String,
        remoteURL: String,
        certSHA256: String,
        pairCode: String
    ): Boolean {
        val cleanLan = PairPayload.normalizeBaseURL(lanURL)
        val cleanRemote = PairPayload.normalizeBaseURL(remoteURL)
        if (cleanLan.isEmpty() && cleanRemote.isEmpty()) {
            _state.update { it.copy(statusMessage = "请至少填写一个有效的局域网或远程地址") }
            return false
        }
        val host = hostname.trim().ifEmpty { PairPayload.extractHostLabel(cleanLan.ifEmpty { cleanRemote }) }
        val cleanFP = certSHA256.lowercase().filter { it in '0'..'9' || it in 'a'..'f' }
        val next = HostProfile(
            hostname = host,
            lanURL = cleanLan,
            tailscaleURL = cleanRemote,
            certSHA256 = cleanFP,
            preference = _state.value.profile?.preference ?: EndpointPreference.AUTO
        )
        return configure(next, pairCode)
    }

    suspend fun submitPairCode(code: String): Boolean {
        val clean = code.trim()
        if (clean.isEmpty()) {
            _state.update { it.copy(statusMessage = "请输入 15 分钟内有效的配对码") }
            return false
        }
        if (_state.value.isPairing) return false
        val base = _state.value.activeURL
        if (!base.isNullOrBlank()) {
            return pairWithEndpoint(clean, base)
        }
        _state.update { it.copy(pendingPairCode = clean) }
        resolveEndpoint(forceReconnect = true)
        return _state.value.isConnectedAndPaired
    }

    private suspend fun pairWithEndpoint(code: String, base: String): Boolean {
        if (_state.value.isPairing) return false
        val revision = probeRevision
        _state.update { it.copy(isPairing = true, pendingPairCode = null) }
        return try {
            makeAPIClient().pair(code, baseOverride = base)
            if (probeRevision != revision) return false
            _state.update { it.copy(requiresPairing = false, statusMessage = "") }
            onReadyForSync?.invoke()
            true
        } catch (e: Exception) {
            if (probeRevision != revision) return false
            _state.update { it.copy(requiresPairing = true, statusMessage = RelayEndpoint.displayError(e.message ?: "配对码校验失败")) }
            false
        } finally {
            _state.update { it.copy(isPairing = false) }
        }
    }

    fun switchPreference(pref: EndpointPreference) {
        val cur = _state.value.profile ?: return
        val updated = cur.copy(preference = pref)
        val (saved, roster) = upsertHostInRoster(updated)
        _state.update { it.copy(profile = saved, savedHosts = roster) }
        scope.launch { resolveEndpoint(forceReconnect = true) }
    }

    fun unbindProfile() {
        val curId = _state.value.profile?.stableId.orEmpty()
        if (curId.isNotEmpty() && _state.value.savedHosts.size > 1) {
            removeHost(curId)
            return
        }
        probeRevision += 1
        if (curId.isNotEmpty()) {
            store.clearSessionTokenForHost(curId)
            clientsByHostId.remove(curId)
        }
        store.saveHosts(emptyList())
        store.saveActiveHostId("")
        store.clearProfile()
        _state.update {
            ConnectionUiState(
                discoveredHosts = it.discoveredHosts,
                appearance = it.appearance
            )
        }
    }

    suspend fun resolveEndpoint(forceReconnect: Boolean) {
        val current = _state.value.profile
        if (current == null || !current.hasAnyEndpoint) {
            _state.update {
                it.copy(
                    activeChannel = ActiveChannel.OFFLINE,
                    activeURL = null,
                    isProbing = false,
                    hasCompletedInitialProbe = true
                )
            }
            return
        }
        if (_state.value.isPairing || (_state.value.isProbing && !forceReconnect)) return
        probeRevision += 1
        val revision = probeRevision
        _state.update { it.copy(isProbing = true) }
        try {
            val candidates = buildCandidates(current)
            val result = selectEndpoint(candidates, current)
            if (revision != probeRevision) return

            if (result.health == EndpointHealth.READY && result.base.isNotEmpty()) {
                _state.update {
                    it.copy(
                        needsRelayAddress = false,
                        activeChannel = result.channel,
                        activeURL = result.base,
                        statusMessage = ""
                    )
                }
                val code = _state.value.pendingPairCode
                if (!code.isNullOrBlank()) {
                    pairWithEndpoint(code, result.base)
                    return
                }
                if (_state.value.sessionToken.isNullOrBlank()) {
                    _state.update {
                        it.copy(
                            requiresPairing = true,
                            statusMessage = "已连通 ${current.displayHostname}，请输入桌面配对码完成授权"
                        )
                    }
                    return
                }
                onReadyForSync?.invoke()
                return
            }

            val isInvalidRelay = result.health == EndpointHealth.INVALID_RELAY
            val msg = when (result.health) {
                EndpointHealth.INVALID_RELAY -> RelayEndpoint.ADDRESS_HELP
                EndpointHealth.OFFLINE -> "目标 Mac 当前离线，请检查电脑网络和云中继连接。"
                EndpointHealth.TIMED_OUT -> "连接超时，请重试或切换到局域网。"
                else -> "无法连回 ${current.displayHostname}。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
            }
            _state.update {
                it.copy(
                    activeURL = null,
                    activeChannel = ActiveChannel.OFFLINE,
                    needsRelayAddress = isInvalidRelay,
                    requiresPairing = if (isInvalidRelay) true else it.requiresPairing,
                    pendingPairCode = if (isInvalidRelay) null else it.pendingPairCode,
                    statusMessage = msg
                )
            }
        } finally {
            if (revision == probeRevision) {
                _state.update { it.copy(isProbing = false, hasCompletedInitialProbe = true) }
            }
        }
    }

    suspend fun handleTransportFailure() {
        val cur = _state.value
        if (cur.profile == null || cur.isProbing) return
        resolveEndpoint(forceReconnect = false)
    }

    private data class ProbeResult(
        val channel: ActiveChannel,
        val base: String,
        val health: EndpointHealth
    )

    private suspend fun selectEndpoint(
        candidates: List<Pair<ActiveChannel, String>>,
        profile: HostProfile
    ): ProbeResult {
        val pin = profile.normalizedFingerprint
        val valid = candidates.filterNot { RelayEndpoint.isInvalid(it.second) }
        var failure = ProbeResult(
            ActiveChannel.OFFLINE,
            "",
            if (valid.size < candidates.size) EndpointHealth.INVALID_RELAY else EndpointHealth.UNAVAILABLE
        )
        if (valid.isEmpty()) return failure
        if (profile.preference != EndpointPreference.AUTO || valid.size == 1) {
            for ((ch, base) in valid) {
                val health = probeHealth(base, pin)
                if (health == EndpointHealth.READY) return ProbeResult(ch, base, health)
                if (health.failurePriority > failure.health.failurePriority) {
                    failure = ProbeResult(ch, base, health)
                }
            }
            return failure
        }
        return coroutineScope {
            val winner = CompletableDeferred<ProbeResult?>()
            val results = java.util.Collections.synchronizedList(mutableListOf<ProbeResult>())
            val jobs = valid.mapIndexed { idx, (ch, base) ->
                launch(Dispatchers.IO) {
                    if (idx > 0) delay(idx * 220L)
                    val health = probeHealth(base, pin)
                    val probe = ProbeResult(ch, base, health)
                    if (health == EndpointHealth.READY) {
                        winner.complete(probe)
                    } else {
                        results.add(probe)
                    }
                }
            }
            launch {
                jobs.forEach { it.join() }
                if (!winner.isCompleted) winner.complete(null)
            }
            val ready = winner.await()
            jobs.forEach { it.cancel() }
            if (ready != null) return@coroutineScope ready
            synchronized(results) {
                for (r in results) {
                    if (r.health.failurePriority > failure.health.failurePriority) {
                        failure = r
                    }
                }
            }
            failure
        }
    }

    private fun buildCandidates(profile: HostProfile): List<Pair<ActiveChannel, String>> {
        val list = mutableListOf<Pair<ActiveChannel, String>>()
        val lan = profile.lanURL.trim()
        val remote = profile.tailscaleURL.trim()
        val remoteKind = profile.remoteChannelKind
        val lanKind = if (lan.contains("127.0.0.1") || lan.contains("localhost") || lan.contains("10.0.2.2")) {
            ActiveChannel.LOCAL
        } else ActiveChannel.LAN

        val mdnsMatch = _state.value.discoveredHosts.firstOrNull { item ->
            if (item.httpsURL.isEmpty()) return@firstOrNull false
            if (profile.normalizedFingerprint.isNotEmpty() && item.fingerprintPrefix.isNotEmpty()) {
                profile.normalizedFingerprint.startsWith(item.fingerprintPrefix, ignoreCase = true)
            } else {
                item.name.contains(profile.hostname, ignoreCase = true)
            }
        }

        when (profile.preference) {
            EndpointPreference.TAILSCALE -> {
                if (remote.isNotEmpty()) list += remoteKind to remote
                if (lan.isNotEmpty()) list += lanKind to lan
                if (mdnsMatch != null && mdnsMatch.httpsURL != lan) list += ActiveChannel.BONJOUR to mdnsMatch.httpsURL
            }
            EndpointPreference.LAN -> {
                if (lan.isNotEmpty()) list += lanKind to lan
                if (mdnsMatch != null && mdnsMatch.httpsURL != lan) list += ActiveChannel.BONJOUR to mdnsMatch.httpsURL
                if (remote.isNotEmpty()) list += remoteKind to remote
            }
            EndpointPreference.AUTO -> {
                if (isOnCellularOnly) {
                    if (remote.isNotEmpty()) list += remoteKind to remote
                    if (lan.isNotEmpty()) list += lanKind to lan
                    if (mdnsMatch != null && mdnsMatch.httpsURL != lan) list += ActiveChannel.BONJOUR to mdnsMatch.httpsURL
                } else {
                    if (lan.isNotEmpty()) list += lanKind to lan
                    if (mdnsMatch != null && mdnsMatch.httpsURL != lan) list += ActiveChannel.BONJOUR to mdnsMatch.httpsURL
                    if (remote.isNotEmpty()) list += remoteKind to remote
                }
            }
        }
        return list
    }

    private suspend fun probeHealth(baseURL: String, pinnedSHA256: String): EndpointHealth = withContext(Dispatchers.IO) {
        if (RelayEndpoint.isInvalid(baseURL)) return@withContext EndpointHealth.INVALID_RELAY
        val clean = baseURL.trim().trimEnd('/')
        if (clean.isEmpty()) return@withContext EndpointHealth.UNAVAILABLE
        val relay = RelayEndpoint.isRelay(clean)
        val connectMs = if (relay) 5000L else 1800L
        val readMs = if (relay) 5000L else 2200L
        val client = CertificatePinning.configurePinning(
            OkHttpClient.Builder()
                .connectTimeout(connectMs, TimeUnit.MILLISECONDS)
                .readTimeout(readMs, TimeUnit.MILLISECONDS),
            pinProvider = { pinnedSHA256 }
        ).build()
        val maxAttempts = if (relay) 2 else 1
        for (attempt in 0 until maxAttempts) {
            if (!currentCoroutineContext().isActive) return@withContext EndpointHealth.UNAVAILABLE
            try {
                val req = Request.Builder()
                    .url("$clean/health")
                    .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
                    .header("Cache-Control", "no-cache")
                    .build()
                client.newCall(req).execute().use { resp ->
                    val text = resp.body?.string().orEmpty()
                    return@withContext EndpointHealth.classify(resp.code, text)
                }
            } catch (_: SocketTimeoutException) {
                if (!relay || attempt == maxAttempts - 1) return@withContext EndpointHealth.TIMED_OUT
            } catch (_: Exception) {
                return@withContext EndpointHealth.UNAVAILABLE
            }
        }
        EndpointHealth.TIMED_OUT
    }

    private fun startNetworkMonitor() {
        val cm = appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                val hasWifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                val hasCell = caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
                isOnCellularOnly = !hasWifi && hasCell
            }

            override fun onAvailable(network: Network) {
                if (_state.value.profile != null) {
                    scope.launch { resolveEndpoint(forceReconnect = false) }
                }
            }
        }
        runCatching { cm.registerDefaultNetworkCallback(cb) }
        networkCallback = cb
    }

    private fun startMdnsDiscovery() {
        val manager = appContext.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return
        nsdManager = manager
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {}
            override fun onServiceFound(service: NsdServiceInfo) {
                if (!service.serviceType.contains("_veeco._tcp")) return
                val name = service.serviceName ?: return
                _state.update { s ->
                    if (s.discoveredHosts.any { it.id == name }) s
                    else s.copy(discoveredHosts = s.discoveredHosts + DiscoveredLanHost(id = name, name = name))
                }
                resolveService(manager, service)
            }

            override fun onServiceLost(service: NsdServiceInfo) {
                val name = service.serviceName ?: return
                _state.update { s -> s.copy(discoveredHosts = s.discoveredHosts.filterNot { it.id == name }) }
            }

            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        discoveryListener = listener
        runCatching { manager.discoverServices("_veeco._tcp.", NsdManager.PROTOCOL_DNS_SD, listener) }
    }

    @Suppress("DEPRECATION")
    private fun resolveService(manager: NsdManager, service: NsdServiceInfo) {
        runCatching {
            manager.resolveService(service, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {}
                override fun onServiceResolved(info: NsdServiceInfo) {
                    val hostAddr = info.host?.hostAddress ?: return
                    val port = if (info.port > 0) info.port else 8766
                    val fp = info.attributes["fp"]?.decodeToString()?.lowercase().orEmpty()
                    val name = info.serviceName ?: return
                    _state.update { s ->
                        val next = s.discoveredHosts.map { item ->
                            if (item.id == name) item.copy(resolvedHost = hostAddr, port = port, fingerprintPrefix = fp)
                            else item
                        }
                        s.copy(discoveredHosts = next)
                    }
                }
            })
        }
    }

    fun cleanup() {
        runCatching { discoveryListener?.let { nsdManager?.stopServiceDiscovery(it) } }
        runCatching {
            val cm = appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            networkCallback?.let { cm?.unregisterNetworkCallback(it) }
        }
    }
}
