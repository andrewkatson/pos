package com.example.positiveonlysocial.ui.components

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.window.DialogProperties

/**
 * Asks the user to agree to the terms of service and privacy policy (issue
 * #632): Register's confirmation, the Google sign-up consent and the re-accept
 * prompt (#620). Each text opens from its own button, on top of this dialog,
 * and agreeing is only possible once both have been scrolled to the end.
 * Mirrors the iOS PolicyAgreementPrompt and the website's PolicyAgreementDialog.
 *
 * With [canDismiss] off, tapping outside or pressing back does nothing: the
 * only ways out are the two answers. [enabled] turns every button off, while a
 * decline is being carried out.
 */
@Composable
fun PolicyAgreementDialog(
    title: String,
    message: String,
    agreeLabel: String,
    declineLabel: String,
    onAgree: () -> Unit,
    onDecline: () -> Unit,
    canDismiss: Boolean = true,
    enabled: Boolean = true
) {
    var hasReadTerms by rememberSaveable { mutableStateOf(false) }
    var hasReadPrivacyPolicy by rememberSaveable { mutableStateOf(false) }
    var showingTerms by rememberSaveable { mutableStateOf(false) }
    var showingPrivacyPolicy by rememberSaveable { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = { if (canDismiss) onDecline() },
        properties = DialogProperties(
            dismissOnBackPress = canDismiss,
            dismissOnClickOutside = canDismiss
        ),
        title = { Text(title) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                Text(message)
                OutlinedButton(
                    onClick = { showingTerms = true },
                    enabled = enabled,
                    modifier = Modifier.fillMaxWidth().testTag("ReadTermsButton")
                ) {
                    Text(if (hasReadTerms) "Read Terms of Service ✓" else "Read Terms of Service")
                }
                OutlinedButton(
                    onClick = { showingPrivacyPolicy = true },
                    enabled = enabled,
                    modifier = Modifier.fillMaxWidth().testTag("ReadPrivacyPolicyButton")
                ) {
                    Text(if (hasReadPrivacyPolicy) "Read Privacy Policy ✓" else "Read Privacy Policy")
                }
            }
        },
        confirmButton = {
            Button(
                onClick = onAgree,
                enabled = enabled && hasReadTerms && hasReadPrivacyPolicy,
                modifier = Modifier.testTag("AgreePoliciesButton")
            ) {
                Text(agreeLabel)
            }
        },
        dismissButton = {
            TextButton(
                onClick = onDecline,
                enabled = enabled,
                modifier = Modifier.testTag("DeclinePoliciesButton")
            ) {
                Text(declineLabel)
            }
        }
    )

    if (showingTerms) {
        TermsOfServiceDialog(
            onReachedEnd = { hasReadTerms = true },
            onDismiss = { showingTerms = false }
        )
    }
    if (showingPrivacyPolicy) {
        PrivacyPolicyDialog(
            onReachedEnd = { hasReadPrivacyPolicy = true },
            onDismiss = { showingPrivacyPolicy = false }
        )
    }
}
