//
//  Positive_Only_SocialTests_Tutorial.swift
//  Positive Only Social
//

import Testing
import Foundation
@testable import Positive_Only_Social

/// Tests for who is offered the optional opening tutorial (issue #589) and how
/// it moves through its steps.
@MainActor
struct Positive_Only_SocialTests_Tutorial {

    /// A store on its own defaults suite, so tests can't see each other's flags.
    private func makeStore() -> TutorialStore {
        TutorialStore(defaults: UserDefaults(suiteName: "tutorial-tests-\(UUID().uuidString)")!)
    }

    @Test func onlyTheAccountJustCreatedIsOffered() {
        let store = makeStore()
        store.markPending(userId: "new")

        let existing = TutorialModel(store: store)
        existing.offerIfPending(userId: "existing")
        #expect(existing.position == nil)

        let signedOut = TutorialModel(store: store)
        signedOut.offerIfPending(userId: nil)
        #expect(signedOut.position == nil)

        let new = TutorialModel(store: store)
        new.offerIfPending(userId: "new")
        #expect(new.position == .offer)
    }

    @Test func decliningSettlesTheOffer() {
        let store = makeStore()
        store.markPending(userId: "new")
        let model = TutorialModel(store: store)
        model.offerIfPending(userId: "new")

        model.close()

        #expect(model.position == nil)
        model.offerIfPending(userId: "new")
        #expect(model.position == nil)
    }

    @Test func anUnansweredOfferIsMadeAgain() {
        let store = makeStore()
        store.markPending(userId: "new")
        TutorialModel(store: store).offerIfPending(userId: "new")

        let relaunched = TutorialModel(store: store)
        relaunched.offerIfPending(userId: "new")
        #expect(relaunched.position == .offer)
    }

    @Test func startingSettlesTheOfferAndStepsStayInRange() {
        let store = makeStore()
        store.markPending(userId: "new")
        let model = TutorialModel(store: store)
        model.offerIfPending(userId: "new")

        model.start()
        #expect(model.position == .step(0))
        #expect(!store.isPending(userId: "new"))

        model.back()
        #expect(model.position == .step(0))
        model.next()
        #expect(model.position == .step(1))
        model.back()
        #expect(model.position == .step(0))

        for _ in 0..<10 { model.next() }
        #expect(model.position == .step(TutorialStep.all.count - 1))
    }

    @Test func canBeReplayedWithoutAnOffer() {
        let model = TutorialModel(store: makeStore())
        model.offerIfPending(userId: "existing")
        model.start()
        #expect(model.position == .step(0))
    }

    @Test func theStepsCoverEveryTabInOrder() {
        #expect(TutorialStep.all.map(\.tab) == [0, 1, 2, 3])
    }

    @Test func registerResponseCarriesTheUserId() throws {
        let data = Data(#"{"user_id": "abc", "membership_number": null}"#.utf8)
        let decoded = try JSONDecoder().decode(RegisterResponse.self, from: data)
        #expect(decoded.userId == "abc")
    }

    /// The offer is keyed by user id, so registering has to report one.
    @Test func registeringReturnsAUserId() async throws {
        let api = StatefulStubbedAPI()
        let data = try await api.register(username: "tutorialmember", email: "t@example.com", password: "StrongPass1-",
                                          rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1990-01-01",
                                          interestCategories: [], interestFreeform: [])
        #expect(try JSONDecoder().decode(RegisterResponse.self, from: data).userId?.isEmpty == false)
    }
}
