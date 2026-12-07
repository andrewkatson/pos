package com.example.positiveonlysocial.api

import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.CommentRequest
import com.example.positiveonlysocial.data.model.CreatePostRequest
import com.example.positiveonlysocial.data.model.RegisterRequest
import com.example.positiveonlysocial.data.model.SetMoodRequest
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Profile mood (issue #628) against the in-memory stub, mirroring the backend
 * set_mood: a preset is stored as is, free text must pass the text rules
 * (length, single line, no semicolon, positivity), and a blank value clears it.
 */
class StatefulStubbedApiMoodTest {

    private suspend fun register(api: StatefulStubbedAPI, username: String): String =
        api.register(
            RegisterRequest(username, "$username@test.com", "Password1", "false", "127.0.0.1", "1970-01-01")
        ).body()!!.sessionToken

    @Test
    fun `a preset or positive free text is stored and shown on the profile`() = runTest {
        val api = StatefulStubbedAPI()
        val token = register(api, "moody")

        val preset = Constants.MOOD_PRESETS[0]
        assertEquals(preset, api.setMood(token, SetMoodRequest(preset)).body()!!.mood)
        assertEquals(preset, api.getProfileDetails(token, "moody").body()!!.mood)

        assertEquals("🌈 Bright", api.setMood(token, SetMoodRequest("  🌈 Bright  ")).body()!!.mood)
        assertEquals("🌈 Bright", api.getProfileDetails(token, "moody").body()!!.mood)
    }

    @Test
    fun `free text that breaks the text rules is rejected and the old mood kept`() = runTest {
        val api = StatefulStubbedAPI()
        val token = register(api, "moody")
        val preset = Constants.MOOD_PRESETS[1]
        api.setMood(token, SetMoodRequest(preset))

        val tooLong = "x".repeat(Constants.MAX_MOOD_LENGTH + 1)
        for (bad in listOf("negative", "a;b", "two\nlines", "Hi there", "Hi there", tooLong)) {
            val response = api.setMood(token, SetMoodRequest(bad))
            assertFalse(bad, response.isSuccessful)
            assertEquals(bad, 400, response.code())
        }
        assertEquals(preset, api.getProfileDetails(token, "moody").body()!!.mood)
    }

    @Test
    fun `a blank mood clears it`() = runTest {
        val api = StatefulStubbedAPI()
        val token = register(api, "moody")
        api.setMood(token, SetMoodRequest(Constants.MOOD_PRESETS[2]))

        assertEquals("", api.setMood(token, SetMoodRequest("   ")).body()!!.mood)
        assertEquals("", api.getProfileDetails(token, "moody").body()!!.mood)
    }

    @Test
    fun `posts and comments carry their author's mood`() = runTest {
        val api = StatefulStubbedAPI()
        val authorToken = register(api, "moodauthor")
        val commenterToken = register(api, "moodcommenter")
        api.setMood(authorToken, SetMoodRequest(Constants.MOOD_PRESETS[0]))
        api.setMood(commenterToken, SetMoodRequest(Constants.MOOD_PRESETS[1]))
        val postId = api.makePost(authorToken, CreatePostRequest(caption = "hello")).body()!!.postIdentifier
        val threadId = api.commentOnPost(commenterToken, postId, CommentRequest("nice"))
            .body()!!.threadIdentifier!!

        assertEquals(Constants.MOOD_PRESETS[0], api.getPostDetails(commenterToken, postId).body()!!.authorMood)
        val comment = api.getCommentsForThread(authorToken, threadId, 0).body()!!.single()
        assertEquals(Constants.MOOD_PRESETS[1], comment.authorMood)
    }

    @Test
    fun `presets fit the length cap and have no semicolon`() {
        // The server skips the free-text checks for a preset, so each must
        // already pass them (and match the backend's MOOD_PRESETS exactly).
        assertEquals(12, Constants.MOOD_PRESETS.size)
        for (preset in Constants.MOOD_PRESETS) {
            assertTrue(preset, preset.codePointCount(0, preset.length) <= Constants.MAX_MOOD_LENGTH)
            assertFalse(preset, preset.contains(";"))
        }
    }
}
