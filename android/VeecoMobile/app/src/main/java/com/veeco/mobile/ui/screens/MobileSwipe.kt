package com.veeco.mobile.ui.screens

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import kotlin.math.abs

// Decide once, before consuming movement. Vertical drags stay with the list.
internal fun Modifier.horizontalSwipe(
    key: Any,
    threshold: Dp,
    onDrag: (Float) -> Unit,
    onRelease: (Float) -> Unit
) = pointerInput(key) {
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        var horizontal = false
        try {
            while (true) {
                val change = awaitPointerEvent().changes.singleOrNull() ?: break
                if (change.id != down.id || change.isConsumed) break
                val delta = change.position - down.position
                if (!change.pressed) {
                    if (horizontal && abs(delta.x) >= threshold.toPx() && abs(delta.x) > abs(delta.y) * 1.5f) {
                        onRelease(delta.x)
                    }
                    break
                }
                if (!horizontal) {
                    if (delta.getDistance() < viewConfiguration.touchSlop) continue
                    if (abs(delta.x) <= abs(delta.y) * 1.5f) break
                    horizontal = true
                }
                change.consume()
                onDrag(delta.x)
            }
        } finally {
            if (horizontal) onDrag(0f)
        }
    }
}
