package com.example.positiveonlysocial.data.security

import com.example.positiveonlysocial.data.model.LoginRequest
import com.google.gson.Gson
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.UUID

class InstallIdTest {

    @get:Rule
    val folder = TemporaryFolder()

    @Test
    fun `is a UUID that stays the same across launches`() {
        val first = InstallId(folder.root).value

        assertEquals(first, UUID.fromString(first).toString())
        assertEquals(first, InstallId(folder.root).value)
    }

    @Test
    fun `differs between installs`() {
        assertNotEquals(
            InstallId(folder.newFolder("a")).value,
            InstallId(folder.newFolder("b")).value
        )
    }

    @Test
    fun `a damaged file is replaced`() {
        File(folder.root, "install_id").writeText("3f2b8c")

        val replaced = InstallId(folder.root).value

        assertNotNull(replaced)
        assertEquals(replaced, InstallId(folder.root).value)
    }

    @Test
    fun `is null when it cannot be stored`() {
        assertNull(InstallId(File(folder.root, "missing")).value)
    }

    @Test
    fun `is sent as device_id and left out when there is none`() {
        fun json(deviceId: String?) = JsonParser.parseString(
            Gson().toJson(LoginRequest("me", "pw", "false", "127.0.0.1", deviceId))
        ).asJsonObject

        assertEquals("abc", json("abc").get("device_id").asString)
        assertFalse(json(null).has("device_id"))
    }
}
