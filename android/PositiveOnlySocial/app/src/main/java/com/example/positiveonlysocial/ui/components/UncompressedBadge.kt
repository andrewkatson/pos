package com.example.positiveonlysocial.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Diamond
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.testTag
import androidx.compose.ui.unit.dp

/**
 * Marks a post whose photo was kept uncompressed (issue #651).
 *
 * @param compact icon only, for the three-column profile grid; the description
 * still reaches TalkBack.
 * @param onOpen opens the full-quality photo. Lists and the post itself show the
 * small copy, so the original loads only on demand.
 */
@Composable
fun UncompressedBadge(
    modifier: Modifier = Modifier,
    compact: Boolean = false,
    onOpen: (() -> Unit)? = null
) {
    val tint = MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(3.dp),
        modifier = modifier
            .clip(CircleShape)
            .background(MaterialTheme.colorScheme.surfaceVariant)
            .then(if (onOpen != null) Modifier.clickable(onClick = onOpen) else Modifier)
            .padding(horizontal = if (compact) 4.dp else 6.dp, vertical = 2.dp)
            .clearAndSetSemantics {
                contentDescription =
                    if (onOpen != null) "Uncompressed photo, open full quality" else "Uncompressed photo"
                testTag = "UncompressedBadge"
                if (onOpen != null) onClick { onOpen(); true }
            }
    ) {
        Icon(
            imageVector = Icons.Default.Diamond,
            contentDescription = null,
            tint = tint,
            modifier = Modifier.size(12.dp)
        )
        if (!compact) {
            Text(text = "Uncompressed", style = MaterialTheme.typography.labelSmall, color = tint)
        }
    }
}
