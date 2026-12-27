package com.example.positiveonlysocial.api

import com.example.positiveonlysocial.data.model.CreatePostRequest
import com.example.positiveonlysocial.data.model.RegisterRequest
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Photos kept uncompressed (issue #651). */
class StatefulStubbedApiUncompressedTest {

    @Test
    fun `an uncompressed post is marked and uses a slot`() = runTest {
        val api = StatefulStubbedAPI().apply { uncompressedImageLimit = 1 }
        val token = api.register(
            RegisterRequest("keeper", "keeper@test.com", "pw12345", "false", "127.0.0.1", "1970-01-01")
        ).body()!!.sessionToken
        assertEquals(1, api.getUncompressedQuota(token).body()!!.remaining)

        val kept = api.makePost(token, CreatePostRequest("a.jpg", "kept", uncompressed = true)).body()!!
        val ordinary = api.makePost(token, CreatePostRequest("b.jpg", "ordinary")).body()!!
        val keptDetails = api.getPostDetails(token, kept.postIdentifier).body()!!
        assertTrue(keptDetails.isUncompressed == true)
        // What the badge opens.
        assertEquals("a.jpg", keptDetails.originalImageUrl)
        assertFalse(api.getPostDetails(token, ordinary.postIdentifier).body()!!.isUncompressed == true)
        assertEquals(0, api.getUncompressedQuota(token).body()!!.remaining)

        val refused = api.makePost(token, CreatePostRequest("c.jpg", "one more", uncompressed = true))
        assertEquals(400, refused.code())
    }
}
