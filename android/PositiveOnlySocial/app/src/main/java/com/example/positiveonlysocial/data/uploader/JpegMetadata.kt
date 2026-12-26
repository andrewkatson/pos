package com.example.positiveonlysocial.data.uploader

import java.io.ByteArrayOutputStream
import java.security.MessageDigest

/**
 * Lossless JPEG metadata stripping, for photos uploaded uncompressed (issue
 * #651), and the hash that identifies one.
 *
 * A byte-for-byte port of backend/user_system/image_metadata.py: the hash only
 * identifies a photo if every client and the server produce identical bytes for
 * it. Change all four together.
 */
object JpegMetadata {

    private const val ORIENTATION_TAG = 0x0112

    fun isJpeg(data: ByteArray): Boolean = data.size >= 2 && data.u8(0) == 0xFF && data.u8(1) == 0xD8

    /** SHA-256 in lowercase hex, as the backend stores it. */
    fun sha256(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }

    /**
     * Returns the JPEG without its metadata (EXIF, GPS, comments, trailing
     * data), keeping only the orientation. The image data is copied untouched.
     * Throws [IllegalArgumentException] if the file can't be parsed, so nothing
     * unstripped is ever let through.
     */
    fun strip(data: ByteArray): ByteArray {
        require(isJpeg(data)) { "Not a JPEG" }
        val body = ByteArrayOutputStream(data.size)
        fun keep(range: IntRange) = body.write(data, range.first, range.last - range.first + 1)
        var orientation: Int? = null
        var ended = false
        var i = 2
        while (!ended && i < data.size - 1) {
            require(data.u8(i) == 0xFF) { "Malformed JPEG" }
            val marker = data.u8(i + 1)
            when (marker) {
                0xFF -> { // fill byte
                    keep(i..i)
                    i += 1
                }
                0xD8 -> throw IllegalArgumentException("Malformed JPEG")
                0xD9 -> {
                    keep(i..i + 1)
                    ended = true
                }
                0x01, in 0xD0..0xD7 -> {
                    keep(i..i + 1)
                    i += 2
                }
                else -> {
                    require(i + 4 <= data.size) { "Malformed JPEG" }
                    val length = data.u8(i + 2) * 256 + data.u8(i + 3)
                    require(length >= 2 && i + 2 + length <= data.size) { "Malformed JPEG" }
                    val segment = i until i + 2 + length
                    i += 2 + length
                    if (marker == 0xE1 && orientation == null) {
                        orientation = readOrientation(data.sliceArray(segment))
                    }
                    if (marker in 0xE0..0xEF) {
                        keptAppSegment(data.sliceArray(segment))?.let { body.write(it) }
                    } else if (marker != 0xFE) {
                        keep(segment)
                        if (marker == 0xDA) {
                            // Image data runs until a marker that is neither a
                            // stuffed zero, fill nor a restart.
                            val start = i
                            while (i < data.size - 1 && !startsMarker(data, i)) i += 1
                            if (i > start) keep(start until i)
                        }
                    }
                }
            }
        }
        require(ended) { "Malformed JPEG" }

        val out = ByteArrayOutputStream(body.size() + 38)
        out.write(byteArrayOf(0xFF.toByte(), 0xD8.toByte()))
        orientation?.let { out.write(orientationSegment(it)) }
        body.writeTo(out)
        return out.toByteArray()
    }

    /**
     * What to keep of an APPn segment, or null for nothing: a JFIF header
     * without its thumbnail, an ICC color profile and the Adobe color
     * transform. The same markers also carry thumbnails with their own EXIF and
     * other private data.
     */
    private fun keptAppSegment(segment: ByteArray): ByteArray? {
        val payload = segment.drop(4)
        fun startsWith(name: String) = payload.take(name.length) == name.map { it.code.toByte() }
        fun header(marker: Int, length: Int) = listOf(0xFF, marker, 0x00, length).map { it.toByte() }
        return when (segment.u8(1)) {
            0xE0 -> if (startsWith("JFIF\u0000") && payload.size >= 14) {
                (header(0xE0, 0x10) + payload.take(12) + listOf<Byte>(0, 0)).toByteArray()
            } else null
            0xE2 -> segment.takeIf { startsWith("ICC_PROFILE\u0000") }
            0xEE -> if (startsWith("Adobe") && payload.size >= 12) {
                (header(0xEE, 0x0E) + payload.take(12)).toByteArray()
            } else null
            else -> null
        }
    }

    private fun startsMarker(data: ByteArray, i: Int): Boolean {
        if (data.u8(i) != 0xFF) return false
        val next = data.u8(i + 1)
        return next != 0x00 && next != 0xFF && next !in 0xD0..0xD7
    }

    /** The orientation (2-8) held in an APP1 segment, or null if it has none. */
    private fun readOrientation(segment: ByteArray): Int? {
        // Marker, length, then "Exif\0\0" ahead of a TIFF block.
        val tiff = 10
        if (segment.size < tiff + 8 || String(segment, 4, 4, Charsets.US_ASCII) != "Exif") return null
        val littleEndian = segment.u8(tiff) == 0x49
        fun read(offset: Int, size: Int): Long {
            val field = (offset until offset + size).map { segment.u8(it).toLong() }
            return (if (littleEndian) field.reversed() else field).fold(0L) { acc, b -> acc * 256 + b }
        }
        val directory = tiff + read(tiff + 4, 4)
        if (directory + 2 > segment.size) return null
        for (index in 0 until read(directory.toInt(), 2).toInt()) {
            val entry = directory.toInt() + 2 + index * 12
            if (entry + 12 > segment.size) return null
            if (read(entry, 2).toInt() == ORIENTATION_TAG) {
                return read(entry + 8, 2).toInt().takeIf { it in 2..8 }
            }
        }
        return null
    }

    /** An APP1 segment whose EXIF block holds nothing but the orientation. */
    private fun orientationSegment(orientation: Int): ByteArray = intArrayOf(
        0xFF, 0xE1, 0x00, 0x22, 0x45, 0x78, 0x69, 0x66, 0x00, 0x00, 0x4D, 0x4D, 0x00, 0x2A,
        0x00, 0x00, 0x00, 0x08, 0x00, 0x01, 0x01, 0x12, 0x00, 0x03, 0x00, 0x00, 0x00, 0x01,
        0x00, orientation, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    ).map { it.toByte() }.toByteArray()

    private fun ByteArray.u8(index: Int): Int = this[index].toInt() and 0xFF
}
