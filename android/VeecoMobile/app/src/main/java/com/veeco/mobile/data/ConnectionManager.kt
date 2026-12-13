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
    private val _state = MutableStateFlow(
        store.loadProfile().let { loaded ->
            ConnectionUiState(
                profile = loaded,
                sessionToken = store.loadSessionToken(),
                appearance = store.loadAppearance(),
                isProbing = loaded != null,
                hasCompletedInitialProbe = loaded == null
            )
        }
    )
    val state: StateFlow<ConnectionUiState> = _state.asStateFlow()

    var onReadyForSync: (suspend () -> Unit)? = null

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

    fun makeAPIClient(): VeecoAPIClient = VeecoAPIClient(
        baseURLProvider = { _state.value.activeURL },
        pinProvider = { _state.value.profile?.normalizedFingerprint.orEmpty() },
        tokenProvider = { _state.value.sessionToken },
        onTokenCaptured = { token ->
            store.saveSessionToken(token)
            _state.update { it.copy(sessionToken = token, requiresPairing = false) }
        },
        onUnauthorized = {
            store.clearSessionToken()
            _state.update { it.copy(sessionToken = null, requiresPairing = true) }
        }
    )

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
        store.saveProfile(next)
        val clean = code.trim()
        _state.update {
            it.copy(
                profile = next,
                activeURL = null,
                activeChannel = ActiveChannel.OFFLINE,
                needsRelayAddress = false,
                pendingPairCode = clean.ifEmpty { null },
                requiresPairing = clean.isNotEmpty(),
                statusMessage = "正在连接 ${next.hostname}…"
            )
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
            _state.update { it.copy(requiresPairing = true, statusMessage = e.message ?: "配对码校验失败") }
            false
        } finally {
            _state.update { it.copy(isPairing = false) }
        }
    }

    fun switchPreference(pref: EndpointPreference) {
        val cur = _state.value.profile ?: return
        val updated = cur.copy(preference = pref)
        store.saveProfile(updated)
        _state.update { it.copy(profile = updated) }
        scope.launch { resolveEndpoint(forceReconnect = true) }
    }

    fun unbindProfile() {
        probeRevision += 1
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
                            statusMessage = "已连通 ${current.hostname}，请输入桌面配对码完成授权"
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
                else -> "无法连回 ${current.hostname}。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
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
