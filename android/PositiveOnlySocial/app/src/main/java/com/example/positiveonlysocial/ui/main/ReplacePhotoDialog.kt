package com.example.positiveonlysocial.ui.main

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.example.positiveonlysocial.models.viewmodels.PostDetailViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Swaps the compressed photo of one of the user's own posts for the original
 * (issue #651). Stays open until the original has been accepted for checking, so
 * a photo that is refused can be swapped for another.
 */
@Composable
fun ReplacePhotoDialog(viewModel: PostDetailViewModel) {
    val quota by viewModel.uncompressedQuota.collectAsState()
    val isSending by viewModel.isReplacingPhoto.collectAsState()
    val error by viewModel.replacePhotoError.collectAsState()
    var photo by rememberSaveable { mutableStateOf<Uri?>(null) }
    val resolver = LocalContext.current.applicationContext.contentResolver
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        // Null means the picker was cancelled, which keeps the current choice.
        if (uri != null) photo = uri
    }
    val canChoose = (quota?.remaining ?: 0) > 0 && !isSending

    AlertDialog(
        onDismissRequest = { viewModel.closeReplacePhotoDialog() },
        title = { Text("Replace with uncompressed photo") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(
                    "Choose the original of the photo in this post. Once it has been checked it takes the " +
                        "place of the compressed one. Likes and comments stay."
                )
                quota?.let {
                    Text(
                        text = if (it.remaining > 0) {
                            "${it.used} of ${it.limit} used. Location data is always removed."
                        } else {
                            "All ${it.limit} used. Delete an uncompressed post to free one up."
                        },
                        style = MaterialTheme.typography.bodySmall
                    )
                }
                photo?.let {
                    AsyncImage(
                        model = it,
                        contentDescription = "Selected photo",
                        contentScale = ContentScale.Fit,
                        modifier = Modifier.fillMaxWidth().height(160.dp)
                    )
                }
                OutlinedButton(
                    onClick = {
                        picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                    },
                    enabled = canChoose,
                    modifier = Modifier.testTag("SelectOriginalPhotoButton")
                ) {
                    Text(if (photo == null) "Select the original" else "Change photo")
                }
                error?.let {
                    Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("ReplacePhotoError"))
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    photo?.let { uri ->
                        viewModel.replacePhoto {
                            withContext(Dispatchers.IO) { resolver.openInputStream(uri)?.use { it.readBytes() } }
                        }
                    }
                },
                enabled = photo != null && canChoose,
                modifier = Modifier.testTag("ReplacePhotoButton")
            ) {
                Text(if (isSending) "Uploading\u2026" else "Replace")
            }
        },
        dismissButton = {
            TextButton(onClick = { viewModel.closeReplacePhotoDialog() }, enabled = !isSending) {
                Text("Cancel")
            }
        }
    )
}
