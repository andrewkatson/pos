package com.example.positiveonlysocial.ui.main

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AddAPhoto
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import coil.compose.AsyncImage
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.CreatePostRequest
import com.example.positiveonlysocial.data.model.PostAudience
import com.example.positiveonlysocial.data.model.UncompressedQuota
import com.example.positiveonlysocial.ui.components.CharacterCounter
import com.example.positiveonlysocial.ui.components.isWithinLength
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.data.uploader.ImageUploader
import com.example.positiveonlysocial.data.uploader.JpegMetadata
import com.example.positiveonlysocial.di.DependencyProvider
import androidx.compose.ui.tooling.preview.Preview
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.ui.dismissKeyboardOnTap
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme

/** Which kind of post is being composed (issue #520). */
private enum class NewPostType(val label: String) {
    TEXT("Text"),
    IMAGE("Image"),
}

@Composable
fun NewPostScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    PositiveOnlySocialTheme {
        var postType by remember { mutableStateOf(NewPostType.TEXT) }
        // Whether the formatting controls are expanded. A text post is all about
        // its caption so they start open; on an image post they're a secondary
        // "Advanced options" that starts collapsed (issue #520).
        var formattingExpanded by remember { mutableStateOf(true) }
        var caption by remember { mutableStateOf("") }
        var selectedAudience by remember { mutableStateOf(PostAudience.PUBLIC) }
        var audienceMenuExpanded by remember { mutableStateOf(false) }
        // Turn off commenting from the moment the post is created (issue #492).
        var commentsDisabled by remember { mutableStateOf(false) }
        // Keep the photo as it is instead of compressing it (issue #651). The
        // option is offered only once the member's allowance is known.
        var keepUncompressed by remember { mutableStateOf(false) }
        var uncompressedQuota by remember { mutableStateOf<UncompressedQuota?>(null) }
        // Whole-caption font + whole-tile background color keys (issue #318).
        var captionFont by remember { mutableStateOf("default") }
        var backgroundColor by remember { mutableStateOf("default") }
        var selectedImageUri by remember { mutableStateOf<Uri?>(null) }
        var isLoading by remember { mutableStateOf(false) }
        var showSuccessAlert by remember { mutableStateOf(false) }
        var successMessage by remember { mutableStateOf("Your post was shared successfully!") }
        var showFailureAlert by remember { mutableStateOf(false) }
        var failureMessage by remember { mutableStateOf("") }

        val scope = rememberCoroutineScope()
        val context = LocalContext.current

        val singlePhotoPickerLauncher = rememberLauncherForActivityResult(
            contract = ActivityResultContracts.PickVisualMedia(),
            onResult = { uri ->
                // A null uri means the user cancelled the picker; keep the
                // current selection rather than clearing it (matches web/iOS,
                // where cancelling "Change Photo" leaves the existing image).
                if (uri != null) {
                    selectedImageUri = uri
                }
            }
        )

        if (showSuccessAlert) {
            AlertDialog(
                onDismissRequest = { showSuccessAlert = false },
                title = { Text("Success!") },
                text = { Text(successMessage) },
                confirmButton = {
                    Button(onClick = {
                        showSuccessAlert = false
                        // Reset form, including the Text tab and its expanded
                        // formatting group — otherwise a second post would open
                        // on an empty Image tab with Share disabled.
                        postType = NewPostType.TEXT
                        formattingExpanded = true
                        caption = ""
                        selectedAudience = PostAudience.PUBLIC
                        commentsDisabled = false
                        keepUncompressed = false
                        captionFont = "default"
                        backgroundColor = "default"
                        selectedImageUri = null
                        // Navigate back to Home tab
                        navController.navigate(com.example.positiveonlysocial.ui.navigation.Screen.Home.route) {
                            popUpTo(com.example.positiveonlysocial.ui.navigation.Screen.Home.route) { inclusive = true }
                        }
                    }) {
                        Text("OK")
                    }
                }
            )
        }

        if (showFailureAlert) {
            AlertDialog(
                onDismissRequest = { showFailureAlert = false },
                title = { Text("Post Failed") },
                text = { Text(failureMessage) },
                confirmButton = {
                    Button(onClick = { showFailureAlert = false }) {
                        Text("OK")
                    }
                }
            )
        }

        val isImagePost = postType == NewPostType.IMAGE
        val uncompressed = isImagePost && keepUncompressed && (uncompressedQuota?.remaining ?: 0) > 0
        LaunchedEffect(isImagePost) {
            if (!isImagePost) return@LaunchedEffect
            uncompressedQuota = try {
                keychainHelper.load(
                    com.example.positiveonlysocial.data.model.UserSession::class.java,
                    "positive-only-social.Positive-Only-Social",
                    "userSessionToken"
                )?.let { api.getUncompressedQuota(it.sessionToken).body() }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Without an answer the option just isn't shown; posting still works.
                null
            }
        }
        // The photo only counts on the Image tab: a picked image is kept across
        // a tab switch (so flipping back doesn't lose it) but a text post never
        // sends it.
        val photoUri = if (isImagePost) selectedImageUri else null
        // On an image post the background color never shows (the photo fills
        // the tile), so the control is hidden and "default" is sent (issue
        // #421). The user's pick survives a round trip through the Image tab.
        val effectiveBackgroundColor = if (isImagePost) "default" else backgroundColor
        // An image post needs its photo before it can be shared — that's what
        // makes it an image post rather than a text post with a stray picture
        // (issue #520).
        val canShare = caption.isNotEmpty() &&
            isWithinLength(caption, Constants.MAX_CAPTION_LENGTH) &&
            (!isImagePost || photoUri != null)
        val previewCaption = caption.ifBlank { "Your caption will look like this." }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .dismissKeyboardOnTap()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            Text(
                text = "Create Post",
                style = MaterialTheme.typography.headlineMedium
            )

            // Text vs. image post (issue #520): the same tab row as the feed's
            // For You / Keep Up With switch.
            TabRow(selectedTabIndex = postType.ordinal) {
                NewPostType.entries.forEach { type ->
                    Tab(
                        selected = postType == type,
                        // Locked while a post is in flight so the kind of post
                        // being sent can't change under the upload.
                        enabled = !isLoading,
                        onClick = {
                            if (postType != type) {
                                postType = type
                                // Each tab has its own default for the
                                // formatting group: open for text, collapsed
                                // behind "Advanced options" for image.
                                formattingExpanded = type == NewPostType.TEXT
                            }
                        },
                        text = { Text(type.label) },
                        modifier = Modifier.testTag("PostType_${type.label}")
                    )
                }
            }

            // Only an image post has a photo picker (issue #520).
            if (isImagePost) {
                // Show the chosen photo prominently first; the "Change Photo"
                // button sits below the larger image and reads as its caption
                // (issue #305).
                if (selectedImageUri != null) {
                    AsyncImage(
                        model = selectedImageUri,
                        contentDescription = "Selected Image",
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(240.dp),
                        contentScale = ContentScale.Crop
                    )
                }

                Button(
                    onClick = {
                        singlePhotoPickerLauncher.launch(
                            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)
                        )
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(52.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.AddAPhoto,
                        contentDescription = null,
                        modifier = Modifier.size(20.dp)
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = if (selectedImageUri == null) "Select a Photo" else "Change Photo",
                        style = MaterialTheme.typography.titleMedium
                    )
                }
            }

            TextField(
                value = caption,
                onValueChange = { caption = it },
                label = { Text("Caption") },
                placeholder = { Text("Put a description here") },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(100.dp)
            )

            CharacterCounter(text = caption, max = Constants.MAX_CAPTION_LENGTH)

            // Who may see the post (issue #392).
            Box(modifier = Modifier.fillMaxWidth()) {
                OutlinedButton(
                    onClick = { audienceMenuExpanded = true },
                    modifier = Modifier
                        .fillMaxWidth()
                        .testTag("AudiencePicker")
                ) {
                    Text("Audience: ${selectedAudience.displayName}")
                }
                DropdownMenu(
                    expanded = audienceMenuExpanded,
                    onDismissRequest = { audienceMenuExpanded = false }
                ) {
                    PostAudience.entries.forEach { audience ->
                        DropdownMenuItem(
                            text = { Text("${audience.displayName} — ${audience.hint}") },
                            onClick = {
                                selectedAudience = audience
                                audienceMenuExpanded = false
                            }
                        )
                    }
                }
            }

            uncompressedQuota?.takeIf { isImagePost }?.let { quota ->
                val canChange = !isLoading && quota.remaining > 0
                // The whole row is the switch, so TalkBack reads its label.
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .toggleable(
                            value = uncompressed,
                            enabled = canChange,
                            role = Role.Switch,
                            onValueChange = { keepUncompressed = it }
                        )
                        .testTag("KeepUncompressedToggle"),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Keep uncompressed")
                        Text(
                            text = if (quota.remaining > 0) {
                                "${quota.used} of ${quota.limit} used. Location data is always removed."
                            } else {
                                "All ${quota.limit} used. Delete an uncompressed post to free one up."
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Switch(
                        checked = uncompressed,
                        onCheckedChange = null,
                        enabled = canChange
                    )
                }
            }

            // Let the author turn off commenting from the moment the post
            // goes up (issue #492), instead of only being able to lock it
            // afterward.
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .testTag("CommentsDisabledToggle"),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text("Turn off commenting")
                Switch(
                    checked = commentsDisabled,
                    onCheckedChange = { commentsDisabled = it }
                )
            }

            // Text customization (issue #318) in a collapsible group. On a text
            // post the caption *is* the post, so the controls start expanded
            // under "Text formatting"; on an image post they're a secondary
            // "Advanced options" that starts collapsed. Either way the user can
            // toggle it (issue #520).
            TextButton(
                onClick = { formattingExpanded = !formattingExpanded },
                modifier = Modifier
                    .fillMaxWidth()
                    .testTag("FormattingToggle")
            ) {
                Text(if (isImagePost) "Advanced options" else "Text formatting")
                Spacer(modifier = Modifier.weight(1f))
                Icon(
                    imageVector = if (formattingExpanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                    contentDescription = if (formattingExpanded) "Collapse" else "Expand"
                )
            }
            if (formattingExpanded) {
                StyleKeyDropdown(
                    label = "Font",
                    options = TextFormatting.fontOptions,
                    selected = captionFont,
                    onSelected = { captionFont = it }
                )
                // On an image post the background color never shows (the photo
                // fills the tile), so hide the control to avoid promising a
                // change that never appears (issue #421).
                if (!isImagePost) {
                    StyleKeyDropdown(
                        label = "Background",
                        options = TextFormatting.backgroundOptions,
                        selected = backgroundColor,
                        onSelected = { backgroundColor = it }
                    )
                }
            }

            // A live preview of how the caption will read on the post: the
            // styled tile for a text post, or the caption under the photo (or
            // its placeholder) for an image post, so the styling is visible
            // before a photo is even chosen (issue #520).
            Text("Preview", style = MaterialTheme.typography.labelMedium)
            if (isImagePost) {
                ImagePostPreview(
                    imageUri = selectedImageUri,
                    caption = previewCaption,
                    isPlaceholder = caption.isBlank(),
                    captionFont = captionFont
                )
            } else {
                CaptionPreview(
                    caption = previewCaption,
                    captionFont = captionFont,
                    backgroundColor = backgroundColor
                )
            }

            // While a post is submitting, keep the button in place and switch it
            // to a "Processing…" state rather than hiding it (issue #306).
            Button(
                onClick = submitPost@{
                    // Guard against a fast double-tap: the button now stays on
                    // screen while submitting (#306), so set the flag before
                    // launching and bail if a submission is already in flight.
                    if (isLoading) return@submitPost
                    isLoading = true
                    scope.launch {
                            try {
                                // Load session first so we can scope the S3 key to the authenticated user.
                                val session = keychainHelper.load(
                                    com.example.positiveonlysocial.data.model.UserSession::class.java,
                                    "positive-only-social.Positive-Only-Social",
                                    "userSessionToken"
                                )

                                if (session == null) {
                                    failureMessage = "User not logged in."
                                    showFailureAlert = true
                                    return@launch
                                }

                                if (session.userId.isEmpty()) {
                                    failureMessage = "Session is invalid. Please log in again."
                                    showFailureAlert = true
                                    return@launch
                                }

                                // Only an image post carries a photo (#520):
                                // photoUri is null for a text post, so the whole
                                // read/upload step is skipped and a text-only
                                // post is created (#307).
                                val uri = photoUri
                                var imageUrl: String? = null
                                var imageSha256: String? = null
                                val keepOriginal = uncompressed
                                if (uri != null) {
                                    // Reading the picked photo can throw (e.g. a
                                    // SecurityException on a lapsed picker grant),
                                    // not just return null — and that must not fall
                                    // through to the generic "post failed" message.
                                    val bytes = try {
                                        withContext(Dispatchers.IO) {
                                            context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                        }
                                    } catch (e: CancellationException) {
                                        throw e
                                    } catch (e: Exception) {
                                        android.util.Log.e("NewPostScreen", "Failed to read picked image $uri", e)
                                        null
                                    }

                                    if (bytes == null) {
                                        failureMessage = "Failed to read image data."
                                        showFailureAlert = true
                                        return@launch
                                    }

                                    // The upload failing must be distinguishable from
                                    // the backend call failing: both used to surface
                                    // the same generic message, which made issue #292
                                    // undiagnosable from the dialog alone. The backend
                                    // issues a presigned PUT URL for a key it scopes to
                                    // this user, so the app holds no AWS credentials
                                    // (issue #310).
                                    var uploadedImageUrl = "https://picsum.photos/id/237/400/400"
                                    if (!DependencyProvider.isUITesting) {
                                        val uploader = ImageUploader()
                                        val maxBytes = uncompressedQuota?.maxBytes ?: 0
                                        val original = try {
                                            uploader.originalJpeg(bytes, if (keepOriginal) maxBytes else Long.MAX_VALUE)
                                        } catch (e: CancellationException) {
                                            throw e
                                        } catch (e: Exception) {
                                            android.util.Log.w("NewPostScreen", "Could not prepare the original photo", e)
                                            null
                                        }
                                        // For a compressed post the original is only hashed, to
                                        // help a future re-upload; never lose a post over it.
                                        if (keepOriginal && (original == null || original.size > maxBytes)) {
                                            failureMessage = if (original == null) {
                                                "This photo can't be kept uncompressed. Turn off \u201cKeep uncompressed\u201d to share it."
                                            } else {
                                                "This photo is larger than ${maxBytes / (1024 * 1024)} MB. Turn off \u201cKeep uncompressed\u201d to share it."
                                            }
                                            showFailureAlert = true
                                            return@launch
                                        }
                                        imageSha256 = original?.let {
                                            withContext(Dispatchers.Default) { JpegMetadata.sha256(it) }
                                        }
                                        try {
                                            val uploadUrlResponse = api.createUploadUrl(token = session.sessionToken)
                                            val uploadUrlBody = uploadUrlResponse.body()
                                            if (!uploadUrlResponse.isSuccessful || uploadUrlBody == null) {
                                                android.util.Log.e("NewPostScreen", "create_upload_url rejected: HTTP ${uploadUrlResponse.code()} - ${uploadUrlResponse.message()}")
                                                failureMessage = "We couldn't upload your image. Please try again."
                                                showFailureAlert = true
                                                return@launch
                                            }
                                            if (keepOriginal && original != null) {
                                                uploader.uploadOriginal(original, uploadUrlBody.uploadUrl)
                                            } else {
                                                uploader.upload(bytes, uploadUrlBody.uploadUrl)
                                            }
                                            uploadedImageUrl = uploadUrlBody.imageUrl
                                        } catch (e: CancellationException) {
                                            throw e
                                        } catch (e: Exception) {
                                            android.util.Log.e("NewPostScreen", "Image upload to S3 failed", e)
                                            failureMessage = "We couldn't upload your image. Please try again."
                                            showFailureAlert = true
                                            return@launch
                                        }
                                    }
                                    imageUrl = uploadedImageUrl
                                }

                                val request = CreatePostRequest(
                                    imageUrl = imageUrl,
                                    caption = caption,
                                    audience = selectedAudience.value,
                                    captionFont = captionFont,
                                    backgroundColor = effectiveBackgroundColor,
                                    commentsDisabled = commentsDisabled,
                                    uncompressed = keepOriginal,
                                    imageSha256 = imageSha256
                                )
                                val response = api.makePost(
                                    token = session.sessionToken,
                                    request = request
                                )
                                 if (!response.isSuccessful) {
                                     // A non-2xx (e.g. final classifier rejection)
                                     // must not show a success dialog.
                                     android.util.Log.e("NewPostScreen", "make_post rejected: HTTP ${response.code()} - ${response.message()}")
                                     failureMessage = ApiErrors.messageFor(response, fallback = "Failed to share post. Please try again.")
                                    showFailureAlert = true
                                    return@launch
                                }
                                // Classification is asynchronous (issue #282):
                                // the backend accepts the post in a pending
                                // state and reviews it in the background, so
                                // say it's under review — the Home grid shows
                                // its progress and outcome. Older backends
                                // classified inline; their hidden response
                                // means the post was flagged but is appealable.
                                val body = response.body()
                                successMessage = if (body?.status == "pending" || body?.hiddenReason == "pending_classification") {
                                    body.message
                                        ?: "Your post is being reviewed and will be visible to others once it is approved."
                                } else if (body?.hidden == true) {
                                    body.message
                                        ?: "Your post did not pass automated review. It is hidden for now but you can appeal the decision."
                                } else {
                                    "Your post was shared successfully!"
                                }
                                showSuccessAlert = true

                             } catch (e: CancellationException) {
                                 throw e
                             } catch (e: Exception) {
                                 android.util.Log.e("NewPostScreen", "Post creation failed", e)
                                 failureMessage = ApiErrors.messageFor(e, fallback = "Failed to share post. Please try again.")
                                 showFailureAlert = true
                            } finally {
                                isLoading = false
                            }
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = !isLoading && canShare
                ) {
                    if (isLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.onPrimary
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text("Processing…")
                    } else {
                        Text("Share Post")
                    }
                }
        }
    }
}

/** A labeled dropdown for picking a curated style key (issue #318). */
@Composable
private fun StyleKeyDropdown(
    label: String,
    options: List<String>,
    selected: String,
    onSelected: (String) -> Unit
) {
    var expanded by remember { mutableStateOf(false) }
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(label, style = MaterialTheme.typography.labelMedium)
        Box {
            OutlinedButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) {
                Text(selected.replaceFirstChar { it.uppercase() })
            }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                options.forEach { option ->
                    DropdownMenuItem(
                        text = { Text(option.replaceFirstChar { it.uppercase() }) },
                        onClick = {
                            onSelected(option)
                            expanded = false
                        }
                    )
                }
            }
        }
    }
}

/**
 * An image post as the feed lays it out: the photo (or a placeholder that holds
 * its place until one is picked) with the caption underneath in the chosen font
 * (issues #450, #520). The media is the same width-derived 1:1 square the feed
 * crops every post to (FeedScreen), for both states, so the preview matches the
 * published post and doesn't jump when a photo is picked.
 */
@Composable
private fun ImagePostPreview(
    imageUri: Uri?,
    caption: String,
    isPlaceholder: Boolean,
    captionFont: String
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .testTag("ImagePostPreview"),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        if (imageUri != null) {
            AsyncImage(
                model = imageUri,
                contentDescription = null,
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(1f)
                    .clip(RoundedCornerShape(12.dp)),
                contentScale = ContentScale.Crop
            )
        } else {
            Surface(
                color = MaterialTheme.colorScheme.surfaceVariant,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(1f)
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text(
                        text = "Your photo will appear here",
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
        Text(
            text = caption,
            fontFamily = TextFormatting.fontFamily(captionFont),
            color = if (isPlaceholder) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface,
            style = MaterialTheme.typography.bodyMedium
        )
    }
}

/** A live preview of the caption with the chosen font + background (issue #318). */
@Composable
private fun CaptionPreview(caption: String, captionFont: String, backgroundColor: String) {
    val background = TextFormatting.backgroundColor(backgroundColor)
    val foreground = TextFormatting.foregroundColor(backgroundColor)
    Surface(
        color = background ?: MaterialTheme.colorScheme.primary,
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier
            .fillMaxWidth()
            .height(120.dp)
    ) {
        Box(contentAlignment = Alignment.Center, modifier = Modifier.padding(12.dp)) {
            Text(
                text = caption,
                fontFamily = TextFormatting.fontFamily(captionFont),
                color = foreground ?: Color.White,
                textAlign = TextAlign.Center
            )
        }
    }
}

@Preview(showBackground = true)
@Composable
fun NewPostScreenPreview() {
    NewPostScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper
    )
}
