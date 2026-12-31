package com.example.positiveonlysocial.ui.components

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.positiveonlysocial.data.constants.Constants
import kotlinx.coroutines.flow.first

/** How close to the bottom, in pixels, counts as the end. */
private const val END_TOLERANCE_PX = 8

/**
 * The terms of service (issue #493), opened from Settings, the register screen,
 * and [PolicyAgreementDialog]. They run to ten sections, so they scroll inside
 * the dialog rather than pushing the Ok button off the screen. Mirrors the iOS
 * TermsOfServiceView and the website's /terms-of-service page.
 *
 * [onReachedEnd] is called once the end has been on screen.
 */
@Composable
fun TermsOfServiceDialog(onReachedEnd: () -> Unit = {}, onDismiss: () -> Unit) {
    PolicyTextDialog("Terms of Service", onReachedEnd, onDismiss) {
        Text(
            text = "Last updated ${Constants.TERMS_OF_SERVICE_LAST_UPDATED}",
            style = MaterialTheme.typography.bodySmall
        )
        Constants.TERMS_OF_SERVICE_SECTIONS.forEach { section ->
            Spacer(modifier = Modifier.height(12.dp))
            Text(
                text = section.heading,
                style = MaterialTheme.typography.titleSmall
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = section.body,
                style = MaterialTheme.typography.bodyMedium
            )
        }
    }
}

/** The privacy policy, opened from [PolicyAgreementDialog]. */
@Composable
fun PrivacyPolicyDialog(onReachedEnd: () -> Unit = {}, onDismiss: () -> Unit) {
    PolicyTextDialog("Privacy Policy", onReachedEnd, onDismiss) {
        Text(
            text = Constants.PRIVACY_POLICY_TEXT,
            style = MaterialTheme.typography.bodyMedium
        )
    }
}

@Composable
private fun PolicyTextDialog(
    title: String,
    onReachedEnd: () -> Unit,
    onDismiss: () -> Unit,
    content: @Composable ColumnScope.() -> Unit
) {
    val scrollState = rememberScrollState()
    val currentOnReachedEnd by rememberUpdatedState(onReachedEnd)
    LaunchedEffect(scrollState) {
        // maxValue is Int.MAX_VALUE until the text is measured, and 0 when it
        // fits without scrolling, which counts as having seen the end.
        snapshotFlow {
            scrollState.maxValue != Int.MAX_VALUE &&
                scrollState.value >= scrollState.maxValue - END_TOLERANCE_PX
        }.first { it }
        currentOnReachedEnd()
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(
                modifier = Modifier
                    .heightIn(max = 400.dp)
                    .testTag("PolicyText")
                    .verticalScroll(scrollState),
                content = content
            )
        },
        confirmButton = {
            Button(onClick = onDismiss) {
                Text("Ok")
            }
        }
    )
}
