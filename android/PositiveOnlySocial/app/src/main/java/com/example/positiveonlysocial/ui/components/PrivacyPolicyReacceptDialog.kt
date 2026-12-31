package com.example.positiveonlysocial.ui.components

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import com.example.positiveonlysocial.data.constants.Constants

/**
 * Asks a signed-in user to accept the terms of service and privacy policy again
 * before using the app (issues #620/#632). Mirrors the iOS re-accept alert and
 * the website's PrivacyPolicyReacceptGate. The terms open in their own dialog on
 * top of this one, which stays up behind them.
 *
 * It can't be dismissed by tapping outside or pressing back: the only ways out
 * are accepting it or logging out. [enabled] is false while a Log Out is in
 * progress, so the dialog keeps covering the app until the user has left it.
 */
@Composable
fun PrivacyPolicyReacceptDialog(
    onAccept: () -> Unit,
    onLogOut: () -> Unit,
    enabled: Boolean = true
) {
    var showingTermsOfService by remember { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = { /* A choice is required. */ },
        properties = DialogProperties(dismissOnBackPress = false, dismissOnClickOutside = false),
        title = { Text(Constants.POLICIES_UPDATED_TITLE) },
        text = {
            Column(
                modifier = Modifier
                    .heightIn(max = 400.dp)
                    .verticalScroll(rememberScrollState())
            ) {
                Text(
                    text = Constants.POLICIES_UPDATED_INTRO,
                    style = MaterialTheme.typography.bodyMedium
                )
                TextButton(onClick = { showingTermsOfService = true }, enabled = enabled) {
                    Text("Read Terms of Service")
                }
                Spacer(modifier = Modifier.height(12.dp))
                Text(
                    text = Constants.PRIVACY_POLICY_TEXT,
                    style = MaterialTheme.typography.bodyMedium
                )
            }
        },
        confirmButton = {
            Button(onClick = onAccept, enabled = enabled) {
                Text("Accept")
            }
        },
        dismissButton = {
            TextButton(onClick = onLogOut, enabled = enabled) {
                Text("Log Out")
            }
        }
    )

    if (showingTermsOfService) {
        TermsOfServiceDialog(onDismiss = { showingTermsOfService = false })
    }
}
