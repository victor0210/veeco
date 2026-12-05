package com.veeco.mobile.ui.theme

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import com.veeco.mobile.model.AppAppearance
import com.veeco.mobile.model.SemanticTone

@Immutable
data class VeecoPaletteColors(
    val isDark: Boolean,
    val canvas: Color,
    val background: Color,
    val surface: Color,
    val elevated: Color,
    val separator: Color,
    val ink: Color,
    val onInk: Color,
    val secondaryInk: Color,
    val tertiaryInk: Color,
    val subtleFill: Color,
    val composerSurface: Color,
    val composerThumb: Color,
    val composerBorder: Color,
    val composerFocusedBorder: Color,
    val ok: Color,
    val info: Color,
    val warn: Color,
    val danger: Color
) {
    fun toneColor(tone: SemanticTone): Color = when (tone) {
        SemanticTone.NEUTRAL -> secondaryInk
        SemanticTone.OK -> ok
        SemanticTone.INFO -> info
        SemanticTone.WARN -> warn
        SemanticTone.DANGER -> danger
    }

    fun toneBackground(tone: SemanticTone): Color = when (tone) {
        SemanticTone.NEUTRAL -> ink.copy(alpha = 0.06f)
        SemanticTone.OK -> ok.copy(alpha = 0.14f)
        SemanticTone.INFO -> info.copy(alpha = 0.14f)
        SemanticTone.WARN -> warn.copy(alpha = 0.15f)
        SemanticTone.DANGER -> danger.copy(alpha = 0.15f)
    }
}

private val LightPalette = VeecoPaletteColors(
    isDark = false,
    canvas = Color(0xFFF5F5F7),
    background = Color(0xFFFFFFFF),
    surface = Color(0xFFFFFFFF),
    elevated = Color(0xFFF2F2F5),
    separator = Color(0xFFE6E6EA),
    ink = Color(0xFF111113),
    onInk = Color(0xFFFFFFFF),
    secondaryInk = Color(0xFF63636A),
    tertiaryInk = Color(0xFF9A9AA2),
    subtleFill = Color(0x0F111113),
    composerSurface = Color(0xFFFFFFFF),
    composerThumb = Color(0xFFFFFFFF),
    composerBorder = Color(0x17000000),
    composerFocusedBorder = Color(0x38000000),
    ok = Color(0xFF14A36B),
    info = Color(0xFF2975E0),
    warn = Color(0xFFD97D0F),
    danger = Color(0xFFD63D3D)
)

private val DarkPalette = VeecoPaletteColors(
    isDark = true,
    canvas = Color(0xFF0A0A0C),
    background = Color(0xFF000000),
    surface = Color(0xFF161619),
    elevated = Color(0xFF202024),
    separator = Color(0xFF2B2B30),
    ink = Color(0xFFFAFAFC),
    onInk = Color(0xFF0B0B0D),
    secondaryInk = Color(0xFF9E9EA7),
    tertiaryInk = Color(0xFF6B6B73),
    subtleFill = Color(0x16FFFFFF),
    composerSurface = Color(0xFF1C1C20),
    composerThumb = Color(0xFF2F2F35),
    composerBorder = Color(0x20FFFFFF),
    composerFocusedBorder = Color(0x42FFFFFF),
    ok = Color(0xFF24C285),
    info = Color(0xFF4D94FF),
    warn = Color(0xFFF29D38),
    danger = Color(0xFFFF5C5C)
)

val LocalVeecoColors = staticCompositionLocalOf { LightPalette }

object VeecoTheme {
    val colors: VeecoPaletteColors
        @Composable get() = LocalVeecoColors.current
}

@Composable
fun VeecoMobileTheme(
    appearance: AppAppearance = AppAppearance.SYSTEM,
    content: @Composable () -> Unit
) {
    val isDark = when (appearance) {
        AppAppearance.SYSTEM -> isSystemInDarkTheme()
        AppAppearance.LIGHT -> false
        AppAppearance.DARK -> true
    }
    val palette = if (isDark) DarkPalette else LightPalette
    val m3Scheme = if (isDark) {
        darkColorScheme(
            primary = palette.ink,
            onPrimary = palette.onInk,
            background = palette.background,
            onBackground = palette.ink,
            surface = palette.surface,
            onSurface = palette.ink,
            surfaceVariant = palette.elevated,
            onSurfaceVariant = palette.secondaryInk,
            outline = palette.separator,
            outlineVariant = palette.separator,
            error = palette.danger
        )
    } else {
        lightColorScheme(
            primary = palette.ink,
            onPrimary = palette.onInk,
            background = palette.background,
            onBackground = palette.ink,
            surface = palette.surface,
            onSurface = palette.ink,
            surfaceVariant = palette.elevated,
            onSurfaceVariant = palette.secondaryInk,
            outline = palette.separator,
            outlineVariant = palette.separator,
            error = palette.danger
        )
    }

    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window ?: return@SideEffect
            val controller = WindowCompat.getInsetsController(window, view)
            controller.isAppearanceLightStatusBars = !isDark
            controller.isAppearanceLightNavigationBars = !isDark
        }
    }

    CompositionLocalProvider(LocalVeecoColors provides palette) {
        MaterialTheme(
            colorScheme = m3Scheme,
            content = content
        )
    }
}
