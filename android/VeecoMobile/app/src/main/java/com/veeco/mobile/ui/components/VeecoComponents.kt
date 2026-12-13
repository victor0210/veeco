package com.veeco.mobile.ui.components

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.media.MediaPlayer
import android.net.Uri
import android.provider.OpenableColumns
import android.widget.MediaController
import android.widget.VideoView
import androidx.annotation.DrawableRes
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.automirrored.rounded.PlaylistAdd
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import com.veeco.mobile.R
import com.veeco.mobile.data.RemoteBitmapCache
import com.veeco.mobile.data.ToastNotice
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.data.WorkbenchUiState
import com.veeco.mobile.model.*
import com.veeco.mobile.net.VeecoAPIClient
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.Locale

// MARK: - Core Style D Native Components

@Composable
fun StatusPill(
    text: String,
    tone: SemanticTone,
    showDot: Boolean = false,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val fg = c.toneColor(tone)
    val bg = c.toneBackground(tone)
    Row(
        modifier = modifier
            .clip(CircleShape)
            .background(bg)
            .padding(horizontal = 8.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp)
    ) {
        if (showDot) {
            Box(
                modifier = Modifier
                    .size(6.dp)
                    .clip(CircleShape)
                    .background(fg)
            )
        }
        Text(
            text = text,
            color = fg,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
fun VeecoCard(
    modifier: Modifier = Modifier,
    borderColor: Color = VeecoTheme.colors.separator,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    val c = VeecoTheme.colors
    val shape = RoundedCornerShape(16.dp)
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .then(if (onClick != null) Modifier.clip(shape).clickable(onClick = onClick) else Modifier),
        shape = shape,
        color = c.surface,
        border = BorderStroke(0.75.dp, borderColor),
        tonalElevation = 0.dp
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            content = content
        )
    }
}

@Composable
fun PrimaryCapsuleButton(
    title: String,
    icon: ImageVector? = null,
    isBusy: Boolean = false,
    enabled: Boolean = true,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    Button(
        onClick = onClick,
        enabled = enabled && !isBusy,
        modifier = modifier.height(36.dp),
        shape = CircleShape,
        colors = ButtonDefaults.buttonColors(
            containerColor = c.ink,
            contentColor = c.onInk,
            disabledContainerColor = c.ink.copy(alpha = 0.25f),
            disabledContentColor = c.onInk.copy(alpha = 0.7f)
        ),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp)
    ) {
        if (isBusy) {
            CircularProgressIndicator(
                modifier = Modifier.size(14.dp),
                strokeWidth = 2.dp,
                color = c.onInk
            )
            Spacer(Modifier.width(6.dp))
        } else if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(15.dp))
            Spacer(Modifier.width(5.dp))
        }
        Text(title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
    }
}

@Composable
fun SecondaryCapsuleButton(
    title: String,
    icon: ImageVector? = null,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    Surface(
        onClick = onClick,
        modifier = modifier.height(36.dp),
        shape = CircleShape,
        color = c.subtleFill,
        contentColor = c.ink
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 13.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp)
        ) {
            if (icon != null) {
                Icon(icon, contentDescription = null, modifier = Modifier.size(15.dp))
            }
            Text(title, fontSize = 13.sp, fontWeight = FontWeight.Medium, maxLines = 1)
        }
    }
}

@Composable
fun ToastBanner(notice: ToastNotice, modifier: Modifier = Modifier) {
    val c = VeecoTheme.colors
    Surface(
        modifier = modifier
            .shadow(10.dp, CircleShape, ambientColor = Color.Black.copy(alpha = 0.14f)),
        shape = CircleShape,
        color = c.surface,
        border = BorderStroke(0.75.dp, c.separator)
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Icon(
                imageVector = if (notice.isError) Icons.Rounded.Error else Icons.Rounded.CheckCircle,
                contentDescription = null,
                tint = if (notice.isError) c.danger else c.ok,
                modifier = Modifier.size(17.dp)
            )
            Text(
                text = notice.message,
                color = c.ink,
                fontSize = 13.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

// MARK: - Redesigned Floating Elevated Composer (Concentric 26dp Corners, Borderless Inline Toolbar)

@Composable
fun VeecoComposerShell(
    isFocused: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit
) {
    val c = VeecoTheme.colors
    val shape = RoundedCornerShape(26.dp)
    val borderColor by animateColorAsState(
        targetValue = if (isFocused) c.composerFocusedBorder else c.composerBorder,
        label = "composerBorder"
    )
    Column(
        modifier = modifier
            .fillMaxWidth()
            .imePadding()
            .navigationBarsPadding()
    ) {
        // Subtle fade above the floating composer
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(14.dp)
                .background(
                    Brush.verticalGradient(
                        listOf(Color.Transparent, c.background.copy(alpha = 0.92f))
                    )
                )
        )
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .background(c.background)
                .padding(horizontal = 12.dp)
                .padding(top = 2.dp, bottom = 8.dp)
        ) {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .shadow(
                        elevation = if (c.isDark) 8.dp else if (isFocused) 12.dp else 7.dp,
                        shape = shape,
                        ambientColor = Color.Black.copy(alpha = if (c.isDark) 0.45f else 0.14f),
                        spotColor = Color.Black.copy(alpha = if (c.isDark) 0.45f else 0.12f)
                    ),
                shape = shape,
                color = c.composerSurface,
                border = BorderStroke(if (isFocused) 1.dp else 0.75.dp, borderColor)
            ) {
                Column(modifier = Modifier.fillMaxWidth(), content = content)
            }
        }
    }
}

@Composable
fun ComposerInputField(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    hasAttachments: Boolean,
    onFocusChange: (Boolean) -> Unit
) {
    val c = VeecoTheme.colors
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .padding(top = if (hasAttachments) 8.dp else 14.dp, bottom = 8.dp)
    ) {
        if (value.isEmpty()) {
            Text(
                text = placeholder,
                color = c.tertiaryInk,
                fontSize = 15.5.sp,
                lineHeight = 22.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier
                .fillMaxWidth()
                .onFocusChanged { onFocusChange(it.isFocused) },
            textStyle = TextStyle(
                color = c.ink,
                fontSize = 15.5.sp,
                lineHeight = 22.sp
            ),
            maxLines = 5,
            cursorBrush = SolidColor(c.ink)
        )
    }
}

// MARK: - Veeco Brand Mark & Vendor Icons

/**
 * Plan A minimalist unboxed Veeco origami "V" brand mark (parity with Web `ICONS.logo`).
 */
@Composable
fun VeecoBrandMark(
    modifier: Modifier = Modifier,
    size: Dp = 44.dp,
    color: Color? = null
) {
    val c = VeecoTheme.colors
    val tint = color ?: if (c.isDark) {
        Color(0xFFF4F4F5).copy(alpha = 0.88f)
    } else {
        Color(0xFF2A2A2A).copy(alpha = 0.86f)
    }
    Canvas(modifier = modifier.size(size)) {
        val sx = this.size.width / 24f
        val sy = this.size.height / 24f
        val path = Path().apply {
            fillType = PathFillType.EvenOdd
            // Outer origami V silhouette
            moveTo(3.8f * sx, 6.2f * sy)
            lineTo(7.9f * sx, 6.2f * sy)
            cubicTo(8.6f * sx, 6.2f * sy, 9.2f * sx, 6.6f * sy, 9.5f * sx, 7.2f * sy)
            lineTo(12.4f * sx, 13.7f * sy)
            lineTo(15.4f * sx, 9.2f * sy)
            lineTo(15.4f * sx, 4.5f * sy)
            cubicTo(15.4f * sx, 3.4f * sy, 16.5f * sx, 2.8f * sy, 17.4f * sx, 3.4f * sy)
            lineTo(21.3f * sx, 6.1f * sy)
            cubicTo(21.9f * sx, 6.5f * sy, 22.1f * sx, 7.3f * sy, 21.8f * sx, 8.0f * sy)
            lineTo(16.0f * sx, 19.8f * sy)
            cubicTo(15.6f * sx, 20.5f * sy, 14.9f * sx, 21.0f * sy, 14.1f * sx, 21.0f * sy)
            lineTo(9.7f * sx, 21.0f * sy)
            cubicTo(8.9f * sx, 21.0f * sy, 8.2f * sx, 20.5f * sy, 7.8f * sx, 19.8f * sy)
            lineTo(2.3f * sx, 8.4f * sy)
            cubicTo(1.8f * sx, 7.3f * sy, 2.6f * sx, 6.2f * sy, 3.8f * sx, 6.2f * sy)
            close()

            // Inner origami fold crease (cut out via EvenOdd)
            moveTo(21.5f * sx, 7.2f * sy)
            lineTo(15.7f * sx, 9.6f * sy)
            lineTo(9.7f * sx, 20.5f * sy)
            lineTo(16.2f * sx, 10.6f * sy)
            close()
        }
        drawPath(path = path, color = tint)
    }
}

/**
 * Warm-ivory / dark-charcoal bordered squircle badge housing the Veeco origami V (echoes AppIcon).
 */
@Composable
fun VeecoBrandBadge(
    modifier: Modifier = Modifier,
    size: Dp = 54.dp,
    cornerRadius: Dp = 15.dp,
    iconSize: Dp = (size.value * 0.56f).dp
) {
    val c = VeecoTheme.colors
    val fillColor = if (c.isDark) Color(0xFF1E1E22) else Color(0xFFFFFEFC)
    val borderColor = if (c.isDark) Color.White.copy(alpha = 0.11f) else Color.Black.copy(alpha = 0.08f)
    val glyphColor = if (c.isDark) Color(0xFFF4F4F5) else Color(0xFF2A2A2A)
    val shape = RoundedCornerShape(cornerRadius)
    Surface(
        modifier = modifier.size(size),
        shape = shape,
        color = fillColor,
        border = BorderStroke(0.75.dp, borderColor),
        shadowElevation = if (c.isDark) 0.dp else 1.5.dp
    ) {
        Box(contentAlignment = Alignment.Center) {
            VeecoBrandMark(size = iconSize, color = glyphColor)
        }
    }
}

sealed class AgentVendorGlyph {
    data class Drawable(@DrawableRes val resId: Int, val isMonochrome: Boolean) : AgentVendorGlyph()
    data class Vector(val icon: ImageVector) : AgentVendorGlyph()

    companion object {
        private val RE_CLAUDE_CODE = Regex("""\b(claudecode|claude-code|claude_code)\b""")
        private val RE_CLAUDE = Regex("""\b(claude|anthropic)\b""")
        private val RE_OPENAI = Regex("""\b(openai|codex|chatgpt)\b|gpt[-_0-9]|(?:^|\s)o[134](?:-|\s|$)""")
        private val RE_GROK = Regex("""\b(grok|grokbot|xai)\b|x\.ai""")
        private val RE_GEMINI_CLI = Regex("""\bgemini_cli\b|\bgeminicli\b""")
        private val RE_AGY = Regex("""\bagy\b""")
        private val RE_GLM = Regex("""\bglm\b""")
        private val RE_META = Regex("""\bmeta\b""")
        private val RE_CURSOR = Regex("""\b(cursor_agent|cursor-agent|cursor)\b""")
        private val RE_HERMES = Regex("""\bhermes\b""")
        private val RE_OPENCLAW = Regex("""\bopenclaw\b""")
        private val RE_OPENCODE = Regex("""\bopencode\b""")
        private val RE_AIDER = Regex("""\baider\b""")
        private val RE_AMP = Regex("""\bamp\b""")
        private val RE_CLINE = Regex("""\bcline\b""")
        private val RE_GOOSE = Regex("""\bgoose\b""")
        private val RE_KIRO = Regex("""\bkiro\b""")
        private val RE_CRUSH = Regex("""\bcrush\b""")
        private val RE_DROID = Regex("""\b(droid|factory[-_ ]?droid)\b""")
        private val RE_COPILOT = Regex("""\bcopilot\b""")
        private val RE_QODER = Regex("""\bqoder\b""")
        private val RE_PI = Regex("""\b(pi|pi_coding|pi-coding)\b""")

        fun resolve(agent: String, hint: String = ""): AgentVendorGlyph {
            val lower = agent.trim().lowercase(Locale.ROOT)
            if (lower.isEmpty() || lower == "auto" || lower.startsWith("route:")) {
                return Vector(Icons.Rounded.AutoAwesome)
            }
            if (lower == "chat") {
                return Vector(Icons.Rounded.ChatBubbleOutline)
            }
            if (lower == "local") {
                return Vector(Icons.Rounded.Computer)
            }

            val isCli = lower.startsWith("cli:")
            val stripped = if (isCli) lower.removePrefix("cli:") else lower
            when (stripped) {
                "claude" -> return Drawable(R.drawable.ic_vendor_claudecode, isMonochrome = false)
                "gemini_cli" -> return Drawable(R.drawable.ic_vendor_geminicli, isMonochrome = false)
                "codex" -> return Drawable(R.drawable.ic_vendor_openai, isMonochrome = true)
                "antigravity" -> return Drawable(R.drawable.ic_vendor_antigravity, isMonochrome = false)
            }

            val searchBase = if (lower.startsWith("model:")) {
                "${lower.removePrefix("model:")} ${hint.lowercase(Locale.ROOT)}"
            } else {
                "$stripped ${hint.lowercase(Locale.ROOT)}"
            }

            matchVendor(searchBase)?.let { return it }
            return Vector(if (isCli) Icons.Rounded.Terminal else Icons.Rounded.Memory)
        }

        private fun matchVendor(s: String): AgentVendorGlyph? = when {
            RE_CLAUDE_CODE.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_claudecode, false)
            RE_CLAUDE.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_claude, false)
            RE_OPENAI.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_openai, true)
            RE_GROK.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_grok, true)
            s.contains("deepseek") -> Drawable(R.drawable.ic_vendor_deepseek, false)
            s.contains("qwen") || s.contains("dashscope") || s.contains("tongyi") || s.contains("通义") -> Drawable(R.drawable.ic_vendor_qwen, false)
            RE_GEMINI_CLI.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_geminicli, false)
            s.contains("gemini") -> Drawable(R.drawable.ic_vendor_gemini, false)
            s.contains("antigravity") || RE_AGY.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_antigravity, false)
            s.contains("kimi") || s.contains("moonshot") -> Drawable(R.drawable.ic_vendor_kimi, false)
            s.contains("chatglm") || s.contains("zhipu") || RE_GLM.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_chatglm, false)
            s.contains("ollama") || s.contains("11434") -> Drawable(R.drawable.ic_vendor_ollama, true)
            s.contains("llama") || RE_META.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_meta, false)
            RE_CURSOR.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_cursor, true)
            RE_HERMES.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_hermes, false)
            RE_OPENCLAW.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_openclaw, false)
            RE_OPENCODE.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_opencode, true)
            RE_AIDER.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_aider, true)
            RE_AMP.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_amp, true)
            RE_CLINE.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_cline, true)
            RE_GOOSE.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_goose, true)
            RE_KIRO.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_kiro, true)
            RE_CRUSH.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_crush, true)
            RE_DROID.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_droid, true)
            RE_COPILOT.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_copilot, true)
            RE_QODER.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_qoder, true)
            RE_PI.containsMatchIn(s) -> Drawable(R.drawable.ic_vendor_pi, true)
            else -> null
        }
    }
}

@Composable
fun AgentVendorIcon(
    agent: String,
    hint: String = "",
    size: Dp = 14.dp,
    monochromeTint: Color = VeecoTheme.colors.secondaryInk
) {
    when (val glyph = AgentVendorGlyph.resolve(agent = agent, hint = hint)) {
        is AgentVendorGlyph.Drawable -> {
            if (glyph.isMonochrome) {
                Icon(
                    painter = painterResource(id = glyph.resId),
                    contentDescription = null,
                    tint = monochromeTint,
                    modifier = Modifier.size(size)
                )
            } else {
                Image(
                    painter = painterResource(id = glyph.resId),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.size(size)
                )
            }
        }
        is AgentVendorGlyph.Vector -> {
            Icon(
                imageVector = glyph.icon,
                contentDescription = null,
                tint = monochromeTint,
                modifier = Modifier.size(size)
            )
        }
    }
}

@Composable
fun ComposerInlineSelector(
    icon: ImageVector,
    label: String,
    highlighted: Boolean = false,
    showBadgeDot: Boolean = false,
    maxLabelWidth: Dp = Dp.Unspecified,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    ComposerInlineSelector(
        label = label,
        highlighted = highlighted,
        showBadgeDot = showBadgeDot,
        maxLabelWidth = maxLabelWidth,
        onClick = onClick,
        leading = {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = if (highlighted) c.ink else c.secondaryInk,
                modifier = Modifier.size(12.5.dp)
            )
        }
    )
}

@Composable
fun ComposerInlineSelector(
    label: String,
    highlighted: Boolean = false,
    showBadgeDot: Boolean = false,
    maxLabelWidth: Dp = Dp.Unspecified,
    onClick: () -> Unit,
    leading: @Composable () -> Unit
) {
    val c = VeecoTheme.colors
    Row(
        modifier = Modifier
            .height(30.dp)
            .clip(CircleShape)
            .background(if (highlighted) c.ink.copy(alpha = 0.06f) else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(horizontal = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        leading()
        Text(
            text = label,
            color = if (highlighted) c.ink else c.ink.copy(alpha = 0.84f),
            fontSize = 12.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = if (maxLabelWidth != Dp.Unspecified) Modifier.widthIn(max = maxLabelWidth) else Modifier
        )
        if (showBadgeDot) {
            Box(
                modifier = Modifier
                    .size(4.5.dp)
                    .clip(CircleShape)
                    .background(c.info)
            )
        }
        Icon(
            imageVector = Icons.Rounded.KeyboardArrowDown,
            contentDescription = null,
            tint = c.tertiaryInk,
            modifier = Modifier.size(12.5.dp)
        )
    }
}

@Composable
fun ComposerInlineDivider() {
    Box(
        modifier = Modifier
            .padding(horizontal = 1.dp)
            .width(0.8.dp)
            .height(11.dp)
            .background(VeecoTheme.colors.ink.copy(alpha = 0.10f))
    )
}

@Composable
fun ComposerActionCircle(
    isLoading: Boolean = false,
    isStop: Boolean = false,
    canSend: Boolean = false,
    onClick: () -> Unit
) {
    val c = VeecoTheme.colors
    val active = isLoading || isStop || canSend
    val bg by animateColorAsState(
        targetValue = if (active) c.ink else c.ink.copy(alpha = 0.06f),
        label = "actionBg"
    )
    Box(
        modifier = Modifier
            .size(34.dp)
            .clip(CircleShape)
            .background(bg)
            .clickable(enabled = active && !isLoading, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        when {
            isLoading -> CircularProgressIndicator(
                modifier = Modifier.size(15.dp),
                strokeWidth = 2.dp,
                color = c.onInk
            )
            isStop -> Icon(
                imageVector = Icons.Rounded.Stop,
                contentDescription = "停止执行",
                tint = c.onInk,
                modifier = Modifier.size(16.dp)
            )
            else -> Icon(
                imageVector = Icons.Rounded.ArrowUpward,
                contentDescription = "发送",
                tint = if (canSend) c.onInk else c.secondaryInk.copy(alpha = 0.55f),
                modifier = Modifier.size(18.dp)
            )
        }
    }
}

@Composable
fun ComposerRunningSegment(
    isSteer: Boolean,
    onSelect: (Boolean) -> Unit
) {
    val c = VeecoTheme.colors
    Row(
        modifier = Modifier
            .clip(CircleShape)
            .background(c.ink.copy(alpha = 0.055f))
            .padding(2.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        val items = listOf(
            Triple(true, Icons.Rounded.Bolt, "立即插话"),
            Triple(false, Icons.AutoMirrored.Rounded.PlaylistAdd, "排队续接")
        )
        items.forEach { (steer, icon, label) ->
            val selected = isSteer == steer
            Row(
                modifier = Modifier
                    .height(26.dp)
                    .then(
                        if (selected) Modifier.shadow(2.dp, CircleShape, ambientColor = Color.Black.copy(alpha = 0.12f))
                        else Modifier
                    )
                    .clip(CircleShape)
                    .background(if (selected) c.composerThumb else Color.Transparent)
                    .clickable { onSelect(steer) }
                    .padding(horizontal = 9.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(3.dp)
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = if (selected) c.ink else c.secondaryInk,
                    modifier = Modifier.size(12.dp)
                )
                Text(
                    text = label,
                    color = if (selected) c.ink else c.secondaryInk,
                    fontSize = 11.5.sp,
                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                    maxLines = 1
                )
            }
        }
    }
}

// MARK: - Authenticated Remote Image & Attachments

internal fun remoteImageVariantPath(path: String, width: Int?): String {
    if (width == null || width <= 0) return path
    val trimmed = path.trim()
    val eligible = trimmed.startsWith("/api/office/upload/") ||
        (trimmed.startsWith("/api/artifact/") && trimmed.contains("/raw"))
    if (!eligible || trimmed.contains("w=") || trimmed.contains("download=1")) return path
    val sep = if (trimmed.contains("?")) "&" else "?"
    return "$trimmed${sep}w=$width"
}

@Composable
fun AuthenticatedRemoteImage(
    path: String,
    store: WorkbenchStore,
    contentDescription: String? = null,
    contentScale: ContentScale = ContentScale.Crop,
    targetWidth: Int? = 640,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val fetchPath = remember(path, targetWidth) { remoteImageVariantPath(path, targetWidth) }
    var reloadNonce by remember(fetchPath) { mutableIntStateOf(0) }
    var bitmap by remember(fetchPath) {
        mutableStateOf(
            RemoteBitmapCache.get(fetchPath)
                ?: RemoteBitmapCache.get(path)
                ?: RemoteBitmapCache.get(remoteImageVariantPath(path, 1600))
                ?: RemoteBitmapCache.get(remoteImageVariantPath(path, 640))
        )
    }
    var failed by remember(fetchPath) { mutableStateOf(false) }

    LaunchedEffect(fetchPath, reloadNonce) {
        if (RemoteBitmapCache.get(fetchPath) != null) {
            bitmap = RemoteBitmapCache.get(fetchPath)
            failed = false
            return@LaunchedEffect
        }
        failed = false
        var loaded = store.loadRemoteBitmap(fetchPath)
        if (loaded == null) {
            kotlinx.coroutines.delay(900)
            loaded = store.loadRemoteBitmap(fetchPath)
        }
        if (loaded != null) {
            bitmap = loaded
            failed = false
        } else if (bitmap == null) {
            failed = true
        }
    }

    Box(
        modifier = modifier
            .background(c.ink.copy(alpha = 0.05f))
            .then(if (failed) Modifier.clickable { failed = false; reloadNonce++ } else Modifier),
        contentAlignment = Alignment.Center
    ) {
        when {
            bitmap != null -> Image(
                bitmap = bitmap!!.asImageBitmap(),
                contentDescription = contentDescription,
                contentScale = contentScale,
                modifier = Modifier.fillMaxSize()
            )
            failed -> Icon(
                imageVector = Icons.Rounded.Refresh,
                contentDescription = "点击重试",
                tint = c.tertiaryInk,
                modifier = Modifier.size(20.dp)
            )
            else -> CircularProgressIndicator(
                modifier = Modifier.size(16.dp),
                strokeWidth = 1.8.dp,
                color = c.tertiaryInk
            )
        }
    }
}

@Composable
fun ComposerAttachmentsStrip(
    attachments: List<UploadedAttachment>,
    isUploading: Boolean,
    store: WorkbenchStore,
    onRemove: (String) -> Unit,
    onPreview: (List<GalleryImageItem>, String) -> Unit
) {
    if (attachments.isEmpty() && !isUploading) return
    val c = VeecoTheme.colors
    var activeVideo by remember { mutableStateOf<UploadedAttachment?>(null) }
    val imageItems = remember(attachments) {
        attachments.filter { it.isImage }.map { GalleryImageItem(it.id, it.filename, it.resolvedPath) }
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState())
            .padding(horizontal = 14.dp)
            .padding(top = 10.dp, bottom = 2.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        attachments.forEach { att ->
            Box(modifier = Modifier.size(54.dp)) {
                when {
                    att.isImage -> AuthenticatedRemoteImage(
                        path = att.resolvedPath,
                        store = store,
                        modifier = Modifier
                            .size(48.dp)
                            .align(Alignment.BottomStart)
                            .clip(RoundedCornerShape(10.dp))
                            .border(0.6.dp, c.separator, RoundedCornerShape(10.dp))
                            .clickable { onPreview(imageItems, att.id) }
                    )
                    att.isVideo -> VideoThumbnailTile(
                        attachment = att,
                        store = store,
                        compact = true,
                        modifier = Modifier
                            .size(48.dp)
                            .align(Alignment.BottomStart)
                            .clip(RoundedCornerShape(10.dp))
                            .border(0.6.dp, c.separator, RoundedCornerShape(10.dp))
                    ) {
                        activeVideo = att
                    }
                    else -> Box(
                        modifier = Modifier
                            .size(48.dp)
                            .align(Alignment.BottomStart)
                            .clip(RoundedCornerShape(10.dp))
                            .background(c.elevated)
                            .border(0.6.dp, c.separator, RoundedCornerShape(10.dp)),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(Icons.Rounded.Description, null, tint = c.secondaryInk, modifier = Modifier.size(18.dp))
                    }
                }
                Box(
                    modifier = Modifier
                        .size(18.dp)
                        .align(Alignment.TopEnd)
                        .clip(CircleShape)
                        .background(c.ink)
                        .clickable { onRemove(att.id) },
                    contentAlignment = Alignment.Center
                ) {
                    Icon(Icons.Rounded.Close, "移除", tint = c.onInk, modifier = Modifier.size(11.dp))
                }
            }
        }
        if (isUploading) {
            Box(
                modifier = Modifier
                    .size(48.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(c.subtleFill),
                contentAlignment = Alignment.Center
            ) {
                CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp, color = c.secondaryInk)
            }
        }
    }
    activeVideo?.let { vid ->
        AuthenticatedVideoPlayerDialog(
            attachment = vid,
            store = store,
            onDismiss = { activeVideo = null }
        )
    }
}

@Composable
fun MessageAttachmentsView(
    attachments: List<UploadedAttachment>,
    store: WorkbenchStore,
    alignEnd: Boolean = true,
    galleryImages: List<GalleryImageItem>? = null,
    onOpenGallery: (List<GalleryImageItem>, String) -> Unit
) {
    val c = VeecoTheme.colors
    var activeVideo by remember { mutableStateOf<UploadedAttachment?>(null) }
    val imgs = remember(attachments) { attachments.filter { it.isImage } }
    val videos = remember(attachments) { attachments.filter { it.isVideo } }
    val files = remember(attachments) { attachments.filterNot { it.isImage || it.isVideo } }
    if (imgs.isEmpty() && videos.isEmpty() && files.isEmpty()) return

    Column(
        horizontalAlignment = if (alignEnd) Alignment.End else Alignment.Start,
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        if (imgs.size == 1) {
            val only = imgs.first()
            val items = galleryImages?.takeIf { g -> g.any { it.id == only.id } }
                ?: listOf(GalleryImageItem(only.id, only.filename, only.resolvedPath))
            AuthenticatedRemoteImage(
                path = only.resolvedPath,
                store = store,
                modifier = Modifier
                    .width(196.dp)
                    .height(148.dp)
                    .clip(RoundedCornerShape(14.dp))
                    .border(0.6.dp, c.separator, RoundedCornerShape(14.dp))
                    .clickable { onOpenGallery(items, only.id) }
            )
        } else if (imgs.size > 1) {
            val items = galleryImages?.takeIf { g -> g.any { it.id == imgs.first().id } }
                ?: imgs.map { GalleryImageItem(it.id, it.filename, it.resolvedPath) }
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                imgs.chunked(3).forEach { row ->
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        row.forEach { att ->
                            AuthenticatedRemoteImage(
                                path = att.resolvedPath,
                                store = store,
                                modifier = Modifier
                                    .size(84.dp)
                                    .clip(RoundedCornerShape(12.dp))
                                    .border(0.6.dp, c.separator, RoundedCornerShape(12.dp))
                                    .clickable { onOpenGallery(items, att.id) }
                            )
                        }
                    }
                }
            }
        }

        videos.forEach { vid ->
            VideoThumbnailTile(
                attachment = vid,
                store = store,
                compact = false,
                modifier = Modifier
                    .width(210.dp)
                    .height(132.dp)
                    .clip(RoundedCornerShape(14.dp))
                    .border(0.6.dp, c.separator, RoundedCornerShape(14.dp))
            ) {
                activeVideo = vid
            }
        }

        files.forEach { att ->
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = c.surface,
                border = BorderStroke(0.75.dp, c.separator)
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Icon(Icons.Rounded.Description, null, tint = c.secondaryInk, modifier = Modifier.size(14.dp))
                    Text(att.filename, color = c.ink, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }

    activeVideo?.let { vid ->
        AuthenticatedVideoPlayerDialog(
            attachment = vid,
            store = store,
            onDismiss = { activeVideo = null }
        )
    }
}

@Composable
fun VideoThumbnailTile(
    attachment: UploadedAttachment,
    store: WorkbenchStore,
    compact: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val posterPath = attachment.posterPath
    var posterBitmap by remember(posterPath) {
        mutableStateOf(if (posterPath.isNotEmpty()) RemoteBitmapCache.get(posterPath) else null)
    }
    LaunchedEffect(posterPath) {
        if (posterPath.isNotEmpty() && posterBitmap == null) {
            posterBitmap = store.loadRemoteBitmap(posterPath)
        }
    }
    Box(
        modifier = modifier
            .background(Color(0xFF1A1B20))
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        if (posterBitmap != null) {
            Image(
                bitmap = posterBitmap!!.asImageBitmap(),
                contentDescription = attachment.filename,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize()
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.20f))
            )
        }
        Box(
            modifier = Modifier
                .size(if (compact) 24.dp else 40.dp)
                .clip(CircleShape)
                .background(Color.Black.copy(alpha = 0.58f)),
            contentAlignment = Alignment.Center
        ) {
            Icon(
                imageVector = Icons.Rounded.PlayArrow,
                contentDescription = "播放视频",
                tint = Color.White,
                modifier = Modifier.size(if (compact) 15.dp else 24.dp)
            )
        }
        val dur = attachment.formattedDuration
        if (dur.isNotEmpty()) {
            Box(
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(if (compact) 3.dp else 6.dp)
                    .clip(RoundedCornerShape(4.dp))
                    .background(Color.Black.copy(alpha = 0.72f))
                    .padding(horizontal = if (compact) 3.dp else 5.dp, vertical = 1.dp)
            ) {
                Text(
                    text = dur,
                    color = Color.White,
                    fontSize = if (compact) 8.5.sp else 10.sp,
                    fontWeight = FontWeight.Medium
                )
            }
        }
    }
}

@Composable
fun AuthenticatedVideoPlayerDialog(
    attachment: UploadedAttachment,
    store: WorkbenchStore,
    onDismiss: () -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val ext = attachment.filename.substringAfterLast('.', "mp4")
        .lowercase(Locale.ROOT)
        .takeIf { it in setOf("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp") } ?: "mp4"
    val targetFile = remember(attachment.id, ext) {
        File(File(context.cacheDir, "shared"), "veeco_vid_${attachment.id}.$ext")
    }
    var localFile by remember(attachment.id) {
        mutableStateOf(targetFile.takeIf { it.exists() && it.length() > 0L })
    }
    var isLoading by remember(attachment.id) { mutableStateOf(localFile == null) }
    var errorMsg by remember(attachment.id) { mutableStateOf("") }
    var reloadNonce by remember(attachment.id) { mutableIntStateOf(0) }

    LaunchedEffect(attachment.id, reloadNonce) {
        if (localFile != null && reloadNonce == 0) {
            isLoading = false
            return@LaunchedEffect
        }
        isLoading = true
        errorMsg = ""
        runCatching {
            store.api.downloadAuthenticatedFile(attachment.resolvedPath, targetFile)
        }.onSuccess { downloaded ->
            localFile = downloaded
            isLoading = false
        }.onFailure { err ->
            errorMsg = err.message ?: "视频加载失败"
            isLoading = false
        }
    }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black)
                .windowInsetsPadding(WindowInsets.systemBars)
        ) {
            when {
                isLoading -> Column(
                    modifier = Modifier.align(Alignment.Center),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    CircularProgressIndicator(color = Color.White, strokeWidth = 2.dp)
                    Text("正在缓冲视频…", color = Color.White.copy(alpha = 0.78f), fontSize = 13.sp)
                }
                errorMsg.isNotEmpty() || localFile == null -> Column(
                    modifier = Modifier.align(Alignment.Center).padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Icon(Icons.Rounded.ErrorOutline, null, tint = Color.White.copy(alpha = 0.8f), modifier = Modifier.size(34.dp))
                    Text(
                        errorMsg.ifBlank { "无法播放此视频" },
                        color = Color.White.copy(alpha = 0.85f),
                        fontSize = 14.sp
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        TextButton(onClick = { reloadNonce++ }) {
                            Text("重试", color = Color.White)
                        }
                    }
                }
                else -> {
                    val fileToPlay = localFile!!
                    AndroidView(
                        factory = { ctx ->
                            VideoView(ctx).apply {
                                val controller = MediaController(ctx)
                                controller.setAnchorView(this)
                                setMediaController(controller)
                                setOnPreparedListener { mp ->
                                    mp.isLooping = false
                                    start()
                                }
                                setOnErrorListener { _, _, _ ->
                                    errorMsg = "本机播放器不支持此视频编码，可尝试用系统应用打开"
                                    true
                                }
                                setVideoPath(fileToPlay.absolutePath)
                            }
                        },
                        modifier = Modifier.fillMaxSize().align(Alignment.Center)
                    )
                }
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .align(Alignment.TopCenter)
                    .background(
                        Brush.verticalGradient(
                            colors = listOf(Color.Black.copy(alpha = 0.72f), Color.Transparent)
                        )
                    )
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                IconButton(
                    onClick = onDismiss,
                    modifier = Modifier.size(38.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.16f))
                ) {
                    Icon(Icons.Rounded.Close, "关闭", tint = Color.White, modifier = Modifier.size(18.dp))
                }
                Column(
                    modifier = Modifier.weight(1f).padding(horizontal = 10.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(
                        text = attachment.filename,
                        color = Color.White,
                        fontSize = 13.5.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    val metaText = listOfNotNull(
                        attachment.formattedDuration.takeIf { it.isNotEmpty() },
                        if ((attachment.width ?: 0) > 0 && (attachment.height ?: 0) > 0) "${attachment.width}×${attachment.height}" else null
                    ).joinToString(" · ")
                    if (metaText.isNotEmpty()) {
                        Text(metaText, color = Color.White.copy(alpha = 0.7f), fontSize = 11.sp)
                    }
                }
                val canOpenExternal = localFile != null
                IconButton(
                    onClick = {
                        val fileToShare = localFile ?: return@IconButton
                        scope.launch {
                            runCatching {
                                val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", fileToShare)
                                val viewIntent = Intent(Intent.ACTION_VIEW).apply {
                                    setDataAndType(uri, attachment.mime.ifBlank { "video/*" })
                                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                }
                                context.startActivity(Intent.createChooser(viewIntent, "打开视频"))
                            }.onFailure { store.showToast("无法调用外部播放器", isError = true) }
                        }
                    },
                    enabled = canOpenExternal,
                    modifier = Modifier.size(38.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.16f))
                ) {
                    Icon(
                        Icons.AutoMirrored.Rounded.OpenInNew,
                        "外部打开",
                        tint = Color.White.copy(alpha = if (canOpenExternal) 1f else 0.4f),
                        modifier = Modifier.size(18.dp)
                    )
                }
            }
        }
    }
}

@Composable
fun ComposerEngineModelSelector(
    ui: WorkbenchUiState,
    activeAgent: String,
    engines: List<String>,
    params: ModelParams,
    onSelectAgent: (String) -> Unit,
    onChangeParams: (ModelParams) -> Unit,
    maxLabelWidth: Dp = 96.dp
) {
    val spec = ui.agentModelSpec(activeAgent)
    var expanded by remember { mutableStateOf(false) }
    var subMenu by remember { mutableStateOf("root") } // root | model | effort | speed

    val activeModel = params.model.ifBlank { spec?.effectiveDefaultModel.orEmpty() }
    val activeEffort = params.effort.ifBlank { spec?.effectiveDefaultEffort.orEmpty() }
    val activeSpeed = params.speed.ifBlank { spec?.effectiveDefaultSpeed.orEmpty() }
    val hasCustomOverride = spec != null && (
        (params.model.isNotBlank() && params.model != spec.effectiveDefaultModel) ||
        (params.effort.isNotBlank() && params.effort != spec.effectiveDefaultEffort) ||
        (params.speed.isNotBlank() && params.speed != spec.effectiveDefaultSpeed)
    )
    val shortLabel = TextClean.compactAgentDisplayName(activeAgent, label = spec?.label)
    val modelDisplay = if (spec != null && activeModel.isNotBlank()) {
        val choiceLabel = spec.models.firstOrNull { it.id == activeModel }?.displayLabel
        TextClean.compactModelDisplayName(activeModel, label = choiceLabel, maxLength = 22)
    } else {
        "默认"
    }

    val c = VeecoTheme.colors
    Box {
        ComposerInlineSelector(
            label = shortLabel,
            highlighted = hasCustomOverride,
            showBadgeDot = hasCustomOverride,
            maxLabelWidth = maxLabelWidth,
            onClick = {
                subMenu = "root"
                expanded = true
            },
            leading = {
                AgentVendorIcon(
                    agent = activeAgent,
                    hint = spec?.label ?: ui.agentDisplayName(activeAgent),
                    size = 14.dp,
                    monochromeTint = if (hasCustomOverride) c.ink else c.secondaryInk
                )
            }
        )
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = {
                expanded = false
                subMenu = "root"
            }
        ) {
            when (subMenu) {
                "model" -> {
                    DropdownMenuItem(
                        text = { Text("返回") },
                        leadingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowLeft, null) },
                        onClick = { subMenu = "root" }
                    )
                    HorizontalDivider()
                    DropdownMenuItem(
                        text = { Text("默认模型") },
                        leadingIcon = { Icon(if (params.model.isBlank()) Icons.Rounded.Check else Icons.Rounded.Memory, null) },
                        onClick = {
                            onChangeParams(params.copy(model = ""))
                            expanded = false
                            subMenu = "root"
                        }
                    )
                    spec?.models.orEmpty().forEach { choice ->
                        DropdownMenuItem(
                            text = { Text(choice.displayLabel) },
                            leadingIcon = { Icon(if (activeModel == choice.id) Icons.Rounded.Check else Icons.Rounded.Memory, null) },
                            onClick = {
                                onChangeParams(params.copy(model = choice.id))
                                expanded = false
                                subMenu = "root"
                            }
                        )
                    }
                }
                "effort" -> {
                    DropdownMenuItem(
                        text = { Text("返回") },
                        leadingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowLeft, null) },
                        onClick = { subMenu = "root" }
                    )
                    HorizontalDivider()
                    spec?.capabilities?.efforts.orEmpty().forEach { eff ->
                        DropdownMenuItem(
                            text = { Text(TextClean.effortDisplayName(eff)) },
                            leadingIcon = { Icon(if (activeEffort == eff) Icons.Rounded.Check else Icons.Rounded.Psychology, null) },
                            onClick = {
                                onChangeParams(params.copy(effort = eff))
                                expanded = false
                                subMenu = "root"
                            }
                        )
                    }
                }
                "speed" -> {
                    DropdownMenuItem(
                        text = { Text("返回") },
                        leadingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowLeft, null) },
                        onClick = { subMenu = "root" }
                    )
                    HorizontalDivider()
                    spec?.capabilities?.speeds.orEmpty().forEach { spd ->
                        DropdownMenuItem(
                            text = { Text(TextClean.speedDisplayName(spd)) },
                            leadingIcon = { Icon(if (activeSpeed == spd) Icons.Rounded.Check else Icons.Rounded.Speed, null) },
                            onClick = {
                                onChangeParams(params.copy(speed = spd))
                                expanded = false
                                subMenu = "root"
                            }
                        )
                    }
                }
                else -> {
                    if (spec != null && spec.hasSelectableOptions) {
                        if (spec.supportsModelSelect && spec.models.isNotEmpty()) {
                            DropdownMenuItem(
                                text = { Text("模型 · $modelDisplay", maxLines = 1, overflow = TextOverflow.Ellipsis) },
                                leadingIcon = { Icon(Icons.Rounded.Memory, null) },
                                trailingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null) },
                                onClick = { subMenu = "model" }
                            )
                        }
                        if (spec.capabilities.efforts.size > 1) {
                            val effText = activeEffort.takeIf { it.isNotBlank() }?.let { TextClean.effortDisplayName(it) } ?: "默认"
                            DropdownMenuItem(
                                text = { Text("思考深度 · $effText") },
                                leadingIcon = { Icon(Icons.Rounded.Psychology, null) },
                                trailingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null) },
                                onClick = { subMenu = "effort" }
                            )
                        }
                        if (spec.capabilities.speeds.size > 1) {
                            val spdText = activeSpeed.takeIf { it.isNotBlank() }?.let { TextClean.speedDisplayName(it) } ?: "默认"
                            DropdownMenuItem(
                                text = { Text("推理速度 · $spdText") },
                                leadingIcon = { Icon(Icons.Rounded.Speed, null) },
                                trailingIcon = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null) },
                                onClick = { subMenu = "speed" }
                            )
                        }
                        HorizontalDivider()
                    }
                    engines.forEach { eng ->
                        val displayName = ui.agentDisplayName(eng)
                        DropdownMenuItem(
                            text = { Text(displayName) },
                            leadingIcon = {
                                AgentVendorIcon(
                                    agent = eng,
                                    hint = displayName,
                                    size = 18.dp,
                                    monochromeTint = c.ink
                                )
                            },
                            trailingIcon = if (activeAgent == eng) {
                                { Icon(Icons.Rounded.Check, null, modifier = Modifier.size(18.dp)) }
                            } else null,
                            onClick = {
                                onSelectAgent(eng)
                                expanded = false
                                subMenu = "root"
                            }
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun InlineModelParamsSelector(
    ui: WorkbenchUiState,
    agent: String,
    params: ModelParams,
    onChange: (ModelParams) -> Unit
) {
    val spec = ui.agentModelSpec(agent)
    if (spec == null || !spec.hasSelectableOptions) return
    var expanded by remember { mutableStateOf(false) }
    val activeModel = params.model.ifBlank { spec.effectiveDefaultModel }
    val activeEffort = params.effort.ifBlank { spec.effectiveDefaultEffort }
    val activeSpeed = params.speed.ifBlank { spec.effectiveDefaultSpeed }

    Box {
        ComposerInlineSelector(
            icon = Icons.Rounded.Tune,
            label = ui.effectiveModelLabel(agent, params),
            highlighted = !params.isEmpty,
            onClick = { expanded = true }
        )
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            if (spec.supportsModelSelect && spec.models.isNotEmpty()) {
                spec.models.forEach { choice ->
                    DropdownMenuItem(
                        text = { Text(choice.displayLabel) },
                        leadingIcon = {
                            Icon(if (activeModel == choice.id) Icons.Rounded.Check else Icons.Rounded.Memory, null)
                        },
                        onClick = {
                            onChange(params.copy(model = choice.id))
                            expanded = false
                        }
                    )
                }
            }
            if (spec.capabilities.efforts.size > 1) {
                if (spec.supportsModelSelect && spec.models.isNotEmpty()) HorizontalDivider()
                spec.capabilities.efforts.forEach { eff ->
                    DropdownMenuItem(
                        text = { Text("推理: ${TextClean.effortDisplayName(eff)}") },
                        leadingIcon = {
                            Icon(if (activeEffort == eff) Icons.Rounded.Check else Icons.Rounded.Psychology, null)
                        },
                        onClick = {
                            onChange(params.copy(effort = eff))
                            expanded = false
                        }
                    )
                }
            }
            if (spec.capabilities.speeds.size > 1) {
                if ((spec.supportsModelSelect && spec.models.isNotEmpty()) || spec.capabilities.efforts.size > 1) HorizontalDivider()
                spec.capabilities.speeds.forEach { spd ->
                    DropdownMenuItem(
                        text = { Text("速度: ${TextClean.speedDisplayName(spd)}") },
                        leadingIcon = {
                            Icon(if (activeSpeed == spd) Icons.Rounded.Check else Icons.Rounded.Speed, null)
                        },
                        onClick = {
                            onChange(params.copy(speed = spd))
                            expanded = false
                        }
                    )
                }
            }
        }
    }
}

suspend fun uploadPickedVisualMedia(
    context: Context,
    store: WorkbenchStore,
    line: String,
    uris: List<Uri>,
    currentCount: Int,
    prefix: String,
    onUploaded: (UploadedAttachment) -> Unit
) {
    val slotsLeft = (TextClean.MAX_ATTACHMENTS - currentCount).coerceAtLeast(0)
    val videoExts = setOf("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp", "ts", "flv")
    for ((idx, uri) in uris.take(slotsLeft).withIndex()) {
        val meta = withContext(Dispatchers.IO) {
            val resolver = context.contentResolver
            val mime = resolver.getType(uri).orEmpty().lowercase(Locale.ROOT)
            var name = ""
            runCatching {
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) name = c.getString(0).orEmpty()
                }
            }
            val ext = name.substringAfterLast('.', "").lowercase(Locale.ROOT)
            val isVid = mime.startsWith("video/") || ext in videoExts
            Triple(mime, name, isVid)
        }
        val (mime, displayName, isVid) = meta
        val fallbackIdx = currentCount + idx + 1
        if (isVid) {
            val safeName = displayName.ifBlank { "${prefix}_$fallbackIdx.mp4" }
            val ext = safeName.substringAfterLast('.', "mp4").lowercase(Locale.ROOT).takeIf { it in videoExts } ?: "mp4"
            val declaredLen = withContext(Dispatchers.IO) {
                runCatching { context.contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L }.getOrDefault(-1L)
            }
            if (declaredLen > VeecoAPIClient.MAX_VIDEO_BYTES) {
                store.showToast("视频超过 120MB 上限，请先裁剪压缩", isError = true)
                continue
            }
            val copyResult = withContext(Dispatchers.IO) {
                runCatching {
                    val tmpFile = File.createTempFile("veeco_vid_up_", ".$ext", context.cacheDir)
                    var total = 0L
                    try {
                        context.contentResolver.openInputStream(uri)?.use { input ->
                            FileOutputStream(tmpFile).use { out ->
                                val buf = ByteArray(64 * 1024)
                                while (true) {
                                    val n = input.read(buf)
                                    if (n <= 0) break
                                    total += n
                                    if (total > VeecoAPIClient.MAX_VIDEO_BYTES) {
                                        throw IllegalArgumentException("视频超过 120MB 上限，请先裁剪压缩")
                                    }
                                    out.write(buf, 0, n)
                                }
                            }
                        } ?: throw IllegalStateException("无法读取视频文件")
                        tmpFile
                    } catch (e: Throwable) {
                        tmpFile.delete()
                        throw e
                    }
                }
            }
            copyResult.fold(
                onSuccess = { tmpFile ->
                    try {
                        runCatching {
                            store.api.uploadVideo(line, safeName, mime.ifBlank { "video/$ext" }, tmpFile)
                        }.onSuccess(onUploaded)
                            .onFailure { store.showToast(it.message ?: "视频上传失败", isError = true) }
                    } finally {
                        tmpFile.delete()
                    }
                },
                onFailure = { store.showToast(it.message ?: "视频读取失败", isError = true) }
            )
        } else {
            val bytes = withContext(Dispatchers.IO) {
                runCatching { context.contentResolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull()
            }
            if (bytes != null) {
                val safeName = displayName.ifBlank { "${prefix}_$fallbackIdx.jpg" }
                runCatching {
                    store.api.uploadImage(line, safeName, bytes)
                }.onSuccess(onUploaded)
                    .onFailure { store.showToast(it.message ?: "图片上传失败", isError = true) }
            }
        }
    }
}

suspend fun uploadPickedDocuments(
    context: Context,
    store: WorkbenchStore,
    line: String,
    uris: List<Uri>,
    currentCount: Int,
    prefix: String = "doc",
    onUploaded: (UploadedAttachment) -> Unit
) {
    val slotsLeft = (TextClean.MAX_ATTACHMENTS - currentCount).coerceAtLeast(0)
    val imageExts = setOf("jpg", "jpeg", "png", "webp", "gif", "heic", "bmp")
    val videoExts = setOf("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp", "ts", "flv")
    for ((idx, uri) in uris.take(slotsLeft).withIndex()) {
        val (mime, displayName) = withContext(Dispatchers.IO) {
            val resolver = context.contentResolver
            val m = resolver.getType(uri).orEmpty().lowercase(Locale.ROOT)
            var n = ""
            runCatching {
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) n = c.getString(0).orEmpty()
                }
            }
            m to n
        }
        val ext = displayName.substringAfterLast('.', "").lowercase(Locale.ROOT)
        val isImg = mime.startsWith("image/") || ext in imageExts
        val isVid = mime.startsWith("video/") || ext in videoExts
        if (isImg || isVid) {
            uploadPickedVisualMedia(
                context = context,
                store = store,
                line = line,
                uris = listOf(uri),
                currentCount = currentCount + idx,
                prefix = prefix,
                onUploaded = onUploaded
            )
            continue
        }
        val fallbackIdx = currentCount + idx + 1
        val safeName = displayName.ifBlank { "${prefix}_$fallbackIdx.bin" }
        val safeExt = safeName.substringAfterLast('.', "bin").take(8).ifBlank { "bin" }
        val copyResult = withContext(Dispatchers.IO) {
            runCatching {
                val tmpFile = File.createTempFile("veeco_doc_up_", ".$safeExt", context.cacheDir)
                var total = 0L
                try {
                    context.contentResolver.openInputStream(uri)?.use { input ->
                        FileOutputStream(tmpFile).use { out ->
                            val buf = ByteArray(64 * 1024)
                            while (true) {
                                val n = input.read(buf)
                                if (n <= 0) break
                                total += n
                                if (total > VeecoAPIClient.MAX_FILE_BYTES) {
                                    throw IllegalArgumentException("文件超过 64MB 上限")
                                }
                                out.write(buf, 0, n)
                            }
                        }
                    } ?: throw IllegalStateException("无法读取所选文件")
                    tmpFile
                } catch (e: Throwable) {
                    tmpFile.delete()
                    throw e
                }
            }
        }
        copyResult.fold(
            onSuccess = { tmpFile ->
                try {
                    runCatching {
                        store.api.uploadFile(line, safeName, mime.ifBlank { "application/octet-stream" }, tmpFile)
                    }.onSuccess(onUploaded)
                        .onFailure { store.showToast(it.message ?: "文件上传失败", isError = true) }
                } finally {
                    tmpFile.delete()
                }
            },
            onFailure = { store.showToast(it.message ?: "读取文件失败", isError = true) }
        )
    }
}

// MARK: - Native Zoomable Image Gallery Lightbox (Pinch + Double-Tap + HorizontalPager + Thumbnails + Share)

@Composable
fun ImageGalleryLightbox(
    items: List<GalleryImageItem>,
    initialID: String,
    store: WorkbenchStore,
    onDismiss: () -> Unit
) {
    if (items.isEmpty()) {
        onDismiss()
        return
    }
    val initialIndex = remember(items, initialID) {
        items.indexOfFirst { it.id == initialID }.coerceAtLeast(0)
    }
    val pagerState = rememberPagerState(initialPage = initialIndex) { items.size }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    var showChrome by remember { mutableStateOf(true) }
    var currentScale by remember { mutableFloatStateOf(1f) }
    var resetSignal by remember { mutableIntStateOf(0) }
    val thumbListState = rememberLazyListState()

    val currentItem = items[pagerState.currentPage.coerceIn(0, items.lastIndex)]

    LaunchedEffect(pagerState.currentPage) {
        currentScale = 1f
        if (items.size > 1) {
            runCatching { thumbListState.animateScrollToItem(pagerState.currentPage) }
        }
        // Prefetch neighbors
        listOf(pagerState.currentPage - 1, pagerState.currentPage + 1)
            .filter { it in items.indices }
            .forEach { idx ->
                launch { store.loadRemoteBitmap(items[idx].path) }
            }
    }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black)
        ) {
            HorizontalPager(
                state = pagerState,
                userScrollEnabled = currentScale <= 1.05f,
                modifier = Modifier.fillMaxSize()
            ) { page ->
                val item = items[page]
                ZoomableRemoteImagePage(
                    path = item.path,
                    store = store,
                    resetSignal = if (page == pagerState.currentPage) resetSignal else page,
                    onSingleTap = { showChrome = !showChrome },
                    onScaleChanged = { s -> if (page == pagerState.currentPage) currentScale = s }
                )
            }

            // Top Chrome
            AnimatedVisibility(
                visible = showChrome,
                enter = fadeIn(),
                exit = fadeOut(),
                modifier = Modifier.align(Alignment.TopCenter)
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                listOf(Color.Black.copy(alpha = 0.72f), Color.Black.copy(alpha = 0.25f), Color.Transparent)
                            )
                        )
                        .statusBarsPadding()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    IconButton(
                        onClick = onDismiss,
                        modifier = Modifier
                            .size(38.dp)
                            .clip(CircleShape)
                            .background(Color.Black.copy(alpha = 0.62f))
                            .border(0.6.dp, Color.White.copy(alpha = 0.22f), CircleShape)
                    ) {
                        Icon(Icons.Rounded.Close, "关闭", tint = Color.White, modifier = Modifier.size(18.dp))
                    }

                    Surface(
                        shape = CircleShape,
                        color = Color.Black.copy(alpha = 0.62f),
                        border = BorderStroke(0.6.dp, Color.White.copy(alpha = 0.20f)),
                        modifier = Modifier.weight(1f, fill = false).padding(horizontal = 10.dp)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            if (items.size > 1) {
                                Text(
                                    text = "${pagerState.currentPage + 1}/${items.size}",
                                    color = Color.White.copy(alpha = 0.78f),
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.SemiBold
                                )
                            }
                            Text(
                                text = currentItem.title,
                                color = Color.White,
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.Medium,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    }

                    IconButton(
                        onClick = {
                            scope.launch {
                                val bmp = store.loadRemoteBitmap(currentItem.path)
                                if (bmp != null) {
                                    shareBitmap(context, bmp, currentItem.title)
                                }
                            }
                        },
                        modifier = Modifier
                            .size(38.dp)
                            .clip(CircleShape)
                            .background(Color.Black.copy(alpha = 0.62f))
                            .border(0.6.dp, Color.White.copy(alpha = 0.22f), CircleShape)
                    ) {
                        Icon(Icons.Rounded.Share, "分享图片", tint = Color.White, modifier = Modifier.size(18.dp))
                    }
                }
            }

            // Bottom Chrome: Zoom reset badge + Thumbnail Strip
            AnimatedVisibility(
                visible = showChrome,
                enter = fadeIn(),
                exit = fadeOut(),
                modifier = Modifier.align(Alignment.BottomCenter)
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                listOf(Color.Transparent, Color.Black.copy(alpha = 0.65f), Color.Black.copy(alpha = 0.88f))
                            )
                        )
                        .navigationBarsPadding()
                        .padding(bottom = 10.dp, top = 12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    if (currentScale > 1.05f) {
                        Surface(
                            onClick = { resetSignal++ },
                            shape = CircleShape,
                            color = Color.Black.copy(alpha = 0.68f),
                            border = BorderStroke(0.6.dp, Color.White.copy(alpha = 0.24f))
                        ) {
                            Text(
                                text = String.format("%.1f× · 还原", currentScale),
                                color = Color.White,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                            )
                        }
                    }

                    if (items.size > 1) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            IconButton(
                                onClick = {
                                    if (pagerState.currentPage > 0) {
                                        scope.launch { pagerState.animateScrollToPage(pagerState.currentPage - 1) }
                                    }
                                },
                                enabled = pagerState.currentPage > 0,
                                modifier = Modifier
                                    .size(34.dp)
                                    .clip(CircleShape)
                                    .background(Color.Black.copy(alpha = 0.62f))
                                    .border(0.6.dp, Color.White.copy(alpha = 0.20f), CircleShape)
                            ) {
                                Icon(
                                    Icons.AutoMirrored.Rounded.KeyboardArrowLeft,
                                    "上一张",
                                    tint = Color.White.copy(alpha = if (pagerState.currentPage > 0) 1f else 0.35f)
                                )
                            }

                            LazyRow(
                                state = thumbListState,
                                modifier = Modifier.weight(1f).height(54.dp),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                contentPadding = PaddingValues(horizontal = 4.dp)
                            ) {
                                items(items, key = { it.id }) { item ->
                                    val idx = items.indexOf(item)
                                    val selected = idx == pagerState.currentPage
                                    AuthenticatedRemoteImage(
                                        path = item.path,
                                        store = store,
                                        targetWidth = 160,
                                        modifier = Modifier
                                            .size(if (selected) 48.dp else 42.dp)
                                            .clip(RoundedCornerShape(8.dp))
                                            .border(
                                                width = if (selected) 2.dp else 0.6.dp,
                                                color = if (selected) Color.White else Color.White.copy(alpha = 0.3f),
                                                shape = RoundedCornerShape(8.dp)
                                            )
                                            .clickable {
                                                scope.launch { pagerState.animateScrollToPage(idx) }
                                            }
                                    )
                                }
                            }

                            IconButton(
                                onClick = {
                                    if (pagerState.currentPage < items.lastIndex) {
                                        scope.launch { pagerState.animateScrollToPage(pagerState.currentPage + 1) }
                                    }
                                },
                                enabled = pagerState.currentPage < items.lastIndex,
                                modifier = Modifier
                                    .size(34.dp)
                                    .clip(CircleShape)
                                    .background(Color.Black.copy(alpha = 0.62f))
                                    .border(0.6.dp, Color.White.copy(alpha = 0.20f), CircleShape)
                            ) {
                                Icon(
                                    Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                                    "下一张",
                                    tint = Color.White.copy(alpha = if (pagerState.currentPage < items.lastIndex) 1f else 0.35f)
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ZoomableRemoteImagePage(
    path: String,
    store: WorkbenchStore,
    resetSignal: Int,
    onSingleTap: () -> Unit,
    onScaleChanged: (Float) -> Unit
) {
    val hiResPath = remember(path) { remoteImageVariantPath(path, 1600) }
    var bitmap by remember(path) {
        mutableStateOf(
            RemoteBitmapCache.get(hiResPath)
                ?: RemoteBitmapCache.get(path)
                ?: RemoteBitmapCache.get(remoteImageVariantPath(path, 640))
                ?: RemoteBitmapCache.get(remoteImageVariantPath(path, 160))
        )
    }
    var scale by remember(path, resetSignal) { mutableFloatStateOf(1f) }
    var offset by remember(path, resetSignal) { mutableStateOf(Offset.Zero) }

    LaunchedEffect(hiResPath) {
        if (RemoteBitmapCache.get(hiResPath) == null && RemoteBitmapCache.get(path) == null) {
            val loaded = store.loadRemoteBitmap(hiResPath)
            if (loaded != null) bitmap = loaded
        }
    }

    LaunchedEffect(scale) {
        onScaleChanged(scale)
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .pointerInput(path, resetSignal) {
                detectTapGestures(
                    onTap = { onSingleTap() },
                    onDoubleTap = {
                        if (scale > 1.05f) {
                            scale = 1f
                            offset = Offset.Zero
                        } else {
                            scale = 2.6f
                        }
                    }
                )
            }
            .pointerInput(path, resetSignal) {
                detectTransformGestures { _, pan, zoom, _ ->
                    val nextScale = (scale * zoom).coerceIn(1f, 6f)
                    scale = nextScale
                    offset = if (nextScale <= 1.02f) {
                        Offset.Zero
                    } else {
                        val maxX = (size.width * (nextScale - 1f)) / 2f
                        val maxY = (size.height * (nextScale - 1f)) / 2f
                        Offset(
                            x = (offset.x + pan.x).coerceIn(-maxX, maxX),
                            y = (offset.y + pan.y).coerceIn(-maxY, maxY)
                        )
                    }
                }
            },
        contentAlignment = Alignment.Center
    ) {
        val bmp = bitmap
        if (bmp != null) {
            Image(
                bitmap = bmp.asImageBitmap(),
                contentDescription = null,
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .fillMaxSize()
                    .graphicsLayer(
                        scaleX = scale,
                        scaleY = scale,
                        translationX = offset.x,
                        translationY = offset.y
                    )
            )
        } else {
            CircularProgressIndicator(color = Color.White, strokeWidth = 2.dp)
        }
    }
}

private fun shareBitmap(context: Context, bmp: Bitmap, title: String) {
    runCatching {
        val dir = File(context.cacheDir, "shared").apply { mkdirs() }
        val safeName = title.replace(Regex("[^a-zA-Z0-9._-]"), "_").ifBlank { "veeco_image" }
        val file = File(dir, if (safeName.endsWith(".png") || safeName.endsWith(".jpg")) safeName else "$safeName.png")
        FileOutputStream(file).use { bmp.compress(Bitmap.CompressFormat.PNG, 95, it) }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "image/png"
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(Intent.createChooser(intent, "分享图片"))
    }
}

// MARK: - Native Clean Markdown Renderer (PC Codex-Parity Editorial Mobile Typography)

private enum class MdCodeKind { PLAIN, ROUTE, CMD, PATH, OK }

private data class MdPalette(
    val ink: Color,
    val proseInk: Color,
    val subInk: Color,
    val separator: Color,
    val codeBg: Color,
    val codeFg: Color,
    val routeFg: Color,
    val routeBg: Color,
    val cmdFg: Color,
    val cmdBg: Color,
    val pathFg: Color,
    val pathBg: Color,
    val okFg: Color,
    val okBg: Color,
    val fileFg: Color,
    val fileBg: Color,
    val stripBg: Color,
    val stripBorder: Color
) {
    fun fg(kind: MdCodeKind): Color = when (kind) {
        MdCodeKind.PLAIN -> codeFg
        MdCodeKind.ROUTE -> routeFg
        MdCodeKind.CMD -> cmdFg
        MdCodeKind.PATH -> pathFg
        MdCodeKind.OK -> okFg
    }

    fun bg(kind: MdCodeKind): Color = when (kind) {
        MdCodeKind.PLAIN -> codeBg
        MdCodeKind.ROUTE -> routeBg
        MdCodeKind.CMD -> cmdBg
        MdCodeKind.PATH -> pathBg
        MdCodeKind.OK -> okBg
    }
}

@Composable
private fun rememberMdPalette(): MdPalette {
    val c = VeecoTheme.colors
    return remember(c.isDark) {
        if (c.isDark) {
            MdPalette(
                ink = c.ink,
                proseInk = Color(0xFFE6E6EA),
                subInk = Color(0xFFC7CAD2),
                separator = c.separator,
                codeBg = Color.White.copy(alpha = 0.085f),
                codeFg = Color(0xFFE6E6EA),
                routeFg = Color(0xFF9ECFF5),
                routeBg = Color(0x2160A5FA),
                cmdFg = Color(0xFFECE1C9),
                cmdBg = Color.White.copy(alpha = 0.085f),
                pathFg = Color(0xFFDAD5EA),
                pathBg = Color.White.copy(alpha = 0.085f),
                okFg = Color(0xFFA8E8C4),
                okBg = Color(0x2234D399),
                fileFg = Color(0xFF6BADFA),
                fileBg = Color(0x244F8FF0),
                stripBg = Color.White.copy(alpha = 0.06f),
                stripBorder = Color.White.copy(alpha = 0.10f)
            )
        } else {
            MdPalette(
                ink = c.ink,
                proseInk = Color(0xFF20242A),
                subInk = Color(0xFF4B5563),
                separator = c.separator,
                codeBg = Color.Black.copy(alpha = 0.052f),
                codeFg = Color(0xFF1E2838),
                routeFg = Color(0xFF244E73),
                routeBg = Color(0x112563EB),
                cmdFg = Color(0xFF554936),
                cmdBg = Color(0x1178603C),
                pathFg = Color(0xFF48405C),
                pathBg = Color(0x10584878),
                okFg = Color(0xFF205E46),
                okBg = Color(0x1810B981),
                fileFg = Color(0xFF1E4BB9),
                fileBg = Color(0x122563EB),
                stripBg = Color(0xFFF5F6F8),
                stripBorder = Color.Black.copy(alpha = 0.075f)
            )
        }
    }
}

@Composable
fun VeecoMarkdownText(
    markdown: String,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val p = rememberMdPalette()
    val blocks = remember(markdown) { parseMarkdownBlocks(markdown) }
    val clipboard = LocalClipboardManager.current

    SelectionContainer(modifier = modifier) {
        Column(modifier = Modifier.fillMaxWidth()) {
            blocks.forEachIndexed { idx, block ->
                val prev = if (idx > 0) blocks[idx - 1] else null
                val topPad = mdTopSpacing(block, prev)
                Box(modifier = Modifier.fillMaxWidth().padding(top = topPad)) {
                    when (block) {
                        is MdBlock.Heading -> {
                            Column(modifier = Modifier.fillMaxWidth()) {
                                if (block.level <= 2 && prev != null && prev !is MdBlock.Divider && prev !is MdBlock.Heading) {
                                    HorizontalDivider(
                                        color = c.separator.copy(alpha = 0.65f),
                                        thickness = 0.75.dp,
                                        modifier = Modifier.padding(bottom = 12.dp)
                                    )
                                }
                                val size = when (block.level) {
                                    1 -> 19.sp
                                    2 -> 17.sp
                                    3 -> 15.5.sp
                                    else -> 14.5.sp
                                }
                                Text(
                                    text = parseInlineMarkdown(block.text, p, isHeading = true, codeSp = (size.value - 2.2f).coerceAtLeast(11.5f).sp),
                                    color = p.ink,
                                    fontSize = size,
                                    fontWeight = if (block.level <= 3) FontWeight.Bold else FontWeight.SemiBold,
                                    lineHeight = size * 1.38f
                                )
                            }
                        }
                        is MdBlock.Paragraph -> {
                            Text(
                                text = parseInlineMarkdown(block.text, p, isHeading = false, codeSp = 12.8.sp),
                                color = p.proseInk,
                                fontSize = 15.sp,
                                lineHeight = 23.5.sp
                            )
                        }
                        is MdBlock.Bullet -> {
                            val isSub = block.indent > 0
                            val startPad = (block.indent.coerceAtMost(2) * 11).dp
                            if (isSub && !block.isNumbered) {
                                Row(
                                    modifier = Modifier.fillMaxWidth().padding(start = startPad),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .padding(top = 4.dp)
                                            .width(1.5.dp)
                                            .height(16.dp)
                                            .clip(CircleShape)
                                            .background(p.separator.copy(alpha = 0.85f))
                                    )
                                    Text(
                                        text = parseInlineMarkdown(block.text, p, isHeading = false, codeSp = 12.sp),
                                        color = p.subInk,
                                        fontSize = 14.sp,
                                        lineHeight = 21.5.sp,
                                        modifier = Modifier.weight(1f)
                                    )
                                }
                            } else {
                                Row(
                                    modifier = Modifier.fillMaxWidth().padding(start = startPad),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                                ) {
                                    if (block.isNumbered) {
                                        Text(
                                            text = block.marker,
                                            color = c.secondaryInk,
                                            fontSize = if (isSub) 13.sp else 13.5.sp,
                                            fontWeight = FontWeight.SemiBold,
                                            lineHeight = if (isSub) 21.5.sp else 23.5.sp
                                        )
                                    } else {
                                        Box(
                                            modifier = Modifier
                                                .padding(top = 9.dp)
                                                .size(5.dp)
                                                .clip(CircleShape)
                                                .background(c.secondaryInk.copy(alpha = 0.65f))
                                        )
                                    }
                                    Text(
                                        text = parseInlineMarkdown(block.text, p, isHeading = false, codeSp = if (isSub) 12.sp else 12.8.sp),
                                        color = if (isSub) p.subInk else p.proseInk,
                                        fontSize = if (isSub) 14.sp else 15.sp,
                                        lineHeight = if (isSub) 21.5.sp else 23.5.sp,
                                        modifier = Modifier.weight(1f)
                                    )
                                }
                            }
                        }
                        is MdBlock.CommandBullet -> {
                            val isSub = block.indent > 0
                            val startPad = (block.indent.coerceAtMost(2) * 11).dp
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(start = startPad),
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                if (isSub) {
                                    Box(
                                        modifier = Modifier
                                            .padding(top = 4.dp)
                                            .width(1.5.dp)
                                            .height(18.dp)
                                            .clip(CircleShape)
                                            .background(p.separator.copy(alpha = 0.85f))
                                    )
                                } else {
                                    Box(
                                        modifier = Modifier
                                            .padding(top = 9.dp)
                                            .size(5.dp)
                                            .clip(CircleShape)
                                            .background(c.secondaryInk.copy(alpha = 0.65f))
                                    )
                                }
                                Column(
                                    modifier = Modifier.weight(1f),
                                    verticalArrangement = Arrangement.spacedBy(4.dp)
                                ) {
                                    Row(
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                        verticalAlignment = Alignment.Top
                                    ) {
                                        Surface(
                                            shape = RoundedCornerShape(6.dp),
                                            color = p.bg(block.kind),
                                            border = BorderStroke(0.5.dp, p.stripBorder),
                                            modifier = Modifier.weight(1f, fill = false)
                                        ) {
                                            Text(
                                                text = block.command,
                                                color = p.fg(block.kind),
                                                fontSize = 12.sp,
                                                lineHeight = 17.sp,
                                                fontFamily = FontFamily.Monospace,
                                                fontWeight = FontWeight.Medium,
                                                modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.5.dp)
                                            )
                                        }
                                        if (!block.verdict.isNullOrBlank()) {
                                            Surface(
                                                shape = CircleShape,
                                                color = p.okBg
                                            ) {
                                                Text(
                                                    text = "✓ ${block.verdict}",
                                                    color = p.okFg,
                                                    fontSize = 11.5.sp,
                                                    fontWeight = FontWeight.SemiBold,
                                                    maxLines = 1,
                                                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp)
                                                )
                                            }
                                        }
                                    }
                                    if (!block.detail.isNullOrBlank()) {
                                        Text(
                                            text = parseInlineMarkdown(block.detail, p, isHeading = false, codeSp = 12.sp),
                                            color = if (isSub) p.subInk else p.proseInk,
                                            fontSize = if (isSub) 13.5.sp else 14.5.sp,
                                            lineHeight = 20.5.sp
                                        )
                                    }
                                }
                            }
                        }
                        is MdBlock.Code -> {
                            var copied by remember(block.code) { mutableStateOf(false) }
                            Surface(
                                shape = RoundedCornerShape(11.dp),
                                color = p.stripBg,
                                border = BorderStroke(0.75.dp, p.stripBorder),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Column {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .background(c.ink.copy(alpha = 0.045f))
                                            .padding(horizontal = 12.dp, vertical = 6.dp),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically
                                    ) {
                                        Text(
                                            text = block.lang.ifBlank { "代码" },
                                            color = c.secondaryInk,
                                            fontSize = 11.sp,
                                            fontFamily = FontFamily.Monospace
                                        )
                                        Text(
                                            text = if (copied) "✓ 已复制" else "复制",
                                            color = if (copied) c.ok else c.secondaryInk,
                                            fontSize = 11.sp,
                                            fontWeight = FontWeight.Medium,
                                            modifier = Modifier.clickable {
                                                clipboard.setText(AnnotatedString(block.code))
                                                copied = true
                                            }
                                        )
                                    }
                                    Text(
                                        text = block.code,
                                        color = p.proseInk,
                                        fontSize = 12.5.sp,
                                        lineHeight = 18.5.sp,
                                        fontFamily = FontFamily.Monospace,
                                        modifier = Modifier
                                            .horizontalScroll(rememberScrollState())
                                            .padding(horizontal = 12.dp, vertical = 10.dp)
                                    )
                                }
                            }
                        }
                        is MdBlock.Table -> {
                            Surface(
                                shape = RoundedCornerShape(11.dp),
                                color = c.surface,
                                border = BorderStroke(0.75.dp, p.stripBorder),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Column(modifier = Modifier.horizontalScroll(rememberScrollState())) {
                                    Row(modifier = Modifier.background(c.ink.copy(alpha = 0.05f))) {
                                        block.headers.forEachIndexed { cIdx, h ->
                                            val w = if (block.headers.size == 2) {
                                                if (cIdx == 0) 118.dp else 205.dp
                                            } else if (cIdx == block.headers.lastIndex) 180.dp else 116.dp
                                            Text(
                                                text = parseInlineMarkdown(h, p, isHeading = true, codeSp = 11.5.sp),
                                                color = p.ink,
                                                fontSize = 12.5.sp,
                                                fontWeight = FontWeight.SemiBold,
                                                lineHeight = 17.sp,
                                                modifier = Modifier.width(w).padding(horizontal = 10.dp, vertical = 8.dp)
                                            )
                                        }
                                    }
                                    block.rows.forEachIndexed { rIdx, row ->
                                        HorizontalDivider(color = c.separator, thickness = 0.6.dp)
                                        Row(
                                            modifier = Modifier.background(
                                                if (rIdx % 2 == 1) c.ink.copy(alpha = 0.022f) else Color.Transparent
                                            )
                                        ) {
                                            block.headers.indices.forEach { cIdx ->
                                                val w = if (block.headers.size == 2) {
                                                    if (cIdx == 0) 118.dp else 205.dp
                                                } else if (cIdx == block.headers.lastIndex) 180.dp else 116.dp
                                                val cell = row.getOrNull(cIdx).orEmpty()
                                                Text(
                                                    text = parseInlineMarkdown(cell, p, isHeading = false, codeSp = 11.5.sp),
                                                    color = p.proseInk,
                                                    fontSize = 13.sp,
                                                    lineHeight = 18.sp,
                                                    modifier = Modifier.width(w).padding(horizontal = 10.dp, vertical = 8.dp)
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        is MdBlock.Quote -> {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(c.ink.copy(alpha = 0.032f))
                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                horizontalArrangement = Arrangement.spacedBy(9.dp)
                            ) {
                                Box(
                                    modifier = Modifier
                                        .width(3.dp)
                                        .height(18.dp)
                                        .clip(CircleShape)
                                        .background(c.separator)
                                )
                                Text(
                                    text = parseInlineMarkdown(block.text, p, isHeading = false, codeSp = 12.sp),
                                    color = p.subInk,
                                    fontSize = 14.sp,
                                    lineHeight = 20.5.sp,
                                    modifier = Modifier.weight(1f)
                                )
                            }
                        }
                        MdBlock.Divider -> {
                            HorizontalDivider(
                                color = c.separator.copy(alpha = 0.7f),
                                thickness = 0.75.dp,
                                modifier = Modifier.padding(vertical = 4.dp)
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun mdTopSpacing(block: MdBlock, prev: MdBlock?): Dp {
    if (prev == null) return 0.dp
    return when (block) {
        is MdBlock.Heading -> if (prev is MdBlock.Heading) 6.dp else when (block.level) {
            1 -> 20.dp
            2 -> 18.dp
            3 -> 15.dp
            else -> 13.dp
        }
        is MdBlock.Paragraph -> if (prev is MdBlock.Heading) 6.dp else 10.dp
        is MdBlock.Bullet -> {
            if (prev is MdBlock.Heading) 6.dp
            else if (block.indent > 0) 6.dp
            else if (prev.listIndentOrNull()?.let { it > 0 } == true) 12.dp
            else 8.dp
        }
        is MdBlock.CommandBullet -> {
            if (prev is MdBlock.Heading) 6.dp
            else if (block.indent > 0) 6.dp
            else if (prev.listIndentOrNull()?.let { it > 0 } == true) 12.dp
            else 8.dp
        }
        is MdBlock.Code, is MdBlock.Quote, is MdBlock.Table -> if (prev is MdBlock.Heading) 6.dp else 10.dp
        MdBlock.Divider -> 14.dp
    }
}

private sealed interface MdBlock {
    data class Heading(val level: Int, val text: String) : MdBlock
    data class Paragraph(val text: String) : MdBlock
    data class Bullet(val marker: String, val indent: Int, val isNumbered: Boolean, val text: String) : MdBlock
    data class CommandBullet(
        val indent: Int,
        val command: String,
        val kind: MdCodeKind,
        val verdict: String?,
        val detail: String?
    ) : MdBlock
    data class Code(val lang: String, val code: String) : MdBlock
    data class Quote(val text: String) : MdBlock
    data class Table(val headers: List<String>, val rows: List<List<String>>) : MdBlock
    data object Divider : MdBlock

    fun listIndentOrNull(): Int? = when (this) {
        is Bullet -> indent
        is CommandBullet -> indent
        else -> null
    }
}

private val MD_CMD_LEAD_RE = Regex("""^`([^`\n]{10,})`\s*(?:[:：—–]|->|→|\s+(?=返回|输出|状态|已|通过|全通))\s*(.+)$""")
private val MD_SHORT_PASS_RE = Regex("""^(?:\*{0,2})((?:\d+/\d+\s*)?(?:全通|全部通过|通过|OK|PASS(?:ED)?))(?:\*{0,2})[。.\s]*$""", RegexOption.IGNORE_CASE)
private val MD_LEAD_PASS_RE = Regex("""^(?:\*{0,2})((?:\d+/\d+\s*)?(?:全通|全部通过|通过|OK|PASS(?:ED)?))(?:\*{0,2})\s*(?:[,，:：—–-]\s*(.+)|([（(].+))$""", RegexOption.IGNORE_CASE)
private val MD_ROUTE_RE = Regex("""^(?:(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+|/(?:api|health|ws|static|v\d)\b\S*|(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/\S*)?|https?://\S+|wss?://\S+)$""", RegexOption.IGNORE_CASE)
private val MD_OK_RE = Regex("""(?:=\s*(?:ok|pass(?:ed)?|true)\s*$)|^(?:200\s*OK|OK|PASS(?:ED)?|\d+/\d+\s+(?:OK|Pass))$""", RegexOption.IGNORE_CASE)
private val MD_CMD_RE = Regex("""^(?:(?:PYTHONPATH=\S+\s+|ENV=\S+\s+)?(?:python3?|node|npm|npx|pnpm|yarn|uv|pip3?|git|curl|bash|zsh|sh|chmod|mkdir|rm|cp|mv|ls|cat|grep|rg|sed|awk|lsof|ps|kill|sqlite3|pytest|playwright|xcodebuild|xcrun|swift|gradle|\./gradlew)\s+\S|(?:PRAGMA|SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s+\S)""", RegexOption.IGNORE_CASE)
private val MD_PATH_RE = Regex("""^(?:\.[a-z0-9_-]+/\S+|~/\S+|/tmp/\S+|(?:\S+/)?[a-z0-9._-]+\.(?:sqlite3?|db|pid|sock|lock|env|swift|kt|py|js|cjs|ts|css|md|json|yaml|yml))$""", RegexOption.IGNORE_CASE)
private val MD_FILE_LINK_RE = Regex("""\[([^\]]+)\]\(file://([^)]+)\)""")
private val MD_FILE_LINE_RE = Regex("""#L(\d+)(?:-L?(\d+))?$""")

private fun classifyMdCodeKind(raw: String): MdCodeKind {
    val s = raw.trim()
    if (s.isEmpty()) return MdCodeKind.PLAIN
    if (MD_ROUTE_RE.containsMatchIn(s)) return MdCodeKind.ROUTE
    if (MD_OK_RE.containsMatchIn(s)) return MdCodeKind.OK
    if (MD_CMD_RE.containsMatchIn(s)) return MdCodeKind.CMD
    if (MD_PATH_RE.containsMatchIn(s)) return MdCodeKind.PATH
    return MdCodeKind.PLAIN
}

private fun parseCommandBulletOrNull(indent: Int, content: String): MdBlock.CommandBullet? {
    val m = MD_CMD_LEAD_RE.matchEntire(content) ?: return null
    val cmd = m.groupValues[1].trim()
    val rest = m.groupValues[2].trim()
    if (cmd.isEmpty() || rest.isEmpty()) return null
    val kind = classifyMdCodeKind(cmd)
    if (kind != MdCodeKind.CMD && kind != MdCodeKind.ROUTE && !(cmd.contains(' ') && cmd.length >= 20)) return null
    val shortPass = MD_SHORT_PASS_RE.matchEntire(rest)
    if (shortPass != null) {
        return MdBlock.CommandBullet(indent, cmd, kind, shortPass.groupValues[1].trim(), null)
    }
    val leadPass = MD_LEAD_PASS_RE.matchEntire(rest)
    if (leadPass != null) {
        val v = leadPass.groupValues[1].trim()
        var d = leadPass.groupValues[2].ifBlank { leadPass.groupValues[3] }.trim()
        if ((d.startsWith("（") && d.endsWith("）")) || (d.startsWith("(") && d.endsWith(")"))) {
            d = d.substring(1, d.length - 1).trim()
        } else if ((d.startsWith("（") && d.endsWith("）。")) || (d.startsWith("(") && d.endsWith(")."))) {
            d = d.substring(1, d.length - 2).trim()
        }
        if (d.isNotEmpty()) {
            return MdBlock.CommandBullet(indent, cmd, kind, v, d)
        }
    }
    return MdBlock.CommandBullet(indent, cmd, kind, null, rest)
}

private fun splitMdTableRow(line: String): List<String> {
    var s = line.trim()
    if (s.startsWith("|")) s = s.drop(1)
    if (s.endsWith("|")) s = s.dropLast(1)
    return s.split("|").map { it.trim().replace("<br>", "\n", ignoreCase = true).replace("<br/>", "\n", ignoreCase = true) }
}

private fun isMdTableSeparator(line: String): Boolean {
    val t = line.trim()
    if (!t.contains("|") || !t.contains("-")) return false
    val cells = splitMdTableRow(t)
    return cells.isNotEmpty() && cells.all { cell ->
        val s = cell.trim()
        s.isNotEmpty() && s.all { it == '-' || it == ':' }
    }
}

private fun parseMarkdownBlocks(raw: String): List<MdBlock> {
    val out = mutableListOf<MdBlock>()
    val lines = raw.replace("\r\n", "\n").lines()
    var i = 0
    val paraBuf = mutableListOf<String>()

    fun flushPara() {
        if (paraBuf.isNotEmpty()) {
            val joined = paraBuf.joinToString("\n").trim()
            if (joined.isNotEmpty()) {
                if (!joined.contains('\n') && joined.startsWith("**") && joined.endsWith("**") && joined.length in 6..48) {
                    val inner = joined.substring(2, joined.length - 2)
                    if (!inner.contains("**") && !inner.endsWith("。") && !inner.endsWith(".")) {
                        out += MdBlock.Heading(4, inner)
                        paraBuf.clear()
                        return
                    }
                }
                out += MdBlock.Paragraph(joined)
            }
            paraBuf.clear()
        }
    }

    while (i < lines.size) {
        val line = lines[i]
        val trimmed = line.trim()
        if (trimmed.startsWith("```")) {
            flushPara()
            val lang = trimmed.removePrefix("```").trim()
            val codeLines = mutableListOf<String>()
            i++
            while (i < lines.size && !lines[i].trim().startsWith("```")) {
                codeLines += lines[i]
                i++
            }
            out += MdBlock.Code(lang, codeLines.joinToString("\n"))
            i++
            continue
        }
        if (trimmed.isEmpty()) {
            flushPara()
            i++
            continue
        }
        if (Regex("^[-*_]{3,}$").matches(trimmed)) {
            flushPara()
            out += MdBlock.Divider
            i++
            continue
        }
        if (trimmed.contains("|") && i + 1 < lines.size && isMdTableSeparator(lines[i + 1])) {
            flushPara()
            val headers = splitMdTableRow(line)
            i += 2
            val rows = mutableListOf<List<String>>()
            while (i < lines.size) {
                val rl = lines[i].trim()
                if (rl.isEmpty() || !rl.contains("|")) break
                rows += splitMdTableRow(lines[i])
                i++
            }
            if (headers.isNotEmpty()) {
                out += MdBlock.Table(headers, rows)
            }
            continue
        }
        val heading = Regex("^(#{1,6})\\s+(.*)$").matchEntire(trimmed)
        if (heading != null) {
            flushPara()
            out += MdBlock.Heading(heading.groupValues[1].length, heading.groupValues[2])
            i++
            continue
        }
        if (trimmed.startsWith(">")) {
            flushPara()
            out += MdBlock.Quote(trimmed.removePrefix(">").trim())
            i++
            continue
        }
        var leadingSpaces = 0
        for (ch in line) {
            if (ch == ' ') leadingSpaces += 1
            else if (ch == '\t') leadingSpaces += 2
            else break
        }
        val indent = leadingSpaces / 2
        val bullet = Regex("^[-*+•]\\s+(.*)$").matchEntire(trimmed)
        if (bullet != null) {
            flushPara()
            val content = bullet.groupValues[1]
            val cmdBlock = parseCommandBulletOrNull(indent, content)
            out += cmdBlock ?: MdBlock.Bullet("•", indent, isNumbered = false, text = content)
            i++
            continue
        }
        val numbered = Regex("^(\\d+\\.)\\s+(.*)$").matchEntire(trimmed)
        if (numbered != null) {
            flushPara()
            out += MdBlock.Bullet(numbered.groupValues[1], indent, isNumbered = true, text = numbered.groupValues[2])
            i++
            continue
        }
        paraBuf += line
        i++
    }
    flushPara()
    return out
}

private fun preprocessFileRefs(raw: String): String {
    return MD_FILE_LINK_RE.replace(raw) { m ->
        var label = m.groupValues[1].trim()
        val urlTail = m.groupValues[2]
        if (!label.contains(":")) {
            val lm = MD_FILE_LINE_RE.find(urlTail)
            if (lm != null) {
                val sLine = lm.groupValues[1]
                val eLine = lm.groupValues[2]
                label = if (eLine.isNotEmpty()) "$label:$sLine-$eLine" else "$label:$sLine"
            }
        }
        "«F:$label»"
    }
}

private fun parseInlineMarkdown(
    raw: String,
    p: MdPalette,
    isHeading: Boolean = false,
    codeSp: androidx.compose.ui.unit.TextUnit = 12.8.sp
): AnnotatedString = buildAnnotatedString {
    val withFiles = preprocessFileRefs(raw)
    // Preserve clean label for web links
    val normalized = withFiles.replace(Regex("""\[([^\]]+)\]\((https?://[^)]+)\)"""), "«L:$1»")
        .replace(Regex("""\[([^\]]+)\]\([^)]+\)"""), "$1")
    var idx = 0
    while (idx < normalized.length) {
        when {
            normalized.startsWith("«F:", idx) -> {
                val end = normalized.indexOf('»', idx + 3)
                if (end > idx + 3) {
                    val label = normalized.substring(idx + 3, end)
                    withStyle(
                        SpanStyle(
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Medium,
                            color = p.fileFg,
                            background = p.fileBg,
                            fontSize = codeSp
                        )
                    ) {
                        append("\u202F$label\u202F")
                    }
                    idx = end + 1
                } else {
                    append(normalized[idx]); idx++
                }
            }
            normalized.startsWith("«L:", idx) -> {
                val end = normalized.indexOf('»', idx + 3)
                if (end > idx + 3) {
                    val label = normalized.substring(idx + 3, end)
                    withStyle(
                        SpanStyle(
                            color = p.fileFg,
                            textDecoration = TextDecoration.Underline,
                            fontWeight = FontWeight.Medium
                        )
                    ) {
                        append(label)
                    }
                    idx = end + 1
                } else {
                    append(normalized[idx]); idx++
                }
            }
            normalized.startsWith("**", idx) -> {
                val end = normalized.indexOf("**", idx + 2)
                if (end > idx + 2) {
                    val inner = normalized.substring(idx + 2, end)
                    withStyle(SpanStyle(fontWeight = if (isHeading) FontWeight.Bold else FontWeight.SemiBold, color = p.ink)) {
                        append(parseInlineMarkdown(inner, p, isHeading = true, codeSp = codeSp))
                    }
                    idx = end + 2
                } else {
                    append("**"); idx += 2
                }
            }
            normalized[idx] == '`' -> {
                val end = normalized.indexOf('`', idx + 1)
                if (end > idx + 1) {
                    val code = normalized.substring(idx + 1, end)
                    val kind = classifyMdCodeKind(code)
                    withStyle(
                        SpanStyle(
                            fontFamily = FontFamily.Monospace,
                            fontWeight = if (isHeading) FontWeight.SemiBold else FontWeight.Normal,
                            color = p.fg(kind),
                            background = p.bg(kind),
                            fontSize = codeSp
                        )
                    ) {
                        append("\u202F$code\u202F")
                    }
                    idx = end + 1
                } else {
                    append('`'); idx++
                }
            }
            normalized[idx] == '*' -> {
                val end = normalized.indexOf('*', idx + 1)
                if (end > idx + 1 && !normalized.substring(idx + 1, end).contains('\n')) {
                    withStyle(SpanStyle(fontStyle = FontStyle.Italic)) {
                        append(normalized.substring(idx + 1, end))
                    }
                    idx = end + 1
                } else {
                    append('*'); idx++
                }
            }
            else -> {
                append(normalized[idx])
                idx++
            }
        }
    }
}
