package com.example.positiveonlysocial.data.security

import java.io.File
import java.util.UUID

/**
 * A random ID this install makes up for itself and sends when signing in, so the
 * backend can tell it from another phone of the same model when deciding whether
 * to send a new-login email (issue #693).
 *
 * It says nothing about the hardware or the person, and is gone when the app is
 * uninstalled or its data is cleared.
 *
 * @param directory Must be [android.content.Context.getNoBackupFilesDir]: a
 *   backup restored onto a second phone would give both the same ID.
 */
class InstallId(private val directory: File) {

    private val file get() = File(directory, "install_id")

    /**
     * The ID, created on first use. Null if it can't be stored: an ID that
     * changed on every launch would make each login look like a new device, and
     * signing in works without one.
     */
    val value: String? by lazy {
        try {
            read() ?: UUID.randomUUID().toString().also { file.writeText(it) }
        } catch (_: Exception) {
            null
        }
    }

    private fun read(): String? {
        if (!file.exists()) return null
        // A write cut short leaves something that isn't an ID; replace it.
        return runCatching { UUID.fromString(file.readText().trim()).toString() }.getOrNull()
    }
}
