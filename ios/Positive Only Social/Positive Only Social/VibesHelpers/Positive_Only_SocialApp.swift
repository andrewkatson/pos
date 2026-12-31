//
//  Positive_Only_SocialApp.swift
//  Vibes
//
//  Created by Andrew Katson on 8/29/25.
//

import SwiftUI
import UIKit

/// Receives the APNs callbacks SwiftUI's `App` can't, forwarding them to
/// `PushNotifications` (issues #342/#343). Registered via the adaptor below.
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        // Become the notification-center delegate at launch so a tap that
        // cold-starts the app still routes to the rejected post.
        PushNotifications.shared.configure()
        return true
    }

    func application(_ application: UIApplication,
                     didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        PushNotifications.shared.handleDeviceToken(deviceToken)
    }

    func application(_ application: UIApplication,
                     didFailToRegisterForRemoteNotificationsWithError error: Error) {
        // Best-effort: without a token the user just relies on in-app
        // reconciliation (#282). No user-facing error.
    }
}

@main
struct Positive_Only_SocialApp: App {
    // The API client and auth manager are created once and shared.
    @StateObject private var authManager = AuthenticationManager()
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    private let api: Networking = Config.api
    private let keychainHelper: KeychainHelperProtocol = KeychainHelper()

    init() {
        let isUnitTesting = isUnitTesting()

        // Avoid capturing `self` inside StateObject's autoclosure by preparing dependencies first
        let helper: KeychainHelperProtocol = KeychainHelper()
        let manager: AuthenticationManager
        if isUnitTesting {
            // For Unit Tests: Initialize without auto-login
            manager = AuthenticationManager(shouldAutoLogin: false, keychainHelper: helper)
        } else {
            // For Normal Runs AND UI Tests: Let it auto-login normally
            manager = AuthenticationManager(shouldAutoLogin: true, keychainHelper: helper)
        }

        _authManager = StateObject(wrappedValue: manager)
    }
    
    // The terms, opened from the re-accept alert (issue #632). SwiftUI clears
    // `showingUpdatedTerms` as the sheet starts closing, too early to present
    // the alert again, so `isReadingUpdatedTerms` holds the alert back until
    // the sheet has gone.
    @State private var showingUpdatedTerms = false
    @State private var isReadingUpdatedTerms = false

    var body: some Scene {
        WindowGroup {
            // If logged in, show HomeView. Otherwise, show WelcomeView.
            Group {
                if authManager.isLoggedIn {
                    HomeView(api: api, keychainHelper: keychainHelper)
                        .environmentObject(authManager) // Make the manager available to all subviews
                        // Ask the backend whether this member has already
                        // accepted the current privacy policy (issue #620);
                        // re-runs for every new session.
                        .task(id: authManager.session?.sessionToken) {
                            // A session that ended with the terms sheet open
                            // must not leave the next one's alert held back.
                            isReadingUpdatedTerms = false
                            showingUpdatedTerms = false
                            await authManager.checkPrivacyPolicyAcceptance(api: api)
                        }
                        // Re-accept the terms and privacy policy on opening the
                        // app (issues #620/#632) unless the current version is
                        // already on record. There is no way
                        // to dismiss it without choosing: the setter ignores
                        // SwiftUI's dismissal, and each button clears the flag
                        // itself.
                        .alert(GVOAppConstants.policiesUpdatedTitle, isPresented: Binding(
                            get: { authManager.needsPrivacyPolicyAcceptance && !isReadingUpdatedTerms },
                            set: { _ in }
                        )) {
                            Button("Accept") {
                                authManager.acceptPrivacyPolicy(recordingWith: api)
                            }
                            .accessibilityIdentifier("AcceptPrivacyPolicyButton")
                            // The terms are too long for the alert. Their sheet
                            // covers the app in its place, and the alert comes
                            // back once the sheet has closed.
                            Button("Read Terms of Service") {
                                isReadingUpdatedTerms = true
                                showingUpdatedTerms = true
                            }
                            .accessibilityIdentifier("ReacceptTermsButton")
                            Button("Log Out", role: .cancel) {
                                declinePrivacyPolicy()
                            }
                            .accessibilityIdentifier("DeclinePrivacyPolicyButton")
                        } message: {
                            Text(GVOAppConstants.policiesUpdatedIntro + "\n\n" + GVOAppConstants.privacyPolicyText)
                        }
                        .sheet(isPresented: $showingUpdatedTerms, onDismiss: {
                            isReadingUpdatedTerms = false
                        }) {
                            TermsOfServiceView()
                        }
                } else {
                    WelcomeView(api: api, keychainHelper: keychainHelper)
                        .environmentObject(authManager)
                }
            }
            // A shared https://smiling.social/post/<id> (issue #382) or
            // /profile/<username> (issue #510) link opened this app as a
            // Universal Link. Route it through the same bus a tapped push
            // notification uses: HomeView consumes the pending request, so a
            // link opened while signed out simply waits there until the user
            // logs in rather than pushing an authenticated screen out of the
            // Welcome flow. A URL that isn't one of ours is ignored.
            .onOpenURL { url in
                switch ShareURL.parse(url) {
                case .post(let link):
                    PushRouter.shared.openPost(link.postIdentifier)
                case .profile(let username):
                    PushRouter.shared.openProfile(username)
                case nil:
                    return
                }
            }
        }
    }

    /// Declining the updated policies signs the user out (issue #620). The local
    /// session goes first so the alert closes at once; telling the backend is
    /// best-effort, the same as Settings' logout.
    private func declinePrivacyPolicy() {
        let sessionToken = authManager.session?.sessionToken
        authManager.logout()
        guard let sessionToken else { return }
        Task {
            _ = try? await api.logoutUser(sessionManagementToken: sessionToken)
        }
    }
}
