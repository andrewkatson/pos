//
//  NotificationSettingsViewModel.swift
//  Vibes
//
//  Loads the signed-in user's per-type push toggles and saves changes to them
//  (issues #342/#343). Reached from Settings.
//

import Foundation
import Combine

@MainActor
final class NotificationSettingsViewModel: ObservableObject {
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let keychainService = GVOAppConstants.keychainService

    @Published var preferences: [NotificationPreference] = []
    @Published var isLoading = false
    /// Loads overlap when the screen reappears before a cancelled one unwinds,
    /// so `isLoading` stays true until the last of them ends.
    private var activeLoads = 0 {
        didSet { isLoading = activeLoads > 0 }
    }
    @Published var errorMessage: String?
    /// Types with a save in flight: the view disables their toggle, and
    /// `update` ignores a re-toggle while present, so concurrent saves for one
    /// type can't race.
    @Published var savingTypes: Set<String> = []
    /// Saves not yet finished, shared by every instance because a save outlives
    /// its screen: the user can leave and reopen it while one is in flight.
    private static var pendingSaves: [UUID: Task<Void, Never>] = [:]

    init(api: Networking, keychainHelper: KeychainHelperProtocol, account: String = "userSessionToken") {
        self.api = api
        self.keychainHelper = keychainHelper
        self.account = account
    }

    private func loadSession() throws -> UserSession? {
        try keychainHelper.load(UserSession.self, from: keychainService, account: account)
    }

    /// Loads the toggles, one per push type the backend reports. Waits for any
    /// outstanding save first, so a reopened screen can't show (or race) a value
    /// that is about to change.
    func load() async {
        activeLoads += 1
        errorMessage = nil
        defer { activeLoads -= 1 }
        for save in Self.pendingSaves.values { await save.value }
        do {
            guard let session = try loadSession() else {
                NSLog("%@", "No active session found — cannot load notification preferences")
                return
            }
            let data = try await api.getNotificationPreferences(sessionManagementToken: session.sessionToken)
            preferences = try JSONDecoder().decode(NotificationPreferencesResponse.self, from: data).preferences ?? []
        } catch {
            if error.isCancellation {
                NSLog("%@", "Notification preferences load cancelled")
            } else {
                NSLog("%@", "Error loading notification preferences: \(error)")
                errorMessage = error.userFacingMessage
            }
        }
    }

    /// Turns one push type on or off. Optimistic: the toggle flips immediately
    /// and reverts (with an error) if the save fails. Returns the save, or nil
    /// when it is ignored: one is already in flight for this type, or the list
    /// is reloading and the response would overwrite the change.
    @discardableResult
    func update(_ pref: NotificationPreference, enabled: Bool) -> Task<Void, Never>? {
        guard !isLoading, !savingTypes.contains(pref.type) else { return nil }
        errorMessage = nil
        setLocal(type: pref.type, enabled: enabled)
        savingTypes.insert(pref.type)
        let saveID = UUID()
        let save = Task {
            defer {
                savingTypes.remove(pref.type)
                Self.pendingSaves[saveID] = nil
            }
            do {
                guard let session = try loadSession() else {
                    setLocal(type: pref.type, enabled: pref.enabled)
                    errorMessage = "You must be logged in to change notification settings."
                    return
                }
                _ = try await api.setNotificationPreference(
                    sessionManagementToken: session.sessionToken,
                    notificationType: pref.type, enabled: enabled)
            } catch {
                NSLog("%@", "Error updating notification preference: \(error)")
                setLocal(type: pref.type, enabled: pref.enabled)
                errorMessage = "Could not update notification settings: \(error.userFacingMessage)"
            }
        }
        Self.pendingSaves[saveID] = save
        return save
    }

    private func setLocal(type: String, enabled: Bool) {
        preferences = preferences.map {
            $0.type == type
                ? NotificationPreference(type: $0.type, label: $0.label, enabled: enabled, parent: $0.parent)
                : $0
        }
    }
}
