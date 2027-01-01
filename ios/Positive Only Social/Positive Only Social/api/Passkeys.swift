//
//  Passkeys.swift
//  Vibes
//
//  Creating and using passkeys (issue #694) through the system's own sheets.
//  iOS only lets this app use smiling.social passkeys because the entitlements
//  name that domain under `webcredentials:` and the site lists this app in
//  .well-known/apple-app-site-association.
//

import AuthenticationServices
import UIKit

enum PasskeyError: Error, Equatable {
    /// The user closed the system sheet: a choice, not a failure.
    case cancelled
    /// This device (or its password manager) already holds a passkey for the account.
    case alreadyExists
    case failed

    var message: String {
        switch self {
        case .cancelled: return "No passkey was saved. Try again when you're ready."
        case .alreadyExists: return "This device already has a passkey for your account."
        case .failed: return "Your device couldn't use a passkey right now. Please try again."
        }
    }
}

/// What the device answers with, in the WebAuthn spec's JSON form. The backend
/// reads it as it is.
struct PasskeyCredential: Codable, Equatable {
    let id: String
    let rawId: String
    var type = "public-key"
    let response: [String: String]

    /// Binary fields are base64url, as the spec's JSON form has them.
    init(credentialID: Data, response: [String: Data]) {
        id = GoogleOAuth.base64URLEncode(credentialID)
        rawId = id
        self.response = response.mapValues(GoogleOAuth.base64URLEncode)
    }
}

/// The parts of the backend's creation options that iOS takes.
struct PasskeyCreationOptions: Codable, Equatable {
    struct RelyingParty: Codable, Equatable { let id: String }
    struct User: Codable, Equatable { let id, name: String }
    struct Descriptor: Codable, Equatable { let id: String }

    let challenge: String
    let rp: RelyingParty
    let user: User
    var excludeCredentials: [Descriptor]?
}

/// The parts of the backend's sign-in options that iOS takes.
struct PasskeyRequestOptions: Codable, Equatable {
    let challenge: String
    let rpId: String
}

/// A one-time value for Google to sign into the ID token.
struct PasskeyGoogleNonceFields: Codable {
    let nonce: String
}

/// Both options endpoints wrap their answer in `public_key`.
struct PasskeyOptionsFields<Options: Codable>: Codable {
    let publicKey: Options

    enum CodingKeys: String, CodingKey {
        case publicKey = "public_key"
    }
}

enum Base64URL {
    static func decode(_ string: String) -> Data? {
        var base64 = string
            .replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        while base64.count % 4 != 0 { base64 += "=" }
        return Data(base64Encoded: base64)
    }
}

/// Injectable so views and tests never reach for the system's passkey sheet.
@MainActor
protocol PasskeyProviding {
    func create(_ options: PasskeyCreationOptions) async throws -> PasskeyCredential
    func signIn(_ options: PasskeyRequestOptions) async throws -> PasskeyCredential
}

@MainActor
final class PasskeyProvider: NSObject, PasskeyProviding {
    /// Held until the sheet is done: the controller only keeps weak references
    /// to its delegate, and nothing else holds the controller.
    private var controller: ASAuthorizationController?
    private var continuation: CheckedContinuation<ASAuthorizationCredential, Error>?

    nonisolated override init() {
        super.init()
    }

    func create(_ options: PasskeyCreationOptions) async throws -> PasskeyCredential {
        let credential = try await perform(Self.registrationRequest(for: options))
        guard let passkey = credential as? ASAuthorizationPlatformPublicKeyCredentialRegistration,
              let attestation = passkey.rawAttestationObject else { throw PasskeyError.failed }
        return PasskeyCredential(credentialID: passkey.credentialID, response: [
            "clientDataJSON": passkey.rawClientDataJSON,
            "attestationObject": attestation,
        ])
    }

    func signIn(_ options: PasskeyRequestOptions) async throws -> PasskeyCredential {
        let credential = try await perform(Self.assertionRequest(for: options))
        guard let passkey = credential as? ASAuthorizationPlatformPublicKeyCredentialAssertion else {
            throw PasskeyError.failed
        }
        return PasskeyCredential(credentialID: passkey.credentialID, response: [
            "clientDataJSON": passkey.rawClientDataJSON,
            "authenticatorData": passkey.rawAuthenticatorData,
            "signature": passkey.signature,
            "userHandle": passkey.userID,
        ])
    }

    static func registrationRequest(
        for options: PasskeyCreationOptions
    ) throws -> ASAuthorizationPlatformPublicKeyCredentialRegistrationRequest {
        guard let challenge = Base64URL.decode(options.challenge),
              let userID = Base64URL.decode(options.user.id) else { throw PasskeyError.failed }
        let request = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: options.rp.id)
            .createCredentialRegistrationRequest(challenge: challenge, name: options.user.name, userID: userID)
        // The backend refuses a passkey used without one.
        request.userVerificationPreference = .required
        request.excludedCredentials = (options.excludeCredentials ?? [])
            .compactMap { Base64URL.decode($0.id) }
            .map(ASAuthorizationPlatformPublicKeyCredentialDescriptor.init(credentialID:))
        return request
    }

    static func assertionRequest(
        for options: PasskeyRequestOptions
    ) throws -> ASAuthorizationPlatformPublicKeyCredentialAssertionRequest {
        guard let challenge = Base64URL.decode(options.challenge) else { throw PasskeyError.failed }
        let request = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: options.rpId)
            .createCredentialAssertionRequest(challenge: challenge)
        request.userVerificationPreference = .required
        return request
    }

    private func perform(_ request: ASAuthorizationRequest) async throws -> ASAuthorizationCredential {
        // One sheet at a time; a second would orphan the first's continuation.
        guard continuation == nil else { throw PasskeyError.failed }
        return try await withCheckedThrowingContinuation { continuation in
            self.continuation = continuation
            let controller = ASAuthorizationController(authorizationRequests: [request])
            controller.delegate = self
            controller.presentationContextProvider = self
            self.controller = controller
            controller.performRequests()
        }
    }

    private func finish(_ result: Result<ASAuthorizationCredential, Error>) {
        controller = nil
        continuation?.resume(with: result)
        continuation = nil
    }

    static func passkeyError(from error: Error) -> PasskeyError {
        switch (error as? ASAuthorizationError)?.code {
        case .canceled: return .cancelled
        case .matchedExcludedCredential: return .alreadyExists
        default: return .failed
        }
    }
}

extension PasskeyProvider: ASAuthorizationControllerDelegate, ASAuthorizationControllerPresentationContextProviding {
    func authorizationController(controller: ASAuthorizationController,
                                 didCompleteWithAuthorization authorization: ASAuthorization) {
        finish(.success(authorization.credential))
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithError error: Error) {
        NSLog("%@", "Passkey request ended with error: \(error)")
        finish(.failure(Self.passkeyError(from: error)))
    }

    func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        let scene = UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .first { $0.activationState == .foregroundActive }
        return scene?.keyWindow ?? ASPresentationAnchor()
    }
}

/// Stands in for the device under UI tests, whose builds carry no associated
/// domain and so can't make a real passkey. It remembers the last one made and
/// signs nothing; StatefulStubbedAPI checks no signatures.
@MainActor
final class StubbedPasskeyProvider: PasskeyProviding {
    private var credentialID: Data?

    nonisolated init() {}

    func create(_ options: PasskeyCreationOptions) async throws -> PasskeyCredential {
        let id = Data(UUID().uuidString.utf8)
        credentialID = id
        return PasskeyCredential(credentialID: id, response: [
            "clientDataJSON": Self.clientData(challenge: options.challenge),
            "attestationObject": Data(),
        ])
    }

    func signIn(_ options: PasskeyRequestOptions) async throws -> PasskeyCredential {
        guard let credentialID else { throw PasskeyError.cancelled }
        return PasskeyCredential(credentialID: credentialID, response: [
            "clientDataJSON": Self.clientData(challenge: options.challenge),
            "authenticatorData": Data(),
            "signature": Data(),
        ])
    }

    private static func clientData(challenge: String) -> Data {
        Data(#"{"challenge":"\#(challenge)"}"#.utf8)
    }
}
