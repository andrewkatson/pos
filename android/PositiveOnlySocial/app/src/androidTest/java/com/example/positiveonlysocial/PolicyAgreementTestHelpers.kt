package com.example.positiveonlysocial

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.ComposeTestRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performSemanticsAction

/**
 * Scrolls both texts of the agreement dialog to the end, which unlocks its agree
 * button (issue #632). Each opens on top of the dialog and leads back to it.
 */
fun ComposeTestRule.readBothPolicies() {
    for (button in listOf("ReadTermsButton", "ReadPrivacyPolicyButton")) {
        onNodeWithTag("AgreePoliciesButton").assertIsNotEnabled()
        onNodeWithTag(button).performScrollTo().performClick()
        onNodeWithTag("PolicyText").performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, 100_000f) }
        waitForIdle()
        onNodeWithText("Ok").performClick()
    }
    onNodeWithTag("AgreePoliciesButton").assertIsEnabled()
}
