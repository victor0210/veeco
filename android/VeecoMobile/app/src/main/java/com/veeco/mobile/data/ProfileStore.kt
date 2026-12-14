package com.veeco.mobile.data

import android.content.Context
import android.content.SharedPreferences
import com.veeco.mobile.model.AppAppearance
import com.veeco.mobile.model.HostProfile
import com.veeco.mobile.model.VeecoJson
import kotlinx.serialization.builtins.ListSerializer

class ProfileStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences("veeco_secure_prefs", Context.MODE_PRIVATE)

    private fun tokenKeyFor(hostId: String): String = "${KEY_TOKEN_PREFIX}${hostId.trim()}"

    fun loadHostsRoster(): Pair<List<HostProfile>, String?> {
        val rawRoster = prefs.getString(KEY_HOSTS_ROSTER, null)
        if (!rawRoster.isNullOrBlank()) {
            val list = runCatching {
                VeecoJson.decodeFromString(ListSerializer(HostProfile.serializer()), rawRoster)
            }.getOrDefault(emptyList())
            if (list.isNotEmpty()) {
                val activeRaw = prefs.getString(KEY_ACTIVE_HOST_ID, null)
                val activeId = if (list.any { it.stableId == activeRaw }) activeRaw else list.first().stableId
                return list to activeId
            }
        }
        // Lossless migration from single-host v0.1..v0.4 slot
        val legacy = loadProfile()
        if (legacy != null) {
            val hid = legacy.stableId
            val normalized = legacy.copy(hostId = hid)
            loadSessionToken()?.let { tok -> saveSessionTokenForHost(hid, tok) }
            saveHosts(listOf(normalized))
            saveActiveHostId(hid)
            return listOf(normalized) to hid
        }
        return emptyList<HostProfile>() to null
    }

    fun saveHosts(hosts: List<HostProfile>) {
        if (hosts.isEmpty()) {
            prefs.edit().remove(KEY_HOSTS_ROSTER).apply()
            return
        }
        val raw = VeecoJson.encodeToString(ListSerializer(HostProfile.serializer()), hosts)
        prefs.edit().putString(KEY_HOSTS_ROSTER, raw).apply()
    }

    fun saveActiveHostId(hostId: String) {
        val clean = hostId.trim()
        if (clean.isEmpty()) prefs.edit().remove(KEY_ACTIVE_HOST_ID).apply()
        else prefs.edit().putString(KEY_ACTIVE_HOST_ID, clean).apply()
    }

    fun loadSessionTokenForHost(hostId: String): String? {
        val clean = hostId.trim()
        if (clean.isEmpty()) return null
        return prefs.getString(tokenKeyFor(clean), null)?.takeIf { it.isNotBlank() }
    }

    fun saveSessionTokenForHost(hostId: String, token: String) {
        val cleanId = hostId.trim()
        val cleanTok = token.trim()
        if (cleanId.isEmpty() || cleanTok.isEmpty()) return
        prefs.edit().putString(tokenKeyFor(cleanId), cleanTok).apply()
    }

    fun clearSessionTokenForHost(hostId: String) {
        val cleanId = hostId.trim()
        if (cleanId.isEmpty()) return
        prefs.edit().remove(tokenKeyFor(cleanId)).apply()
    }

    fun loadProfile(): HostProfile? {
        val raw = prefs.getString(KEY_PROFILE, null) ?: return null
        return runCatching { VeecoJson.decodeFromString(HostProfile.serializer(), raw) }.getOrNull()
    }

    fun saveProfile(profile: HostProfile) {
        val raw = VeecoJson.encodeToString(HostProfile.serializer(), profile)
        prefs.edit().putString(KEY_PROFILE, raw).apply()
    }

    fun clearProfile() {
        prefs.edit().remove(KEY_PROFILE).remove(KEY_TOKEN).apply()
    }

    fun loadSessionToken(): String? = prefs.getString(KEY_TOKEN, null)?.takeIf { it.isNotBlank() }

    fun saveSessionToken(token: String) {
        prefs.edit().putString(KEY_TOKEN, token).apply()
    }

    fun clearSessionToken() {
        prefs.edit().remove(KEY_TOKEN).apply()
    }

    fun loadAppearance(): AppAppearance {
        val raw = prefs.getString(KEY_APPEARANCE, null) ?: return AppAppearance.SYSTEM
        return AppAppearance.entries.firstOrNull { it.name.equals(raw, ignoreCase = true) } ?: AppAppearance.SYSTEM
    }

    fun saveAppearance(appearance: AppAppearance) {
        prefs.edit().putString(KEY_APPEARANCE, appearance.name).apply()
    }

    companion object {
        private const val KEY_PROFILE = "host_profile_json"
        private const val KEY_TOKEN = "session_token"
        private const val KEY_HOSTS_ROSTER = "saved_hosts_roster_v2_json"
        private const val KEY_ACTIVE_HOST_ID = "active_host_id_v2"
        private const val KEY_TOKEN_PREFIX = "session_token_v2_"
        private const val KEY_APPEARANCE = "app_appearance"
    }
}
