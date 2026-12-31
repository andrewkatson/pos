//
//  Register.swift
//  Vibes
//
//  Created by Andrew Katson on 10/6/25.
//

import SwiftUI

import SwiftUI

struct RegisterView: View {
    // Dependencies passed from the parent view
    let api: Networking
    let keychainHelper: KeychainHelperProtocol
    
    // MARK: Envrionment Properties
    @EnvironmentObject var authManager: AuthenticationManager
    
    @Binding var path: NavigationPath

    // MARK: - State Properties
    @State private var username = ""
    @State private var email = ""
    @State private var password = ""
    @State private var confirmPassword = ""
    @State private var dateOfBirth = Date()

    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var showingErrorAlert = false
    @State private var showingPolicies = false
    // The terms are accepted in the same alert as the privacy policy; this sheet
    // is how they can be read first, since a signed-out user cannot reach
    // Settings (issue #493).
    @State private var showingTermsOfService = false
    // Set while the terms were opened from the agreement alert, which comes
    // back once they close (issue #632).
    @State private var returnsToPolicies = false

    // Optional positive interests collected during sign-up (issues #446/#35),
    // sent along in the register call since the account has no session yet.
    @State private var interestOptions: [InterestOption] = []
    @State private var selectedInterestSlugs: [String] = []
    @State private var freeformInterests: [String] = []

    // Which field currently owns the keyboard. Cleared (set to nil) to dismiss
    // the keyboard through SwiftUI's focus system — the only dismissal that
    // sticks; see KeyboardDismiss.swift (issue #205).
    private enum Field: Hashable { case username, email, password, confirmPassword }
    @FocusState private var focusedField: Field?
    
    // Unique identifiers for Keychain
    private let keychainService = GVOAppConstants.keychainService
    private let sessionAccount = "userSessionToken"

    // MARK: - Computed Properties for Validation
    private var isPasswordMatching: Bool {
        // Don't show an error if confirm password field is empty
        if confirmPassword.isEmpty {
            return true
        }
        return password == confirmPassword
    }

    private var isFormValid: Bool {
        AuthRequirements.allMet(AuthRequirements.username(username))
            && !email.isEmpty
            && AuthRequirements.allMet(AuthRequirements.password(password))
            && password == confirmPassword
    }

    // MARK: - View Body
    var body: some View {
        // Wrap the form in a ScrollView so that when the keyboard covers the
        // lower fields, the user can scroll to reach them and the Register
        // button (issue #277). The GeometryReader + minHeight keeps the button
        // anchored to the bottom when the keyboard is down, preserving the
        // original layout; with the keyboard up the content simply scrolls.
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: 15) {
                    Text("Create Account")
                .font(.largeTitle).fontWeight(.bold)
                .padding(.bottom, 20)
                // Let taps on this decorative title fall through to the
                // container's dismiss-keyboard gesture (issue #205).
                .allowsHitTesting(false)

            // MARK: - Input Fields
            TextField("Username", text: $username)
                .padding()
                .background(Color(.systemGray6))
                .cornerRadius(10)
                // Under UI testing, drop the credential content types (here and on
                // the password fields below). iOS offers "Automatic Strong Passwords"
                // when it recognizes a credential form — a `.username` field followed
                // by a secure field — and that floating QuickType panel steals focus
                // and breaks typing in the UI tests. Nulling `.username` stops iOS
                // from classifying the screen as a sign-up form at all.
                .textContentType(isUITesting() ? nil : .username)
                .autocapitalization(.none)
                .focused($focusedField, equals: .username)
                .accessibilityIdentifier("UsernameTextField")
            if !username.isEmpty {
                RequirementHints(requirements: AuthRequirements.username(username))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 4)
            }

            TextField("Email", text: $email)
                .padding()
                .background(Color(.systemGray6))
                .cornerRadius(10)
                .textContentType(.emailAddress)
                .autocapitalization(.none)
                .keyboardType(.emailAddress)
                .focused($focusedField, equals: .email)
                .accessibilityIdentifier("EmailTextField")

            SecureField("Password", text: $password)
                .padding()
                .background(Color(.systemGray6))
                .cornerRadius(10)
                // Disable the automatic "Use Strong Password" AutoFill prompt
                // during UI tests, where it would block interaction. Real users
                // still get the new-password content type.
                .textContentType(isUITesting() ? nil : .newPassword)
                .focused($focusedField, equals: .password)
                .accessibilityIdentifier("PasswordSecureField")
            if !password.isEmpty {
                RequirementHints(requirements: AuthRequirements.password(password))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 4)
            }
            SecureField("Confirm Password", text: $confirmPassword)
                .padding()
                .background(Color(.systemGray6))
                .cornerRadius(10)
                .textContentType(isUITesting() ? nil : .newPassword)
                .focused($focusedField, equals: .confirmPassword)
                .accessibilityIdentifier("ConfirmPasswordSecureField")
            
            DatePicker("Date of Birth", selection: $dateOfBirth, displayedComponents: .date)
                .datePickerStyle(.compact)
                .padding()
                .background(Color(.systemGray6))
                .cornerRadius(10)
                .accessibilityIdentifier("DateOfBirthPicker")
            
            // Real-time password mismatch warning
            if !isPasswordMatching {
                Text("Passwords do not match.")
                    .font(.caption)
                    .foregroundColor(.red)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }

            // MARK: - Interests (optional, issues #446/#35)
            VStack(alignment: .leading, spacing: 8) {
                Text("Interests (optional)")
                    .font(.headline)
                    .frame(maxWidth: .infinity, alignment: .leading)
                InterestPickerView(
                    options: interestOptions,
                    selectedSlugs: selectedInterestSlugs,
                    freeformTerms: freeformInterests,
                    rejected: [],
                    isBusy: isLoading,
                    onToggle: { toggleInterest($0) },
                    onAddFreeform: { addFreeformInterests($0) },
                    onRemoveFreeform: { removeFreeformInterest($0) }
                )
            }

            Spacer()

            if isLoading {
                ProgressView()
            } else {
                // The button opens the text so it can be read beforehand (issue
                // #493). The agreement itself, to the terms and the privacy
                // policy, is the alert Register puts up (issue #632). Kept above
                // the Register button so that button stays the last thing in
                // the scroll view, where the UI tests reach for it.
                VStack(spacing: 2) {
                    Text("By creating an account you agree to our")
                        .font(.footnote)
                        .foregroundColor(.secondary)
                    Button("Terms of Service") {
                        showingTermsOfService = true
                    }
                    .font(.footnote)
                    .accessibilityIdentifier("RegisterTermsOfServiceButton")
                }
                .padding(.bottom, 4)

                Button(action: { showingPolicies = true }) {
                    Text("Register")
                        .font(.headline)
                        .fontWeight(.semibold)
                        .foregroundColor(.white)
                        .padding()
                        .frame(maxWidth: .infinity)
                        .background(isFormValid ? Color.blue : Color.gray)
                        .cornerRadius(12)
                }
                    .disabled(!isFormValid)
                    .accessibilityIdentifier("RegisterButton")
                }
                }
                .padding()
                // Fill at least the viewport so the Spacer keeps the button at
                // the bottom when there's room, while still allowing the content
                // to scroll once the keyboard shrinks the visible area (#277).
                .frame(minHeight: proxy.size.height)
            }
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap { focusedField = nil }
            .onSubmit { focusedField = nil }
            .task { await loadInterestOptions() }
            .navigationTitle("Register")
            .navigationBarTitleDisplayMode(.inline)
            .alert("Registration Failed", isPresented: $showingErrorAlert) {
                Button("OK") { }
            } message: {
                Text(errorMessage ?? "An unknown error occurred.")
            }
            .alert(GVOAppConstants.registerPoliciesTitle, isPresented: $showingPolicies) {
                Button("Agree") {
                    register()
                }
                Button("Read Terms of Service") {
                    returnsToPolicies = true
                    showingTermsOfService = true
                }
                Button("Cancel", role: .cancel) { }
            } message: {
                Text(GVOAppConstants.registerPoliciesIntro + "\n\n" + GVOAppConstants.privacyPolicyText)
            }
            .sheet(isPresented: $showingTermsOfService, onDismiss: {
                guard returnsToPolicies else { return }
                returnsToPolicies = false
                showingPolicies = true
            }) {
                TermsOfServiceView()
            }
        }
    }

    // MARK: - Registration Action
    /// Load the preset bucket vocabulary (public endpoint). Best-effort: on
    /// failure the picker just shows no presets and freeform entry still works.
    private func loadInterestOptions() async {
        guard interestOptions.isEmpty else { return }
        if let data = try? await api.getInterestOptions(),
           let response = try? JSONDecoder().decode(InterestOptionsResponse.self, from: data) {
            interestOptions = response.options
        }
    }

    private func toggleInterest(_ slug: String) {
        if let index = selectedInterestSlugs.firstIndex(of: slug) {
            selectedInterestSlugs.remove(at: index)
        } else {
            selectedInterestSlugs.append(slug)
        }
    }

    private func addFreeformInterests(_ terms: [String]) {
        var seen = Set(freeformInterests.map { $0.lowercased() })
        for term in terms {
            let key = term.lowercased()
            if !seen.contains(key) && freeformInterests.count < GVOAppConstants.maxFreeformInterests {
                seen.insert(key)
                freeformInterests.append(term)
            }
        }
    }

    private func removeFreeformInterest(_ term: String) {
        freeformInterests.removeAll { $0 == term }
    }

    private func register() {
        Task {
            isLoading = true
            do {
                let formatter = DateFormatter()
                formatter.dateFormat = "yyyy-MM-dd"
                let dateString = formatter.string(from: dateOfBirth)
                
                // The session the response carries is deliberately not kept
                // (the account can't act until email verification). We only
                // pull out the new member's join number (issue #198) to greet
                // them — decoded with `try?` so a decode failure can never
                // strand a successfully registered user on the form.
                let data = try await api.register(
                    username: username,
                    email: email,
                    password: password,
                    rememberMe: "false", // We don't need remember me on registration
                    ip: "127.0.0.1",
                    dateOfBirth: dateString,
                    interestCategories: selectedInterestSlugs,
                    interestFreeform: freeformInterests
                )
                let registered = try? JSONDecoder().decode(RegisterResponse.self, from: data)
                let membershipNumber = registered?.membershipNumber
                // Offer the opening tutorial once they first reach Home (#589).
                if let userId = registered?.userId {
                    TutorialStore().markPending(userId: userId)
                }

                // The account can't do anything until the emailed verification
                // link is used (issue #237), so don't keep the registration
                // session — send the user to the "check your email" screen
                // (which welcomes them with their number) and have them log in
                // after verifying.
                NSLog("%@", "✅ Registration successful. Awaiting email verification.")
                path.append(CheckEmailRoute(email: email, membershipNumber: membershipNumber))

            } catch let error as APIError {
                if case .serverError(_, let message) = error {
                    errorMessage = message
                } else {
                    // Transport/status-code failures (timeouts, 5xx) aren't a
                    // duplicate-account problem — show what actually went wrong.
                    errorMessage = error.userFacingMessage
                }
                showingErrorAlert = true
                NSLog("%@", "🔴 Registration failed: \(error)")
            } catch {
                errorMessage = "This username or email may already be taken. Please try again."
                showingErrorAlert = true
                NSLog("%@", "🔴 Registration failed: \(error)")
            }
            isLoading = false
        }
    }
}


// MARK: - Preview
#Preview {
    // Provide a constant binding for the preview to work
    @Previewable @State var path = NavigationPath()
    
    NavigationStack(path: $path) {
        RegisterView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper, path: $path).environmentObject(PreviewHelpers.authManager)
    }
}
