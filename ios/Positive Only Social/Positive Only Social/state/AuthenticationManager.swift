//
//  AuthenticationManager.swift
//  Vibes
//
//  Created by Andrew Katson on 10/8/25.
//

import Foundation
import Combine

@MainActor
final class AuthenticationManager: ObservableObject {
    @Published var isLoggedIn: Bool = false
    
    // This is the new source of truth for the session data
    @Published var session: UserSession?

    /// Whether the signed-in user still has to accept the policies (terms and privacy) before
    /// using the app (issue #620). Drives the re-accept alert.
    ///
    /// Every launch that restores a session, and every fresh login, starts a
    /// check (`isCheckingPrivacyPolicyAcceptance`): `checkPrivacyPolicyAcceptance`
    /// asks the backend which version the user last accepted, and this only
    /// turns true when that is missing or older than the version this build
    /// bundles — or when the check fails, since asking is the safe answer.
    /// Accepting records the bundled version on the backend.
    @Published private(set) var needsPrivacyPolicyAcceptance: Bool = false

    /// True from a login (or a restored session) until the backend has said
    /// whether the user still has to accept the privacy policy (issue #620).
    @Published private(set) var isCheckingPrivacyPolicyAcceptance: Bool = false

    /// True from `logout()` until the session is actually cleared. The privacy
    /// flags above drop first, so anything waiting on them alone (the opening
    /// tutorial, #589) would flash up over the app the user is leaving.
    @Published private(set) var isLoggingOut: Bool = false

    /// Bumped by every login and logout, so a check still in flight for an
    /// earlier session can't settle the next one.
    private var privacyPolicyCheckGeneration = 0
    
    // Unique identifiers for Keychain
    private let keychainService = GVOAppConstants.keychainService
    private var sessionAccount: String {
        let base = "userSessionToken"
        guard isUITesting(), let testName = ProcessInfo.processInfo.environment["test-name"] else {
            return base
        }
        return base + "-" + testName
    }
    
    private let keychainHelper: KeychainHelperProtocol

    // The notification center used to observe app-wide events such as
    // account bans. Injectable so tests can isolate it from the shared
    // `.default` center and avoid cross-test contamination.
    private let notificationCenter: NotificationCenter

    // A private lock to ensure thread-safe access to the keychain.
    private let lock = NSLock()
    
    private var cancellables = Set<AnyCancellable>()
    
    private(set) var logoutCallCount = 0
    
    // Keep a default init
    convenience init() {
        // By default, do not try to auto-login
        // since UI and app runs will know they are not unit tests
        // and pass true to shouldAutoLogin
        self.init(shouldAutoLogin: false, keychainHelper: KeychainHelper())
    }
    
    init(shouldAutoLogin: Bool, keychainHelper: KeychainHelperProtocol, notificationCenter: NotificationCenter = .default) {
        self.keychainHelper = keychainHelper
        self.notificationCenter = notificationCenter

        // Check for a session token when the app starts
        if shouldAutoLogin {
            checkInitialState()
        } else {
            self.session = nil
            self.isLoggedIn = false
        }
        
        // A banned account has its sessions revoked server-side; when the API
        // layer sees the account_banned rejection, drop the local session so
        // the user lands back on the welcome screen.
        notificationCenter.publisher(for: .accountBanned)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.logout() }
            .store(in: &cancellables)

        // An unverified email blocks every authenticated endpoint, so a
        // session that hits email_not_verified is useless — drop it too.
        notificationCenter.publisher(for: .emailNotVerified)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.logout() }
            .store(in: &cancellables)

        // Signed out from another device (issue #699). A late answer for a
        // session that has since been replaced must not end the new one.
        notificationCenter.publisher(for: .sessionEnded)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] notification in
                guard let self, let token = notification.object as? String,
                      token == self.session?.sessionToken, !self.isLoggingOut else { return }
                // At once, not in a Task like logout(): a login could get in
                // before that ran and be cleared instead.
                self.beginLogout()
                self.clearSession()
            }
            .store(in: &cancellables)
    }
    
    private func checkInitialState() {
        do {
            // Try to load the *entire* session object
            if let loadedSession = try keychainHelper.load(UserSession.self, from: keychainService, account: sessionAccount) {
                // We're logged in, and we have the user data
                self.session = loadedSession
                self.isLoggedIn = true
                // Opening the app with a saved session checks again (#620).
                startPrivacyPolicyCheck()
            } else {
                // No session object found
                self.session = nil
                self.isLoggedIn = false
            }
        } catch {
            self.session = nil
            self.isLoggedIn = false
        }
    }
    
    /// Call this after your API login call succeeds. To change the details of
    /// the session in use, call `updateSession` instead.
    func login(with sessionData: UserSession) {
        
        // --- Acquire lock for thread-safety ---
        lock.lock()
        // --- Ensure lock is released on exit, even if an error is thrown ---
        defer { lock.unlock() }
        
        do {
            // Save the *entire* session object to the Keychain
            try keychainHelper.save(sessionData, for: keychainService, account: sessionAccount)

            // Signing in, or remember-me auto-login, checks the privacy policy
            // acceptance afresh (#620).
            startPrivacyPolicyCheck()

            if let old = session?.sessionToken, old != sessionData.sessionToken {
                SavedAudience.endSession(old)
            }

            // Publish the new session and state
            self.session = sessionData
            self.isLoggedIn = true
            
        } catch {
            NSLog("%@", "Failed to save session: \(error)")
            // Handle error (e.g., show an alert)
        }
    }
    
    /// Exchanges the "Remember Me" tokens for a new session and cookie token.
    /// The backend only does that along with the session token they belong to, so
    /// the saved session is needed too.
    static func refresh(_ savedSession: UserSession?, seriesId: String, cookieToken: String,
                        api: Networking) async throws -> (session: UserSession, cookieToken: String?) {
        guard let savedSession else {
            throw NSError(domain: "AutoLoginError", code: 0, userInfo: [NSLocalizedDescriptionKey: "No existing session found for remember-me refresh."])
        }
        guard !savedSession.userId.isEmpty else {
            throw NSError(domain: "AutoLoginError", code: 0, userInfo: [NSLocalizedDescriptionKey: "Stored session has no valid user ID. Please log in again."])
        }
        let responseData = try await api.loginUserWithRememberMe(
            sessionManagementToken: savedSession.sessionToken,
            seriesIdentifier: seriesId,
            loginCookieToken: cookieToken,
            ip: "127.0.0.1"
        )
        let loginDetails = try JSONDecoder().decode(LoginResponseFields.self, from: responseData)
        let session = UserSession(sessionToken: loginDetails.sessionManagementToken, username: savedSession.username, userId: savedSession.userId, isIdentityVerified: savedSession.isIdentityVerified)
        return (session, loginDetails.loginCookieToken)
    }

    /// Replaces the details of the session in use after a request made with it
    /// changed them (a rename, identity verification). Returns false, changing
    /// nothing, if that session has ended or been replaced since: a late answer
    /// must not bring it back (issue #699). Keeps the privacy policy answer, so
    /// nobody is asked again mid-session (#620).
    func updateSession(_ updated: UserSession) throws -> Bool {
        guard session?.sessionToken == updated.sessionToken else { return false }
        lock.lock()
        defer { lock.unlock() }
        try keychainHelper.save(updated, for: keychainService, account: sessionAccount)
        session = updated
        return true
    }

    /// Whether a version on record covers the one this build shows. Versions
    /// are `YYYY-MM-DD` dates, so they compare as strings; someone who accepted
    /// a newer copy on a more up-to-date client isn't asked about this one.
    static func isPolicyVersionCurrent(_ acceptedVersion: String?,
                                       bundledVersion: String = GVOAppConstants.policyVersion) -> Bool {
        guard let acceptedVersion else { return false }
        return acceptedVersion >= bundledVersion
    }

    private func startPrivacyPolicyCheck() {
        privacyPolicyCheckGeneration += 1
        needsPrivacyPolicyAcceptance = false
        isCheckingPrivacyPolicyAcceptance = true
    }

    /// Asks the backend which privacy policy version the signed-in user last
    /// accepted (GET /me/) and settles the pending check (#620): the alert only
    /// comes up when that is missing or older than `GVOAppConstants.policyVersion`,
    /// or when the request fails. Does nothing when no check is pending.
    ///
    /// The same response also catches the stored username up with a rename
    /// made on another device (`syncUsername`).
    func checkPrivacyPolicyAcceptance(api: Networking) async {
        guard isCheckingPrivacyPolicyAcceptance, let requested = session else { return }
        let generation = privacyPolicyCheckGeneration
        var acceptedVersion: String?
        do {
            let data = try await api.getCurrentUser(sessionManagementToken: requested.sessionToken)
            let fields = try JSONDecoder().decode(CurrentUserFields.self, from: data)
            syncUsername(requested: requested, fields: fields)
            acceptedVersion = fields.policiesAcceptedVersion
        } catch {
            acceptedVersion = nil
        }
        guard generation == privacyPolicyCheckGeneration, isCheckingPrivacyPolicyAcceptance else { return }
        isCheckingPrivacyPolicyAcceptance = false
        needsPrivacyPolicyAcceptance = !Self.isPolicyVersionCurrent(acceptedVersion)
    }

    /// Catches the stored session up with the username GET /me/ reports, when
    /// the account was renamed on another device (issue #594). Every "is this
    /// me?" check compares against the stored name, so without this a stale
    /// name outlives app restarts and your own new posts lose their owner
    /// controls.
    ///
    /// `requested` is the session the request was made with. Nothing changes if
    /// the session has since been replaced (logout, another login) or renamed
    /// here (a newer local rename wins over this older response). Returns
    /// whether the session was updated.
    @discardableResult
    func syncUsername(requested: UserSession, fields: CurrentUserFields) -> Bool {
        let serverUsername = fields.username
        guard !serverUsername.isEmpty, serverUsername != requested.username,
              session == requested else { return false }
        let renamed = UserSession(sessionToken: requested.sessionToken,
                                  username: serverUsername,
                                  userId: requested.userId,
                                  isIdentityVerified: requested.isIdentityVerified)
        lock.lock()
        do {
            try keychainHelper.save(renamed, for: keychainService, account: sessionAccount)
        } catch {
            lock.unlock()
            // Leave the old name in place; the next launch tries again.
            NSLog("%@", "Could not save the synced username: \(error)")
            return false
        }
        lock.unlock()
        session = renamed
        var userInfo: [String: Any] = [:]
        if let formerUsername = fields.formerUsername,
           let heldUntil = SettingsViewModel.parseChangeTime(fields.formerUsernameHeldUntil) {
            userInfo["formerUsername"] = formerUsername
            userInfo["formerUsernameHeldUntil"] = heldUntil
        }
        notificationCenter.post(name: .usernameChanged, object: serverUsername, userInfo: userInfo)
        return true
    }

    /// Records, for this session, that the signed-in user accepted the privacy
    /// policy (#620). Also used right after the Google consent dialog, whose
    /// sign-up the backend already records.
    func acceptPrivacyPolicy() {
        isCheckingPrivacyPolicyAcceptance = false
        needsPrivacyPolicyAcceptance = false
    }

    /// The user tapped Accept on the re-accept alert: let them in at once (the
    /// alert closes synchronously) and record the bundled version on the
    /// backend. Recording is best-effort, like logout — if it fails they are
    /// simply asked again next time. Returns the recording task for tests.
    @discardableResult
    func acceptPrivacyPolicy(recordingWith api: Networking) -> Task<Void, Never> {
        let token = session?.sessionToken
        acceptPrivacyPolicy()
        return Task {
            guard let token else { return }
            _ = try? await api.acceptPolicies(sessionManagementToken: token,
                                              policyVersion: GVOAppConstants.policyVersion)
        }
    }

    func logout() {
        beginLogout()
        Task { clearSession() }
    }

    /// Logs out of the session a finished request was made with. Does nothing if
    /// the user has signed in again since: an ended session clears itself while a
    /// logout is pending (issue #699), which must not then take the new one.
    /// Clears at once, not in a Task, so no login can get in after the check.
    func logout(endingSession sessionToken: String) {
        if let current = session?.sessionToken, current != sessionToken { return }
        beginLogout()
        clearSession()
    }

    private func beginLogout() {
        logoutCallCount += 1
        isLoggingOut = true
        if let token = session?.sessionToken { SavedAudience.endSession(token) }

        // Drop the prompt synchronously rather than in the Task below: logging
        // out is also how the user declines the policy, and the alert must not
        // re-present itself in the moment before the session is cleared.
        privacyPolicyCheckGeneration += 1
        isCheckingPrivacyPolicyAcceptance = false
        needsPrivacyPolicyAcceptance = false
    }

    private func clearSession() {
        // Delete the *entire* session object
        try? keychainHelper.delete(service: keychainService, account: sessionAccount)

        // Clear the published properties
        self.session = nil
        self.isLoggedIn = false
        self.isLoggingOut = false
    }
}
