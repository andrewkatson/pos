package com.example.positiveonlysocial.ui.main

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.GoogleSignInProvider
import com.example.positiveonlysocial.data.auth.GoogleSignInProviding
import com.example.positiveonlysocial.data.auth.PasskeyProvider
import com.example.positiveonlysocial.data.auth.PasskeyProviding
import com.example.positiveonlysocial.data.model.Passkey
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.models.viewmodels.PasskeysViewModel
import com.example.positiveonlysocial.models.viewmodels.PasskeysViewModelFactory
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme
import com.example.positiveonlysocial.util.parseBackendDate
import java.text.DateFormat

/** "Added Jan 2, 2027 · Last used Jan 5, 2027". A time that can't be read is left out. */
internal fun passkeyDetails(passkey: Passkey): String {
    fun day(time: String?) = time?.let(::parseBackendDate)?.let { DateFormat.getDateInstance().format(it) }
    return listOfNotNull(
        day(passkey.creationTime)?.let { "Added $it" },
        day(passkey.lastUsedTime)?.let { "Last used $it" },
    ).joinToString(" · ")
}

/** Settings → Passkeys (issue #694): see, add and remove the account's passkeys. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PasskeysScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    passkeyProvider: PasskeyProviding = remember { PasskeyProvider() },
    googleSignIn: GoogleSignInProviding = remember { GoogleSignInProvider() },
) {
    PositiveOnlySocialTheme {
        val viewModel: PasskeysViewModel = viewModel(factory = PasskeysViewModelFactory(api, keychainHelper))
        val list by viewModel.list.collectAsState()
        val loadFailed by viewModel.loadFailed.collectAsState()
        val isBusy by viewModel.isBusy.collectAsState()
        val isAdding by viewModel.isAdding.collectAsState()
        val errorMessage by viewModel.errorMessage.collectAsState()
        val statusMessage by viewModel.statusMessage.collectAsState()
        var passkeyToRemove by remember { mutableStateOf<Passkey?>(null) }

        LaunchedEffect(Unit) { viewModel.load() }

        errorMessage?.let { message ->
            AlertDialog(
                onDismissRequest = { viewModel.clearError() },
                title = { Text("Error") },
                text = { Text(message) },
                confirmButton = { Button(onClick = { viewModel.clearError() }) { Text("OK") } }
            )
        }
        passkeyToRemove?.let { passkey ->
            AlertDialog(
                onDismissRequest = { passkeyToRemove = null },
                title = { Text("Remove Passkey?") },
                text = { Text("You won't be able to sign in with \"${passkey.name}\" any more.") },
                confirmButton = {
                    Button(
                        onClick = {
                            passkeyToRemove = null
                            viewModel.remove(passkey)
                        },
                        modifier = Modifier.testTag("ConfirmRemovePasskeyButton")
                    ) { Text("Remove") }
                },
                dismissButton = { TextButton(onClick = { passkeyToRemove = null }) { Text("Cancel") } }
            )
        }
        if (isAdding) {
            AddPasskeyDialog(
                viewModel = viewModel,
                hasPassword = list?.hasPassword == true,
                needsCode = list?.totpEnabled == true,
                isBusy = isBusy,
                passkeyProvider = passkeyProvider,
                googleSignIn = googleSignIn,
            )
        }

        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text("Passkeys") },
                    navigationIcon = {
                        IconButton(onClick = { navController.popBackStack() }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                        }
                    }
                )
            }
        ) { padding ->
            LazyColumn(
                modifier = Modifier.fillMaxSize().padding(padding),
                contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                item {
                    Text(
                        "Sign in with your face, fingerprint or screen lock instead of a password. " +
                            "No two-factor code needed."
                    )
                }
                statusMessage?.let { item { Text(it, modifier = Modifier.announced().testTag("PasskeyStatusText")) } }
                val passkeys = list?.passkeys.orEmpty()
                if (list == null && loadFailed) {
                    item {
                        Text("Your passkeys couldn't be loaded.")
                        Button(onClick = { viewModel.load() }, modifier = Modifier.testTag("ReloadPasskeysButton")) {
                            Text("Try Again")
                        }
                    }
                } else if (passkeys.isEmpty()) {
                    item { Text(if (list == null) "Loading…" else "You don't have any passkeys yet.") }
                }
                items(passkeys, key = { it.passkeyId }) { passkey ->
                    Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(passkey.name)
                            Text(
                                passkeyDetails(passkey),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        TextButton(
                            onClick = { passkeyToRemove = passkey },
                            enabled = !isBusy,
                            modifier = Modifier.semantics { contentDescription = "Remove ${passkey.name}" }
                        ) { Text("Remove", color = MaterialTheme.colorScheme.error) }
                    }
                    HorizontalDivider()
                }
                if (list != null) {
                    item {
                        if (passkeyProvider.isSupported) {
                            Button(
                                onClick = { viewModel.startAdding() },
                                modifier = Modifier.testTag("AddPasskeyButton")
                            ) { Text("Add a Passkey") }
                        } else {
                            Text("Creating a passkey needs Android 9 or newer.")
                        }
                    }
                }
            }
        }
    }
}

/** Has a screen reader read the text out when it appears or changes. */
private fun Modifier.announced() = semantics { liveRegion = LiveRegionMode.Polite }

@Composable
private fun AddPasskeyDialog(
    viewModel: PasskeysViewModel,
    hasPassword: Boolean,
    needsCode: Boolean,
    isBusy: Boolean,
    passkeyProvider: PasskeyProviding,
    googleSignIn: GoogleSignInProviding,
) {
    val approval by viewModel.approval.collectAsState()
    val errorMessage by viewModel.addErrorMessage.collectAsState()
    val context = LocalContext.current
    var name by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var useRecoveryCode by remember { mutableStateOf(false) }

    val isApproved = approval != null
    // A code works once, so a fresh confirmation needs a fresh one.
    LaunchedEffect(isApproved) { if (!isApproved) code = "" }
    val hasCode = !needsCode || PasskeysViewModel.isCodeValid(code, useRecoveryCode)

    fun submit() = viewModel.add(
        name = name,
        password = password.takeIf { hasPassword },
        // A Google-only account has no password; it signs in with Google again
        // to prove it's the owner asking.
        googleIdToken = if (hasPassword) null else ({ nonce -> googleSignIn.signIn(context, nonce) }),
        code = code,
        isRecoveryCode = useRecoveryCode,
        createPasskey = { passkeyProvider.create(context, it) },
    )

    AlertDialog(
        properties = DialogProperties(dismissOnBackPress = !isBusy, dismissOnClickOutside = false),
        onDismissRequest = { viewModel.stopAdding() },
        title = { Text("Add a Passkey") },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text(
                    if (isApproved) "Your device will ask where to save the passkey."
                    else "First, confirm it's you. Your device will then ask where to save the passkey."
                )
                errorMessage?.let {
                    Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.announced().testTag("AddPasskeyError"))
                }
                TextField(
                    value = name,
                    onValueChange = { name = it.take(PasskeysViewModel.MAX_NAME_LENGTH) },
                    label = { Text("Name (optional)") },
                    placeholder = { Text("My phone") },
                    singleLine = true,
                    enabled = !isBusy,
                    modifier = Modifier.testTag("PasskeyNameField")
                )
                if (!isApproved && hasPassword) {
                    TextField(
                        value = password,
                        onValueChange = { password = it },
                        label = { Text("Current password") },
                        singleLine = true,
                        enabled = !isBusy,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        modifier = Modifier.testTag("PasskeyPasswordField")
                    )
                }
                if (!isApproved && needsCode) {
                    TextField(
                        value = code,
                        onValueChange = { code = it },
                        label = { Text(if (useRecoveryCode) "Recovery code" else "Authenticator code") },
                        singleLine = true,
                        enabled = !isBusy,
                        keyboardOptions = KeyboardOptions(
                            keyboardType = if (useRecoveryCode) KeyboardType.Ascii else KeyboardType.NumberPassword
                        ),
                        modifier = Modifier.testTag("PasskeyCodeField")
                    )
                    TextButton(
                        onClick = {
                            useRecoveryCode = !useRecoveryCode
                            code = ""
                        },
                        enabled = !isBusy
                    ) {
                        Text(if (useRecoveryCode) "Use an authenticator code instead" else "Use a recovery code instead")
                    }
                }
                if (!isApproved && !hasPassword && !googleSignIn.isConfigured) {
                    Text("Google sign-in isn't available right now.")
                }
            }
        },
        confirmButton = {
            if (isApproved || hasPassword || googleSignIn.isConfigured) {
                Button(
                    onClick = { submit() },
                    enabled = !isBusy && (isApproved || (hasCode && (!hasPassword || password.isNotEmpty()))),
                    modifier = Modifier.testTag("ConfirmAddPasskeyButton")
                ) {
                    Text(
                        when {
                            isApproved -> "Try Again"
                            hasPassword -> "Continue"
                            else -> "Confirm with Google"
                        }
                    )
                }
            }
        },
        dismissButton = {
            TextButton(onClick = { viewModel.stopAdding() }, enabled = !isBusy) { Text("Cancel") }
        }
    )
}

@Preview(showBackground = true)
@Composable
fun PasskeysScreenPreview() {
    PasskeysScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper
    )
}
