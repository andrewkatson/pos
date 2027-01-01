//
//  Positive_Only_SocialTests_StubSeed.swift
//  Positive Only Social
//
//  Seeding the stub with content before a UI test starts (issue #687).
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_StubSeed {

    let stubAPI = StatefulStubbedAPI()

    private func register(_ username: String) async throws -> String {
        let data = try await stubAPI.register(
            username: username, email: "\(username)@test.com", password: "123",
            rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01",
            interestCategories: [], interestFreeform: [])
        struct Fields: Decodable { let session_management_token: String }
        return try JSONDecoder().decode(Fields.self, from: data).session_management_token
    }

    /// Seeds the way a UI test does: as JSON, through the launch environment.
    private func seedThroughJSON(_ seed: StubSeed) throws {
        try stubAPI.seed(JSONDecoder().decode(StubSeed.self, from: JSONEncoder().encode(seed)))
    }

    private func feed(_ token: String) async throws -> [Post] {
        try JSONDecoder().decode([Post].self, from: await stubAPI.getPostsInFeed(sessionManagementToken: token, batch: 0))
    }

    @Test func testSeededPostAndThreadAreVisibleToAThirdAccount() async throws {
        _ = try await register("author")
        _ = try await register("commenter")
        let viewer = try await register("viewer")
        try seedThroughJSON(StubSeed(posts: [.init(
            author: "author",
            caption: "Seeded #post",
            threads: [[.init(author: "commenter", text: "Root"), .init(author: "author", text: "Reply")]])]))

        let post = try #require(try await feed(viewer).first)
        #expect(post.caption == "Seeded #post")
        #expect(post.authorUsername == "author")
        #expect(post.imageUrl == nil)

        struct ThreadFields: Decodable { let comment_thread_identifier: String }
        let threads = try JSONDecoder().decode([ThreadFields].self, from: await stubAPI.getCommentsForPost(
            sessionManagementToken: viewer, postIdentifier: post.postIdentifier, batch: 0))
        #expect(threads.count == 1)

        struct CommentFields: Decodable {
            let comment_identifier, body, author_username, creation_time: String
        }
        let threadId = try #require(threads.first).comment_thread_identifier
        let comments = try JSONDecoder().decode([CommentFields].self, from: await stubAPI.getCommentsForThread(
            sessionManagementToken: viewer, commentThreadIdentifier: threadId, batch: 0))
        #expect(comments.map(\.body) == ["Root", "Reply"])
        #expect(comments.map(\.author_username) == ["commenter", "author"])
        // Clients re-sort by this whole-second time, so the two must differ.
        #expect(comments[0].creation_time < comments[1].creation_time)

        // Seeded rows take part in the stub's rules like any other.
        _ = try await stubAPI.reportComment(
            sessionManagementToken: viewer, postIdentifier: post.postIdentifier,
            commentThreadIdentifier: threadId, commentIdentifier: comments[1].comment_identifier, reason: "Test")
    }

    @Test func testLaterPostsAreNewer() async throws {
        _ = try await register("author")
        let viewer = try await register("viewer")
        try seedThroughJSON(StubSeed(posts: [
            .init(author: "author", caption: "First"), .init(author: "author", caption: "Second"),
        ]))
        #expect(try await feed(viewer).map(\.caption) == ["Second", "First"])
    }

    @Test func testSeededFollowFillsTheFollowingFeed() async throws {
        _ = try await register("author")
        let follower = try await register("follower")
        let stranger = try await register("stranger")
        try seedThroughJSON(StubSeed(
            posts: [.init(author: "author", caption: "Followed")],
            follows: [.init(follower: "follower", followed: "author")]))

        func following(_ token: String) async throws -> [String] {
            try JSONDecoder().decode([Post].self, from: await stubAPI.getPostsForFollowedUsers(
                sessionManagementToken: token, batch: 0)).map(\.caption)
        }
        #expect(try await following(follower) == ["Followed"])
        #expect(try await following(stranger).isEmpty)
    }

    @Test(arguments: [true, false])
    func testPoliciesAccepted(accepted: Bool) async throws {
        let token = try await register("member")
        try seedThroughJSON(StubSeed(policiesAccepted: accepted))

        let me = try JSONDecoder().decode(
            CurrentUserFields.self, from: await stubAPI.getCurrentUser(sessionManagementToken: token))
        #expect(AuthenticationManager.isPolicyVersionCurrent(me.policiesAcceptedVersion) == accepted)
    }

    @Test func testUnknownAccountIsReported() async throws {
        #expect(throws: UnknownSeedUserError.self) {
            try stubAPI.seed(StubSeed(posts: [.init(author: "nobody", caption: "Orphan")]))
        }
    }
}
