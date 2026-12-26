package com.example.positiveonlysocial.data.uploader

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.util.Log
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** The image upload to S3 failed (non-2xx from S3 or a transport error). */
class ImageUploadException(message: String, cause: Throwable? = null) : Exception(message, cause)

/**
 * Uploads post images to S3 via a backend-issued presigned PUT URL.
 *
 * The app used to hold Cognito guest credentials and write to the bucket with
 * the AWS SDK, but that identity pool allowed anonymous writes to arbitrary
 * keys (issue #310). Now the backend picks the object key (scoped to the
 * authenticated user) and signs a short-lived URL for exactly that key and
 * content type, so the app needs no AWS credentials at all.
 */
class ImageUploader {

    // The presigned URL is signed over this exact content type; sending
    // anything else makes S3 reject the signature.
    private val contentType = "image/jpeg"

    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        // Uploads can be up to ~25MB on a slow cellular link.
        .writeTimeout(120, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build()

    /**
     * Compresses [data] to a JPEG and PUTs it to [uploadUrl] (a presigned S3 URL).
     * Throws [ImageUploadException] if S3 rejects the upload.
     */
    suspend fun upload(data: ByteArray, uploadUrl: String) = withContext(Dispatchers.IO) {
        put(compressImage(data, 10 * 1024 * 1024), uploadUrl) // 10MB
    }

    /**
     * PUTs an already prepared, metadata-free JPEG as it is (issue #651). Only
     * pass what [originalJpeg] returned: picked bytes would leak their metadata.
     */
    suspend fun uploadOriginal(jpeg: ByteArray, uploadUrl: String) = withContext(Dispatchers.IO) {
        put(jpeg, uploadUrl)
    }

    /**
     * The photo as the author has it, minus metadata (issue #651). A JPEG keeps
     * its exact image data; any other format is converted at the best quality
     * that fits [maxBytes], never dropping below what an ordinary upload roughly
     * starts at, so the result can still exceed [maxBytes].
     */
    suspend fun originalJpeg(data: ByteArray, maxBytes: Long = Long.MAX_VALUE): ByteArray =
        withContext(Dispatchers.Default) {
            if (JpegMetadata.isJpeg(data)) return@withContext JpegMetadata.strip(data)
            val decoded = BitmapFactory.decodeByteArray(data, 0, data.size)
                ?: throw IllegalArgumentException("Failed to decode image data")
            val bitmap = rotateImageIfRequired(data, decoded)
            try {
                var jpeg = ByteArray(0)
                for (quality in listOf(100, 95, 90)) {
                    val stream = ByteArrayOutputStream()
                    bitmap.compress(Bitmap.CompressFormat.JPEG, quality, stream)
                    jpeg = stream.toByteArray()
                    if (jpeg.size <= maxBytes) break
                }
                jpeg
            } finally {
                bitmap.recycle()
            }
        }

    private fun put(jpeg: ByteArray, uploadUrl: String) {
        val request = Request.Builder()
            .url(uploadUrl)
            .put(jpeg.toRequestBody(contentType.toMediaType()))
            .build()

        httpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw ImageUploadException("S3 rejected the upload: HTTP ${response.code}")
            }
        }
        Log.d("ImageUploader", "Successfully uploaded image via presigned URL")
    }

    private fun rotateImageIfRequired(data: ByteArray, bitmap: Bitmap): Bitmap {
        try {
            val exifInterface = ExifInterface(ByteArrayInputStream(data))
            val orientation = exifInterface.getAttributeInt(
                ExifInterface.TAG_ORIENTATION,
                ExifInterface.ORIENTATION_NORMAL
            )
            val matrix = Matrix()
            when (orientation) {
                ExifInterface.ORIENTATION_ROTATE_90 -> matrix.postRotate(90f)
                ExifInterface.ORIENTATION_ROTATE_180 -> matrix.postRotate(180f)
                ExifInterface.ORIENTATION_ROTATE_270 -> matrix.postRotate(270f)
                ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.postScale(-1f, 1f)
                ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.postScale(1f, -1f)
                ExifInterface.ORIENTATION_TRANSPOSE -> {
                    matrix.postRotate(90f)
                    matrix.postScale(-1f, 1f)
                }
                ExifInterface.ORIENTATION_TRANSVERSE -> {
                    matrix.postRotate(270f)
                    matrix.postScale(-1f, 1f)
                }
                else -> return bitmap
            }
            val rotatedBitmap = Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
            bitmap.recycle()
            return rotatedBitmap
        } catch (e: Exception) {
            Log.w("ImageUploader", "Failed to check EXIF orientation: ${e.localizedMessage}")
            return bitmap
        }
    }

    /**
     * Compresses the image data to be within the specified max size and strips
     * all metadata.
     *
     * We always decode to a [Bitmap] and re-encode, even when the input is
     * already a small JPEG. Returning the original bytes untouched would upload
     * the camera's EXIF metadata — including GPS coordinates — to the source
     * bucket (issue #346). Decoding into a bitmap and re-encoding produces a
     * JPEG carrying no EXIF at all; [rotateImageIfRequired] first bakes any
     * orientation into the pixels so the picture still displays upright.
     *
     * If the image exceeds [maxSizeBytes], quality is lowered step by step and
     * then the image is progressively downscaled until it fits — the same
     * strategy the web and iOS uploaders use.
     *
     * @param data The original image data
     * @param maxSizeBytes The maximum allowed size in bytes
     * @return The compressed, metadata-free image data
     */
    private fun compressImage(data: ByteArray, maxSizeBytes: Long): ByteArray {
        Log.d("ImageUploader", "Transcoding image to a metadata-free JPEG... Original size: ${data.size} bytes")

        var bitmap = BitmapFactory.decodeByteArray(data, 0, data.size) ?: throw IllegalArgumentException("Failed to decode image data for transcoding")

        bitmap = rotateImageIfRequired(data, bitmap)

        // Small inputs start from a high quality so re-encoding barely touches
        // the picture; the loop below only steps down if the result is too big.
        var quality = 95
        val stream = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, quality, stream)
        var compressedData = stream.toByteArray()

        // Iteratively reduce quality until size is under limit, clamping at the
        // quality-10 floor so the last step encodes at exactly 10 rather than
        // below it (the downscale loop reuses `quality`, so undershooting would
        // degrade every downscaled attempt too).
        while (compressedData.size > maxSizeBytes && quality > 10) {
            val nextStream = ByteArrayOutputStream()
            quality = maxOf(quality - 10, 10)
            bitmap.compress(Bitmap.CompressFormat.JPEG, quality, nextStream)
            compressedData = nextStream.toByteArray()
            Log.d("ImageUploader", "Compressed to quality $quality, size: ${compressedData.size} bytes")
        }

        // Still too big at the lowest quality — progressively downscale until it
        // fits, the same strategy the web and iOS uploaders use.
        while (compressedData.size > maxSizeBytes && bitmap.width > 1 && bitmap.height > 1) {
            val scaled = Bitmap.createScaledBitmap(
                bitmap,
                maxOf(1, (bitmap.width * 0.9).toInt()),
                maxOf(1, (bitmap.height * 0.9).toInt()),
                true
            )
            bitmap.recycle()
            bitmap = scaled
            val nextStream = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.JPEG, quality, nextStream)
            compressedData = nextStream.toByteArray()
            Log.d("ImageUploader", "Downscaled to ${bitmap.width}x${bitmap.height}, size: ${compressedData.size} bytes")
        }

        bitmap.recycle() // Free memory
        return compressedData
    }
}
