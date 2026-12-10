package com.example.positiveonlysocial.ui.components

import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/**
 * An author's mood (issue #628) as a small pill beside their name on posts and
 * comments. Renders nothing when they have none; moods are capped at
 * Constants.MAX_MOOD_LENGTH (10), so it always fits on the name line.
 */
@Composable
fun AuthorMoodPill(mood: String?, modifier: Modifier = Modifier) {
    if (mood.isNullOrEmpty()) return
    Surface(
        shape = RoundedCornerShape(50),
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = modifier
            .testTag("AuthorMood")
            .semantics { contentDescription = "Mood: $mood" }
    ) {
        Text(
            text = mood,
            style = MaterialTheme.typography.labelSmall,
            maxLines = 1,
            overflow = TextOverflow.Clip,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp)
        )
    }
}
