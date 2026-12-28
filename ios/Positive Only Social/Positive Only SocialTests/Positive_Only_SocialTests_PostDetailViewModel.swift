//
//  Positive_Only_SocialTests_PostDetailViewModel.swift
//  Positive Only Social
//
//  Created by Andrew Katson on 11/9/25.
//

//
//  Positive_Only_SocialTests_PostDetailViewModel.swift
//  Positive Only Social
//
//  Created by Andrew Katson on 11/10/25.
//

import Testing
import Foundation
import UIKit
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_PostDetailViewModel {

    // --- SUT & Stub ---
    var stubAPI: StatefulStubbedAPI!
    var keychainHelper: KeychainHelperProtocol!
    
    // --- Keychain Test Fixtures ---

    // --- Test Setup ---
    init() {
        keychainHelper = MockKeychainHelper()
        stubAPI = StatefulStubbedAPI()
    }

    // MARK: - Test Helpers
    
    /// Helper to pause the test and let async/debounce tasks complete.
    private func yield(for duration: Duration = .seconds(TestConstants.shortTimeout)) async {
        try? await Task.sleep(for: duration)
    }
    
    /// Helper to register a user and return their session token.
    private func registerUserAndGetToken(username: String) async throws -> String {
        let data = try await stubAPI.register(username: username, email: "\(username)@test.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        
        struct RegFields: Decodable { let session_management_token: String }
        return try JSONDecoder().decode(RegFields.self, from: data).session_management_token
    }
    
    /// Helper to log in the "testuser" and save their token to the keychain
    private func setupLoggedInUser(username: String, account: String) async throws -> String {
        let token = try await registerUserAndGetToken(username: username)
        let userSession = UserSession(sessionToken: token, username: username, userId: "1", isIdentityVerified: false)
        try keychainHelper.save(userSession, for: GVOAppConstants.keychainService, account: account)
        return token
    }
    
    /// Helper to create a post and return its identifier
    private func makePostAndGetID(token: String, caption: String) async throws -> String {
        let data = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "my.image/1", caption: caption)
        
        struct PostFields: Decodable { let post_identifier: String }
        return try JSONDecoder().decode(PostFields.self, from: data).post_identifier
    }
    
    /// Helper to create a comment and return its thread and comment identifiers
    private func commentOnPostAndGetIDs(token: String, postID: String, body: String) async throws -> (threadID: String, commentID: String) {
        let data = try await stubAPI.commentOnPost(sessionManagementToken: token, postIdentifier: postID, commentText: body)
        
        struct CommentFields: Decodable {
            let comment_thread_identifier: String
            let comment_identifier: String
        }
        
        let decoded = try JSONDecoder().decode(CommentFields.self, from: data)
        return (decoded.comment_thread_identifier, decoded.comment_identifier)
    }

    /// Helper to reply to a comment and return its new comment identifier
    private func replyToCommentAndGetID(token: String, postID: String, threadID: String, body: String) async throws -> String {
        let data = try await stubAPI.replyToCommentThread(sessionManagementToken: token, postIdentifier: postID, commentThreadIdentifier: threadID, commentText: body)
        
        struct ReplyFields: Decodable { let comment_identifier: String }
        return try JSONDecoder().decode(ReplyFields.self, from: data).comment_identifier
    }
    
    /// A master helper to set up a full environment for testing.
    ///
    /// The signed-in user is a "viewer" who authored neither the post nor the
    /// comment, so the like actions are allowed. Self-like prevention is covered
    /// by the dedicated own-content tests below.
    private func setupTestEnvironment(account: String) async throws -> (sut: PostDetailViewModel, postID: String, threadID: String, commentID: String) {
        // 1. The signed-in user — a viewer, not the post/comment author.
        _ = try await setupLoggedInUser(username: "viewer", account: account)

        // 2. Create the post author and a separate commenter.
        let postOwnerToken = try await registerUserAndGetToken(username: "postOwner")
        let commenterToken = try await registerUserAndGetToken(username: "commenter")

        // 3. Create a post (authored by postOwner)
        let postID = try await makePostAndGetID(token: postOwnerToken, caption: "Test Post 1")

        // 4. Create a comment thread (authored by commenter)
        let (threadID, commentID) = try await commentOnPostAndGetIDs(token: commenterToken, postID: postID, body: "First comment")

        // 5. Create a reply in that thread (authored by postOwner)
        _ = try await replyToCommentAndGetID(token: postOwnerToken, postID: postID, threadID: threadID, body: "Reply comment")

        // 6. Create the SUT. This triggers `loadAllData()`
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)

        // 7. Wait for all loading to finish
        await yield()

        return (sut, postID, threadID, commentID)
    }

    // --- Loading Tests ---
    
    @Test func testLoadAllData_Success_PopulatesPostAndComments() async throws {
        // When: The environment is set up and SUT is initialized
        let (sut, postID, _, _) = try await setupTestEnvironment(account: "loadAllData_account")
        
        // Then: The SUT should be done loading
        #expect(sut.isLoading == false)
        
        // And: The post details should be loaded
        #expect(sut.postDetail != nil)
        #expect(sut.postDetail?.id == postID)
        #expect(sut.postDetail?.caption == "Test Post 1")
        #expect(sut.postDetail?.authorUsername == "postOwner")
        // And: The current user has not liked the post, so it seeds as not-liked
        #expect(sut.postDetail?.isLiked == false)
        // And: The post's creation timestamp is populated (issue #174)
        #expect(sut.postDetail?.createdDate != nil)

        // And: The comment threads should be loaded
        #expect(sut.commentThreads.count == 1, "Should be 1 comment thread")
        #expect(sut.commentThreads.first?.comments.count == 2, "Thread should have 2 comments")
        // And: Comments seed as not-liked for a user who hasn't liked them
        #expect(sut.commentThreads.first?.comments.first?.isLiked == false)
        
        // And: Comments should be sorted by creation date (oldest first)
        let firstComment = sut.commentThreads.first?.comments.first
        let secondComment = sut.commentThreads.first?.comments.last
        
        #expect(firstComment?.body == "First comment")
        #expect(firstComment?.authorUsername == "commenter")
        #expect(secondComment?.body == "Reply comment")
        #expect(secondComment?.authorUsername == "postOwner")
    }

    @Test func testRefresh_PullsLatestCommentsFromBackend() async throws {
        // Given: A fully loaded SUT with one comment thread
        let (sut, postID, _, _) = try await setupTestEnvironment(account: "refresh_account")
        #expect(sut.commentThreads.count == 1, "Pre-condition: Should have 1 thread")

        // And: Another user adds a brand new comment thread on the backend
        let otherCommenterToken = try await registerUserAndGetToken(username: "commenter2")
        _ = try await commentOnPostAndGetIDs(token: otherCommenterToken, postID: postID, body: "Fresh comment")

        // When: We pull-to-refresh
        await sut.refresh()

        // Then: The newest data is pulled in and loading is finished
        #expect(sut.isLoading == false)
        #expect(sut.commentThreads.count == 2, "Refreshed feed should include the new thread")
    }

    @Test func testRefresh_WhileAlreadyLoading_DoesNotReload() async throws {
        // Given: A fully loaded SUT with one comment thread
        let (sut, postID, _, _) = try await setupTestEnvironment(account: "refreshWhileLoading_account")
        #expect(sut.commentThreads.count == 1, "Pre-condition: Should have 1 thread")

        // And: A new comment thread appears on the backend
        let otherCommenterToken = try await registerUserAndGetToken(username: "commenter2")
        _ = try await commentOnPostAndGetIDs(token: otherCommenterToken, postID: postID, body: "Fresh comment")

        // And: A load is already in flight
        sut.isLoading = true

        // When: We pull-to-refresh
        await sut.refresh()

        // Then: The refresh is skipped (so a stale in-flight load can't be
        // raced), and the new thread is NOT pulled in.
        #expect(sut.commentThreads.count == 1, "Refresh should be a no-op while a load is already in flight")
    }

    // --- Post Action Tests ---

    @Test func testLikePost_OptimisticUpdate_IncrementsCount() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "likePostOptimisticUpdate_account")
        let initialLikeCount = sut.postDetail?.likeCount
        #expect(initialLikeCount == 0, "Pre-condition: Post likes should be 0")
        
        // When: The post is liked
        sut.likePost()
        
        // Then: The like count is optimistically updated immediately
        #expect(sut.postDetail?.likeCount == 1, "Like count should immediately increment")
        // And: The heart reflects the liked state
        #expect(sut.postDetail?.isLiked == true, "Post should be marked liked")

        // And: After the network call finishes, the count remains 1
        await yield()
        #expect(sut.postDetail?.likeCount == 1)
    }
    
    @Test func testUnlikePost_OptimisticUpdate_DecrementsCount() async throws {
        // Given: A fully loaded SUT with a liked post
        let (sut, _, _, _) = try await setupTestEnvironment(account: "unlikePostOptimisticUpdate_account")
        sut.likePost()
        await yield()
        #expect(sut.postDetail?.likeCount == 1, "Pre-condition: Post likes should be 1")
        
        // When: The post is unliked
        sut.unlikePost()
        
        // Then: The like count is optimistically updated immediately
        #expect(sut.postDetail?.likeCount == 0, "Like count should immediately decrement")
        // And: The heart reflects the not-liked state
        #expect(sut.postDetail?.isLiked == false, "Post should be marked not liked")

        // And: After the network call finishes, the count remains 0
        await yield()
        #expect(sut.postDetail?.likeCount == 0)
    }
    
    @Test func testUnlikePost_AtZero_StaysAtZero() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "unlikePostAtZero_account")
        #expect(sut.postDetail?.likeCount == 0, "Pre-condition: Post likes should be 0")
        
        // When: The post is unliked
        sut.unlikePost()
        
        // Then: The like count stays at 0
        #expect(sut.postDetail?.likeCount == 0, "Like count should not go below 0")
    }
    
    // --- Comment Action Tests ---
    
    @Test func testLikeComment_OptimisticUpdate_IncrementsCount() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "likeCommentOptimisticUpdate_account")
        guard let comment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find comment")
            return
        }
        #expect(comment.likeCount == 0, "Pre-condition: Comment likes should be 0")
        
        // When: The comment is liked
        sut.likeComment(comment)
        
        // Then: The like count is optimistically updated immediately
        let updatedComment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID })
        #expect(updatedComment?.likeCount == 1, "Like count should immediately increment")
        // And: The heart reflects the liked state
        #expect(updatedComment?.isLiked == true, "Comment should be marked liked")

        // And: After the network call finishes, the count remains 1
        await yield()
        #expect(sut.commentThreads.first?.comments.first?.likeCount == 1)
    }
    
    @Test func testUnlikeComment_OptimisticUpdate_DecrementsCount() async throws {
        // Given: A fully loaded SUT with a liked comment
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "unlikeCommentOptimisticUpdate_account")
        guard let comment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find comment")
            return
        }
        
        sut.likeComment(comment) // Like it first
        await yield()
        #expect(sut.commentThreads.first?.comments.first?.likeCount == 1, "Pre-condition: Comment likes should be 1")

        // When: The comment is unliked
        guard let likedComment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find liked comment")
            return
        }
        sut.unlikeComment(likedComment)
        
        // Then: The like count is optimistically updated immediately
        let unlikedComment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID })
        #expect(unlikedComment?.likeCount == 0, "Like count should immediately decrement")
        // And: The heart reflects the not-liked state
        #expect(unlikedComment?.isLiked == false, "Comment should be marked not liked")

        // And: After the network call finishes, the count remains 0
        await yield()
        #expect(sut.commentThreads.first?.comments.first?.likeCount == 0)
    }
    
    @Test func testUnlikeComment_AtZero_StaysAtZero() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "unlikeCommentAtZero_account")
        guard let comment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find comment")
            return
        }
        #expect(comment.likeCount == 0, "Pre-condition: Comment likes should be 0")
        
        // When: The comment is unliked
        sut.unlikeComment(comment)
        
        // Then: The like count stays at 0
        let updatedComment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID })
        #expect(updatedComment?.likeCount == 0, "Like count should not go below 0")
    }

    // --- Audience badge (issue #518) ---

    @Test func testLoadAllData_CarriesPostAudienceForBadge() async throws {
        // Given: The signed-in user shared a post with family only
        let authorToken = try await setupLoggedInUser(username: "author", account: "audience_account")
        let data = try await stubAPI.makePost(
            sessionManagementToken: authorToken, imageURL: "my.image/1",
            caption: "Family news", audience: PostAudience.family.rawValue)
        struct PostFields: Decodable { let post_identifier: String }
        let postID = try JSONDecoder().decode(PostFields.self, from: data).post_identifier

        // When: The detail screen loads it
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: "audience_account")
        await yield()

        // Then: The audience reaches the view, so the author's badge can name it
        #expect(sut.isOwnPost)
        #expect(sut.postDetail?.audience == PostAudience.family.rawValue)
    }

    @Test func testLoadAllData_DefaultsPostAudienceToPublic() async throws {
        // Given: A post made without an explicit audience (older clients)
        let (sut, _, _) = try await setupOwnContentEnvironment(account: "audienceDefault_account")

        // Then: The stub reports public, as the backend does for the default
        #expect(sut.postDetail?.audience == PostAudience.public.rawValue)
    }

    // --- Self-Like Prevention Tests ---

    /// Sets up an environment where the signed-in user authored both the post
    /// and the single comment, so both are "own" content.
    private func setupOwnContentEnvironment(account: String) async throws -> (sut: PostDetailViewModel, postID: String, commentID: String) {
        // The signed-in user authors everything here.
        let authorToken = try await setupLoggedInUser(username: "author", account: account)
        let postID = try await makePostAndGetID(token: authorToken, caption: "My own post")
        let (_, commentID) = try await commentOnPostAndGetIDs(token: authorToken, postID: postID, body: "My own comment")

        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()
        return (sut, postID, commentID)
    }

    @Test func testLikePost_OwnPost_DoesNothing() async throws {
        // Given: The signed-in user is viewing their own post
        let (sut, _, _) = try await setupOwnContentEnvironment(account: "likeOwnPost_account")
        #expect(sut.isOwnPost, "Pre-condition: the post should be the user's own")
        #expect(sut.postDetail?.likeCount == 0, "Pre-condition: Post likes should be 0")

        // When: They attempt to like their own post
        sut.likePost()

        // Then: Nothing happens — no optimistic like is applied
        #expect(sut.postDetail?.likeCount == 0, "Own post like count should not change")
        #expect(sut.postDetail?.isLiked == false, "Own post should not be marked liked")
    }

    @Test func testLikeComment_OwnComment_DoesNothing() async throws {
        // Given: The signed-in user is viewing their own comment
        let (sut, _, commentID) = try await setupOwnContentEnvironment(account: "likeOwnComment_account")
        guard let comment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find comment")
            return
        }
        #expect(sut.isOwnComment(comment), "Pre-condition: the comment should be the user's own")
        #expect(comment.likeCount == 0, "Pre-condition: Comment likes should be 0")

        // When: They attempt to like their own comment
        sut.likeComment(comment)

        // Then: Nothing happens — no optimistic like is applied
        let updatedComment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID })
        #expect(updatedComment?.likeCount == 0, "Own comment like count should not change")
        #expect(updatedComment?.isLiked == false, "Own comment should not be marked liked")
    }

    @Test func testCommentOnPost_Success_ReloadsData() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "commentOnPost_account")
        #expect(sut.commentThreads.count == 1, "Pre-condition: Should have 1 thread")
        
        let newCommentText = "This is a new comment thread"
        sut.newCommentText = newCommentText // Set the text in the VM
        
        // When: We comment on the post
        sut.commentOnPost(commentText: newCommentText)
        
        // And: We wait for the API call and the reload
        await yield()
        
        // Then: The text field should be cleared
        #expect(sut.newCommentText == "", "Text field should be cleared on success")
        
        // And: The number of threads should increase
        #expect(sut.commentThreads.count == 2, "Should have 2 threads after commenting")
        
        // And: We should find the new comment, authored by the SUT's user ("viewer")
        let newThread = sut.commentThreads.first {
            $0.comments.first?.body == newCommentText
        }
        #expect(newThread != nil, "New comment thread was not found")
        #expect(newThread?.comments.count == 1)
        #expect(newThread?.comments.first?.authorUsername == "viewer")
    }
    
    @Test func testReplyToCommentThread_Success_ReloadsData() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "replyToComment_account")
        guard let threadToReplyTo = sut.commentThreads.first else {
            #expect(Bool(false), "Test setup error: Could not find thread")
            return
        }
        #expect(sut.commentThreads.count == 1, "Pre-condition: Should have 1 thread")
        #expect(threadToReplyTo.comments.count == 2, "Pre-condition: Thread should have 2 comments")
        
        let newReplyText = "This is a new reply"
        
        // When: We reply to the thread
        sut.replyToCommentThread(thread: threadToReplyTo, commentText: newReplyText)
        
        // And: We wait for the API call and the reload
        await yield()
        
        // Then: The number of threads should stay the same
        #expect(sut.commentThreads.count == 1, "Should still have 1 thread")
        
        // And: The number of comments in that thread should increase
        #expect(sut.commentThreads.first?.comments.count == 3, "Thread should now have 3 comments")
        
        // And: The new comment should be the last one (most recent)
        let newReply = sut.commentThreads.first?.comments.last
        #expect(newReply?.body == newReplyText, "New reply text is incorrect")
        #expect(newReply?.authorUsername == "viewer", "New reply author is incorrect")
    }
    
    @Test func testCommentOnPost_EmptyText_DoesNotReload() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "commentOnPostEmpty_account")
        #expect(sut.commentThreads.count == 1, "Pre-condition: Should have 1 thread")
        
        // When: We try to comment with empty text
        sut.commentOnPost(commentText: "")
        
        // And: We wait
        await yield()
        
        // Then: The number of threads should NOT change (reload was not called)
        #expect(sut.commentThreads.count == 1, "Should still have 1 thread")
        #expect(sut.alertMessage == nil, "No alert should be shown for an empty guard")
    }
    
    @Test func testReplyToCommentThread_EmptyText_DoesNotReload() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "replyToCommentEmpty_account")
        guard let threadToReplyTo = sut.commentThreads.first else {
            #expect(Bool(false), "Test setup error: Could not find thread")
            return
        }
        #expect(threadToReplyTo.comments.count == 2, "Pre-condition: Thread should have 2 comments")
        
        // When: We try to reply with empty text
        sut.replyToCommentThread(thread: threadToReplyTo, commentText: "")
        
        // And: We wait
        await yield()
        
        // Then: The number of comments should NOT change (reload was not called)
        #expect(sut.commentThreads.first?.comments.count == 2, "Thread should still have 2 comments")
        #expect(sut.alertMessage == nil, "No alert should be shown for an empty guard")
    }

    // --- Report / Retract-Report Tests (issues #304, #176) ---

    @Test func testReportPost_ThenRetract_ClearsReportedState() async throws {
        // Given: A fully loaded SUT viewing someone else's post
        let (sut, _, _, _) = try await setupTestEnvironment(account: "retractPost_account")
        #expect(sut.isPostReported == false, "Pre-condition: post not reported")

        // When: The post is reported
        sut.reportPost(reason: "Not positive at all")
        await yield()

        // Then: The reported flag and the user's own reason are surfaced so the
        // retract dialog can pre-populate it.
        #expect(sut.isPostReported == true)
        #expect(sut.postDetail?.isReported == true)
        #expect(sut.postDetail?.reportReason == "Not positive at all")

        // When: The report is retracted
        sut.retractReportPost()
        await yield()

        // Then: The reported state clears
        #expect(sut.isPostReported == false)
        #expect(sut.postDetail?.isReported == false)
        #expect(sut.postDetail?.reportReason == nil)
    }

    @Test func testReportComment_ThenRetract_ClearsReportedState() async throws {
        // Given: A fully loaded SUT viewing someone else's comment
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "retractComment_account")
        guard let comment = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Test setup error: Could not find comment")
            return
        }
        #expect(sut.isCommentReported(comment) == false, "Pre-condition: comment not reported")

        // When: The comment is reported
        sut.reportComment(comment, reason: "Unkind words")
        await yield()

        // Then: The reload surfaces the reported flag and the user's own reason.
        guard let reported = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Could not find comment after report")
            return
        }
        #expect(sut.isCommentReported(reported) == true)
        #expect(reported.isReported == true)
        #expect(reported.reportReason == "Unkind words")

        // When: The report is retracted
        sut.retractReportComment(reported)
        await yield()

        // Then: The reported state clears, and re-reporting is possible again.
        guard let retracted = sut.commentThreads.first?.comments.first(where: { $0.id == commentID }) else {
            #expect(Bool(false), "Could not find comment after retract")
            return
        }
        #expect(sut.isCommentReported(retracted) == false)
        #expect(retracted.isReported == false)
        #expect(retracted.reportReason == nil)
    }

    @Test func testToggleCommentCollapsed_AddsThenRemovesId() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "collapse_account")

        // Starts uncollapsed.
        #expect(!sut.collapsedCommentIds.contains("c1"))

        // First toggle collapses the thread below this comment...
        sut.toggleCommentCollapsed("c1")
        #expect(sut.collapsedCommentIds == ["c1"])

        // ...and a second toggle expands it again.
        sut.toggleCommentCollapsed("c1")
        #expect(!sut.collapsedCommentIds.contains("c1"))
    }

    @Test func testToggleCommentCollapsed_TracksEachCommentIndependently() async throws {
        // Given: A fully loaded SUT
        let (sut, _, _, _) = try await setupTestEnvironment(account: "collapseIndependent_account")

        sut.toggleCommentCollapsed("c1")
        sut.toggleCommentCollapsed("c2")
        #expect(sut.collapsedCommentIds == ["c1", "c2"])

        // Expanding one leaves the other collapsed.
        sut.toggleCommentCollapsed("c1")
        #expect(sut.collapsedCommentIds == ["c2"])
    }

    // MARK: - Collapse control only with replies (issue #537)

    @Test func testCommentIdsWithReplies_ExcludesTheLastComment() async throws {
        // Given: A thread of a root comment and one reply
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "hasReplies_account")
        let thread = try #require(sut.commentThreads.first)
        let reply = try #require(thread.comments.last)

        // Then: Only the root has a comment below it to fold away
        #expect(thread.commentIdsWithReplies == [commentID])
        #expect(!thread.commentIdsWithReplies.contains(reply.id))
    }

    @Test func testCommentIdsWithReplies_EmptyForASingleComment() async throws {
        // A one-comment thread has nothing to collapse.
        let only = CommentViewData(id: "c1", threadId: "t1", authorUsername: "someone",
                                   body: "love this", likeCount: 0, isLiked: false,
                                   createdDate: Date())
        #expect(CommentThreadViewData(comments: [only]).commentIdsWithReplies.isEmpty)
    }

    @Test func testAppendingNewComments_SkipsACommentRepeatedOnTheNextPage() {
        // The ranking shifted between requests, so "c30" comes back again.
        let merged = PostDetailViewModel.appendingNewComments(
            ["c30", "c31"], to: ["c29", "c30"], id: { $0 }
        )
        #expect(merged == ["c29", "c30", "c31"])
    }

    @Test func testLoadAllData_LoadsEveryCommentPage() async throws {
        // Given: A thread longer than one comment page
        let account = "commentPages_account"
        _ = try await setupLoggedInUser(username: "viewer", account: account)
        let ownerToken = try await registerUserAndGetToken(username: "postOwner")
        let postID = try await makePostAndGetID(token: ownerToken, caption: "Long thread")
        let (threadID, _) = try await commentOnPostAndGetIDs(token: ownerToken, postID: postID, body: "Reply 0")
        let pageSize = PostDetailViewModel.commentBatchSize
        for index in 1...pageSize {
            _ = try await replyToCommentAndGetID(token: ownerToken, postID: postID, threadID: threadID, body: "Reply \(index)")
        }

        // When: The post detail loads
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()

        // Then: The comment past the first page is loaded, so the last comment
        // of the first page knows it has a reply below it
        let thread = try #require(sut.commentThreads.first)
        #expect(thread.comments.count == pageSize + 1)
        #expect(thread.comments.last?.body == "Reply \(pageSize)")
        #expect(thread.commentIdsWithReplies.count == pageSize)
        #expect(thread.commentIdsWithReplies.contains(thread.comments[pageSize - 1].id))
    }

    // MARK: - Text formatting (issue #318)

    @Test func testCaptionStyleRoundTrips() async throws {
        let account = "captionStyle_account"
        _ = try await setupLoggedInUser(username: "viewer", account: account)
        let ownerToken = try await registerUserAndGetToken(username: "styleOwner")

        let data = try await stubAPI.makePost(
            sessionManagementToken: ownerToken, imageURL: nil, caption: "styled words",
            captionFont: "serif", backgroundColor: "mint")
        struct PostFields: Decodable { let post_identifier: String }
        let postID = try JSONDecoder().decode(PostFields.self, from: data).post_identifier

        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()

        #expect(sut.postDetail?.captionFont == "serif")
        #expect(sut.postDetail?.backgroundColor == "mint")
    }

    @Test func testCommentFormattingRoundTrips() async throws {
        let account = "commentFormatting_account"
        _ = try await setupLoggedInUser(username: "viewer", account: account)
        let ownerToken = try await registerUserAndGetToken(username: "fmtOwner")
        let postID = try await makePostAndGetID(token: ownerToken, caption: "a post")

        let spans = [
            CommentFormatSpan(start: 0, end: 4, bold: true),
            CommentFormatSpan(start: 5, end: 9, italic: true, size: "large"),
        ]
        _ = try await stubAPI.commentOnPost(
            sessionManagementToken: ownerToken, postIdentifier: postID,
            commentText: "love this", formatting: spans)

        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()

        let comment = sut.commentThreads.first?.comments.first
        #expect(comment?.body == "love this")
        #expect(comment?.formatting == spans)
    }

    @Test func testAttributedCommentPreservesPlainText() throws {
        let spans = [CommentFormatSpan(start: 0, end: 5, bold: true, italic: true, size: "large")]
        let attributed = TextFormatting.attributedComment("hello world", spans: spans, baseSize: 15)
        // The rendered text is the same plain string — formatting is styling only.
        #expect(NSAttributedString(attributed).string == "hello world")
    }

    // --- Lock/Unlock Comments Tests (issue #492) ---

    @Test func testLockComments_OwnPost_DisablesCommentingImmediately() async throws {
        // Given: The signed-in user is viewing their own post
        let (sut, _, _) = try await setupOwnContentEnvironment(account: "lockComments_account")
        #expect(sut.isOwnPost, "Pre-condition: the post should be the user's own")
        #expect(sut.postDetail?.commentsDisabled == false, "Pre-condition: comments start enabled")

        // When: They lock comments
        sut.lockComments()

        // Then: The optimistic update applies immediately
        #expect(sut.postDetail?.commentsDisabled == true)

        // And: It persists after the network call settles and a reload
        await yield()
        #expect(sut.postDetail?.commentsDisabled == true)
    }

    @Test func testUnlockComments_OwnPost_ReenablesCommenting() async throws {
        // Given: The signed-in user's own post already has comments locked
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: "unlockComments_account")
        let ownerSession = try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: "unlockComments_account")
        _ = try await stubAPI.lockComments(sessionManagementToken: ownerSession!.sessionToken, postIdentifier: postID)
        await sut.refresh()
        #expect(sut.postDetail?.commentsDisabled == true, "Pre-condition: comments start locked")

        // When: They unlock comments
        sut.unlockComments()

        // Then: The optimistic update applies immediately and persists
        #expect(sut.postDetail?.commentsDisabled == false)
        await yield()
        #expect(sut.postDetail?.commentsDisabled == false)
    }

    @Test func testCommentOnPost_CommentsDisabled_ShowsAlertAndDoesNotAddComment() async throws {
        // Given: A post with comments disabled
        // Locked through the API and awaited, not via sut.lockComments(): that
        // sends its request from an unstructured Task, which could still be in
        // flight when the comment's own Task reaches the stub.
        let account = "commentOnLockedPost_account"
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: account)
        let ownerSession = try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account)
        _ = try await stubAPI.lockComments(sessionManagementToken: ownerSession!.sessionToken, postIdentifier: postID)
        await sut.refresh()
        #expect(sut.postDetail?.commentsDisabled == true, "Pre-condition: comments start locked")
        let threadCountBefore = sut.commentThreads.count

        // When: An attempt is made to add a new top-level comment
        sut.commentOnPost(commentText: "should not be added")
        await yield()

        // Then: No new thread is added and an alert surfaces the failure
        #expect(sut.commentThreads.count == threadCountBefore)
        #expect(sut.alertMessage != nil)
    }

    @Test func testReplyToCommentThread_CommentsDisabled_ShowsAlertAndDoesNotAddReply() async throws {
        let account = "replyToLockedPost_account"
        // Given: A post by its owner, a thread on it by a separate commenter,
        // and the owner locking comments before the viewer tries to reply.
        _ = try await setupLoggedInUser(username: "viewer", account: account)
        let postOwnerToken = try await registerUserAndGetToken(username: "postOwner")
        let commenterToken = try await registerUserAndGetToken(username: "commenter")
        let postID = try await makePostAndGetID(token: postOwnerToken, caption: "Test Post")
        let (threadID, _) = try await commentOnPostAndGetIDs(token: commenterToken, postID: postID, body: "First comment")
        _ = try await stubAPI.lockComments(sessionManagementToken: postOwnerToken, postIdentifier: postID)

        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()
        guard let thread = sut.commentThreads.first(where: { $0.id == threadID }) else {
            #expect(Bool(false), "Test setup error: Could not find thread")
            return
        }
        let commentCountBefore = thread.comments.count

        // When: An attempt is made to reply to the existing thread
        sut.replyToCommentThread(thread: thread, commentText: "should not be added")
        await yield()

        // Then: The reply is not added and an alert surfaces the failure
        #expect(sut.commentThreads.first(where: { $0.id == threadID })?.comments.count == commentCountBefore)
        #expect(sut.alertMessage != nil)
    }

    // --- Editing (issue #462) ---

    @Test func testSetPostAudience_OwnPost_UpdatesTheBadgeAndTheServer() async throws {
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: "setPostAudience_account")

        sut.setPostAudience(.family)
        await yield()

        #expect(sut.postDetail?.audience == PostAudience.family.rawValue)
        #expect(sut.postDetail?.isEdited == false, "Changing who sees a post isn't an edit")
        let reloaded = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: "setPostAudience_account")
        await yield()
        #expect(reloaded.postDetail?.audience == PostAudience.family.rawValue)
    }

    @Test func testAudiencesSavedOnOneScreen_ReachAnotherAlreadyOpen() async throws {
        let account = "audienceAcrossScreens_account"
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: account)
        let reopened = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()
        let comment = try #require(sut.commentThreads.first?.comments.first)

        sut.setPostAudience(.family)
        sut.setCommentAudience(comment, to: .friends)
        await yield()

        #expect(reopened.postDetail?.audience == PostAudience.family.rawValue)
        #expect(reopened.commentThreads.first?.comments.first?.audience == PostAudience.friends.rawValue)
    }

    @Test func testSetCommentAudience_AllowedOnceCommentsAreLocked() async throws {
        let (sut, _, commentID) = try await setupOwnContentEnvironment(account: "setCommentAudience_account")
        sut.lockComments()
        await yield()
        let comment = try #require(sut.commentThreads.first?.comments.first(where: { $0.id == commentID }))

        sut.setCommentAudience(comment, to: .friends)
        await yield()
        await sut.refresh()

        #expect(sut.commentThreads.first?.comments.first?.audience == PostAudience.friends.rawValue)
        #expect(sut.alertMessage == nil)
    }

    @Test func testAudienceSavedWhileARefreshLoadsOtherThreads_SurvivesItButNotALaterChange() async throws {
        let account = "audienceDuringRefresh_account"
        let (sut, postID, commentID) = try await setupOwnContentEnvironment(account: account)
        let otherToken = try await registerUserAndGetToken(username: "otherCommenter")
        let (slowThreadID, _) = try await commentOnPostAndGetIDs(token: otherToken, postID: postID, body: "Their comment")
        await sut.refresh()
        func ownComment() throws -> CommentViewData {
            try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        }

        // The user's own thread comes back with the old audience and is
        // buffered while the other one loads.
        stubAPI.extraCommentLatencyByThread[slowThreadID] = 2
        let refresh = Task { await sut.refresh() }
        await yield(for: .seconds(0.5))
        sut.setCommentAudience(try ownComment(), to: .family)
        await refresh.value
        #expect(try ownComment().audience == PostAudience.family.rawValue)

        // Another device makes it public again; a refresh sent since then wins.
        stubAPI.extraCommentLatencyByThread[slowThreadID] = nil
        let session = try #require(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account))
        _ = try await stubAPI.setCommentAudience(sessionManagementToken: session.sessionToken, postIdentifier: postID, commentThreadIdentifier: try ownComment().threadId, commentIdentifier: commentID, audience: PostAudience.public.rawValue)
        await sut.refresh()
        #expect(try ownComment().audience == PostAudience.public.rawValue)
    }

    @Test func testSetPostAudience_SomeoneElsesPost_ChangesNothingAndAlerts() async throws {
        let authorToken = try await registerUserAndGetToken(username: "author")
        let postID = try await makePostAndGetID(token: authorToken, caption: "Not yours")
        _ = try await setupLoggedInUser(username: "viewer", account: "setOthersAudience_account")
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: "setOthersAudience_account")
        await yield()

        sut.setPostAudience(.family)
        await yield()

        #expect(sut.postDetail?.audience == PostAudience.public.rawValue)
        #expect(sut.alertMessage != nil)
    }

    // --- Swapping the photo for the original (issue #651) ---

    /// Your own post with a compressed photo, open on its page. Uploads are
    /// recorded instead of sent.
    private func setupPhotoPost(account: String) async throws -> (sut: PostDetailViewModel, token: String, postID: String) {
        let token = try await setupLoggedInUser(username: "author", account: account)
        let data = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "https://example.com/old.jpeg", caption: "Sunny")
        struct Created: Decodable { let post_identifier: String }
        let postID = try JSONDecoder().decode(Created.self, from: data).post_identifier
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.photoCheckInterval = .milliseconds(20)
        sut.uploadOriginal = { _, _ in }
        await yield()
        return (sut, token, postID)
    }

    private func original() throws -> Data {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8)).image { $0.fill(CGRect(x: 0, y: 0, width: 8, height: 8)) }
        return try #require(image.jpegData(compressionQuality: 1))
    }

    @Test func testReplacePhoto_SwapsItAndUsesASlot() async throws {
        let (sut, token, _) = try await setupPhotoPost(account: "replacePhoto_account")
        #expect(sut.canReplacePhoto)
        var uploaded: Data?
        sut.uploadOriginal = { data, _ in uploaded = data }
        let photo = try original()
        let list = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "replacePhoto_account")
        let rows = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "author", batch: 0)
        let row = try #require(try JSONDecoder().decode([Post].self, from: rows).first)
        #expect(!list.photo(for: row).isUncompressed)

        try await sut.replacePhoto(with: photo, maxBytes: 1_000_000)

        #expect(uploaded == (try OriginalPhoto.jpeg(from: photo)))
        #expect(sut.postDetail?.isUncompressed == true)
        #expect(sut.postDetail?.imageURL != "https://example.com/old.jpeg")
        #expect(sut.photoReplacement == nil)
        #expect(!sut.canReplacePhoto, "An uncompressed photo can't be replaced again")
        #expect(try await sut.uncompressedQuota().used == 1)
        await yield()
        #expect(list.photo(for: row) == PostPhoto(
            imageUrl: sut.postDetail?.imageURL, originalImageUrl: sut.postDetail?.originalImageURL, isUncompressed: true),
            "A list loaded before the swap shows the new photo")
    }

    @Test func testReplacePhoto_WaitsForTheCheckThenReloads() async throws {
        let (sut, token, postID) = try await setupPhotoPost(account: "replacePhotoPending_account")
        stubAPI.uncompressedImageLimit = 1
        let pending = ImageReplacement(status: "pending", message: "Being checked")
        stubAPI.nextImageReplacement = pending

        try await sut.replacePhoto(with: try original(), maxBytes: 1_000_000)
        #expect(sut.photoReplacement == pending)
        #expect(sut.postDetail?.isUncompressed == false)
        #expect(!sut.canReplacePhoto, "One attempt at a time")
        #expect(try await sut.uncompressedQuota().used == 1, "A pending original holds a slot")
        do {
            _ = try await stubAPI.replacePostImage(sessionManagementToken: token, postIdentifier: postID, imageURL: "https://example.com/x.jpeg", imageSHA256: nil)
            Issue.record("A second replacement was accepted while one is being checked")
        } catch APIError.serverError(let statusCode, _) {
            #expect(statusCode == 409)
        }
        await #expect(throws: (any Error).self) {
            try await self.stubAPI.makePost(sessionManagementToken: token, imageURL: "https://example.com/x.jpeg", caption: "Sunny", uncompressed: true)
        }

        stubAPI.finishImageReplacement(postIdentifier: postID, as: nil)
        for _ in 0..<100 where sut.postDetail?.isUncompressed != true { try await Task.sleep(for: .milliseconds(30)) }
        #expect(sut.postDetail?.isUncompressed == true)
        #expect(sut.postDetail?.imageURL != "https://example.com/old.jpeg")
        #expect(sut.photoReplacement == nil)
    }

    @Test func testReplacePhoto_ListsHearOfItAfterThePageIsClosed() async throws {
        let account = "replacePhotoClosed_account"
        var sut: PostDetailViewModel?
        let token, postID: String
        (sut, token, postID) = try await setupPhotoPost(account: account)
        let list = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        let rows = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "author", batch: 0)
        let row = try #require(try JSONDecoder().decode([Post].self, from: rows).first)
        stubAPI.nextImageReplacement = ImageReplacement(status: "pending", message: "Being checked")
        try await sut?.replacePhoto(with: try original(), maxBytes: 1_000_000)

        sut = nil
        stubAPI.finishImageReplacement(postIdentifier: postID, as: nil)
        for _ in 0..<100 where !list.photo(for: row).isUncompressed { try await Task.sleep(for: .milliseconds(30)) }
        #expect(list.photo(for: row).isUncompressed)
    }

    @Test func testReplacePhoto_LoadSentBeforeTheSwapNeitherHidesNorUndoesIt() async throws {
        let (sut, _, postID) = try await setupPhotoPost(account: "replacePhotoStaleLoad_account")
        let pending = ImageReplacement(status: "pending", message: "Being checked")
        stubAPI.nextImageReplacement = pending
        /// Starts a load whose answer is decided now but arrives on `finish`.
        func startSlowLoad() async -> (load: Task<Void, Never>, finish: AsyncStream<Void>.Continuation) {
            let (gate, finish) = AsyncStream<Void>.makeStream()
            let (held, isHeld) = AsyncStream<Void>.makeStream()
            stubAPI.beforeNextPostDetails = {
                isHeld.finish()
                for await _ in gate {}
            }
            let load = Task { await sut.refresh() }
            for await _ in held {}
            return (load, finish)
        }

        // Slow enough that the check doesn't finish before the second load.
        sut.photoCheckInterval = .milliseconds(300)
        let first = await startSlowLoad()
        try await sut.replacePhoto(with: try original(), maxBytes: 1_000_000)
        first.finish.finish()
        await first.load.value
        #expect(sut.photoReplacement == pending)

        // The check finishes while another load is still under way.
        let second = await startSlowLoad()
        stubAPI.finishImageReplacement(postIdentifier: postID, as: nil)
        for _ in 0..<100 where sut.postDetail?.isUncompressed != true { try await Task.sleep(for: .milliseconds(30)) }
        #expect(sut.isLoading)
        #expect(sut.postDetail?.isUncompressed == true)
        second.finish.finish()
        await second.load.value
        #expect(sut.postDetail?.isUncompressed == true)
        #expect(sut.postDetail?.imageURL != "https://example.com/old.jpeg")
        #expect(sut.photoReplacement == nil)
    }

    @Test func testReplacePhoto_TurnedDownSaysWhyAndCanBeRetried() async throws {
        let (sut, _, _) = try await setupPhotoPost(account: "replacePhotoDifferent_account")
        let different = ImageReplacement(status: "different_photo", message: "Another photo")
        stubAPI.nextImageReplacement = different

        try await sut.replacePhoto(with: try original(), maxBytes: 1_000_000)
        await sut.refresh()

        #expect(sut.photoReplacement == different)
        #expect(sut.postDetail?.isUncompressed == false)
        #expect(sut.postDetail?.imageURL == "https://example.com/old.jpeg")
        #expect(try await sut.uncompressedQuota().used == 0, "Turned down, it frees its slot")
        #expect(sut.canReplacePhoto)
    }

    @Test func testReplacePhoto_TooLargeIsRefusedBeforeUploading() async throws {
        let (sut, _, _) = try await setupPhotoPost(account: "replacePhotoTooLarge_account")
        sut.uploadOriginal = { _, _ in Issue.record("Nothing should be uploaded") }
        let photo = try original()
        do {
            try await sut.replacePhoto(with: photo, maxBytes: 10)
            Issue.record("A photo over the limit was accepted")
        } catch {
            #expect(error.userFacingMessage.contains("larger than"))
        }
    }

    @Test func testReplacePhoto_NotOfferedForTextOrSomeoneElsesPost() async throws {
        struct Created: Decodable { let post_identifier: String }
        let token = try await setupLoggedInUser(username: "author", account: "replacePhotoText_account")
        let textData = try await stubAPI.makePost(sessionManagementToken: token, imageURL: nil, caption: "Just words")
        let textID = try JSONDecoder().decode(Created.self, from: textData).post_identifier
        let text = PostDetailViewModel(postIdentifier: textID, api: stubAPI, keychainHelper: keychainHelper, account: "replacePhotoText_account")
        await yield()
        #expect(text.isOwnPost)
        #expect(!text.canReplacePhoto)

        let otherToken = try await registerUserAndGetToken(username: "photographer")
        let data = try await stubAPI.makePost(sessionManagementToken: otherToken, imageURL: "https://example.com/a.jpeg", caption: "Theirs")
        let postID = try JSONDecoder().decode(Created.self, from: data).post_identifier
        let other = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: "replacePhotoText_account")
        await yield()
        #expect(other.postDetail != nil)
        #expect(!other.canReplacePhoto)
    }

    @Test func testEditCaption_OwnPost_SavesCaptionAndMarksEdited() async throws {
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: "editCaption_account")
        #expect(sut.canEditPost, "Pre-condition: a live post of your own is editable")
        #expect(sut.postDetail?.isEdited == false)

        sut.editCaption("My edited post")
        await yield()

        #expect(sut.postDetail?.caption == "My edited post")
        #expect(sut.postDetail?.isEdited == true)
        // The edit is server-side, so it survives a reload.
        await sut.refresh()
        #expect(sut.postDetail?.caption == "My edited post")
        #expect(sut.postDetail?.isEdited == true)
        _ = postID
    }

    @Test func testEditCaption_Rejected_KeepsOriginalAndAlerts() async throws {
        let (sut, _, _) = try await setupOwnContentEnvironment(account: "editCaptionRejected_account")

        sut.editCaption("a negative caption")
        await yield()

        #expect(sut.postDetail?.caption == "My own post")
        #expect(sut.postDetail?.isEdited == false)
        #expect(sut.alertMessage != nil)
    }

    @Test func testEditComment_OwnComment_SavesBodyAndFormatting() async throws {
        let (sut, _, commentID) = try await setupOwnContentEnvironment(account: "editComment_account")
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(sut.canEditComment(comment))

        let bold = [CommentFormatSpan(start: 0, end: 2, bold: true)]
        sut.editComment(comment, commentText: "My edited comment", formatting: bold)
        await yield()

        let edited = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(edited.body == "My edited comment")
        #expect(edited.formatting == bold)
        #expect(edited.isEdited)
        await sut.refresh()
        let reloaded = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(reloaded.body == "My edited comment")
        #expect(reloaded.isEdited)
    }

    @Test func testEditComment_Rejected_KeepsOriginalAndAlerts() async throws {
        let (sut, _, commentID) = try await setupOwnContentEnvironment(account: "editCommentRejected_account")
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))

        sut.editComment(comment, commentText: "negative now", formatting: nil)
        await yield()

        let after = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(after.body == "My own comment")
        #expect(!after.isEdited)
        #expect(sut.alertMessage != nil)
    }

    @Test func testEdit_NotOfferedOnOthersContent() async throws {
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "editOthers_account")
        #expect(!sut.canEditPost)
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(!sut.canEditComment(comment))
    }

    // --- Post authors deleting comments on their post (issue #603) ---

    @Test func testDeleteComment_OthersCommentOnOwnPost_IsOfferedAndDeletes() async throws {
        let account = "deleteOthersCommentOnOwnPost_account"
        let ownerToken = try await setupLoggedInUser(username: "owner", account: account)
        let commenterToken = try await registerUserAndGetToken(username: "commenter")
        let postID = try await makePostAndGetID(token: ownerToken, caption: "My own post")
        let (_, commentID) = try await commentOnPostAndGetIDs(token: commenterToken, postID: postID, body: "Their comment")
        let sut = PostDetailViewModel(postIdentifier: postID, api: stubAPI, keychainHelper: keychainHelper, account: account)
        await yield()

        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(!sut.isOwnComment(comment))
        #expect(sut.canDeleteComment(comment))
        // Moderating the comment section doesn't make the comment yours to edit.
        #expect(!sut.canEditComment(comment))

        sut.deleteComment(comment)
        await yield()

        #expect(!sut.commentThreads.flatMap(\.comments).contains(where: { $0.id == commentID }))
        #expect(sut.alertMessage == nil)
    }

    @Test func testDeleteComment_NotOfferedOnOthersCommentOnOthersPost() async throws {
        let (sut, _, _, commentID) = try await setupTestEnvironment(account: "deleteOthersCommentOthersPost_account")
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(!sut.canDeleteComment(comment))
    }

    @Test func testEditComment_NotOfferedOnceCommentsAreLocked() async throws {
        let account = "editLockedComment_account"
        let (sut, postID, commentID) = try await setupOwnContentEnvironment(account: account)
        let session = try #require(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account))
        _ = try await stubAPI.lockComments(sessionManagementToken: session.sessionToken, postIdentifier: postID)
        await sut.refresh()

        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(!sut.canEditComment(comment))
    }

    @Test func testStaleLoadAfterCaptionEdit_KeepsTheSavedCaption() async throws {
        let (sut, _, _) = try await setupOwnContentEnvironment(account: "staleCaptionLoad_account")
        let beforeEdit = try #require(sut.postDetail)
        sut.editCaption("My edited post")
        await yield()

        // A load whose request went out before the save: old caption, no edit time.
        let stale = sut.applyingSavedEdit(to: beforeEdit, fetchedEditedTime: nil)
        #expect(stale.caption == "My edited post")
        #expect(stale.isEdited)

        // A load carrying a later edit made on another device wins.
        var later = beforeEdit
        later.caption = "Edited elsewhere"
        let newer = sut.applyingSavedEdit(to: later, fetchedEditedTime: "2999-01-01T00:00:00Z")
        #expect(newer.caption == "Edited elsewhere")
    }

    @Test func testStaleLoadAfterCommentEdit_KeepsTheSavedComment() async throws {
        let (sut, _, commentID) = try await setupOwnContentEnvironment(account: "staleCommentLoad_account")
        let beforeEdit = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        sut.editComment(beforeEdit, commentText: "My edited comment", formatting: nil)
        await yield()

        let stale = sut.applyingSavedEdit(to: beforeEdit)
        #expect(stale.body == "My edited comment")
        #expect(stale.isEdited)

        var later = beforeEdit
        later.body = "Edited elsewhere"
        later.editedTime = "2999-01-01T00:00:00Z"
        #expect(sut.applyingSavedEdit(to: later).body == "Edited elsewhere")
    }

    @Test func testEditSavedWhileARefreshLoadsOtherThreads_SurvivesIt() async throws {
        let account = "editDuringRefresh_account"
        let (sut, postID, commentID) = try await setupOwnContentEnvironment(account: account)
        let otherToken = try await registerUserAndGetToken(username: "otherCommenter")
        let (slowThreadID, _) = try await commentOnPostAndGetIDs(token: otherToken, postID: postID, body: "Their comment")
        await sut.refresh()
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))

        // Refresh again with the other thread held: the user's own thread
        // comes back (pre-edit) and is buffered while that one loads.
        stubAPI.extraCommentLatencyByThread[slowThreadID] = 2
        let refresh = Task { await sut.refresh() }
        await yield(for: .seconds(0.5))
        sut.editComment(comment, commentText: "Edited mid-refresh", formatting: nil)
        await refresh.value

        let after = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(after.body == "Edited mid-refresh")
    }

    @Test func testSlowCaptionSaveAfterARefreshShowedALaterEdit_ChangesNothing() async throws {
        let account = "slowCaptionSave_account"
        let (sut, postID, _) = try await setupOwnContentEnvironment(account: account)
        // Another device edits the caption; a refresh shows it.
        let session = try #require(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account))
        _ = try await stubAPI.editPost(sessionManagementToken: session.sessionToken, postIdentifier: postID, caption: "Edited elsewhere")
        await sut.refresh()
        #expect(sut.postDetail?.caption == "Edited elsewhere")

        // This device's earlier save's response arrives last.
        sut.applySavedCaption(EditPostResponse(caption: "Saved here", editedTime: "2000-01-01T00:00:00Z", tags: []))

        #expect(sut.postDetail?.caption == "Edited elsewhere")
    }

    @Test func testSlowCommentSaveAfterARefreshShowedALaterEdit_ChangesNothing() async throws {
        let account = "slowCommentSave_account"
        let (sut, postID, commentID) = try await setupOwnContentEnvironment(account: account)
        let comment = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        let session = try #require(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account))
        _ = try await stubAPI.editComment(sessionManagementToken: session.sessionToken, postIdentifier: postID,
                                          commentThreadIdentifier: comment.threadId, commentIdentifier: commentID,
                                          commentText: "Edited elsewhere", formatting: nil)
        await sut.refresh()

        sut.applySavedComment(EditCommentResponse(body: "Saved here", bodyFormatting: nil, editedTime: "2000-01-01T00:00:00Z"),
                              commentId: commentID, threadId: comment.threadId)

        let shown = try #require(sut.commentThreads.flatMap(\.comments).first(where: { $0.id == commentID }))
        #expect(shown.body == "Edited elsewhere")
    }

    @Test func testSavedEditIsNewer_ComparesEditTimes() {
        #expect(SavedEdit.isNewer(saved: "2024-01-02T00:00:00Z", fetched: nil))
        #expect(SavedEdit.isNewer(saved: "2024-01-02T00:00:00Z", fetched: "2024-01-01T00:00:00Z"))
        #expect(!SavedEdit.isNewer(saved: "2024-01-02T00:00:00Z", fetched: "2024-01-02T00:00:00Z"))
        #expect(!SavedEdit.isNewer(saved: nil, fetched: nil))
    }

    @Test func testComposerController_SeedsTextAndFormattingForAnEdit() {
        let spans = [CommentFormatSpan(start: 0, end: 4, bold: true), CommentFormatSpan(start: 5, end: 9, italic: true, size: "large")]
        let controller = CommentFormatController(text: "love this", spans: spans)
        #expect(controller.text == "love this")
        #expect(controller.spans == spans)
        #expect(controller.isSubmittable)

        let caption = CommentFormatController(text: String(repeating: "a", count: GVOAppConstants.maxCaptionLength + 1), maxLength: GVOAppConstants.maxCaptionLength)
        #expect(!caption.isSubmittable, "A caption edit is held to the caption limit, not the comment one")
    }
}
