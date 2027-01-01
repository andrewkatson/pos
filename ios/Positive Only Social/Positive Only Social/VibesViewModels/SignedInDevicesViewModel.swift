//
//  SignedInDevicesViewModel.swift
//  Vibes
//
//  Loads where the account is signed in and signs other devices out
//  (issue #699). Reached from Settings.
//

import Foundation
import Combine

@MainActor
final class SignedInDevicesViewModel: ObservableObject {
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let keychainService = GVOAppConstants.keychainService

    @Published var devices: [SignedInDevice] = []
    @Published var isLoading = false
    @Published var errorMessage: String?
    /// The devices with a sign-out in flight, so each row's button can be
    /// disabled independently (several may overlap).
    @Published var signingOut: Set<String> = []
    @Published var isSigningOutOthers = false

    var hasOtherDevices: Bool { devices.contains { !$0.isCurrent } }

    init(api: Networking, keychainHelper: KeychainHelperProtocol, account: String = "userSessionToken") {
        self.api = api
        self.keychainHelper = keychainHelper
        self.account = account
    }

    private func loadSession() throws -> UserSession? {
        try keychainHelper.load(UserSession.self, from: keychainService, account: account)
    }

    /// Loads (or reloads) the list of devices.
    func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            guard let session = try loadSession() else {
                NSLog("%@", "No active session found — cannot load signed-in devices")
                return
            }
            let data = try await api.getSignedInDevices(sessionManagementToken: session.sessionToken)
            devices = try JSONDecoder().decode(SignedInDevicesResponse.self, from: data).devices
        } catch {
            if error.isCancellation {
                NSLog("%@", "Signed-in devices load cancelled")
            } else {
                NSLog("%@", "Error loading signed-in devices: \(error)")
                errorMessage = error.userFacingMessage
            }
        }
    }

    /// Signs one other device out and removes it from the list.
    func signOut(_ device: SignedInDevice) async {
        signingOut.insert(device.id)
        defer { signingOut.remove(device.id) }
        await perform { token in
            _ = try await self.api.signOutDevice(sessionManagementToken: token, deviceIdentifier: device.id)
            self.devices.removeAll { $0.id == device.id }
        }
    }

    /// Signs out every device except this one.
    func signOutOthers() async {
        isSigningOutOthers = true
        defer { isSigningOutOthers = false }
        await perform { token in
            _ = try await self.api.signOutOtherDevices(sessionManagementToken: token)
            self.devices.removeAll { !$0.isCurrent }
        }
    }

    private func perform(_ action: (String) async throws -> Void) async {
        errorMessage = nil
        do {
            guard let session = try loadSession() else {
                errorMessage = "You must be logged in to sign out a device."
                return
            }
            try await action(session.sessionToken)
        } catch {
            NSLog("%@", "Error signing out a device: \(error)")
            errorMessage = error.userFacingMessage
        }
    }
}
