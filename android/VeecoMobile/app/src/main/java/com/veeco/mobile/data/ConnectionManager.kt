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
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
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
        val current = _state.value.profile
        val next = HostProfile(
            hostname = parsed.hostname.ifBlank { current?.hostname ?: "Veeco Mac" },
            lanURL = parsed.lanURL.ifBlank { current?.lanURL.orEmpty() },
            tailscaleURL = parsed.tailscaleURL.ifBlank { current?.tailscaleURL.orEmpty() },
            certSHA256 = if (parsed.certSHA256.length == 64) parsed.certSHA256 else current?.certSHA256.orEmpty(),
            preference = current?.preference ?: EndpointPreference.AUTO
        )
        store.saveProfile(next)
        _state.update {
            it.copy(
                profile = next,
                pendingPairCode = parsed.code.ifBlank { it.pendingPairCode },
                requiresPairing = false,
                statusMessage = "已绑定 ${next.hostname}，正在建立连接…"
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
        store.saveProfile(next)
        val code = pairCode.trim()
        _state.update {
            it.copy(
                profile = next,
                pendingPairCode = if (code.isNotEmpty()) code else it.pendingPairCode,
                requiresPairing = false
            )
        }
        scope.launch { resolveEndpoint(forceReconnect = true) }
        return true
    }

    suspend fun submitPairCode(code: String): Boolean {
        val clean = code.trim()
        if (clean.isEmpty()) {
            _state.update { it.copy(statusMessage = "请输入 15 分钟内有效的配对码") }
            return false
        }
        if (_state.value.activeURL.isNullOrBlank()) {
            _state.update { it.copy(pendingPairCode = clean) }
            resolveEndpoint(forceReconnect = true)
            return _state.value.isConnectedAndPaired
        }
        return try {
            makeAPIClient().pair(clean)
            _state.update { it.copy(pendingPairCode = null, requiresPairing = false, statusMessage = "") }
            onReadyForSync?.invoke()
            true
        } catch (e: Exception) {
            _state.update { it.copy(statusMessage = e.message ?: "配对失败") }
            false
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
        if (_state.value.isProbing && !forceReconnect) return
        _state.update { it.copy(isProbing = true) }
        try {
            val candidates = buildCandidates(current)
            val pin = current.normalizedFingerprint
            val winner: Pair<ActiveChannel, String>? =
                if (current.preference == EndpointPreference.AUTO && candidates.size > 1) {
                    raceCandidates(candidates, pin)
                } else {
                    probeSequentially(candidates, pin)
                }

            if (winner != null) {
                _state.update {
                    it.copy(
                        activeChannel = winner.first,
                        activeURL = winner.second,
                        statusMessage = ""
                    )
                }
                val code = _state.value.pendingPairCode
                if (!code.isNullOrBlank()) {
                    _state.update { it.copy(pendingPairCode = null) }
                    try {
                        makeAPIClient().pair(code)
                        _state.update { it.copy(requiresPairing = false) }
                    } catch (e: Exception) {
                        if (_state.value.sessionToken.isNullOrBlank()) {
                            _state.update {
                                it.copy(requiresPairing = true, statusMessage = e.message ?: "配对码校验失败")
                            }
                            return
                        }
                    }
                } else if (_state.value.sessionToken.isNullOrBlank()) {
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

            _state.update {
                it.copy(
                    activeURL = null,
                    activeChannel = ActiveChannel.OFFLINE,
                    statusMessage = "无法连回 ${current.hostname}。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
                )
            }
        } finally {
            _state.update { it.copy(isProbing = false, hasCompletedInitialProbe = true) }
        }
    }

    suspend fun handleTransportFailure() {
        val cur = _state.value
        if (cur.profile == null || cur.isProbing) return
        resolveEndpoint(forceReconnect = false)
    }

    private suspend fun probeSequentially(
        candidates: List<Pair<ActiveChannel, String>>,
        pin: String
    ): Pair<ActiveChannel, String>? {
        for ((ch, base) in candidates) {
            if (probeHealth(base, pin)) return ch to base
        }
        return null
    }

    /** Happy-Eyeballs race: 220ms head start for primary candidate, then parallel fallback. */
    private suspend fun raceCandidates(
        candidates: List<Pair<ActiveChannel, String>>,
        pin: String
    ): Pair<ActiveChannel, String>? = coroutineScope {
        val result = CompletableDeferred<Pair<ActiveChannel, String>?>()
        val jobs = candidates.mapIndexed { idx, (ch, base) ->
            launch(Dispatchers.IO) {
                if (idx > 0) delay(idx * 220L)
                if (probeHealth(base, pin)) {
                    result.complete(ch to base)
                }
            }
        }
        launch {
            jobs.forEach { it.join() }
            if (!result.isCompleted) result.complete(null)
        }
        val winner = result.await()
        jobs.forEach { it.cancel() }
        winner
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

    private suspend fun probeHealth(baseURL: String, pinnedSHA256: String): Boolean = withContext(Dispatchers.IO) {
        val clean = baseURL.trimEnd('/')
        val client = CertificatePinning.configurePinning(
            OkHttpClient.Builder()
                .connectTimeout(1800, TimeUnit.MILLISECONDS)
                .readTimeout(2200, TimeUnit.MILLISECONDS),
            pinProvider = { pinnedSHA256 }
        ).build()
        runCatching {
            val req = Request.Builder().url("$clean/health").header("Cache-Control", "no-cache").build()
            client.newCall(req).execute().use { resp ->
                if (resp.code !in 200..299) return@use false
                val text = resp.body?.string().orEmpty()
                val ok = runCatching {
                    VeecoJson.parseToJsonElement(text).jsonObject["ok"]?.jsonPrimitive?.booleanOrNull
                }.getOrNull()
                ok ?: true
            }
        }.getOrDefault(false)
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
