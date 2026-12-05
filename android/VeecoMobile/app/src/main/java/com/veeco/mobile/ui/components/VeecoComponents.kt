package com.veeco.mobile.ui.components

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import com.veeco.mobile.data.RemoteBitmapCache
import com.veeco.mobile.data.ToastNotice
import com.veeco.mobile.data.WorkbenchStore
import com.veeco.mobile.model.GalleryImageItem
import com.veeco.mobile.model.SemanticTone
import com.veeco.mobile.model.UploadedAttachment
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch
import java.io.File
import java.io.FileOutputStream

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

@Composable
fun ComposerInlineSelector(
    icon: ImageVector,
    label: String,
    highlighted: Boolean = false,
    onClick: () -> Unit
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
        horizontalArrangement = Arrangement.spacedBy(3.dp)
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = if (highlighted) c.ink else c.secondaryInk,
            modifier = Modifier.size(12.5.dp)
        )
        Text(
            text = label,
            color = if (highlighted) c.ink else c.ink.copy(alpha = 0.84f),
            fontSize = 12.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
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

@Composable
fun AuthenticatedRemoteImage(
    path: String,
    store: WorkbenchStore,
    contentDescription: String? = null,
    contentScale: ContentScale = ContentScale.Crop,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    var bitmap by remember(path) { mutableStateOf(RemoteBitmapCache.get(path)) }
    var failed by remember(path) { mutableStateOf(false) }

    LaunchedEffect(path) {
        if (bitmap == null) {
            val loaded = store.loadRemoteBitmap(path)
            if (loaded != null) {
                bitmap = loaded
            } else {
                failed = true
            }
        }
    }

    Box(
        modifier = modifier.background(c.ink.copy(alpha = 0.05f)),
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
                imageVector = Icons.Rounded.Image,
                contentDescription = null,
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
                if (att.isImage) {
                    AuthenticatedRemoteImage(
                        path = att.resolvedPath,
                        store = store,
                        modifier = Modifier
                            .size(48.dp)
                            .align(Alignment.BottomStart)
                            .clip(RoundedCornerShape(10.dp))
                            .border(0.6.dp, c.separator, RoundedCornerShape(10.dp))
                            .clickable { onPreview(imageItems, att.id) }
                    )
                } else {
                    Box(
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
    val imgs = remember(attachments) { attachments.filter { it.isImage } }
    val files = remember(attachments) { attachments.filterNot { it.isImage } }
    if (imgs.isEmpty() && files.isEmpty()) return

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
    var bitmap by remember(path) { mutableStateOf(RemoteBitmapCache.get(path)) }
    var scale by remember(path, resetSignal) { mutableFloatStateOf(1f) }
    var offset by remember(path, resetSignal) { mutableStateOf(Offset.Zero) }

    LaunchedEffect(path) {
        if (bitmap == null) {
            bitmap = store.loadRemoteBitmap(path)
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

// MARK: - Native Clean Markdown Renderer (Zero WebView)

@Composable
fun VeecoMarkdownText(
    markdown: String,
    modifier: Modifier = Modifier
) {
    val c = VeecoTheme.colors
    val blocks = remember(markdown) { parseMarkdownBlocks(markdown) }

    SelectionContainer(modifier = modifier) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            blocks.forEach { block ->
                when (block) {
                    is MdBlock.Heading -> {
                        val size = when (block.level) {
                            1 -> 19.sp
                            2 -> 17.sp
                            else -> 15.5.sp
                        }
                        Text(
                            text = parseInlineMarkdown(block.text, c.ink, c.elevated),
                            color = c.ink,
                            fontSize = size,
                            fontWeight = FontWeight.Bold,
                            lineHeight = size * 1.35f,
                            modifier = Modifier.padding(top = 4.dp)
                        )
                    }
                    is MdBlock.Paragraph -> {
                        Text(
                            text = parseInlineMarkdown(block.text, c.ink, c.elevated),
                            color = c.ink,
                            fontSize = 15.sp,
                            lineHeight = 23.sp
                        )
                    }
                    is MdBlock.Bullet -> {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(start = 4.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Text(
                                text = block.marker,
                                color = c.secondaryInk,
                                fontSize = 14.5.sp,
                                fontWeight = FontWeight.Medium,
                                lineHeight = 22.sp
                            )
                            Text(
                                text = parseInlineMarkdown(block.text, c.ink, c.elevated),
                                color = c.ink,
                                fontSize = 15.sp,
                                lineHeight = 22.5.sp,
                                modifier = Modifier.weight(1f)
                            )
                        }
                    }
                    is MdBlock.Code -> {
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = c.elevated,
                            border = BorderStroke(0.6.dp, c.separator),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Column(modifier = Modifier.padding(12.dp)) {
                                if (block.lang.isNotBlank()) {
                                    Text(
                                        text = block.lang,
                                        color = c.tertiaryInk,
                                        fontSize = 11.sp,
                                        fontFamily = FontFamily.Monospace,
                                        modifier = Modifier.padding(bottom = 6.dp)
                                    )
                                }
                                Text(
                                    text = block.code,
                                    color = c.ink,
                                    fontSize = 12.5.sp,
                                    lineHeight = 18.sp,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.horizontalScroll(rememberScrollState())
                                )
                            }
                        }
                    }
                    is MdBlock.Quote -> {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(8.dp))
                                .background(c.subtleFill)
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .width(3.dp)
                                    .height(18.dp)
                                    .clip(CircleShape)
                                    .background(c.secondaryInk.copy(alpha = 0.5f))
                            )
                            Text(
                                text = parseInlineMarkdown(block.text, c.secondaryInk, c.elevated),
                                color = c.secondaryInk,
                                fontSize = 14.sp,
                                lineHeight = 20.sp,
                                modifier = Modifier.weight(1f)
                            )
                        }
                    }
                    MdBlock.Divider -> {
                        HorizontalDivider(color = c.separator, thickness = 0.75.dp, modifier = Modifier.padding(vertical = 2.dp))
                    }
                }
            }
        }
    }
}

private sealed interface MdBlock {
    data class Heading(val level: Int, val text: String) : MdBlock
    data class Paragraph(val text: String) : MdBlock
    data class Bullet(val marker: String, val text: String) : MdBlock
    data class Code(val lang: String, val code: String) : MdBlock
    data class Quote(val text: String) : MdBlock
    data object Divider : MdBlock
}

private fun parseMarkdownBlocks(raw: String): List<MdBlock> {
    val out = mutableListOf<MdBlock>()
    val lines = raw.lines()
    var i = 0
    val paraBuf = mutableListOf<String>()

    fun flushPara() {
        if (paraBuf.isNotEmpty()) {
            out += MdBlock.Paragraph(paraBuf.joinToString("\n"))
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
        val bullet = Regex("^[-*+]\\s+(.*)$").matchEntire(trimmed)
        if (bullet != null) {
            flushPara()
            out += MdBlock.Bullet("•", bullet.groupValues[1])
            i++
            continue
        }
        val numbered = Regex("^(\\d+\\.)\\s+(.*)$").matchEntire(trimmed)
        if (numbered != null) {
            flushPara()
            out += MdBlock.Bullet(numbered.groupValues[1], numbered.groupValues[2])
            i++
            continue
        }
        paraBuf += line
        i++
    }
    flushPara()
    return out
}

private fun parseInlineMarkdown(raw: String, ink: Color, codeBg: Color) = buildAnnotatedString {
    // Strip markdown link syntax cleanly [label](url) -> label
    val normalized = raw.replace(Regex("""\[([^\]]+)\]\([^)]+\)"""), "$1")
    var idx = 0
    while (idx < normalized.length) {
        when {
            normalized.startsWith("**", idx) -> {
                val end = normalized.indexOf("**", idx + 2)
                if (end > idx + 2) {
                    withStyle(SpanStyle(fontWeight = FontWeight.SemiBold, color = ink)) {
                        append(normalized.substring(idx + 2, end))
                    }
                    idx = end + 2
                } else {
                    append("**"); idx += 2
                }
            }
            normalized[idx] == '`' -> {
                val end = normalized.indexOf('`', idx + 1)
                if (end > idx + 1) {
                    withStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = codeBg, fontSize = 13.5.sp)) {
                        append(" ${normalized.substring(idx + 1, end)} ")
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
