//
//  Positive_Only_SocialTests_UncompressedPhotos.swift
//  Positive Only Social
//
//  Photos kept uncompressed (issue #651).
//

import Testing
import Foundation
import UIKit
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_UncompressedPhotos {

    // The same photo and expected hash are checked by the web and Android tests;
    // both come from the backend's canonicalize_jpeg. It is a progressive JPEG
    // with EXIF (camera make, orientation 6), a comment, trailing data and thumbnails.
    private let photo = Data(base64Encoded: "/9j/4AATSkZJRgABAQAAAQABAQFsb2P/4AAQSkZYWAAQbG9jYXRpb27/4QA2RXhpZgAATU0AKgAAAAgAAgEPAAIAAAAHAAAAJgESAAMAAAABAAYAAAAAAABTcHlDYW0AAP/+AARoaf/iAA9GUFhSAGxvY2F0aW9u/+IAFElDQ19QUk9GSUxFAAEBa2VwdP/uABZBZG9iZQBkAAAAAAFsb2NhdGlvbv/bAEMADQkKCwoIDQsKCw4ODQ8TIBUTEhITJxweFyAuKTEwLiktLDM6Sj4zNkY3LC1AV0FGTE5SU1IyPlphWlBgSlFST//bAEMBDg4OExETJhUVJk81LTVPT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT//CABEIAAQACAMBIgACEQEDEQH/xAAVAAEBAAAAAAAAAAAAAAAAAAAABf/EABUBAQEAAAAAAAAAAAAAAAAAAAQG/9oADAMBAAIQAxAAAAGeBUn/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAEFAn//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/AX//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/AX//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/An//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IX//2gAMAwEAAgADAAAAEA//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/EH//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/EH//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/EH//2WxvY2F0aW9u")!
    private let strippedSHA256 = "246300febbd46304cb6bc6d98030b1f58c32fd97e0e0550ac55c5756b8fb261d"

    @Test func stripsToExactlyTheBytesTheBackendExpects() throws {
        #expect(photo.range(of: Data("SpyCam".utf8)) != nil)
        let stripped = try OriginalPhoto.jpeg(from: photo)
        #expect(OriginalPhoto.sha256(of: stripped) == strippedSHA256)
        #expect(stripped.range(of: Data("SpyCam".utf8)) == nil)
        #expect(stripped.range(of: Data("location".utf8)) == nil)
        #expect(UIImage(data: stripped) != nil)
    }

    @Test func leavesAnAlreadyCleanPhotoAlone() throws {
        let stripped = try OriginalPhoto.jpeg(from: photo)
        #expect(try OriginalPhoto.jpeg(from: stripped) == stripped)
    }

    @Test func refusesWhatItCannotParse() {
        #expect(throws: ImageUploadError.self) { try OriginalPhoto.jpeg(from: Data([1, 2, 3])) }
        #expect(throws: ImageUploadError.self) { try OriginalPhoto.jpeg(from: photo.prefix(300)) }
    }

    @Test func convertsOtherFormatsToJPEG() throws {
        let png = UIGraphicsImageRenderer(size: CGSize(width: 4, height: 4)).pngData { $0.fill(CGRect(x: 0, y: 0, width: 4, height: 4)) }
        #expect(try OriginalPhoto.jpeg(from: png).starts(with: [0xFF, 0xD8]))
    }

    private func register(_ api: StatefulStubbedAPI) async throws -> String {
        let data = try await api.register(username: "keeper", email: "keeper@example.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        struct Fields: Decodable { let session_management_token: String }
        return try JSONDecoder().decode(Fields.self, from: data).session_management_token
    }

    private func quota(_ api: StatefulStubbedAPI, _ token: String) async throws -> UncompressedQuota {
        try JSONDecoder().decode(UncompressedQuota.self, from: await api.getUncompressedQuota(sessionManagementToken: token))
    }

    @Test func uncompressedPostIsMarkedAndUsesASlot() async throws {
        let api = StatefulStubbedAPI()
        api.uncompressedImageLimit = 1
        let token = try await register(api)
        #expect(try await quota(api, token).remaining == 1)

        _ = try await api.makePost(sessionManagementToken: token, imageURL: "image.url/1", caption: "kept", uncompressed: true)
        _ = try await api.makePost(sessionManagementToken: token, imageURL: "image.url/2", caption: "ordinary")
        #expect(try await quota(api, token).remaining == 0)

        let data = try await api.getPostsForUser(sessionManagementToken: token, username: "keeper", batch: 0)
        let posts = try JSONDecoder().decode([Post].self, from: data)
        #expect(posts.first { $0.caption == "kept" }?.isUncompressed == true)
        // What the badge opens.
        #expect(posts.first { $0.caption == "kept" }?.originalImageUrl == "image.url/1")
        #expect(posts.first { $0.caption == "ordinary" }?.isUncompressed == false)

        await #expect(throws: APIError.self) {
            _ = try await api.makePost(sessionManagementToken: token, imageURL: "image.url/3", caption: "one more", uncompressed: true)
        }
    }
}
