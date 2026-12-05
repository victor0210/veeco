package com.veeco.mobile.data

import android.content.Context
import android.content.SharedPreferences
import com.veeco.mobile.model.AppAppearance
import com.veeco.mobile.model.HostProfile
import com.veeco.mobile.model.VeecoJson

class ProfileStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences("veeco_secure_prefs", Context.MODE_PRIVATE)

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
        private const val KEY_APPEARANCE = "app_appearance"
    }
}
