package com.example.positiveonlysocial.ui.main

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import com.example.positiveonlysocial.ui.navigation.Screen

/** One step of the opening tutorial (issue #589). */
data class TutorialStep(
    /** The bottom-bar destination shown behind this step. */
    val route: String,
    val title: String,
    val body: String
)

/** Kept in sync with the website (tutorial.ts) and iOS (Tutorial.swift). */
val TUTORIAL_STEPS = listOf(
    TutorialStep(
        route = Screen.Home.route,
        title = "Your profile",
        body = "Your posts, followers and following live here. Use the search bar to find people to follow."
    ),
    TutorialStep(
        route = Screen.Feed.route,
        title = "Your feed",
        body = "For You suggests posts, Keep Up With shows the people you follow, and Top shows the most-liked posts and most-followed profiles."
    ),
    TutorialStep(
        route = Screen.NewPost.route,
        title = "Share something positive",
        body = "Post a photo or just words. Vibes is for positivity only, so every post is checked before other people can see it."
    ),
    TutorialStep(
        route = Screen.Settings.route,
        title = "Make it yours",
        body = "Pick your interests, choose your notifications or make your account private. You can take this tour again from here, too."
    ),
)

/** Position meaning "asking whether to take the tour"; steps count from 0. */
const val TUTORIAL_OFFER = -1

/**
 * Remembers which accounts created on this device still have to be offered the
 * opening tutorial (issue #589).
 *
 * Keyed by user id because a password sign-up only reaches Home later, after
 * verifying the email and logging in — possibly after someone else has used
 * this device.
 */
class TutorialStore(private val prefs: SharedPreferences) {
    constructor(context: Context) : this(
        context.applicationContext.getSharedPreferences("tutorial", Context.MODE_PRIVATE)
    )

    private fun key(userId: String) = "pending-$userId"

    fun markPending(userId: String) = prefs.edit().putBoolean(key(userId), true).apply()

    fun isPending(userId: String?): Boolean = userId != null && prefs.getBoolean(key(userId), false)

    /** Called once the offer is answered, either way, so it is only made once. */
    fun clearPending(userId: String?) {
        if (userId != null) prefs.edit().remove(key(userId)).apply()
    }
}

/**
 * The optional opening tutorial (issue #589): a yes/no offer, then a card per
 * step sitting above the bottom bar with the tab it describes on show behind it.
 * Both are dialogs, so nothing behind them can be used until they are answered;
 * pressing back skips. [MainScreen] owns [position] and switches the tabs.
 */
@Composable
fun Tutorial(
    position: Int,
    onMove: (Int) -> Unit,
    onSkip: () -> Unit,
    onFinish: () -> Unit
) {
    if (position == TUTORIAL_OFFER) {
        AlertDialog(
            onDismissRequest = onSkip,
            // A stray tap shouldn't answer an offer that is only made once.
            properties = DialogProperties(dismissOnClickOutside = false),
            title = { Text("Take a quick tour?") },
            text = {
                Text("We'll show you around Vibes in four short steps. You can skip it now and take it later from Settings.")
            },
            confirmButton = { Button(onClick = { onMove(0) }) { Text("Show Me Around") } },
            dismissButton = { TextButton(onClick = onSkip) { Text("Not Now") } }
        )
        return
    }

    Dialog(
        onDismissRequest = onSkip,
        properties = DialogProperties(dismissOnClickOutside = false, usePlatformDefaultWidth = false)
    ) {
        // Lighter than a normal dialog's dim: the screen behind is the subject.
        val window = (LocalView.current.parent as? DialogWindowProvider)?.window
        SideEffect { window?.setDimAmount(0.35f) }

        Box(
            // The bottom padding clears the navigation bar.
            modifier = Modifier.fillMaxSize().padding(start = 16.dp, top = 16.dp, end = 16.dp, bottom = 96.dp),
            contentAlignment = Alignment.BottomCenter
        ) {
            TutorialCard(position, onMove, onSkip, onFinish)
        }
    }
}

@Composable
private fun TutorialCard(
    position: Int,
    onMove: (Int) -> Unit,
    onSkip: () -> Unit,
    onFinish: () -> Unit
) {
    val step = TUTORIAL_STEPS[position]
    val isLast = position == TUTORIAL_STEPS.lastIndex

    Card(modifier = Modifier.widthIn(max = 480.dp).fillMaxWidth()) {
        Column(modifier = Modifier.padding(20.dp)) {
            // The text scrolls on its own, so a large font on a short screen
            // can't push the buttons out of reach.
            Column(
                modifier = Modifier
                    .weight(1f, fill = false)
                    .verticalScroll(rememberScrollState())
                    // Reads the new step out when it changes.
                    .semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite }
            ) {
                Text(
                    "Step ${position + 1} of ${TUTORIAL_STEPS.size}",
                    style = MaterialTheme.typography.labelMedium
                )
                Spacer(Modifier.height(8.dp))
                Text(
                    step.title,
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.semantics { heading() }
                )
                Spacer(Modifier.height(8.dp))
                Text(step.body, style = MaterialTheme.typography.bodyMedium)
            }
            Spacer(Modifier.height(16.dp))
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                // On the last step too: Skip stays on this tab, Done leaves it.
                TextButton(onClick = onSkip) { Text("Skip") }
                Spacer(Modifier.weight(1f))
                if (position > 0) TextButton(onClick = { onMove(position - 1) }) { Text("Back") }
                Button(onClick = { if (isLast) onFinish() else onMove(position + 1) }) {
                    Text(if (isLast) "Done" else "Next")
                }
            }
        }
    }
}

@Preview(showBackground = true)
@Composable
private fun TutorialCardPreview() {
    TutorialCard(position = 1, onMove = {}, onSkip = {}, onFinish = {})
}
