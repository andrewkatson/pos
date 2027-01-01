package com.example.positiveonlysocial.ui.main

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.SignedInDevice
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.models.viewmodels.SignedInDevicesViewModel
import com.example.positiveonlysocial.models.viewmodels.SignedInDevicesViewModelFactory
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme
import com.example.positiveonlysocial.util.RelativeTime
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Date

/**
 * Lists where the account is signed in, with a button to sign each other
 * device out (issue #699). Reached from Settings.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SignedInDevicesScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    PositiveOnlySocialTheme {
        val viewModel: SignedInDevicesViewModel = viewModel(
            factory = SignedInDevicesViewModelFactory(api, keychainHelper)
        )

        val devices by viewModel.devices.collectAsState()
        val isLoading by viewModel.isLoading.collectAsState()
        val errorMessage by viewModel.errorMessage.collectAsState()
        val signingOut by viewModel.signingOut.collectAsState()
        val isSigningOutOthers by viewModel.isSigningOutOthers.collectAsState()
        var confirmingOthers by remember { mutableStateOf(false) }

        LaunchedEffect(Unit) { viewModel.load() }

        if (errorMessage != null) {
            AlertDialog(
                onDismissRequest = { viewModel.clearError() },
                title = { Text("Error") },
                text = { Text(errorMessage ?: "Unknown error") },
                confirmButton = { Button(onClick = { viewModel.clearError() }) { Text("OK") } }
            )
        }

        if (confirmingOthers) {
            AlertDialog(
                onDismissRequest = { confirmingOthers = false },
                title = { Text("Sign out all other devices?") },
                text = { Text("Everywhere except this device will need to log in again.") },
                confirmButton = {
                    Button(onClick = {
                        confirmingOthers = false
                        viewModel.signOutOthers()
                    }) { Text("Sign Out") }
                },
                dismissButton = { TextButton(onClick = { confirmingOthers = false }) { Text("Cancel") } }
            )
        }

        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text("Signed-In Devices") },
                    navigationIcon = {
                        IconButton(onClick = { navController.popBackStack() }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                        }
                    }
                )
            }
        ) { padding ->
            LazyColumn(modifier = Modifier.fillMaxSize().padding(padding)) {
                if (isLoading && devices.isEmpty()) {
                    item {
                        Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator()
                        }
                    }
                }
                items(devices, key = { it.deviceIdentifier }) { device ->
                    val details = deviceDetails(device)
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(16.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(device.deviceName)
                            if (details.isNotEmpty()) {
                                Text(
                                    details,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                        Spacer(Modifier.width(8.dp))
                        if (device.isCurrent) {
                            Text(
                                "This device",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        } else {
                            Button(
                                onClick = { viewModel.signOut(device.deviceIdentifier) },
                                enabled = !isSigningOutOthers && device.deviceIdentifier !in signingOut,
                                modifier = Modifier
                                    .testTag("signOutDeviceButton")
                                    .semantics { contentDescription = "Sign out ${device.deviceName}" }
                            ) {
                                Text("Sign Out")
                            }
                        }
                    }
                    HorizontalDivider()
                }
                if (devices.any { !it.isCurrent }) {
                    item {
                        TextButton(
                            onClick = { confirmingOthers = true },
                            enabled = !isSigningOutOthers,
                            colors = ButtonDefaults.textButtonColors(
                                contentColor = MaterialTheme.colorScheme.error
                            ),
                            modifier = Modifier.padding(8.dp).testTag("signOutOtherDevicesButton")
                        ) {
                            Text("Sign Out All Other Devices")
                        }
                    }
                }
            }
        }
    }
}

/**
 * "Last active 3 hr ago · Signed in March 3, 2027 · 203.0.113.7", leaving out
 * whatever isn't known.
 */
internal fun deviceDetails(device: SignedInDevice, now: Instant = Instant.now()): String {
    fun parse(iso: String?): Instant? = try {
        iso?.let(Instant::parse)
    } catch (e: Exception) {
        null
    }
    return listOfNotNull(
        parse(device.lastActiveTime)?.let {
            "Last active ${RelativeTime.format(Date.from(it), Date.from(now))} ago"
        },
        parse(device.loginTime)?.let {
            "Signed in " + DateTimeFormatter.ofLocalizedDate(FormatStyle.LONG)
                .withZone(ZoneId.systemDefault()).format(it)
        },
        device.ip
    ).joinToString(" · ")
}

@Preview(showBackground = true)
@Composable
fun SignedInDevicesScreenPreview() {
    SignedInDevicesScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper
    )
}
