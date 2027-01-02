//
//  PreviewHelpers.swift
//  Vibes
//
//  Created by Andrew Katson on 10/7/25.
//

import Foundation
import SwiftUI

// MARK: - Mock Keychain Helper

class MockKeychainHelper: KeychainHelperProtocol {
    private var storage: [String: Data] = [:]
    
    func save<T: Codable>(_ value: T, for service: String, account: String) throws {
        let key = "\(service):\(account)"
        let data = try JSONEncoder().encode(value)
        storage[key] = data
    }
    
    func load<T: Codable>(_ type: T.Type, from service: String, account: String) throws -> T? {
        let key = "\(service):\(account)"
        guard let data = storage[key] else { return nil }
        return try JSONDecoder().decode(T.self, from: data)
    }
    
    func delete(service: String, account: String) throws {
        let key = "\(service):\(account)"
        storage.removeValue(forKey: key)
    }
}

// MARK: - Mocked API

struct MockedAPI: Networking {
    private let previewS3Bucket = "https://example-bucket.s3.us-east-2.amazonaws.com/"

    // MARK: - Encoding Helpers

    private func encode<T: Encodable>(_ value: T) throws -> Data {
        return try JSONEncoder().encode(value)
    }

    private func encodeGenericSuccess() throws -> Data {
        return try JSONEncoder().encode(["message": "ok"])
    }

    // MARK: - User & Session Management

    func register(username: String, email: String, password: String, rememberMe: String, ip: String, dateOfBirth: String, interestCategories: [String], interestFreeform: [String]) async throws -> Data {
        let response = LoginResponseFields(
            sessionManagementToken: "mock_session_token",
            username: username,
            userId: "00000000-0000-0000-0000-000000000001",
            seriesIdentifier: "mock_series_id",
            loginCookieToken: "mock_login_cookie"
        )
        return try encode(response)
    }

    func loginUser(usernameOrEmail: String, password: String, rememberMe: String, ip: String) async throws -> Data {
        let response = LoginResponseFields(
            sessionManagementToken: "mock_session_token",
            username: usernameOrEmail,
            userId: "00000000-0000-0000-0000-000000000001",
            seriesIdentifier: "mock_series_id",
            loginCookieToken: "mock_login_cookie"
        )
        return try encode(response)
    }

    func loginWithGoogle(idToken: String, rememberMe: String, acceptedPolicies: Bool, ip: String) async throws -> Data {
        let response = LoginResponseFields(
            sessionManagementToken: "mock_session_token",
            username: "mockgoogleuser",
            userId: "00000000-0000-0000-0000-000000000001",
            seriesIdentifier: "mock_series_id",
            loginCookieToken: "mock_login_cookie",
            createdAccount: true,
            membershipNumber: 1
        )
        return try encode(response)
    }

    func loginUserWithRememberMe(sessionManagementToken: String, seriesIdentifier: String, loginCookieToken: String, ip: String) async throws -> Data {
        let response = LoginResponseFields(
            sessionManagementToken: "new_mock_session",
            username: "mock_user",
            userId: "00000000-0000-0000-0000-000000000001",
            seriesIdentifier: "mock_series_id",
            loginCookieToken: "new_mock_cookie"
        )
        return try encode(response)
    }
    
    func verifyIdentity(sessionManagementToken: String, dateOfBirth: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    // MARK: - Two-Factor Authentication (issue #348)

    func loginUser2FA(challengeToken: String, totpCode: String?, recoveryCode: String?, ip: String) async throws -> Data {
        let response = LoginResponseFields(
            sessionManagementToken: "mock_session_token",
            username: "mock_user",
            userId: "00000000-0000-0000-0000-000000000001",
            seriesIdentifier: "mock_series_id",
            loginCookieToken: "mock_login_cookie"
        )
        return try encode(response)
    }

    func getPasskeyLoginOptions() async throws -> Data { Data() }
    func loginWithPasskey(credential: PasskeyCredential, rememberMe: String) async throws -> Data { Data() }
    func getPasskeys(sessionManagementToken: String) async throws -> Data { Data() }
    func getPasskeyGoogleNonce(sessionManagementToken: String) async throws -> Data { Data() }
    func startAddingPasskey(sessionManagementToken: String, password: String?, idToken: String?, totpCode: String?, recoveryCode: String?) async throws -> Data { Data() }
    func finishAddingPasskey(sessionManagementToken: String, credential: PasskeyCredential, name: String) async throws -> Data { Data() }
    func deletePasskey(sessionManagementToken: String, passkeyId: String) async throws -> Data { Data() }

    func setupTotp(sessionManagementToken: String) async throws -> Data {
        let response = TotpSetupFields(
            totpSecret: "PREVIEWSECRETBASE32PREVIEWSECRET",
            otpauthUri: "otpauth://totp/Positive%20Only%20Social:preview@example.com?secret=PREVIEWSECRETBASE32PREVIEWSECRET&issuer=Positive%20Only%20Social"
        )
        return try encode(response)
    }

    func confirmTotp(sessionManagementToken: String, password: String, totpCode: String) async throws -> Data {
        // 10-hex-character codes matching the format the UI validates, so the
        // preview Disable / recovery-code login flows accept them.
        let response = ConfirmTotpFields(
            totpEnabled: true,
            recoveryCodes: (0..<10).map { _ in String((0..<10).map { _ in "0123456789abcdef".randomElement()! }) }
        )
        return try encode(response)
    }

    func disableTotp(sessionManagementToken: String, password: String, totpCode: String?, recoveryCode: String?) async throws -> Data {
        return try encode(DisableTotpFields(totpEnabled: false))
    }

    func getCurrentUser(sessionManagementToken: String) async throws -> Data {
        return try encode(CurrentUserFields(username: "preview_user", email: "preview@example.com",
                                            isPrivate: false, pendingEmail: nil, hasPassword: true,
                                            nextUsernameChangeTime: nil,
                                            policiesAcceptedVersion: GVOAppConstants.policyVersion))
    }

    func getSignedInDevices(sessionManagementToken: String) async throws -> Data {
        func time(hoursAgo: Double) -> String {
            ISO8601DateFormatter().string(from: Date().addingTimeInterval(-hoursAgo * 60 * 60))
        }
        return try encode(SignedInDevicesResponse(devices: [
            SignedInDevice(id: "1", deviceName: "Vibes for iOS", ip: "203.0.113.7", loginTime: time(hoursAgo: 400),
                           lastActiveTime: time(hoursAgo: 0), isCurrent: true),
            SignedInDevice(id: "2", deviceName: "Chrome on macOS", ip: "198.51.100.1", loginTime: time(hoursAgo: 90),
                           lastActiveTime: time(hoursAgo: 3), isCurrent: false),
            SignedInDevice(id: "3", deviceName: "Earlier sign-ins", ip: nil, loginTime: nil,
                           lastActiveTime: nil, isCurrent: false)
        ]))
    }

    func signOutDevice(sessionManagementToken: String, deviceIdentifier: String) async throws -> Data {
        return try encode(["message": "Signed out"])
    }

    func signOutOtherDevices(sessionManagementToken: String) async throws -> Data {
        return try encode(["message": "Signed out"])
    }

    func acceptPolicies(sessionManagementToken: String, policyVersion: String) async throws -> Data {
        return try encode(["policies_accepted_version": policyVersion])
    }

    func changePassword(sessionManagementToken: String, currentPassword: String, newPassword: String) async throws -> Data {
        return try encode(["message": "Password changed successfully"])
    }

    func changeUsername(sessionManagementToken: String, newUsername: String) async throws -> Data {
        return try encode(ChangeUsernameFields(username: newUsername, nextUsernameChangeTime: nil,
                                               formerUsername: nil, formerUsernameHeldUntil: nil))
    }

    func requestEmailChange(sessionManagementToken: String, email: String, password: String?, idToken: String?) async throws -> Data {
        return try encode(RequestEmailChangeFields(pendingEmail: email))
    }

    func cancelEmailChange(sessionManagementToken: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func resetPassword(username: String, email: String, newPassword: String, resetToken: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func requestPasswordReset(usernameOrEmail: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func verifyPasswordReset(usernameOrEmail: String, verificationToken: String) async throws -> Data {
        return try encode(["message": "ok", "reset_token": "preview_reset_token"])
    }

    func verifyEmail(verificationToken: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func resendVerificationEmail(usernameOrEmail: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func logoutUser(sessionManagementToken: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func deleteUser(sessionManagementToken: String) async throws -> Data {
        return try encodeGenericSuccess()
    }
    
    func followUser(sessionManagementToken: String, username: String, category: String? = nil) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func unfollowUser(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func setFollowCategory(sessionManagementToken: String, username: String, category: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func toggleBlock(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func reportAccount(sessionManagementToken: String, username: String, reason: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func retractReportAccount(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }
    
    // MARK: - Post Management

    func createUploadUrl(sessionManagementToken: String) async throws -> Data {
        let imageUrl = "\(previewS3Bucket)preview-user/preview.jpeg"
        let response = UploadUrlResponse(
            uploadUrl: "\(imageUrl)?X-Amz-Signature=preview",
            imageUrl: imageUrl
        )
        return try JSONEncoder().encode(response)
    }

    func getUncompressedQuota(sessionManagementToken: String) async throws -> Data {
        return try JSONEncoder().encode(UncompressedQuota(used: 3, limit: 25, maxBytes: 25 * 1024 * 1024))
    }

    func makePost(sessionManagementToken: String, imageURL: String?, caption: String, audience: String? = nil, captionFont: String = "default", backgroundColor: String = "default", commentsDisabled: Bool = false, uncompressed: Bool = false, imageSHA256: String? = nil) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func getPostStatus(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // Previews treat every post as already approved (issue #282).
        let response = PostStatusResponse(
            postIdentifier: postIdentifier,
            status: "approved",
            reasonCode: nil,
            appealable: false,
            hidden: false,
            hiddenReason: "",
            message: nil
        )
        return try JSONEncoder().encode(response)
    }

    func deletePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func editPost(sessionManagementToken: String, postIdentifier: String, caption: String) async throws -> Data {
        return try encode(EditPostResponse(caption: caption, editedTime: nil, tags: []))
    }

    func replacePostImage(sessionManagementToken: String, postIdentifier: String, imageURL: String, imageSHA256: String?) async throws -> Data {
        return try encode(ReplacePostImageResponse(imageReplacement: nil))
    }

    func setPostAudience(sessionManagementToken: String, postIdentifier: String, audience: String) async throws -> Data {
        return try encode(SetAudienceResponse(audience: audience))
    }

    func setCommentAudience(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, audience: String) async throws -> Data {
        return try encode(SetAudienceResponse(audience: audience))
    }

    func lockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        struct Fields: Codable { let comments_disabled: Bool }
        return try encode(Fields(comments_disabled: true))
    }

    func unlockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        struct Fields: Codable { let comments_disabled: Bool }
        return try encode(Fields(comments_disabled: false))
    }

    func reportPost(sessionManagementToken: String, postIdentifier: String, reason: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func retractReportPost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func likePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func unlikePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func getPostLikers(sessionManagementToken: String, postIdentifier: String, batch: Int) async throws -> Data {
        // One batch only, so the preview shows the list without a Load more.
        guard batch == 0 else { return try encode([User]()) }
        return try encode([
            User(username: "liker_1", identityIsVerified: true),
            User(username: "liker_2", identityIsVerified: false)
        ])
    }

    func getCommentLikers(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, batch: Int) async throws -> Data {
        guard batch == 0 else { return try encode([User]()) }
        return try encode([User(username: "liker_1", identityIsVerified: false)])
    }

    func savePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func unsavePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func getPostsInFeed(sessionManagementToken: String, batch: Int) async throws -> Data {
        let posts = [
            Post(postIdentifier: "1", imageUrl: "https://picsum.photos/400/300", originalImageUrl: nil, caption: "Beautiful sunset!", authorUsername: "nature_lover"),
            Post(postIdentifier: "2", imageUrl: "https://picsum.photos/400/301", originalImageUrl: nil, caption: "My new puppy", authorUsername: "dog_fan"),
            // A text-only post (#307) so previews exercise the caption tile.
            Post(postIdentifier: "5", imageUrl: nil, originalImageUrl: nil, caption: "Words only today — feeling grateful!", authorUsername: "text_poster")
        ]
        return try encode(posts)
    }

    func getPostsForFollowedUsers(sessionManagementToken: String, batch: Int, category: String? = nil) async throws -> Data {
        let posts = [
            Post(postIdentifier: "3", imageUrl: "https://picsum.photos/400/302", originalImageUrl: nil, caption: "Coffee time", authorUsername: "coffee_addict")
        ]
        return try encode(posts)
    }

    func getTopPosts(sessionManagementToken: String, batch: Int, period: String) async throws -> Data {
        // One page only: TopPostsViewModel pages past repeat-only pages, so the
        // same rows on every batch would make a preview request forever.
        guard batch == 0 else { return try encode([Post]()) }
        let posts = [
            Post(postIdentifier: "7", imageUrl: "https://picsum.photos/400/305", originalImageUrl: nil, caption: "Crowd favorite", authorUsername: "popular_pal")
        ]
        return try encode(posts)
    }

    func getTopProfiles(sessionManagementToken: String, batch: Int) async throws -> Data {
        // One page only, for the same reason as getTopPosts above.
        guard batch == 0 else { return try encode([TopProfile]()) }
        return try encode([
            TopProfile(username: "popular_pal", identityIsVerified: true, followerCount: 1200),
            TopProfile(username: "coffee_addict", identityIsVerified: false, followerCount: 87),
        ])
    }

    func getPostsForTag(sessionManagementToken: String, tag: String, batch: Int) async throws -> Data {
        let posts = [
            Post(postIdentifier: "6", imageUrl: "https://picsum.photos/400/304", originalImageUrl: nil, caption: "Tagged #\(tag)", authorUsername: "tag_fan", tags: [tag])
        ]
        return try encode(posts)
    }

    func getPostsForUser(sessionManagementToken: String, username: String, batch: Int) async throws -> Data {
        let posts = [
            Post(postIdentifier: "4", imageUrl: "https://picsum.photos/400/303", originalImageUrl: nil, caption: "Just me", authorUsername: username)
        ]
        return try encode(posts)
    }

    func getPostDetails(sessionManagementToken: String, postIdentifier: String) async throws -> Data {
        // Matches PostDetailViewModel.PostDetailsFields
        struct PostDetailsResponse: Codable {
            let post_identifier: String
            let image_url: String
            let caption: String
            //TODO: eBlender rename to camelCase creationTime (via CodingKeys).
            let creation_time: String
            let post_likes: Int
            let is_liked: Bool
            let author_username: String
        }

        let detail = PostDetailsResponse(
            post_identifier: postIdentifier,
            image_url: "https://picsum.photos/400/400",
            caption: "Detailed view of the post",
            creation_time: ISO8601DateFormatter().string(from: Date().addingTimeInterval(-2 * 60 * 60)),
            post_likes: 100,
            is_liked: false,
            author_username: "mock_author"
        )
        return try encode(detail)
    }
    
    // MARK: - Comment Management

    func commentOnPost(sessionManagementToken: String, postIdentifier: String, commentText: String, formatting: [CommentFormatSpan]? = nil, audience: String? = nil) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func likeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func unlikeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func deleteComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func editComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, commentText: String, formatting: [CommentFormatSpan]?) async throws -> Data {
        return try encode(EditCommentResponse(body: commentText, bodyFormatting: formatting, editedTime: nil))
    }

    func reportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, reason: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func retractReportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func getCommentsForPost(sessionManagementToken: String, postIdentifier: String, batch: Int, category: String? = nil) async throws -> Data {
        // Matches PostDetailViewModel.ThreadIDFields
        struct ThreadIDResponse: Codable {
            let comment_thread_identifier: String
        }
        
        let threads = [
            ThreadIDResponse(comment_thread_identifier: "thread_1"),
            ThreadIDResponse(comment_thread_identifier: "thread_2")
        ]
        return try encode(threads)
    }

    func getCommentsForThread(sessionManagementToken: String, commentThreadIdentifier: String, batch: Int, category: String? = nil) async throws -> Data {
        // Matches PostDetailViewModel.CommentFields
        struct CommentResponse: Codable {
            let comment_identifier: String
            let body: String
            let author_username: String
            let creation_time: String
            let updated_time: String
            let comment_likes: Int
            let is_liked: Bool
        }

        let comments = [
            CommentResponse(
                comment_identifier: "c1",
                body: "Great post!",
                author_username: "fan_1",
                creation_time: "2023-01-01T12:00:00Z",
                updated_time: "2023-01-01T12:00:00Z",
                comment_likes: 5,
                is_liked: false
            ),
            CommentResponse(
                comment_identifier: "c2",
                body: "I agree!",
                author_username: "fan_2",
                creation_time: "2023-01-01T12:05:00Z",
                updated_time: "2023-01-01T12:05:00Z",
                comment_likes: 2,
                is_liked: true
            )
        ]
        return try encode(comments)
    }

    func replyToCommentThread(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentText: String, formatting: [CommentFormatSpan]? = nil, audience: String? = nil) async throws -> Data {
        return try encodeGenericSuccess()
    }

    // MARK: - User Discovery

    func getUsersMatchingFragment(sessionManagementToken: String, usernameFragment: String) async throws -> Data {
        let users = [
            User(username: "search_result_1", identityIsVerified: true),
            User(username: "search_result_2", identityIsVerified: false)
        ]
        return try encode(users)
    }
    
    func getBlockedUsers(sessionManagementToken: String) async throws -> Data {
        let users = [
            User(username: "blocked_user_1", identityIsVerified: true),
            User(username: "blocked_user_2", identityIsVerified: false)
        ]
        return try encode(users)
    }

    func getFollowers(sessionManagementToken: String) async throws -> Data {
        let users = [
            User(username: "follower_1", identityIsVerified: true),
            User(username: "follower_2", identityIsVerified: false)
        ]
        return try encode(users)
    }

    func getFollowing(sessionManagementToken: String) async throws -> Data {
        let users = [
            User(username: "following_1", identityIsVerified: true),
            User(username: "following_2", identityIsVerified: false)
        ]
        return try encode(users)
    }

    func getFollowRequests(sessionManagementToken: String, after: Int?) async throws -> Data {
        guard after == nil else { return try encode([User]()) }
        // Newest first, with request ids so the view model gets a cursor and
        // "Load more" reaches the empty page above.
        let users = [
            User(username: "requester_1", identityIsVerified: true, requestId: 2),
            User(username: "requester_2", identityIsVerified: false, requestId: 1)
        ]
        return try encode(users)
    }

    func approveFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func denyFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func cancelFollowRequest(sessionManagementToken: String, username: String) async throws -> Data {
        return try encodeGenericSuccess()
    }

    func setAccountPrivacy(sessionManagementToken: String, isPrivate: Bool) async throws -> Data {
        return try encode(["is_private": isPrivate])
    }

    func getProfileDetails(sessionManagementToken: String, username: String) async throws -> Data {
        let profile = ProfileDetailsResponse(
            username: username,
            postCount: 10,
            followerCount: 100,
            followingCount: 50,
            isFollowing: false
        )
        return try encode(profile)
    }

    // MARK: - Profile Photo (issue #7)

    func setProfilePhoto(sessionManagementToken: String, imageURL: String) async throws -> Data {
        let response = ProfilePhotoResponse(profileImageStatus: "pending", message: "Your photo is being reviewed.")
        return try encode(response)
    }

    func removeProfilePhoto(sessionManagementToken: String) async throws -> Data {
        let response = ProfilePhotoResponse(profileImageStatus: "none", message: "Your profile photo has been removed.")
        return try encode(response)
    }

    func setBio(sessionManagementToken: String, bio: String) async throws -> Data {
        struct BioResponse: Codable { let bio: String; let message: String }
        return try encode(BioResponse(bio: bio, message: "Your bio has been updated."))
    }

    func setMood(sessionManagementToken: String, mood: String) async throws -> Data {
        struct MoodResponse: Codable { let mood: String; let message: String }
        return try encode(MoodResponse(mood: mood, message: "Your mood has been updated."))
    }

    // MARK: - Positive interest tags (issues #446/#35)

    func getInterestOptions() async throws -> Data {
        struct Fields: Codable { let options: [InterestOption] }
        return try encode(Fields(options: InterestVocabulary.options))
    }

    func getInterests(sessionManagementToken: String) async throws -> Data {
        struct Fields: Codable { let categories: [String]; let freeform: [String] }
        return try encode(Fields(categories: [], freeform: []))
    }

    func setInterests(sessionManagementToken: String, categories: [String], freeform: [String]) async throws -> Data {
        struct RejectedFields: Codable { let text: String; let reason_code: String?; let reason: String? }
        struct FreeformFields: Codable { let accepted: [String]; let rejected: [RejectedFields] }
        struct Fields: Codable { let categories: [String]; let freeform: FreeformFields; let message: String }
        return try encode(Fields(
            categories: categories,
            freeform: FreeformFields(accepted: freeform, rejected: []),
            message: "Your interests have been updated."))
    }

    // MARK: - Push notifications (issue #342/#343)

    func registerDevice(sessionManagementToken: String, platform: String, token: String) async throws -> Data {
        struct DeviceResponse: Codable { let message: String }
        return try encode(DeviceResponse(message: "Device registered."))
    }

    func getNotificationPreferences(sessionManagementToken: String) async throws -> Data {
        let prefs = [NotificationPreference(type: "all", label: "Push notifications", enabled: true),
                     NotificationPreference(type: "post_rejected", label: "Post moderation", enabled: true, parent: "all"),
                     NotificationPreference(type: "new_like", label: "Likes", enabled: true, parent: "all"),
                     NotificationPreference(type: "new_like_friend", label: "From friends", enabled: true, parent: "new_like")]
        return try encode(NotificationPreferencesResponse(preferences: prefs))
    }

    func setNotificationPreference(sessionManagementToken: String, notificationType: String, enabled: Bool) async throws -> Data {
        struct PrefResponse: Codable { let type: String; let enabled: Bool }
        return try encode(PrefResponse(type: notificationType, enabled: enabled))
    }

    // MARK: - Appeals

    func getHiddenPosts(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try encode([HiddenPost]())
    }

    func getHiddenComments(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try encode([HiddenComment]())
    }

    func getMyAppeals(sessionManagementToken: String, batch: Int) async throws -> Data {
        return try encode([MyAppeal]())
    }

    func submitAppeal(sessionManagementToken: String, targetType: String, targetIdentifier: String, reason: String) async throws -> Data {
        struct Fields: Codable { let appeal_identifier: String }
        return try encode(Fields(appeal_identifier: UUID().uuidString))
    }
}

// MARK: - Preview Helpers

struct PreviewHelpers {
    static let api: Networking = MockedAPI()
    static let keychainHelper: KeychainHelperProtocol = MockKeychainHelper()
    
    @MainActor static var authManager: AuthenticationManager {
        let manager = AuthenticationManager(shouldAutoLogin: false, keychainHelper: keychainHelper)
        return manager
    }
    
    @MainActor static let loggedInAuthManager: AuthenticationManager = {
        let manager = AuthenticationManager(shouldAutoLogin: false, keychainHelper: keychainHelper)
        manager.login(with: UserSession(sessionToken: "mock_token", username: "preview_user", userId: "00000000-0000-0000-0000-000000000001", isIdentityVerified: true))
        return manager
    }()
}
