import SwiftUI

struct LoginView: View {
    let api: Networking
    let keychainHelper: KeychainHelperProtocol
    /// Google sign-in (issue #10). Injected so previews and tests never reach
    /// for a real ASWebAuthenticationSession.
    var googleSignIn: GoogleSignInProviding = Config.googleSignIn

    /// Passkeys (issue #694), injected for the same reason.
    var passkeys: PasskeyProviding = Config.passkeys

    // MARK: Environment Properties
    @EnvironmentObject var authManager: AuthenticationManager

    // MARK: - State Properties
    @State private var usernameOrEmail = ""
    @State private var password = ""
    @State private var rememberMe = false
    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var showingErrorAlert = false

    // MARK: - Two-Factor State (issue #348)
    // Set when login answered with a challenge instead of a session; the login
    // form is replaced by the code-entry step until the challenge is exchanged
    // (or the user goes back).
    @State private var twoFactorChallengeToken: String?
    @State private var twoFactorCode = ""
    @State private var useRecoveryCode = false

    // MARK: - Google Sign-Up Consent
    // A Google ID token for which no account exists yet. The backend won't
    // create one until the user agrees to the privacy policy and terms, so the
    // token waits here while they read, then is retried with consent. Google's
    // ID tokens stay valid for an hour, which is plenty.
    @State private var pendingGoogleIdToken: String?
    @State private var showingGoogleConsent = false

    // Which field currently owns the keyboard. Cleared (set to nil) to dismiss
    // the keyboard through SwiftUI's focus system — the only dismissal that
    // sticks; see KeyboardDismiss.swift (issue #205).
    private enum Field: Hashable { case usernameOrEmail, password, twoFactorCode }
    @FocusState private var focusedField: Field?


    // Unique identifiers for Keychain items
    private let keychainService = GVOAppConstants.keychainService
    private let sessionAccount = "userSessionToken"
    private let rememberMeAccount = "userRememberMeTokens"

    // Authenticator codes are 6 digits; recovery codes are 10 hex characters
    // (backend/user_system/constants.py Patterns).
    private var isTwoFactorCodeValid: Bool {
        let trimmed = twoFactorCode.trimmingCharacters(in: .whitespaces)
        if useRecoveryCode {
            return trimmed.count == 10 && trimmed.lowercased().allSatisfy { "0123456789abcdef".contains($0) }
        }
        return trimmed.count == 6 && trimmed.allSatisfy(\.isNumber)
    }

    // MARK: - View Body
    var body: some View {
        // Scrolls so that every way to sign in stays reachable on a small phone.
        ScrollView {
            VStack(spacing: 20) {
                Image(systemName: "lock.shield.fill").font(.system(size: 80)).foregroundColor(.blue)
                    // Let taps on this decorative icon fall through to the
                    // container's dismiss-keyboard gesture (issue #205).
                    .allowsHitTesting(false)
                if twoFactorChallengeToken != nil {
                    twoFactorSection
                } else {
                    loginSection
                }
            }
            .padding()
        }
        .scrollBounceBehavior(.basedOnSize)
        .scrollDismissesKeyboard(.immediately)
        .dismissKeyboardOnTap { focusedField = nil }
        .onSubmit { focusedField = nil }
        .navigationTitle(twoFactorChallengeToken != nil ? "Two-Factor Login" : "Login")
        .navigationDestination(for: String.self) { routeName in if routeName == "RequestResetView" { RequestResetView(api: api, keychainHelper: keychainHelper) } }
        .alert("Login Failed", isPresented: $showingErrorAlert) { Button("OK") {}.accessibilityIdentifier("LoginFailedOkButton") } message: { Text(errorMessage ?? "An unknown error occurred.") }
        // Reading the terms or the policy comes back to the alert, so the token
        // isn't lost.
        .modifier(PolicyAgreementPrompt(
            title: GVOAppConstants.googleSignUpConsentTitle,
            message: GVOAppConstants.googleSignUpConsentIntro,
            agreeLabel: "Agree and Create Account",
            declineLabel: "Cancel",
            isPresented: showingGoogleConsent,
            onAgree: {
                showingGoogleConsent = false
                acceptPoliciesAndSignUp()
            },
            onDecline: {
                showingGoogleConsent = false
                pendingGoogleIdToken = nil
            }
        ))
    }

    @ViewBuilder
    private var loginSection: some View {
        // Both fields below drop their content type under UI testing. A
        // `.username`/`.password` pairing makes iOS surface the AutoFill /
        // strong-password QuickType panel, which steals focus and breaks
        // typing; real users keep the credential types.
        //
        // Suppressing is only half of it, and deliberately the weaker half.
        // `.oneTimeCode` was tried here (issue #377) to opt the secure field
        // out of password AutoFill outright and made things worse — the field
        // then never took keyboard focus at all in CI, so every login failed.
        // Dropping the type makes the panel less likely; the test helper
        // dismissing it is what actually carries this.
        TextField("Username or Email", text: $usernameOrEmail).padding().background(Color(.systemGray6)).cornerRadius(10).textContentType(isUITesting() ? nil : .username).autocapitalization(.none).keyboardType(.emailAddress)
            .focused($focusedField, equals: .usernameOrEmail)
            .accessibilityIdentifier("UsernameOrEmailTextField")
        SecureField("Password", text: $password).padding().background(Color(.systemGray6)).cornerRadius(10).textContentType(isUITesting() ? nil : .password)
            .focused($focusedField, equals: .password)
            .accessibilityIdentifier("PasswordSecureField")
        Toggle("Remember Me", isOn: $rememberMe)
            .accessibilityIdentifier("RememberMeToggle")
        if isLoading { ProgressView().padding() } else {
            Button(action: login) { Text("Login").font(.headline).fontWeight(.semibold).foregroundColor(.white).padding().frame(maxWidth: .infinity).background(usernameOrEmail.isEmpty || password.isEmpty ? Color.gray : Color.blue).cornerRadius(12) }.disabled(usernameOrEmail.isEmpty || password.isEmpty).accessibilityIdentifier("LoginButton")
        }
        NavigationLink(value: "RequestResetView") {
            Text("Forgot Password?")
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .accessibilityIdentifier("ForgotPasswordButton")

        HStack {
            VStack { Divider() }
            Text("or").font(.footnote).foregroundColor(.secondary)
            VStack { Divider() }
        }
        Button(action: signInWithPasskey) {
            Label("Sign in with a passkey", systemImage: "person.badge.key.fill").fontWeight(.semibold)
        }
        .disabled(isLoading)
        .accessibilityIdentifier("PasskeySignInButton")

        // Hidden outright when this build has no Google client ID, rather than
        // shown as a button that could only ever fail (see GoogleSignInConfig).
        if googleSignIn.isConfigured {
            Button(action: signInWithGoogle) {
                HStack {
                    Image(systemName: "g.circle.fill")
                    Text("Sign in with Google").font(.headline).fontWeight(.semibold)
                }
                .foregroundColor(.white)
                .padding().frame(maxWidth: .infinity)
                .background(isLoading ? Color.gray : Color.black)
                .cornerRadius(12)
            }
            .disabled(isLoading)
            .accessibilityIdentifier("GoogleSignInButton")
        }
    }

    @ViewBuilder
    private var twoFactorSection: some View {
        Text(useRecoveryCode
             ? "Enter one of your recovery codes. Each code works only once."
             : "Enter the 6-digit code from your authenticator app.")
            .font(.subheadline)
            .foregroundColor(.secondary)
            .multilineTextAlignment(.center)
        TextField(useRecoveryCode ? "Recovery Code" : "Authenticator Code", text: $twoFactorCode)
            .padding().background(Color(.systemGray6)).cornerRadius(10)
            .textContentType(.oneTimeCode)
            .keyboardType(useRecoveryCode ? .asciiCapable : .numberPad)
            .autocapitalization(.none)
            .focused($focusedField, equals: .twoFactorCode)
            .accessibilityIdentifier("TwoFactorCodeTextField")
        if isLoading { ProgressView().padding() } else {
            Button(action: verifyTwoFactorCode) { Text("Verify").font(.headline).fontWeight(.semibold).foregroundColor(.white).padding().frame(maxWidth: .infinity).background(isTwoFactorCodeValid ? Color.blue : Color.gray).cornerRadius(12) }.disabled(!isTwoFactorCodeValid).accessibilityIdentifier("VerifyTwoFactorButton")
        }
        Button(useRecoveryCode ? "Use an authenticator code instead" : "Use a recovery code instead") {
            useRecoveryCode.toggle()
            twoFactorCode = ""
        }
        .disabled(isLoading)
        .accessibilityIdentifier("ToggleRecoveryCodeButton")
        Button("Back to login") {
            twoFactorChallengeToken = nil
            twoFactorCode = ""
            useRecoveryCode = false
        }
        // Disabled while a verification request is in flight so the task can't
        // complete and log the user in after they've navigated back.
        .disabled(isLoading)
        .accessibilityIdentifier("BackToLoginButton")
    }

    // MARK: - Updated Login Action
    private func login() {
        Task {
            isLoading = true
            do {
                let responseData = try await api.loginUser(usernameOrEmail: usernameOrEmail, password: password, rememberMe: String(rememberMe), ip: "127.0.0.1")

                // A 2FA-enrolled account answers with a challenge, not a
                // session; swap to the code-entry step (issue #348).
                if let challenge = try? JSONDecoder().decode(TwoFactorRequiredFields.self, from: responseData),
                   challenge.twoFactorRequired {
                    twoFactorChallengeToken = challenge.challengeToken
                    twoFactorCode = ""
                    isLoading = false
                    return
                }

                let loginDetails = try JSONDecoder().decode(LoginResponseFields.self, from: responseData)
                try completeLogin(with: loginDetails)
            } catch let error as APIError {
                handleLoginError(error)
            } catch {
                errorMessage = "Login failed. Please check your credentials and try again."
                showingErrorAlert = true
                NSLog("%@", "🔴 Login failed with error: \(error)")
            }
            isLoading = false
        }
    }

    // MARK: - Passkey Action (issue #694)
    private func signInWithPasskey() {
        focusedField = nil
        Task {
            isLoading = true
            do {
                let options = try JSONDecoder().decode(
                    PasskeyOptionsFields<PasskeyRequestOptions>.self, from: await api.getPasskeyLoginOptions())
                let credential = try await passkeys.signIn(options.publicKey)
                let responseData = try await api.loginWithPasskey(credential: credential, rememberMe: String(rememberMe))
                try completeLogin(with: JSONDecoder().decode(LoginResponseFields.self, from: responseData))
            } catch PasskeyError.cancelled {
                // Closing the sheet is a choice, not a failure.
            } catch let error as PasskeyError {
                errorMessage = error.message
                showingErrorAlert = true
            } catch let error as APIError where error.isAccountBanned || error.isEmailNotVerified {
                handleLoginError(error)
            } catch {
                errorMessage = error.userFacingMessage
                showingErrorAlert = true
                NSLog("%@", "🔴 Passkey login failed with error: \(error)")
            }
            isLoading = false
        }
    }

    // MARK: - Google Sign-In Action (issue #10)
    private func signInWithGoogle() {
        Task {
            isLoading = true
            do {
                let idToken = try await googleSignIn.signIn()
                await exchangeGoogleToken(idToken, acceptedPolicies: false)
            } catch GoogleSignInError.cancelled {
                // Dismissing Google's sheet is a choice, not a failure — say
                // nothing rather than popping an alert over it.
                NSLog("%@", "Google sign-in cancelled by the user.")
            } catch let error as GoogleSignInError {
                errorMessage = error.errorDescription
                showingErrorAlert = true
                NSLog("%@", "🔴 Google sign-in failed with error: \(error)")
            } catch {
                errorMessage = GVOAppConstants.googleSignInFailedMessage
                showingErrorAlert = true
                NSLog("%@", "🔴 Google sign-in failed with error: \(error)")
            }
            isLoading = false
        }
    }

    /// The consent alert's "Agree": retry the held token, this time with consent.
    private func acceptPoliciesAndSignUp() {
        guard let idToken = pendingGoogleIdToken else { return }
        pendingGoogleIdToken = nil
        Task {
            isLoading = true
            await exchangeGoogleToken(idToken, acceptedPolicies: true)
            isLoading = false
        }
    }

    /// Trades a Google ID token for a session. The first attempt never claims
    /// consent: an existing member needs none, and if the token belongs to
    /// nobody yet the backend refuses with `policy_acceptance_required` — the
    /// cue to show the privacy policy and terms and ask before an account is
    /// created.
    private func exchangeGoogleToken(_ idToken: String, acceptedPolicies: Bool) async {
        do {
            let responseData = try await api.loginWithGoogle(idToken: idToken, rememberMe: String(rememberMe), acceptedPolicies: acceptedPolicies, ip: "127.0.0.1")

            // A 2FA-enrolled account answers with a challenge here too:
            // holding the Google account is a first factor, not a way past
            // the second.
            if let challenge = try? JSONDecoder().decode(TwoFactorRequiredFields.self, from: responseData),
               challenge.twoFactorRequired {
                twoFactorChallengeToken = challenge.challengeToken
                twoFactorCode = ""
                isLoading = false
                return
            }

            let loginDetails = try JSONDecoder().decode(LoginResponseFields.self, from: responseData)
            try completeLogin(with: loginDetails, acceptedPolicies: acceptedPolicies)
        } catch let error where GoogleSignUpConsent.isRequired(by: error) {
            // Not a failure: this sign-in would create an account. Ask first.
            pendingGoogleIdToken = idToken
            showingGoogleConsent = true
        } catch let error as APIError {
            handleGoogleSignInError(error)
        } catch {
            errorMessage = GVOAppConstants.googleSignInFailedMessage
            showingErrorAlert = true
            NSLog("%@", "🔴 Google sign-in failed with error: \(error)")
        }
    }

    /// The backend answers login/google/ with stable codes rather than prose
    /// (see backend/user_system/constants.py), so the copy lives here. Anything
    /// unrecognized falls through to the shared password-login handling, which
    /// already reports transport failures readably.
    private func handleGoogleSignInError(_ error: APIError) {
        guard case .serverError(_, let code) = error else {
            handleLoginError(error)
            return
        }
        switch code {
        case GVOAppConstants.googleEmailUnverifiedError:
            errorMessage = GVOAppConstants.googleEmailUnverifiedMessage
        case GVOAppConstants.googleEmailAmbiguousError:
            errorMessage = GVOAppConstants.googleEmailAmbiguousMessage
        case GVOAppConstants.googleSignInUnavailableError:
            errorMessage = GVOAppConstants.googleSignInUnavailableMessage
        case GVOAppConstants.invalidGoogleTokenError:
            errorMessage = GVOAppConstants.googleSignInFailedMessage
        default:
            handleLoginError(error)
            return
        }
        showingErrorAlert = true
        NSLog("%@", "🔴 Google sign-in rejected with code: \(code)")
    }

    // MARK: - Two-Factor Verify Action
    private func verifyTwoFactorCode() {
        guard let challengeToken = twoFactorChallengeToken else { return }
        Task {
            isLoading = true
            do {
                let trimmed = twoFactorCode.trimmingCharacters(in: .whitespaces)
                let responseData = try await api.loginUser2FA(
                    challengeToken: challengeToken,
                    totpCode: useRecoveryCode ? nil : trimmed,
                    // Recovery codes are sent lowercased to match the backend pattern.
                    recoveryCode: useRecoveryCode ? trimmed.lowercased() : nil,
                    ip: "127.0.0.1"
                )
                let loginDetails = try JSONDecoder().decode(LoginResponseFields.self, from: responseData)
                try completeLogin(with: loginDetails)
            } catch let error as APIError {
                if case .serverError(_, let message) = error, message == GVOAppConstants.invalidTwoFactorChallengeError {
                    // The challenge timed out (or was invalidated): start over
                    // from the default authenticator-code entry.
                    twoFactorChallengeToken = nil
                    twoFactorCode = ""
                    useRecoveryCode = false
                    errorMessage = "Your login expired. Please sign in again."
                    showingErrorAlert = true
                } else {
                    handleLoginError(error)
                }
            } catch {
                errorMessage = "Verification failed. Please try again."
                showingErrorAlert = true
                NSLog("%@", "🔴 Two-factor login failed with error: \(error)")
            }
            isLoading = false
        }
    }

    /// Shared tail of both login steps: persist the session and tokens.
    /// `acceptedPolicies` is true when this sign-in follows the Google consent
    /// dialog, where the user has just agreed to the privacy policy.
    private func completeLogin(with loginDetails: LoginResponseFields, acceptedPolicies: Bool = false) throws {
        guard let userId = loginDetails.userId else {
            throw NSError(domain: "LoginError", code: 0, userInfo: [NSLocalizedDescriptionKey: "Login failed: server did not return a user ID."])
        }

        // A first Google sign-in creates the account, so it is a registration
        // too: offer the opening tutorial (#589). Before login, which shows Home.
        if loginDetails.createdAccount == true {
            TutorialStore().markPending(userId: userId)
        }

        // MARK: - Securely Store Token in Keychain
        authManager.login(with: UserSession(sessionToken: loginDetails.sessionManagementToken, username: loginDetails.username ?? usernameOrEmail, userId: userId, isIdentityVerified: false))
        // A sign-in checks the re-accept question afresh (#620); someone who
        // answered it in the Google consent dialog a moment ago isn't asked twice.
        if acceptedPolicies {
            authManager.acceptPrivacyPolicy()
        }

        NSLog("%@", "✅ Session token securely saved to Keychain.")

        // Store "Remember Me" tokens if they exist and toggle is on
        if rememberMe, let seriesId = loginDetails.seriesIdentifier, let cookieToken = loginDetails.loginCookieToken {
            // We can store a simple struct for these tokens
            struct RememberMeTokens: Codable { let seriesId: String; let cookieToken: String }
            let tokens = RememberMeTokens(seriesId: seriesId, cookieToken: cookieToken)
            try keychainHelper.save(tokens, for: keychainService, account: rememberMeAccount)
            NSLog("%@", "🔑 Remember Me tokens saved to Keychain.")
        } else {
            // If "Remember Me" is off, ensure any old tokens are deleted.
            try keychainHelper.delete(service: keychainService, account: rememberMeAccount)
        }
    }

    private func handleLoginError(_ error: APIError) {
        if error.isAccountBanned {
            errorMessage = GVOAppConstants.accountSuspendedMessage
        } else if error.isEmailNotVerified {
            errorMessage = GVOAppConstants.emailNotVerifiedMessage
        } else if case .serverError(_, let message) = error {
            errorMessage = message
        } else {
            // Transport/status-code failures (timeouts, 5xx) aren't a
            // credentials problem — show what actually went wrong.
            errorMessage = error.userFacingMessage
        }
        showingErrorAlert = true
        NSLog("%@", "🔴 Login failed with error: \(error)")
    }
}

#Preview {
    LoginView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper).environmentObject(PreviewHelpers.authManager)
}
