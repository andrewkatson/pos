package com.example.positiveonlysocial.ui.main

import android.content.SharedPreferences
import com.example.positiveonlysocial.ui.navigation.Screen
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.mockito.kotlin.any
import org.mockito.kotlin.doAnswer
import org.mockito.kotlin.mock

/** Who is offered the optional opening tutorial, and what it covers (issue #589). */
class TutorialTest {

    /** Just enough of SharedPreferences to hold the store's booleans. */
    private fun fakePrefs(): SharedPreferences {
        val values = mutableMapOf<String, Boolean>()
        val editor = mock<SharedPreferences.Editor> {
            on { putBoolean(any(), any()) } doAnswer { call ->
                values[call.getArgument(0)] = call.getArgument(1)
                call.mock as SharedPreferences.Editor
            }
            on { remove(any()) } doAnswer { call ->
                values.remove(call.getArgument<String>(0))
                call.mock as SharedPreferences.Editor
            }
        }
        return mock {
            on { edit() } doAnswer { editor }
            on { getBoolean(any(), any()) } doAnswer { call ->
                values[call.getArgument<String>(0)] ?: call.getArgument<Boolean>(1)
            }
        }
    }

    @Test
    fun onlyTheAccountJustCreatedIsOffered() {
        val store = TutorialStore(fakePrefs())
        store.markPending("new")

        assertTrue(store.isPending("new"))
        assertFalse(store.isPending("existing"))
        assertFalse(store.isPending(null))
    }

    @Test
    fun answeringSettlesOnlyThatAccount() {
        val store = TutorialStore(fakePrefs())
        store.markPending("a")
        store.markPending("b")

        store.clearPending("a")
        store.clearPending(null)

        assertFalse(store.isPending("a"))
        assertTrue(store.isPending("b"))
    }

    @Test
    fun theStepsCoverEveryTabInOrder() {
        assertEquals(
            listOf(Screen.Home.route, Screen.Feed.route, Screen.NewPost.route, Screen.Settings.route),
            TUTORIAL_STEPS.map { it.route }
        )
    }
}
