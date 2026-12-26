package com.example.positiveonlysocial.data.uploader

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Base64

class JpegMetadataTest {

    // The same photo and expected hash are checked by the web and iOS tests;
    // both come from the backend's canonicalize_jpeg. It is a progressive JPEG
    // with EXIF (camera make, orientation 6), a comment, trailing data and thumbnails.
    private val photo = Base64.getDecoder().decode(
        "/9j/4AATSkZJRgABAQAAAQABAQFsb2P/4AAQSkZYWAAQbG9jYXRpb27/4QA2RXhpZgAATU0AKgAAAAgAAgEPAAIAAAAHAAAAJgESAAMAAAABAAYAAAAAAABTcHlDYW0AAP/+AARoaf/iAA9GUFhSAGxvY2F0aW9u/+IAFElDQ19QUk9GSUxFAAEBa2VwdP/uABZBZG9iZQBkAAAAAAFsb2NhdGlvbv/bAEMADQkKCwoIDQsKCw4ODQ8TIBUTEhITJxweFyAuKTEwLiktLDM6Sj4zNkY3LC1AV0FGTE5SU1IyPlphWlBgSlFST//bAEMBDg4OExETJhUVJk81LTVPT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT//CABEIAAQACAMBIgACEQEDEQH/xAAVAAEBAAAAAAAAAAAAAAAAAAAABf/EABUBAQEAAAAAAAAAAAAAAAAAAAQG/9oADAMBAAIQAxAAAAGeBUn/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAEFAn//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/AX//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/AX//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/An//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IX//2gAMAwEAAgADAAAAEA//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/EH//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/EH//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/EH//2WxvY2F0aW9u"
    )
    private val strippedSha256 = "246300febbd46304cb6bc6d98030b1f58c32fd97e0e0550ac55c5756b8fb261d"

    private fun text(data: ByteArray) = String(data, Charsets.ISO_8859_1)

    @Test
    fun `strips to exactly the bytes the backend expects`() {
        assertTrue(text(photo).contains("SpyCam"))
        val stripped = JpegMetadata.strip(photo)
        assertEquals(strippedSha256, JpegMetadata.sha256(stripped))
        assertFalse(text(stripped).contains("SpyCam"))
        assertFalse(text(stripped).contains("location"))
    }

    @Test
    fun `leaves an already clean photo alone`() {
        assertEquals(strippedSha256, JpegMetadata.sha256(JpegMetadata.strip(JpegMetadata.strip(photo))))
    }

    @Test
    fun `refuses what it cannot parse`() {
        assertThrows(IllegalArgumentException::class.java) { JpegMetadata.strip(byteArrayOf(1, 2, 3)) }
        assertThrows(IllegalArgumentException::class.java) { JpegMetadata.strip(photo.copyOf(300)) }
    }
}
