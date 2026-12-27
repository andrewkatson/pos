//
//  SettingsView.swift
//  Vibes
//
//  Created by Andrew Katson on 10/8/25.
//

import SwiftUI
import UIKit
import CoreImage.CIFilterBuiltins
import UniformTypeIdentifiers

/// How long copied recovery codes stay on the pasteboard before expiring.
private let _recoveryCodeClipboardTTL: TimeInterval = 120

struct SettingsView: View {
    /// Footer under the Private Account toggle (issue #96).
    private static let privateAccountFooter =
        "Only people you approve can see your posts. Your comments keep the audience you pick for each one."

    // Changing the username or email (issue #594).
    private static let changeUsernameDescription =
        "You can change your username once every 30 days. Your old username stays reserved for you for 30 days, so links to your profile keep working."
    private static let changeEmailDescription =
        "We'll send a link to your new address. Your email changes once you open it — until then, your current address keeps working."
    private static let invalidUsernameHint =
        "Use 10 to 150 letters, numbers, and underscores, different from your current username."
    private static let invalidEmailHint =
        "Enter a valid email address that's different from your current one."
    /// Mirrors Patterns.username: 10–150 letters, digits and underscores.
    private static let usernamePattern = "^[\\p{L}\\p{N}_]{10,150}$"
    /// Mirrors Patterns.email.
    private static let emailPattern = "^[^@]+@[^@]+\\.[^@]+$"

    // The AuthenticationManager is still needed to trigger the final UI change.
    @EnvironmentObject private var authManager: AuthenticationManager
    @Environment(\.startTutorial) private var startTutorial

    // The ViewModel manages the state and logic for this view.
    @StateObject private var viewModel: SettingsViewModel
    @State private var dateOfBirth = Date()
    @State private var showingDatePicker = false
    @State private var showingPrivacyPolicy = false
    // The terms are too long for an alert, so they get their own sheet (#493).
    @State private var showingTermsOfService = false

    // Two-factor authentication sheets (issue #348).
    @State private var showingEnrollTwoFactor = false
    @State private var showingDisableTwoFactor = false
    @State private var twoFactorConfirmCode = ""
    @State private var twoFactorConfirmPassword = ""
    @State private var disablePassword = ""
    @State private var disableCode = ""
    @State private var disableUsesRecoveryCode = false

    // Change-password sheet (issue #197).
    @State private var showingChangePassword = false
    @State private var changePasswordCurrent = ""
    @State private var changePasswordNew = ""
    @State private var changePasswordConfirm = ""

    // Username and email change sheets (issue #594).
    @State private var showingChangeUsername = false
    @State private var showingChangeEmail = false
    @State private var newUsername = ""
    @State private var newEmail = ""
    @State private var changeEmailPassword = ""
    private let googleSignIn: GoogleSignInProviding = Config.googleSignIn

    // Interests sheet (issues #446/#35).
    @State private var showingInterests = false

    /// The support address shown under "Contact Us" (issue #194). Constant,
    /// unlike the Contact Information section which now shows the signed-in
    /// user's own username and email.
    private let supportEmail = "katsonsoftware@gmail.com"

    /// The full strength policy the backend enforces (Patterns.password): at
    /// least eight non-whitespace characters with a lower- and upper-case letter
    /// and a digit. Kept in sync with the website's change-password modal.
    private let strongPasswordRegex = "^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])(?=\\S+$).{8,}$"

    // Kept so the appeals screen can be built with the same API/keychain.
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol

    init(api: Networking, keychainHelper: KeychainHelperProtocol) {
        self.api = api
        self.keychainHelper = keychainHelper
        _viewModel = StateObject(wrappedValue: SettingsViewModel(api: api, keychainHelper: keychainHelper))
    }
    
    var body: some View {
        NavigationStack {
            List {
                // MARK: - Contact Information Section (issues #194/#197)
                // The signed-in user's own username + email (was a hardcoded
                // support address). Falls back to a placeholder while loading.
                Section(header: Text("Contact Information"), footer: contactInfoFooter) {
                    if viewModel.canChangeAccountDetails,
                       let username = viewModel.currentUsername,
                       let email = viewModel.currentEmail {
                        // Changing the username or email (issue #594).
                        Button {
                            newUsername = ""
                            showingChangeUsername = true
                        } label: {
                            accountDetailRow(username)
                        }
                        // One rename per cooldown: the footer says when the
                        // next one is allowed instead of opening a form that
                        // would only fail.
                        .disabled(!viewModel.canRenameNow)
                        .accessibilityIdentifier("ContactInfoUsername")
                        Button {
                            newEmail = ""
                            changeEmailPassword = ""
                            showingChangeEmail = true
                        } label: {
                            accountDetailRow(email)
                        }
                        .accessibilityIdentifier("ContactInfoEmail")
                        if viewModel.pendingEmail != nil {
                            Button("Cancel Email Change", role: .destructive) {
                                viewModel.cancelEmailChange()
                            }
                            .accessibilityIdentifier("CancelEmailChangeButton")
                        }
                    } else {
                        Text(viewModel.currentUsername ?? "…")
                            .foregroundColor(.gray)
                            .accessibilityIdentifier("ContactInfoUsername")
                        Text(viewModel.currentEmail ?? "…")
                            .foregroundColor(.gray)
                            .accessibilityIdentifier("ContactInfoEmail")
                    }
                }

                // MARK: - Contact Us Section (issue #194)
                // The support address, kept constant, for feedback and help.
                Section(header: Text("Contact Us")) {
                    Text(supportEmail)
                        .foregroundColor(.gray)
                        .accessibilityIdentifier("ContactUsEmail")
                }

                // MARK: - Logout Section
                Section {
                    Button(role: .destructive) {
                        // Show the confirmation alert before proceeding
                        viewModel.showingLogoutConfirm = true
                    } label: {
                        Text("Logout")
                    }.accessibilityIdentifier("LogoutButton")
                }
                
                // MARK: - Verification Section
                Section {
                    Button {
                        showingDatePicker = true
                    } label: {
                        Text("Verify Identity")
                            .foregroundColor(.blue)
                    }.accessibilityIdentifier("VerifyIdentityButton")
                }
                
                Section {
                    Button {
                        showingPrivacyPolicy = true
                    } label: {
                        Text("Privacy Policy")
                    }.accessibilityIdentifier("PrivacyPolicyButton")

                    Button {
                        showingTermsOfService = true
                    } label: {
                        Text("Terms of Service")
                    }.accessibilityIdentifier("TermsOfServiceButton")

                    // The opening tutorial again (issue #589).
                    Button {
                        startTutorial()
                    } label: {
                        Text("Take the Tour")
                    }.accessibilityIdentifier("TakeTourButton")
                }

                // MARK: - Appeals Section
                Section {
                    NavigationLink {
                        AppealsView(api: api, keychainHelper: keychainHelper)
                    } label: {
                        Text("Hidden Content & Appeals")
                    }.accessibilityIdentifier("AppealsButton")
                }

                // MARK: - Privacy Section (issue #96)
                Section(
                    header: Text("Privacy"),
                    footer: Text(Self.privateAccountFooter)
                ) {
                    Toggle("Private Account", isOn: Binding(
                        get: { viewModel.isPrivate ?? false },
                        set: { viewModel.setAccountPrivacy($0) }
                    ))
                    .disabled(viewModel.isPrivate == nil || viewModel.isSavingPrivacy)
                    .accessibilityIdentifier("PrivateAccountToggle")

                    NavigationLink {
                        FollowRequestsView(api: api, keychainHelper: keychainHelper)
                    } label: {
                        Text("Follow Requests")
                    }.accessibilityIdentifier("FollowRequestsButton")
                }

                // MARK: - Blocked Users Section
                Section {
                    NavigationLink {
                        BlockedUsersView(api: api, keychainHelper: keychainHelper)
                    } label: {
                        Text("Blocked Users")
                    }.accessibilityIdentifier("BlockedUsersButton")
                }

                // MARK: - Feed / Interests Section (issues #446/#35)
                Section(header: Text("Feed")) {
                    Button {
                        viewModel.loadInterests()
                        showingInterests = true
                    } label: {
                        Text("Interests")
                            .foregroundColor(.blue)
                    }.accessibilityIdentifier("InterestsButton")
                }

                // MARK: - Notifications Section (issues #342/#343)
                // Rows nest under their parent and hide while it is off (#444).
                if !viewModel.notificationPreferences.isEmpty {
                    Section(header: Text("Notifications")) {
                        ForEach(NotificationPreference.visibleRows(viewModel.notificationPreferences), id: \.pref.type) { row in
                            let pref = row.pref
                            Toggle(pref.label, isOn: Binding(
                                get: { pref.enabled },
                                set: { viewModel.updateNotificationPreference(pref, enabled: $0) }
                            ))
                            // Disabled while its save is in flight, so a rapid
                            // re-toggle can't race (#342/#343).
                            .disabled(viewModel.savingPreferences.contains(pref.type))
                            .padding(.leading, CGFloat(row.depth) * 16)
                            .accessibilityIdentifier("NotificationToggle_\(pref.type)")
                        }
                    }
                }

                // MARK: - Security Section (issues #348 / #197)
                Section(header: Text("Security")) {
                    Button {
                        changePasswordCurrent = ""
                        changePasswordNew = ""
                        changePasswordConfirm = ""
                        viewModel.cancelPasswordChange()
                        showingChangePassword = true
                    } label: {
                        Text("Change Password")
                            .foregroundColor(.blue)
                    }.accessibilityIdentifier("ChangePasswordButton")

                    Button {
                        twoFactorConfirmCode = ""
                        twoFactorConfirmPassword = ""
                        viewModel.startTotpSetup()
                        showingEnrollTwoFactor = true
                    } label: {
                        Text("Enable Two-Factor Authentication")
                            .foregroundColor(.blue)
                    }.accessibilityIdentifier("EnableTwoFactorButton")

                    Button {
                        disablePassword = ""
                        disableCode = ""
                        disableUsesRecoveryCode = false
                        showingDisableTwoFactor = true
                    } label: {
                        Text("Disable Two-Factor Authentication")
                    }.accessibilityIdentifier("DisableTwoFactorButton")
                }
            
                
                // MARK: - Delete Account Section
                Section(header: Text("Account Actions")) {
                    Button(role: .destructive) {
                        // Show the delete confirmation alert
                        viewModel.showingDeleteConfirm = true
                    } label: {
                        Text("Delete Account")
                            .foregroundColor(.red)
                    }.accessibilityIdentifier("DeleteAccountButton")
                }
            }
            .navigationTitle("Settings")
            // Load the signed-in account's own username + email for the Contact
            // Information section (load-on-mount, matching the rest of the app).
            .onAppear {
                viewModel.loadCurrentUser()
                viewModel.loadNotificationPreferences()
            }
            // MARK: - Confirmation Alerts
            .alert("Are you sure you want to log out?", isPresented: $viewModel.showingLogoutConfirm) {
                Button("Cancel", role: .cancel) { }.accessibilityIdentifier("CancelLogoutButton")
                Button("Logout", role: .destructive) {
                    viewModel.logout(authManager: authManager)
                }.accessibilityIdentifier("ConfirmLogoutButton")
            }
            .alert("Delete Your Account?", isPresented: $viewModel.showingDeleteConfirm) {
                Button("Cancel", role: .cancel) { }.accessibilityIdentifier("CancelDeleteAccountButton")
                Button("Delete", role: .destructive) {
                    viewModel.deleteAccount(authManager: authManager)
                }.accessibilityIdentifier("ConfirmDeleteAccountButton")
            } message: {
                Text("This action is permanent and cannot be undone.")
            }
            .alert("Error", isPresented: $viewModel.showingErrorAlert) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(viewModel.errorMessage)
            }
            .alert("Identity Verified", isPresented: $viewModel.showingVerificationAlert) {
                Button("OK", role: .cancel) { }
            } message: {
                Text(viewModel.verificationMessage)
            }
            .alert("Privacy Policy", isPresented: $showingPrivacyPolicy) {
                Button("Ok", role: .cancel) { }
            } message: {
                Text(GVOAppConstants.privacyPolicyText)
            }
            .sheet(isPresented: $showingTermsOfService) {
                TermsOfServiceView()
            }
            .alert("Two-Factor Authentication", isPresented: $viewModel.showingTwoFactorStatusAlert) {
                Button("OK", role: .cancel) { }
            } message: {
                Text(viewModel.twoFactorStatusMessage)
            }
            .alert("Account", isPresented: $viewModel.showingAccountChangeStatusAlert) {
                Button("OK", role: .cancel) { }
            } message: {
                Text(viewModel.accountChangeStatusMessage)
            }
            .alert("Change Password", isPresented: $viewModel.showingPasswordChangeStatusAlert) {
                Button("OK", role: .cancel) { }
            } message: {
                Text(viewModel.passwordChangeStatusMessage)
            }
            .alert("Interests", isPresented: $viewModel.showingInterestsStatusAlert) {
                Button("OK", role: .cancel) { }
            } message: {
                Text(viewModel.interestsStatusMessage)
            }
            .sheet(isPresented: $showingEnrollTwoFactor, onDismiss: {
                // A swipe-down (or the Done/Cancel buttons, which just close the
                // sheet) ends enrollment here. If recovery codes were already
                // issued the enrollment succeeded, so report it as enabled;
                // otherwise it was abandoned before confirming.
                if viewModel.recoveryCodes != nil {
                    viewModel.finishTotpEnrollment()
                } else {
                    viewModel.cancelTotpEnrollment()
                }
            }) {
                enrollTwoFactorSheet
                    // Block swipe-to-dismiss while a confirm is in flight (the
                    // request can succeed on the backend, and dismissing would
                    // drop the response along with the one-time recovery codes)
                    // and once those codes are on screen, since they're shown
                    // exactly once and can't be re-issued. The Cancel button is
                    // disabled for the same window; Done remains, since by then the
                    // codes are already on screen.
                    .interactiveDismissDisabled(
                        viewModel.isConfirmingTotp || viewModel.recoveryCodes != nil
                    )
            }
            .sheet(isPresented: $showingDisableTwoFactor) {
                disableTwoFactorSheet
            }
            .sheet(isPresented: $showingChangeUsername, onDismiss: {
                viewModel.finishAccountChangeSheet()
            }) {
                changeUsernameSheet
                    .onChange(of: viewModel.usernameChangeSucceeded) { _, succeeded in
                        if succeeded { showingChangeUsername = false }
                    }
                    .interactiveDismissDisabled(viewModel.isChangingAccountDetails)
            }
            .sheet(isPresented: $showingChangeEmail, onDismiss: {
                // The password is sensitive; don't keep it once the sheet closes.
                changeEmailPassword = ""
                viewModel.finishAccountChangeSheet()
            }) {
                changeEmailSheet
                    .onChange(of: viewModel.emailChangeRequested) { _, requested in
                        if requested { showingChangeEmail = false }
                    }
                    .interactiveDismissDisabled(viewModel.isChangingAccountDetails)
            }
            .sheet(isPresented: $showingChangePassword, onDismiss: {
                // Clear the entered passwords from memory once the sheet closes —
                // they're sensitive and there's no reason to keep them around.
                // If the change went through, raise the confirmation alert;
                // otherwise it was cancelled, so just clear any inline error.
                changePasswordCurrent = ""
                changePasswordNew = ""
                changePasswordConfirm = ""
                if viewModel.passwordChangeSucceeded {
                    viewModel.finishPasswordChange()
                } else {
                    viewModel.cancelPasswordChange()
                }
            }) {
                changePasswordSheet
                    // A successful change closes the sheet automatically; the
                    // confirmation alert is then raised from onDismiss.
                    .onChange(of: viewModel.passwordChangeSucceeded) { _, succeeded in
                        if succeeded { showingChangePassword = false }
                    }
                    // Don't let a swipe-down drop an in-flight request; the
                    // backend may already have rotated the password.
                    .interactiveDismissDisabled(viewModel.isChangingPassword)
            }
            .sheet(isPresented: $showingInterests, onDismiss: {
                // A clean save (no rejected terms) closes the sheet and raises
                // the confirmation alert; otherwise it was cancelled.
                if viewModel.interestsSaved {
                    viewModel.finishInterestsSave()
                }
            }) {
                interestsSheet
                    .onChange(of: viewModel.interestsSaved) { _, saved in
                        if saved { showingInterests = false }
                    }
                    .interactiveDismissDisabled(viewModel.isSavingInterests)
            }
            .sheet(isPresented: $showingDatePicker) {
                VStack(spacing: 20) {
                    Text("Verify Identity")
                        .font(.headline)
                        .padding(.top)
                    
                    Text("Please enter your date of birth.")
                        .font(.subheadline)
                    
                    DatePicker("Date of Birth", selection: $dateOfBirth, displayedComponents: .date)
                        .datePickerStyle(.wheel)
                        .labelsHidden()
                        .padding()
                    
                    Button("Verify") {
                        showingDatePicker = false
                        viewModel.verifyIdentity(authManager: authManager, dateOfBirth: dateOfBirth)
                    }
                    .padding()
                    .background(Color.blue)
                    .foregroundColor(.white)
                    .cornerRadius(8)
                    .accessibilityIdentifier("SubmitVerificationButton")
                    
                    Button("Cancel") {
                        showingDatePicker = false
                    }
                    .foregroundColor(.red)
                }
                .padding()
                .presentationDetents([.medium])
            }
        }
    }

    // MARK: - Interests Sheet (issues #446/#35)

    /// Pick topics you enjoy to weight your feed toward them. Prefilled from the
    /// current selection so buckets show selected and freeform terms show as
    /// removable pills; saving the remaining set removes anything deselected.
    @ViewBuilder
    private var interestsSheet: some View {
        NavigationStack {
            Group {
                if viewModel.isLoadingInterests {
                    ProgressView()
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 16) {
                            Text("Pick topics you enjoy to see more of them in your feed. You can remove any at any time.")
                                .font(.subheadline)
                                .foregroundColor(.secondary)
                            if let error = viewModel.interestsErrorMessage {
                                Text(error).font(.subheadline).foregroundColor(.red)
                            }
                            // Say why the preset chips are missing rather than
                            // leaving an unexplained empty section.
                            if viewModel.hasLoadedInterests && viewModel.interestOptions.isEmpty {
                                Text("Topic suggestions couldn't be loaded. You can still add your own below.")
                                    .font(.subheadline)
                                    .foregroundColor(.secondary)
                            }
                            InterestPickerView(
                                options: viewModel.interestOptions,
                                selectedSlugs: viewModel.selectedInterestSlugs,
                                freeformTerms: viewModel.freeformInterests,
                                rejected: viewModel.rejectedInterests,
                                isBusy: viewModel.isSavingInterests,
                                onToggle: { viewModel.toggleInterest($0) },
                                onAddFreeform: { viewModel.addFreeformInterests($0) },
                                onRemoveFreeform: { viewModel.removeFreeformInterest($0) }
                            )
                        }
                        .padding()
                    }
                }
            }
            .navigationTitle("Your Interests")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { showingInterests = false }
                        .disabled(viewModel.isSavingInterests)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { viewModel.saveInterests() }
                        .disabled(viewModel.isLoadingInterests || viewModel.isSavingInterests
                                  || !viewModel.hasLoadedInterests)
                }
            }
        }
    }

    // MARK: - Change Password Sheet (issue #197)

    /// Changing the password asks for the current one as well: the current
    /// password is required by the backend so a stolen session alone can't
    /// change it, and a successful change evicts the account's other sessions
    /// and remember-me cookies (only this device stays signed in).
    @ViewBuilder
    // MARK: - Username and email (issue #594)

    /// A Contact Information row: the value, with "Change" on the right.
    private func accountDetailRow(_ value: String) -> some View {
        HStack {
            Text(value)
                .foregroundColor(.primary)
                .lineLimit(2)
                .truncationMode(.middle)
            Spacer()
            Text("Change")
                .foregroundColor(viewModel.isChangingAccountDetails ? .gray : .blue)
        }
    }

    /// When the next rename is allowed, and any email waiting on its link.
    @ViewBuilder
    private var contactInfoFooter: some View {
        let renameDate = viewModel.canRenameNow ? nil : viewModel.nextUsernameChangeTime
        if renameDate != nil || viewModel.pendingEmail != nil {
            VStack(alignment: .leading, spacing: 4) {
                if let renameDate {
                    Text("You can change your username again on \(renameDate.formatted(date: .long, time: .omitted)).")
                }
                if let pending = viewModel.pendingEmail {
                    Text("Waiting for you to confirm \(pending) — open the link we sent there.")
                        .accessibilityIdentifier("PendingEmailNotice")
                }
            }
        }
    }

    private var newUsernameIsValid: Bool {
        let trimmed = newUsername.trimmingCharacters(in: .whitespaces)
        return trimmed.range(of: Self.usernamePattern, options: .regularExpression) != nil
            && trimmed != viewModel.currentUsername
    }

    private var changeUsernameSheet: some View {
        VStack(spacing: 16) {
            Text("Change Username")
                .font(.headline)
                .padding(.top)

            Text(Self.changeUsernameDescription)
                .font(.subheadline)
                .multilineTextAlignment(.center)

            if let changeError = viewModel.accountChangeErrorMessage {
                Text(changeError)
                    .font(.subheadline)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
                    .accessibilityIdentifier("AccountChangeError")
            }

            TextField("New username", text: $newUsername)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .accessibilityIdentifier("NewUsernameField")

            if !newUsername.isEmpty && !newUsernameIsValid {
                Text(Self.invalidUsernameHint)
                    .font(.footnote)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }

            Button("Change Username") {
                viewModel.changeUsername(newUsername.trimmingCharacters(in: .whitespaces), authManager: authManager)
            }
            .disabled(!newUsernameIsValid || viewModel.isChangingAccountDetails)
            .padding()
            .background(Color.blue)
            .foregroundColor(.white)
            .cornerRadius(8)
            .accessibilityIdentifier("ConfirmChangeUsernameButton")

            Button("Cancel") {
                showingChangeUsername = false
            }
            .disabled(viewModel.isChangingAccountDetails)
            .foregroundColor(.red)
            Spacer()
        }
        .padding()
        .presentationDetents([.large])
    }

    private var newEmailIsValid: Bool {
        let trimmed = newEmail.trimmingCharacters(in: .whitespaces)
        return trimmed.range(of: Self.emailPattern, options: .regularExpression) != nil
            && trimmed.lowercased() != viewModel.currentEmail?.lowercased()
    }

    private var changeEmailSheet: some View {
        VStack(spacing: 16) {
            Text("Change Email")
                .font(.headline)
                .padding(.top)

            Text(Self.changeEmailDescription)
                .font(.subheadline)
                .multilineTextAlignment(.center)

            if let changeError = viewModel.accountChangeErrorMessage {
                Text(changeError)
                    .font(.subheadline)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
                    .accessibilityIdentifier("AccountChangeError")
            }

            TextField("New email", text: $newEmail)
                .keyboardType(.emailAddress)
                .textContentType(.emailAddress)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .accessibilityIdentifier("NewEmailField")

            if !newEmail.isEmpty && !newEmailIsValid {
                Text(Self.invalidEmailHint)
                    .font(.footnote)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }

            let trimmedEmail = newEmail.trimmingCharacters(in: .whitespaces)
            if viewModel.hasPassword == false {
                // A Google-only account has no password; it signs in with
                // Google again to prove it's the owner asking.
                if googleSignIn.isConfigured {
                    Button {
                        viewModel.requestEmailChangeWithGoogle(trimmedEmail, googleSignIn: googleSignIn)
                    } label: {
                        HStack {
                            Image(systemName: "g.circle.fill")
                            Text("Confirm with Google")
                        }
                    }
                    .disabled(!newEmailIsValid || viewModel.isChangingAccountDetails)
                    .padding()
                    .background(Color.black)
                    .foregroundColor(.white)
                    .cornerRadius(8)
                    .accessibilityIdentifier("ConfirmEmailWithGoogleButton")
                } else {
                    Text("Google sign-in isn't available right now.")
                        .font(.footnote)
                        .foregroundColor(.secondary)
                }
            } else {
                SecureField("Current password", text: $changeEmailPassword)
                    .padding().background(Color(.systemGray6)).cornerRadius(10)
                    .textContentType(isUITesting() ? nil : .password)
                    .accessibilityIdentifier("ChangeEmailPasswordField")

                Button("Send Link") {
                    viewModel.requestEmailChange(trimmedEmail, password: changeEmailPassword, idToken: nil)
                }
                .disabled(!newEmailIsValid || changeEmailPassword.isEmpty || viewModel.isChangingAccountDetails)
                .padding()
                .background(Color.blue)
                .foregroundColor(.white)
                .cornerRadius(8)
                .accessibilityIdentifier("ConfirmChangeEmailButton")
            }

            Button("Cancel") {
                showingChangeEmail = false
            }
            .disabled(viewModel.isChangingAccountDetails)
            .foregroundColor(.red)
            Spacer()
        }
        .padding()
        .presentationDetents([.large])
    }

    private var changePasswordSheet: some View {
        VStack(spacing: 16) {
            Text("Change Password")
                .font(.headline)
                .padding(.top)

            Text("Enter your current password and choose a new one. Your new password must be at least 8 characters and include an uppercase letter, a lowercase letter, and a number.")
                .font(.subheadline)
                .multilineTextAlignment(.center)

            if let changeError = viewModel.passwordChangeErrorMessage {
                Text(changeError)
                    .font(.subheadline)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }

            // Under UI testing these drop their content type so iOS is less
            // likely to offer the "Use Strong Password" panel, which steals
            // focus and makes every password field slow to type into (issue
            // #377). Real users keep the credential content types. The test
            // helper still dismisses the panel actively, which is the part that
            // is reliable inside a Form/Section (see 2f07f7b).
            SecureField("Current password", text: $changePasswordCurrent)
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .textContentType(isUITesting() ? nil : .password)
                .accessibilityIdentifier("ChangePasswordCurrentField")
            SecureField("New password", text: $changePasswordNew)
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .textContentType(isUITesting() ? nil : .newPassword)
                .accessibilityIdentifier("ChangePasswordNewField")
            SecureField("Confirm new password", text: $changePasswordConfirm)
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .textContentType(isUITesting() ? nil : .newPassword)
                .accessibilityIdentifier("ChangePasswordConfirmField")

            // Inline guidance so the disabled Change button isn't a dead end.
            if !changePasswordNew.isEmpty && !newPasswordIsStrong {
                Text("New password doesn't meet the requirements.")
                    .font(.footnote)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }
            if !changePasswordConfirm.isEmpty && changePasswordNew != changePasswordConfirm {
                Text("Passwords don't match.")
                    .font(.footnote)
                    .foregroundColor(.red)
            }
            if newPasswordIsStrong && changePasswordNew == changePasswordCurrent {
                Text("New password must be different from your current one.")
                    .font(.footnote)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }

            Button("Change Password") {
                viewModel.changePassword(currentPassword: changePasswordCurrent,
                                         newPassword: changePasswordNew)
            }
            .disabled(!changePasswordIsValid || viewModel.isChangingPassword)
            .padding()
            .background(Color.blue)
            .foregroundColor(.white)
            .cornerRadius(8)
            .accessibilityIdentifier("ConfirmChangePasswordButton")

            Button("Cancel") {
                showingChangePassword = false
            }
            .disabled(viewModel.isChangingPassword)
            .foregroundColor(.red)
        }
        .padding()
        .presentationDetents([.large])
    }

    /// Whether the new password satisfies the backend's strength policy.
    private var newPasswordIsStrong: Bool {
        changePasswordNew.range(of: strongPasswordRegex, options: .regularExpression) != nil
    }

    /// The client-side gate on the Change button: the new password must be
    /// strong, match its confirmation, and differ from the current one, and the
    /// current password must be present. The backend re-checks all of this.
    private var changePasswordIsValid: Bool {
        !changePasswordCurrent.isEmpty
            && newPasswordIsStrong
            && changePasswordNew == changePasswordConfirm
            && changePasswordNew != changePasswordCurrent
    }

    // MARK: - Two-Factor Sheets (issue #348)

    /// Enrollment: scan the QR (or copy the secret), confirm one code, then
    /// save the one-time recovery codes.
    @ViewBuilder
    private var enrollTwoFactorSheet: some View {
        VStack(spacing: 16) {
            Text("Enable Two-Factor Authentication")
                .font(.headline)
                .padding(.top)

            if let twoFactorError = viewModel.twoFactorErrorMessage {
                Text(twoFactorError)
                    .font(.subheadline)
                    .foregroundColor(.red)
                    .multilineTextAlignment(.center)
            }

            if let recoveryCodes = viewModel.recoveryCodes {
                Text("Two-factor authentication is on. Save these recovery codes somewhere safe — each works once, and they will not be shown again.")
                    .font(.subheadline)
                    .multilineTextAlignment(.center)
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(recoveryCodes, id: \.self) { code in
                            Text(code)
                                .font(.system(.body, design: .monospaced))
                                .textSelection(.enabled)
                        }
                    }
                }
                .frame(maxHeight: 220)
                Button("Copy All") {
                    // Recovery codes are account keys, so keep them off other
                    // devices' clipboards (Universal Clipboard) and let them
                    // expire rather than sitting on the pasteboard indefinitely.
                    UIPasteboard.general.setItems(
                        [[UTType.plainText.identifier: recoveryCodes.joined(separator: "\n")]],
                        options: [
                            .localOnly: true,
                            .expirationDate: Date().addingTimeInterval(_recoveryCodeClipboardTTL),
                        ]
                    )
                }
                .accessibilityIdentifier("CopyRecoveryCodesButton")
                Button("Done") {
                    // Just close; onDismiss finishes enrollment (recovery codes
                    // are present), so the success path is handled in one place.
                    showingEnrollTwoFactor = false
                }
                .padding()
                .background(Color.blue)
                .foregroundColor(.white)
                .cornerRadius(8)
                .accessibilityIdentifier("FinishTwoFactorEnrollmentButton")
            } else if let setup = viewModel.totpSetup {
                Text("Scan this QR code with your authenticator app (Google Authenticator, 1Password, …), or enter the secret manually.")
                    .font(.subheadline)
                    .multilineTextAlignment(.center)
                if let qrImage = Self.qrCodeImage(for: setup.otpauthUri) {
                    Image(uiImage: qrImage)
                        .interpolation(.none)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 180, height: 180)
                        .background(Color.white)
                        .accessibilityLabel("Two-factor authentication QR code")
                        .accessibilityIdentifier("TwoFactorQRCode")
                }
                Text(setup.totpSecret)
                    .font(.system(.footnote, design: .monospaced))
                    .textSelection(.enabled)
                    .accessibilityIdentifier("TwoFactorSecretText")
                TextField("6-digit code", text: $twoFactorConfirmCode)
                    .padding().background(Color(.systemGray6)).cornerRadius(10)
                    .keyboardType(.numberPad)
                    .textContentType(.oneTimeCode)
                    .accessibilityIdentifier("TwoFactorConfirmCodeTextField")
                // Confirming asks for the account password as well: without it a
                // stolen session could enrol its own authenticator and lock the
                // real owner out permanently.
                SecureField("Account password", text: $twoFactorConfirmPassword)
                    .padding().background(Color(.systemGray6)).cornerRadius(10)
                    .textContentType(isUITesting() ? nil : .password)
                    .accessibilityIdentifier("TwoFactorConfirmPasswordSecureField")
                Button("Verify") {
                    viewModel.confirmTotp(password: twoFactorConfirmPassword,
                                          code: twoFactorConfirmCode.trimmingCharacters(in: .whitespaces))
                }
                // Also blocked while a confirm is in flight: a second tap would
                // enqueue another enrollment whose response races the first, and
                // the loser reports a spurious "already enabled" failure.
                .disabled(viewModel.isConfirmingTotp
                          || twoFactorConfirmPassword.isEmpty
                          || !(twoFactorConfirmCode.trimmingCharacters(in: .whitespaces).count == 6
                               && twoFactorConfirmCode.trimmingCharacters(in: .whitespaces).allSatisfy(\.isNumber)))
                .padding()
                .background(Color.blue)
                .foregroundColor(.white)
                .cornerRadius(8)
                .accessibilityIdentifier("ConfirmTwoFactorButton")
                Button("Cancel") {
                    showingEnrollTwoFactor = false
                }
                // Same reason swipe-dismiss is blocked mid-confirm: enrollment may
                // already have succeeded server-side, and tearing the sheet down
                // discards the response carrying the only copy of the recovery codes.
                .disabled(viewModel.isConfirmingTotp)
                .foregroundColor(.red)
            } else if viewModel.twoFactorErrorMessage != nil {
                // Setup failed before a secret arrived (the error is shown above);
                // offer a way out instead of an indefinite spinner.
                Button("Close") {
                    showingEnrollTwoFactor = false
                }
                .foregroundColor(.red)
            } else {
                ProgressView()
            }
        }
        .padding()
        .presentationDetents([.large])
    }

    /// Disabling requires the password plus a current or recovery code, so a
    /// stolen unlocked phone alone cannot strip the protection.
    @ViewBuilder
    private var disableTwoFactorSheet: some View {
        VStack(spacing: 16) {
            Text("Disable Two-Factor Authentication")
                .font(.headline)
                .padding(.top)

            Text("Confirm your password and a current \(disableUsesRecoveryCode ? "recovery" : "authenticator") code.")
                .font(.subheadline)
                .multilineTextAlignment(.center)

            SecureField("Password", text: $disablePassword)
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                // Declared for the same reason as the other secure fields: a
                // SecureField with no content type is still treated as a
                // password by iOS, so it can float the AutoFill panel. No test
                // drives the disable flow today, but leaving the one field out
                // is how that panel creeps back in later.
                .textContentType(isUITesting() ? nil : .password)
                .accessibilityIdentifier("DisableTwoFactorPasswordField")
            TextField(disableUsesRecoveryCode ? "Recovery code" : "Authenticator code", text: $disableCode)
                .padding().background(Color(.systemGray6)).cornerRadius(10)
                .keyboardType(disableUsesRecoveryCode ? .asciiCapable : .numberPad)
                .autocapitalization(.none)
                .accessibilityIdentifier("DisableTwoFactorCodeField")
            Button(disableUsesRecoveryCode ? "Use an authenticator code instead" : "Use a recovery code instead") {
                disableUsesRecoveryCode.toggle()
                disableCode = ""
            }
            .accessibilityIdentifier("DisableToggleRecoveryCodeButton")

            Button("Disable") {
                showingDisableTwoFactor = false
                viewModel.disableTotp(
                    password: disablePassword,
                    code: disableCode.trimmingCharacters(in: .whitespaces),
                    isRecoveryCode: disableUsesRecoveryCode
                )
            }
            .disabled(disablePassword.isEmpty || !disableCodeIsValid)
            .padding()
            .background(Color.blue)
            .foregroundColor(.white)
            .cornerRadius(8)
            .accessibilityIdentifier("ConfirmDisableTwoFactorButton")

            Button("Cancel") {
                showingDisableTwoFactor = false
            }
            .foregroundColor(.red)
        }
        .padding()
        .presentationDetents([.medium])
    }

    /// Whether the disable-flow code is well-formed: a 6-digit authenticator
    /// code, or a 10-hex-character recovery code (backend Patterns), so clearly
    /// invalid codes can't be submitted.
    private var disableCodeIsValid: Bool {
        let trimmed = disableCode.trimmingCharacters(in: .whitespaces)
        if disableUsesRecoveryCode {
            return trimmed.count == 10 && trimmed.lowercased().allSatisfy { "0123456789abcdef".contains($0) }
        }
        return trimmed.count == 6 && trimmed.allSatisfy(\.isNumber)
    }

    /// A single reused CIContext: creating one is comparatively expensive, so
    /// keeping it static avoids churn each time the enrollment sheet recomputes.
    private static let ciContext = CIContext()

    /// Renders an otpauth:// URI as a QR code via CoreImage — no dependency.
    private static func qrCodeImage(for string: String) -> UIImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(string.utf8)
        guard let output = filter.outputImage?.transformed(by: CGAffineTransform(scaleX: 8, y: 8)),
              let cgImage = ciContext.createCGImage(output, from: output.extent) else {
            return nil
        }
        return UIImage(cgImage: cgImage)
    }
}

#Preview {
    // The preview needs the authManager in its environment to work correctly.
    SettingsView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
        .environmentObject(AuthenticationManager())
}
