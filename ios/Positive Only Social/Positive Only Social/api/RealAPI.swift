//
//  RealAPI.swift
//  Vibes
//
//  Created by Andrew Katson on 10/5/25.
//

import Foundation

// MARK: - API Error Definition
/// Defines specific errors that can occur during an API call.
///
enum APIError: Error, LocalizedError {
    case invalidURL
    case badServerResponse(statusCode: Int)
    case serverError(statusCode: Int, serverMessage: String)
    case requestFailed(Error)
    case decodingError(Error)
    case encodingError(Error)

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "The URL provided was invalid."
        case .badServerResponse(let statusCode):
            return "The server returned an unsuccessful status code: \(statusCode)."
        case .serverError(_, let message):
            return message
        case .requestFailed(let error):
            return "The network request failed: \(error.localizedDescription)."
        case .decodingError(let error):
            return "Failed to decode the server response: \(error.localizedDescription)."
        case .encodingError(let error):
            return "Failed to encode the request body: \(error.localizedDescription)."
        }
    }
}

// MARK: - Device User-Agent
/// The User-Agent sent with every API request, e.g.
/// "Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone16,2)".
///
/// The backend names the device in new-login emails from it, and uses it to
/// tell one device from another (backend/user_system/device_identity.py, which
/// matches on the "Vibes-iOS/" prefix). URLSession's default,
/// "<app>/<build> CFNetwork/… Darwin/…", says neither.
enum DeviceUserAgent {
    static let value: String = {
        let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        let os = ProcessInfo.processInfo.operatingSystemVersion
        return "Vibes-iOS/\(appVersion ?? "unknown") "
            + "(iOS \(os.majorVersion).\(os.minorVersion).\(os.patchVersion); \(hardwareModel))"
    }()

    /// The hardware identifier, such as "iPhone16,2". `UIDevice.model` is only
    /// "iPhone", which would make every iPhone look like the same device.
    private static var hardwareModel: String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { bytes in
            String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        }
    }
}

// MARK: - Install ID
/// A random ID this install makes up for itself and sends when signing in, so
/// the backend can tell it from another device of the same model when deciding
/// whether to send a new-login email (issue #693).
///
/// It says nothing about the hardware or the person. It is kept in the
/// keychain, next to the session, because `KeychainHelper` stores items as
/// "this device only": a backup restored onto a second iPhone doesn't bring it
/// along, which would give both the same ID. Like the session, it can outlive
/// deleting the app.
enum InstallID {
    private static let service = "positive-only-social.install"
    private static let account = "installId"
    private static let lock = NSLock()

    static var value: String? { value(in: KeychainHelper()) }

    /// The ID, created on first use. Nil if the keychain can't be used: an ID
    /// that changed every time would make each login look like a new device,
    /// and signing in works without one.
    static func value(in keychain: KeychainHelperProtocol) -> String? {
        lock.lock()
        defer { lock.unlock() }
        do {
            if let saved = try keychain.load(String.self, from: service, account: account) {
                return saved
            }
            let created = UUID().uuidString.lowercased()
            try keychain.save(created, for: service, account: account)
            return created
        } catch {
            return nil
        }
    }
}

// MARK: - Real API Implementation
/// A concrete class that implements the APIProtocol to make live network requests.
final class RealAPI: Networking {
    
    /// The base URL for all API endpoints. Remember to replace this with your actual server address.
    private let baseURL = "https://api.smiling.social/user_index/"
    
    /// Defines the HTTP methods used by the API.
    private enum HTTPMethod: String {
        case get = "GET"
        case post = "POST"
    }
    
    // MARK: - Request Body Structs
    // Defines all Encodable structs used for JSON request bodies.
    
    private struct RegisterBody: Encodable {
        let username: String
        let email: String
        let password: String
        let remember_me: String
        let ip: String
        let date_of_birth: String
        // Positive interest picks (issues #446/#35). Empty arrays encode
        // harmlessly — the backend skips them when both are empty.
        let interest_categories: [String]
        let interest_freeform: [String]
        // Register is only ever called from RegisterView's privacy-policy
        // alert, after the user tapped Ok, so the backend can record when they
        // agreed, and to the version of the texts this build shows.
        var accepted_policies: Bool = true
        var policy_version: String = GVOAppConstants.policyVersion
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }

    private struct AcceptPoliciesBody: Encodable {
        let policy_version: String
    }

    private struct VerifyIdentityBody: Encodable {
        let date_of_birth: String
    }
    
    private struct LoginBody: Encodable {
        let username_or_email: String
        let password: String
        let remember_me: String
        let ip: String
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }

    private struct GoogleLoginBody: Encodable {
        let id_token: String
        let remember_me: String
        let accepted_policies: Bool
        // The version of the policies this build showed; only sent with consent.
        let policy_version: String?
        let ip: String
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }
    
    private struct RememberMeBody: Encodable {
        let session_management_token: String
        let series_identifier: String
        let login_cookie_token: String
        let ip: String
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }

    // TODO(#331): see above — covered by the same file-wide naming refactor.
    // Exactly one of totp_code / recovery_code is set; JSONEncoder omits the
    // nil one, matching the backend's exactly-one-of validation.
    private struct Login2FABody: Encodable {
        let challenge_token: String
        let totp_code: String?
        let recovery_code: String?
        let ip: String
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }

    private struct PasskeyLoginBody: Encodable {
        let credential: PasskeyCredential
        let remember_me: String
        // Left out of the JSON when nil.
        var device_id: String? = InstallID.value
    }

    // Only the proofs that apply are sent; a nil one is omitted.
    private struct StartAddingPasskeyBody: Encodable {
        let password: String?
        let id_token: String?
        let totp_code: String?
        let recovery_code: String?
    }

    private struct FinishAddingPasskeyBody: Encodable {
        let credential: PasskeyCredential
        let name: String
    }

    private struct ConfirmTotpBody: Encodable {
        let password: String
        let totp_code: String
    }

    private struct DisableTotpBody: Encodable {
        let password: String
        let totp_code: String?
        let recovery_code: String?
    }
    
    // The current password is `password` and the replacement is `new_password`,
    // matching the backend's change_password fields.
    private struct ChangePasswordBody: Encodable {
        let password: String
        let new_password: String
    }

    private struct ChangeUsernameBody: Encodable {
        let username: String
    }

    /// Exactly one of `password` / `idToken` is sent; a nil one is omitted.
    private struct RequestEmailChangeBody: Encodable {
        let email: String
        let password: String?
        let idToken: String?

        enum CodingKeys: String, CodingKey {
            case email
            case password
            case idToken = "id_token"
        }
    }

    private struct ResetPasswordBody: Encodable {
        let username: String
        let email: String
        let password: String
        let reset_token: String
    }

    private struct RequestResetBody: Encodable {
        let username_or_email: String
    }

    private struct VerifyResetBody: Encodable {
        let username_or_email: String
        let verification_token: String
    }

    // TODO(#331): adopt camelCase + CodingKeys across every request-body struct
    // in this file in one pass, mapping back to the backend's snake_case JSON.
    private struct VerifyEmailBody: Encodable {
        let verification_token: String
    }

    // TODO(#331): see above — covered by the same file-wide naming refactor.
    private struct ResendVerificationEmailBody: Encodable {
        let username_or_email: String
    }
    
    private struct MakePostBody: Encodable {
        // Nil for a text-only post (#307); JSONEncoder omits nil fields.
        let image_url: String?
        let caption: String
        // Nil defaults to public on the backend (issue #392); omitted when nil.
        let audience: String?
        // Whole-caption font + whole-tile background color keys (issue #318).
        let caption_font: String
        let background_color: String
        // Turns off commenting from the moment the post is created (issue #492).
        let comments_disabled: Bool
        // The uploaded image is the original, and that original's hash, which is
        // omitted when nil (issue #651).
        let uncompressed: Bool
        let image_sha256: String?
    }

    private struct FollowBody: Encodable {
        // Nil uses the backend's default "following" bucket (issue #392).
        let category: String?
    }

    private struct CategoryBody: Encodable {
        let category: String
    }

    private struct ReplaceImageBody: Encodable {
        let image_url: String
        // Omitted when nil.
        let image_sha256: String?
    }

    private struct AudienceBody: Encodable {
        let audience: String
    }

    private struct EditPostBody: Encodable {
        let caption: String
    }

    private struct EditCommentBody: Encodable {
        let comment_text: String
        // Nil omits the field, which the backend reads as a plain comment.
        let body_formatting: [CommentFormatSpan]?
    }

    private struct ReportBody: Encodable { // Re-used for posts and comments
        let reason: String
    }

    private struct CommentBody: Encodable {
        let comment_text: String
        // Inline formatting spans (issue #318); nil omits the field.
        let body_formatting: [CommentFormatSpan]?
        // Nil defaults to public on the backend (issue #445); omitted when nil.
        let audience: String?
    }

    private struct SubmitAppealBody: Codable {
        let target_type: String
        let target_identifier: String
        let reason: String
    }

    private struct SetProfilePhotoBody: Encodable {
        let image_url: String
    }

    private struct SetBioBody: Encodable {
        let bio: String
    }

    private struct SetMoodBody: Encodable {
        let mood: String
    }

    private struct SetPrivacyBody: Encodable {
        let is_private: Bool
    }

    private struct SetInterestsBody: Encodable {
        let categories: [String]
        let freeform: [String]
    }

    private struct RegisterDeviceBody: Encodable {
        let platform: String
        let token: String
    }

    private struct SetNotificationPreferenceBody: Encodable {
        let type: String
        let enabled: Bool
    }

    // MARK: - Private Helpers
    
    /// Encodes an `Encodable` value into `Data`.
    /// - Throws: `APIError.encodingError` if serialization fails.
    private func encode<T: Encodable>(_ body: T) throws -> Data {
        do {
            let encoder = JSONEncoder()
            // Can configure encoder here if needed (e.g., date strategies)
            return try encoder.encode(body)
        } catch {
            throw APIError.encodingError(error)
        }
    }
    
    /// A generic helper function to perform a network request.
    /// - Parameter pathSegments: The components of the URL path that will be joined by `/`.
    /// - Parameter method: The HTTP method to use (e.g., .get, .post).
    /// - Parameter body: Optional `Data` to be sent as the request body (for POST).
    /// - Parameter authToken: Optional token for the `Authorization: Bearer` header.
    /// - Returns: The raw `Data` from the server response.
    /// - Throws: An `APIError` if the request fails at any stage.
    private func performRequest(
        pathSegments: [String],
        method: HTTPMethod,
        body: Data? = nil,
        authToken: String? = nil,
        queryItems: [URLQueryItem]? = nil
    ) async throws -> Data {

        // 1. Construct a safe URL from the path segments
        var urlComponents = URLComponents(string: baseURL)
        let basePath = urlComponents?.path ?? ""
        let path = pathSegments.map {
            // Ensure each path component is properly encoded
            $0.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? ""
        }.joined(separator: "/")

        let fullPath = basePath + path + "/"
        urlComponents?.path = fullPath.replacingOccurrences(of: "//", with: "/")
        if let queryItems, !queryItems.isEmpty {
            urlComponents?.queryItems = queryItems
        }

        guard let url = urlComponents?.url else {
            throw APIError.invalidURL
        }
        
        // 2. Create the request and set the method
        var request = URLRequest(url: url)
        request.httpMethod = method.rawValue
        
        // 3. Add Headers
        request.setValue(DeviceUserAgent.value, forHTTPHeaderField: GVOAppConstants.userAgentHeaderField)
        if let authToken = authToken {
            request.setValue("\(GVOAppConstants.bearer) \(authToken)", forHTTPHeaderField: GVOAppConstants.authHeaderField)
        }
        
        // 4. Add Body
        if let body = body {
            request.httpBody = body
            request.setValue(GVOAppConstants.requestType, forHTTPHeaderField: GVOAppConstants.httpHeaderField)
        }
        
        // 5. Perform the network call
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            
            // 6. Validate the HTTP response
            guard let httpResponse = response as? HTTPURLResponse else {
                throw APIError.badServerResponse(statusCode: -1) // Should not happen with HTTP/S
            }
            
            guard (200...299).contains(httpResponse.statusCode) else {
                // Try to extract the server's error message from the response body
                struct ServerErrorBody: Decodable { let error: String? }
                if let body = try? JSONDecoder().decode(ServerErrorBody.self, from: data),
                   let message = body.error {
                    // Only authenticated requests signal a forced logout: a
                    // banned login attempt is handled by the login screen.
                    // TODO: NotificationCenter here is a UIKit-era pattern.
                    // Replace with a more SwiftUI-native signal (e.g. an async
                    // stream or an injected observable the API holds) so the
                    // forced-logout path doesn't lean on global broadcast.
                    if authToken != nil && message == GVOAppConstants.accountBannedError {
                        NotificationCenter.default.post(name: .accountBanned, object: nil)
                    }
                    // An unverified email blocks every authenticated endpoint,
                    // so the local session is useless — drop it like a ban.
                    if authToken != nil && message == GVOAppConstants.emailNotVerifiedError {
                        NotificationCenter.default.post(name: .emailNotVerified, object: nil)
                    }
                    if let authToken, httpResponse.statusCode == 401,
                       message == GVOAppConstants.invalidSessionTokenError {
                        NotificationCenter.default.post(name: .sessionEnded, object: authToken)
                    }
                    throw APIError.serverError(statusCode: httpResponse.statusCode, serverMessage: sanitizeErrorMessage(message))
                }
                throw APIError.badServerResponse(statusCode: httpResponse.statusCode)
            }
            
            // 7. Return the response data
            return data
        } catch let error as APIError {
            throw error // Re-throw our specific API errors
        } catch {
            throw APIError.requestFailed(error) // Wrap other errors
        }
    }
    
    // MARK: - User & Session Management
    
    /// Creates a user if they do not exist.
    func register(username: String, email: String, password: String, rememberMe: String, ip: String, dateOfBirth: String, interestCategories: [String], interestFreeform: [String]) async throws -> Data {
        let body = RegisterBody(username: username, email: email, password: password, remember_me: rememberMe, ip: ip, date_of_birth: dateOfBirth, interest_categories: interestCategories, interest_freeform: interestFreeform)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentRegister],
            method: .post,
            body: requestBody
        )
    }
    
    /// Logs the user in if they exist.
    func loginUser(usernameOrEmail: String, password: String, rememberMe: String, ip: String) async throws -> Data {
        let body = LoginBody(username_or_email: usernameOrEmail, password: password, remember_me: rememberMe, ip: ip)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin],
            method: .post,
            body: requestBody
        )
    }
    
    /// Logs the user in using a "remember me" token.
    func loginUserWithRememberMe(sessionManagementToken: String, seriesIdentifier: String, loginCookieToken: String, ip: String) async throws -> Data {
        let body = RememberMeBody(
            session_management_token: sessionManagementToken,
            series_identifier: seriesIdentifier,
            login_cookie_token: loginCookieToken,
            ip: ip
        )
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin, GVOAppConstants.pathSegmentRemember],
            method: .post,
            body: requestBody
        )
    }
    
    /// Exchanges a Google ID token for a session, creating the account on the
    /// first sign-in. Can answer with a two-factor challenge, like loginUser.
    func loginWithGoogle(idToken: String, rememberMe: String, acceptedPolicies: Bool, ip: String) async throws -> Data {
        let body = GoogleLoginBody(
            id_token: idToken,
            remember_me: rememberMe,
            accepted_policies: acceptedPolicies,
            policy_version: acceptedPolicies ? GVOAppConstants.policyVersion : nil,
            ip: ip
        )
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin, GVOAppConstants.pathSegmentGoogle],
            method: .post,
            body: requestBody
        )
    }

    /// Second step of a two-factor login: exchanges the challenge for a session.
    func loginUser2FA(challengeToken: String, totpCode: String?, recoveryCode: String?, ip: String) async throws -> Data {
        let body = Login2FABody(challenge_token: challengeToken, totp_code: totpCode, recovery_code: recoveryCode, ip: ip)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin, GVOAppConstants.pathSegmentTwoFactor],
            method: .post,
            body: requestBody
        )
    }

    // MARK: - Passkeys (issue #694)

    func getPasskeyLoginOptions() async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin, GVOAppConstants.pathSegmentPasskey, GVOAppConstants.pathSegmentOptions],
            method: .post
        )
    }

    func loginWithPasskey(credential: PasskeyCredential, rememberMe: String) async throws -> Data {
        let requestBody = try encode(PasskeyLoginBody(credential: credential, remember_me: rememberMe))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogin, GVOAppConstants.pathSegmentPasskey],
            method: .post,
            body: requestBody
        )
    }

    func getPasskeys(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPasskeys],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getPasskeyGoogleNonce(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPasskeys, GVOAppConstants.pathSegmentGoogleNonce],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func startAddingPasskey(sessionManagementToken: String, password: String?, idToken: String?, totpCode: String?, recoveryCode: String?) async throws -> Data {
        let requestBody = try encode(StartAddingPasskeyBody(
            password: password, id_token: idToken, totp_code: totpCode, recovery_code: recoveryCode))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPasskeys, GVOAppConstants.pathSegmentRegister, GVOAppConstants.pathSegmentOptions],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    func finishAddingPasskey(sessionManagementToken: String, credential: PasskeyCredential, name: String) async throws -> Data {
        let requestBody = try encode(FinishAddingPasskeyBody(credential: credential, name: name))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPasskeys, GVOAppConstants.pathSegmentRegister],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    func deletePasskey(sessionManagementToken: String, passkeyId: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPasskeys, passkeyId, GVOAppConstants.pathSegmentDelete],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Starts TOTP enrollment.
    func setupTotp(sessionManagementToken: String) async throws -> Data {
        // This is a POST request, no body, with auth.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentTwoFactor, GVOAppConstants.pathSegmentTotp, GVOAppConstants.pathSegmentSetup],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Finishes TOTP enrollment with the account password and one working code.
    func confirmTotp(sessionManagementToken: String, password: String, totpCode: String) async throws -> Data {
        let body = ConfirmTotpBody(password: password, totp_code: totpCode)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentTwoFactor, GVOAppConstants.pathSegmentTotp, GVOAppConstants.pathSegmentConfirm],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Turns two-factor authentication off.
    func disableTotp(sessionManagementToken: String, password: String, totpCode: String?, recoveryCode: String?) async throws -> Data {
        let body = DisableTotpBody(password: password, totp_code: totpCode, recovery_code: recoveryCode)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentTwoFactor, GVOAppConstants.pathSegmentDisable],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Account (issues #194 / #197)

    /// Fetches the signed-in account's own username and email.
    func getCurrentUser(sessionManagementToken: String) async throws -> Data {
        // Authenticated GET, no body; scoped to the caller on the backend.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getSignedInDevices(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentDevices],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func signOutDevice(sessionManagementToken: String, deviceIdentifier: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentDevices,
                           deviceIdentifier, GVOAppConstants.pathSegmentSignOut],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func signOutOtherDevices(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentDevices,
                           GVOAppConstants.pathSegmentSignOutOthers],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Records that the signed-in user accepted the terms and privacy policy (#620).
    func acceptPolicies(sessionManagementToken: String, policyVersion: String) async throws -> Data {
        let requestBody = try encode(AcceptPoliciesBody(policy_version: policyVersion))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPolicies, GVOAppConstants.pathSegmentAccept],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Changes the signed-in account's password.
    func changePassword(sessionManagementToken: String, currentPassword: String, newPassword: String) async throws -> Data {
        let body = ChangePasswordBody(password: currentPassword, new_password: newPassword)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPassword, GVOAppConstants.pathSegmentChange],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Renames the signed-in account (issue #594).
    func changeUsername(sessionManagementToken: String, newUsername: String) async throws -> Data {
        let requestBody = try encode(ChangeUsernameBody(username: newUsername))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentUsername],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Asks to move the signed-in account to a new email (issue #594).
    func requestEmailChange(sessionManagementToken: String, email: String, password: String?, idToken: String?) async throws -> Data {
        let requestBody = try encode(RequestEmailChangeBody(email: email, password: password, idToken: idToken))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentEmail],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Withdraws a pending email change (issue #594).
    func cancelEmailChange(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentMe, GVOAppConstants.pathSegmentEmail,
                           GVOAppConstants.pathSegmentCancel],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Resets the user's password.
    func resetPassword(username: String, email: String, newPassword: String, resetToken: String) async throws -> Data {
        let body = ResetPasswordBody(username: username, email: email, password: newPassword, reset_token: resetToken)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPassword, GVOAppConstants.pathSegmentReset],
            method: .post,
            body: requestBody
        )
    }
    
    /// Requests a password reset and sends the user an email.
    func requestPasswordReset(usernameOrEmail: String) async throws -> Data {
        let body = RequestResetBody(username_or_email: usernameOrEmail)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPassword, GVOAppConstants.pathSegmentRequestReset],
            method: .post,
            body: requestBody
        )
    }
    
    /// Verifies the password reset token received via email.
    func verifyPasswordReset(usernameOrEmail: String, verificationToken: String) async throws -> Data {
        let body = VerifyResetBody(username_or_email: usernameOrEmail, verification_token: verificationToken)
        let requestBody = try encode(body)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPassword, GVOAppConstants.pathSegmentVerifyReset],
            method: .post,
            body: requestBody
        )
    }

    /// Verifies the account's email address with the token from the welcome email.
    func verifyEmail(verificationToken: String) async throws -> Data {
        let verifyEmailBody = VerifyEmailBody(verification_token: verificationToken)
        let requestBody = try encode(verifyEmailBody)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentVerifyEmail],
            method: .post,
            body: requestBody
        )
    }

    /// Sends a fresh email-verification link, invalidating the previous one.
    func resendVerificationEmail(usernameOrEmail: String) async throws -> Data {
        let resendVerificationEmailBody = ResendVerificationEmailBody(username_or_email: usernameOrEmail)
        let requestBody = try encode(resendVerificationEmailBody)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentResendVerificationEmail],
            method: .post,
            body: requestBody
        )
    }
    
    /// Logs the user out.
    func logoutUser(sessionManagementToken: String) async throws -> Data {
        // This is a POST request, no body, with auth.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentLogout],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Deletes the user account.
    func deleteUser(sessionManagementToken: String) async throws -> Data {
        // This is a POST request, no body, with auth.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUser, GVOAppConstants.pathSegmentDelete],
            method: .post,
            authToken: sessionManagementToken
        )
    }
        
        
    /// Verifies the identity of the user
    func verifyIdentity(sessionManagementToken: String, dateOfBirth: String) async throws -> Data {
        let body = VerifyIdentityBody(date_of_birth: dateOfBirth)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentVerifyIdentity],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }
    
    /// Follow a user
    func followUser(sessionManagementToken: String, username: String, category: String? = nil) async throws -> Data {
        // POST with auth. Username is in path; an optional category rides in the
        // body (issue #392). A nil category sends no body, matching older clients.
        let requestBody = category == nil ? nil : try encode(FollowBody(category: category))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentFollow],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Unfollow a user
    func unfollowUser(sessionManagementToken: String, username: String) async throws -> Data {
        // This is a POST request, no body, with auth. Username is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentUnfollow],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Re-categorize an existing follow relationship (issue #392).
    func setFollowCategory(sessionManagementToken: String, username: String, category: String) async throws -> Data {
        let requestBody = try encode(CategoryBody(category: category))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentCategory],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }
    
    /// Block or unblock a user
    func toggleBlock(sessionManagementToken: String, username: String) async throws -> Data {
        // This is a POST request, no body, with auth. Username is in path.
        // URL pattern: users/<str:username_to_toggle_block>/block/
        // Wait, backend URL is `users/<username>/block/`.
        // My RealAPI seems to use older patterns like `unfollow_user`.
        // But `toggle_block` view URL was added as: `path('users/<str:username_to_toggle_block>/block/', views.toggle_block, name='toggle_block')`
        // So the path segments should be ["users", username, "block"]
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentBlock],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Reports an account (issue #602): POST users/<username>/report/.
    func reportAccount(sessionManagementToken: String, username: String, reason: String) async throws -> Data {
        let requestBody = try encode(ReportBody(reason: reason))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentReport],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Retracts the current user's report of an account (issue #602).
    func retractReportAccount(sessionManagementToken: String, username: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentReport, GVOAppConstants.pathSegmentRetract],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    // MARK: - Post Management

    /// Requests a backend-issued presigned S3 PUT URL for a new post image.
    func createUploadUrl(sessionManagementToken: String) async throws -> Data {
        // This is a POST request, no body, with auth.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, GVOAppConstants.pathSegmentUploadUrl],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func getUncompressedQuota(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, GVOAppConstants.pathSegmentUncompressedQuota],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Creates and stores a new post. A nil `imageURL` creates a text-only post (#307).
    func makePost(sessionManagementToken: String, imageURL: String?, caption: String, audience: String? = nil, captionFont: String = "default", backgroundColor: String = "default", commentsDisabled: Bool = false, uncompressed: Bool = false, imageSHA256: String? = nil) async throws -> Data {
        let body = MakePostBody(image_url: imageURL, caption: caption, audience: audience, caption_font: captionFont, background_color: backgroundColor, comments_disabled: commentsDisabled, uncompressed: uncompressed, image_sha256: imageSHA256)
        let requestBody = try encode(body)

        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, GVOAppConstants.pathSegmentCreate],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Deletes a post.
    func deletePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentDelete],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Owner-only: replaces a live post's caption (issue #462).
    func editPost(sessionManagementToken: String, postIdentifier: String, caption: String) async throws -> Data {
        let requestBody = try encode(EditPostBody(caption: caption))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentEdit],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    func replacePostImage(sessionManagementToken: String, postIdentifier: String, imageURL: String, imageSHA256: String?) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentReplaceImage],
            method: .post,
            body: try encode(ReplaceImageBody(image_url: imageURL, image_sha256: imageSHA256)),
            authToken: sessionManagementToken
        )
    }

    /// Owner-only: changes who may see an existing post (issue #650).
    func setPostAudience(sessionManagementToken: String, postIdentifier: String, audience: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentAudience],
            method: .post,
            body: try encode(AudienceBody(audience: audience)),
            authToken: sessionManagementToken
        )
    }

    /// Owner-only: stops new comments/replies on a post (issue #492).
    func lockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentComments, GVOAppConstants.pathSegmentLock],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Owner-only: re-allows new comments on a post previously locked (issue #492).
    func unlockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentComments, GVOAppConstants.pathSegmentUnlock],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Reports a post for a specific reason.
    func reportPost(sessionManagementToken: String, postIdentifier: String, reason: String) async throws -> Data {
        let body = ReportBody(reason: reason)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentReport],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Retracts the current user's report against a post (issue #176).
    func retractReportPost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentReport, GVOAppConstants.pathSegmentRetract],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Likes a post.
    func likePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentLike],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Unlikes a post.
    func unlikePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier,  GVOAppConstants.pathSegmentUnlike],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Gets a batch of the users who liked one of the caller's own posts (#478).
    func getPostLikers(sessionManagementToken: String, postIdentifier: String, batch: Int) async throws -> Data {
        // GET posts/<id>/likes/<batch>/ with auth. Owner-only server-side.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentLikes, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Saves a post to the viewer's saved collection (issue #193/#412).
    func savePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentSave],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Removes a post from the viewer's saved collection (issue #193/#412).
    func unsavePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentUnsave],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Gets all posts for the user's feed in batches.
    func getPostsInFeed(sessionManagementToken: String, batch: Int) async throws -> Data {
        // This is a GET request, no body, with auth. Batch is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSregmenFeed, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }
    
    /// Get all posts for a user's feed in batches for anyone they follow,
    /// optionally narrowed to one relationship category (issue #392).
    func getPostsForFollowedUsers(sessionManagementToken: String, batch: Int, category: String? = nil) async throws -> Data {
        // This is a GET request, no body, with auth. Batch is in path; an
        // optional category rides in the query string.
        let query = category.map { [URLQueryItem(name: GVOAppConstants.queryKeyCategory, value: $0)] }
        return try await performRequest(
            pathSegments: [ GVOAppConstants.pathSregmenFeed, GVOAppConstants.pathSegmentFollowed, String(batch)],
            method: .get,
            authToken: sessionManagementToken,
            queryItems: query
        )
    }
    
    
    /// Fetches one page of the Top posts scoreboard (issue #558): the most-liked
    /// public posts created within `period`, most likes first.
    ///
    /// - Parameters:
    ///   - batch: Which page to fetch, starting at 0. Each page holds up to 10
    ///     posts; pages past the top 100 come back empty.
    ///   - period: The time window, one of `TopPostPeriod`'s raw values:
    ///     "day", "week", "month" or "year".
    /// - Returns: The raw JSON array of posts, in the same shape as the other feeds.
    func getTopPosts(sessionManagementToken: String, batch: Int, period: String) async throws -> Data {
        // Sends an authenticated GET to /feed/top/<batch>/?period=<period>:
        // the page number goes in the path and the period in the query string.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSregmenFeed, GVOAppConstants.pathSegmentTop, String(batch)],
            method: .get,
            authToken: sessionManagementToken,
            queryItems: [URLQueryItem(name: GVOAppConstants.queryKeyPeriod, value: period)]
        )
    }

    func getTopProfiles(sessionManagementToken: String, batch: Int) async throws -> Data {
        // Sends an authenticated GET to /feed/top/profiles/<batch>/ (issue #588).
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSregmenFeed, GVOAppConstants.pathSegmentTop,
                           GVOAppConstants.pathSegmentProfiles, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Gets a batch of posts for another user.
    func getPostsForUser(sessionManagementToken: String, username: String, batch: Int) async throws -> Data {
        // This is a GET request, no body, with auth. Username/Batch are in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmentPosts, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }
    
    /// Gets a batch of posts carrying a given #hashtag (issue #379).
    func getPostsForTag(sessionManagementToken: String, tag: String, batch: Int) async throws -> Data {
        // GET tags/<tag>/posts/<batch>/, authenticated. Tag/batch are in the path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentTags, tag, GVOAppConstants.pathSegmentPosts, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Gets the details for a single post.
    func getPostDetails(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // Authenticated GET so the response can include the current user's like state. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentDetails],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Gets the classification status of one of the signed-in user's own posts (issue #282).
    func getPostStatus(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // Authenticated GET; author-only on the backend. ID is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentStatus],
            method: .get,
            authToken: sessionManagementToken
        )
    }
    
    // MARK: - Comment Management
    
    /// Adds a direct comment to a post.
    func commentOnPost(sessionManagementToken: String, postIdentifier: String, commentText: String, formatting: [CommentFormatSpan]? = nil, audience: String? = nil) async throws -> Data {
        let body = CommentBody(comment_text: commentText, body_formatting: formatting, audience: audience)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentComment],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Likes a specific comment within a post.
    func likeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. IDs are in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentLike],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Unlikes a specific comment.
    func unlikeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. IDs are in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentUnlike],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Gets a batch of the users who liked one of the caller's own comments (#478).
    func getCommentLikers(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, batch: Int) async throws -> Data {
        // GET .../comments/<id>/likes/<batch>/ with auth. Owner-only server-side.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentLikes, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    /// Deletes a comment.
    func deleteComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        // This is a POST request, no body, with auth. IDs are in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentDelete],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    /// Author-only: replaces a comment's text and formatting (issue #462).
    func editComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, commentText: String, formatting: [CommentFormatSpan]?) async throws -> Data {
        let requestBody = try encode(EditCommentBody(comment_text: commentText, body_formatting: formatting))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentEdit],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }
    
    /// Author-only: changes who may see an existing comment (issue #650).
    func setCommentAudience(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, audience: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentAudience],
            method: .post,
            body: try encode(AudienceBody(audience: audience)),
            authToken: sessionManagementToken
        )
    }

    /// Reports a comment for a specific reason.
    func reportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, reason: String) async throws -> Data {
        let body = ReportBody(reason: reason)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentReport],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Retracts the current user's report against a comment (issue #176).
    func retractReportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, commentIdentifier, GVOAppConstants.pathSegmentReport, GVOAppConstants.pathSegmentRetract],
            method: .post,
            authToken: sessionManagementToken
        )
    }
    
    /// Gets a batch of comment threads for a post.
    func getCommentsForPost(sessionManagementToken: String, postIdentifier: String, batch: Int, category: String? = nil) async throws -> Data {
        // Authenticated GET. ID/Batch are in path; an optional category (issue
        // #445) rides in the query string, mirroring the followed feed.
        let query = category.map { [URLQueryItem(name: GVOAppConstants.queryKeyCategory, value: $0)] }
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentComments, String(batch)],
            method: .get,
            authToken: sessionManagementToken,
            queryItems: query
        )
    }

    /// Gets a batch of comments for a specific comment thread.
    func getCommentsForThread(sessionManagementToken: String, commentThreadIdentifier: String, batch: Int, category: String? = nil) async throws -> Data {
        // Authenticated GET so each comment can include the current user's like state. ID/Batch are in path.
        let query = category.map { [URLQueryItem(name: GVOAppConstants.queryKeyCategory, value: $0)] }
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentComments, String(batch)],
            method: .get,
            authToken: sessionManagementToken,
            queryItems: query
        )
    }

    /// Replies to a comment thread.
    func replyToCommentThread(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentText: String, formatting: [CommentFormatSpan]? = nil, audience: String? = nil) async throws -> Data {
        let body = CommentBody(comment_text: commentText, body_formatting: formatting, audience: audience)
        let requestBody = try encode(body)
        
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentPosts, postIdentifier, GVOAppConstants.pathSegmentThreads, commentThreadIdentifier, GVOAppConstants.pathSegmentReply],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }
    
    // MARK: - User Discovery
    
    /// Gets users with a username matching the provided fragment.
    func getUsersMatchingFragment(sessionManagementToken: String, usernameFragment: String) async throws -> Data {
        // This is a GET request, no body, with auth. Fragment is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, GVOAppConstants.pathSegmenSearch, usernameFragment],
            method: .get,
            authToken: sessionManagementToken
        )
    }
    
    /// Gets every user the signed-in user has blocked.
    func getBlockedUsers(sessionManagementToken: String) async throws -> Data {
        // This is a GET request, no body, with auth.
        // URL pattern: users/blocked/
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, GVOAppConstants.pathSegmentBlocked],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getFollowers(sessionManagementToken: String) async throws -> Data {
        // GET users/followers/ with auth — the signed-in user's own followers.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, GVOAppConstants.pathSegmentFollowers],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getFollowing(sessionManagementToken: String) async throws -> Data {
        // GET users/following/ with auth — the users the signed-in user follows.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, GVOAppConstants.pathSegmentFollowing],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Private accounts & follow requests (issue #96)

    func getFollowRequests(sessionManagementToken: String, after: Int?) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, GVOAppConstants.pathSegmentFollowRequests],
            method: .get,
            authToken: sessionManagementToken,
            queryItems: after.map { [URLQueryItem(name: GVOAppConstants.queryKeyAfter, value: String($0))] }
        )
    }

    func approveFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username,
                           GVOAppConstants.pathSegmentFollowRequest, GVOAppConstants.pathSegmentApprove],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func denyFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username,
                           GVOAppConstants.pathSegmentFollowRequest, GVOAppConstants.pathSegmentDeny],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func cancelFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username,
                           GVOAppConstants.pathSegmentFollowRequest, GVOAppConstants.pathSegmentCancel],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    func setAccountPrivacy(sessionManagementToken: String, isPrivate: Bool) async throws -> Data {
        let requestBody = try encode(SetPrivacyBody(is_private: isPrivate))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmenProfile, GVOAppConstants.pathSegmentPrivate],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Gets the profile details for a user
    func getProfileDetails(sessionManagementToken: String, username: String) async throws -> Data {
        // This is a GET request, no body, with auth. Username is in path.
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentUsers, username, GVOAppConstants.pathSegmenProfile],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Profile Photo (issue #7)

    /// Sets the signed-in user's profile photo. Path: profile/photo/.
    func setProfilePhoto(sessionManagementToken: String, imageURL: String) async throws -> Data {
        let body = SetProfilePhotoBody(image_url: imageURL)
        let requestBody = try encode(body)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmenProfile, GVOAppConstants.pathSegmentPhoto],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    /// Removes the signed-in user's profile photo. Path: profile/photo/remove/.
    func removeProfilePhoto(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmenProfile, GVOAppConstants.pathSegmentPhoto, GVOAppConstants.pathSegmentRemove],
            method: .post,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Bio (issue #380)

    /// Sets (or clears) the signed-in user's bio. Path: profile/bio/.
    func setBio(sessionManagementToken: String, bio: String) async throws -> Data {
        let body = SetBioBody(bio: bio)
        let requestBody = try encode(body)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmenProfile, GVOAppConstants.pathSegmentBio],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Mood (issue #628)

    /// Sets (or clears) the signed-in user's mood. Path: profile/mood/.
    func setMood(sessionManagementToken: String, mood: String) async throws -> Data {
        let requestBody = try encode(SetMoodBody(mood: mood))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmenProfile, GVOAppConstants.pathSegmentMood],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Positive interest tags (issues #446/#35)

    func getInterestOptions() async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentInterests, GVOAppConstants.pathSegmentOptions],
            method: .get
        )
    }

    func getInterests(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentInterests],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Push notifications (issue #342/#343)

    func registerDevice(sessionManagementToken: String, platform: String, token: String) async throws -> Data {
        let requestBody = try encode(RegisterDeviceBody(platform: platform, token: token))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentDevices, GVOAppConstants.pathSegmentRegister],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    func getNotificationPreferences(sessionManagementToken: String) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentNotifications, GVOAppConstants.pathSegmentPreferences],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func setInterests(sessionManagementToken: String, categories: [String], freeform: [String]) async throws -> Data {
        let body = SetInterestsBody(categories: categories, freeform: freeform)
        let requestBody = try encode(body)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentInterests, GVOAppConstants.pathSegmentSet],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    func setNotificationPreference(sessionManagementToken: String, notificationType: String, enabled: Bool) async throws -> Data {
        let requestBody = try encode(SetNotificationPreferenceBody(type: notificationType, enabled: enabled))
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentNotifications, GVOAppConstants.pathSegmentPreferences],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }

    // MARK: - Appeals

    func getHiddenPosts(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentAppeals, GVOAppConstants.pathSegmentHidden, GVOAppConstants.pathSegmentPosts, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getHiddenComments(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentAppeals, GVOAppConstants.pathSegmentHidden, GVOAppConstants.pathSegmentComments, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func getMyAppeals(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentAppeals, GVOAppConstants.pathSegmentMine, String(batch)],
            method: .get,
            authToken: sessionManagementToken
        )
    }

    func submitAppeal(sessionManagementToken: String, targetType: String, targetIdentifier: String, reason: String) async throws -> Data {
        let body = SubmitAppealBody(target_type: targetType, target_identifier: targetIdentifier, reason: reason)
        let requestBody = try encode(body)
        return try await performRequest(
            pathSegments: [GVOAppConstants.pathSegmentAppeals, GVOAppConstants.pathSegmentSubmit],
            method: .post,
            body: requestBody,
            authToken: sessionManagementToken
        )
    }
}
