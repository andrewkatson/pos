//
//  Tutorial.swift
//  Vibes
//

import SwiftUI
import Combine

/// One step of the opening tutorial: the tab shown behind it, and its copy.
struct TutorialStep: Equatable {
    /// The `HomeView` tab this step describes.
    let tab: Int
    let title: String
    let body: String

    /// Kept in sync with the website (tutorial.ts) and Android (Tutorial.kt).
    static let all: [TutorialStep] = [
        TutorialStep(
            tab: GVOAppConstants.profileTabIndex,
            title: "Your profile",
            body: "Your posts, followers and following live here. Use the search bar to find people to follow."
        ),
        TutorialStep(
            tab: GVOAppConstants.feedTabIndex,
            title: "Your feed",
            body: "For You suggests posts, Keep Up With shows the people you follow, and Top shows the most-liked posts and most-followed profiles."
        ),
        TutorialStep(
            tab: GVOAppConstants.newPostTabIndex,
            title: "Share something positive",
            body: "Post a photo or just words. Vibes is for positivity only, so every post is checked before other people can see it."
        ),
        TutorialStep(
            tab: GVOAppConstants.settingsTabIndex,
            title: "Make it yours",
            body: "Pick your interests, choose your notifications or make your account private. You can take this tour again from here, too."
        ),
    ]
}

/// Remembers which accounts created on this device still have to be offered the
/// opening tutorial (issue #589).
///
/// Keyed by user id because a password sign-up only reaches Home later, after
/// verifying the email and logging in — possibly after someone else has used
/// this device.
struct TutorialStore {
    var defaults: UserDefaults = .standard

    private func key(_ userId: String) -> String { "tutorialPending-\(userId)" }

    func markPending(userId: String) { defaults.set(true, forKey: key(userId)) }
    func isPending(userId: String) -> Bool { defaults.bool(forKey: key(userId)) }
    func clearPending(userId: String) { defaults.removeObject(forKey: key(userId)) }
}

/// Where the user is in the optional opening tutorial (issue #589).
@MainActor
final class TutorialModel: ObservableObject {
    enum Position: Equatable {
        /// Asking whether to take the tour at all.
        case offer
        /// An index into `TutorialStep.all`.
        case step(Int)
    }

    /// nil while the tutorial isn't showing.
    @Published private(set) var position: Position?

    private let store: TutorialStore
    private var userId: String?

    init(store: TutorialStore = TutorialStore()) {
        self.store = store
    }

    /// Offers the tour if this account was just created and hasn't answered yet.
    func offerIfPending(userId: String?) {
        self.userId = userId
        guard position == nil, let userId, store.isPending(userId: userId) else { return }
        position = .offer
    }

    /// Starts at the first step: accepting the offer, or replaying from Settings.
    func start() { move(to: 0) }

    func next() {
        guard case .step(let index) = position else { return }
        move(to: index + 1)
    }

    func back() {
        guard case .step(let index) = position else { return }
        move(to: index - 1)
    }

    /// Declined, skipped part-way, or finished: any of them settles the offer.
    func close() {
        settleOffer()
        position = nil
    }

    private func move(to index: Int) {
        guard TutorialStep.all.indices.contains(index) else { return }
        settleOffer()
        position = .step(index)
    }

    private func settleOffer() {
        if let userId { store.clearPending(userId: userId) }
    }
}

/// The tutorial card, laid over `HomeView`. It covers the app with a light
/// scrim so nothing behind it can be tapped, and sits above the tab bar so the
/// tab each step describes stays visible.
struct TutorialOverlay: View {
    let position: TutorialModel.Position
    let onStart: () -> Void
    let onBack: () -> Void
    let onNext: () -> Void
    let onSkip: () -> Void
    let onFinish: () -> Void

    /// Like the tab bar, the buttons stop growing before their labels no longer
    /// fit side by side; the text above them keeps scaling.
    private static let maxButtonTextSize = DynamicTypeSize.xxxLarge

    // Moved to each new step's title so VoiceOver reads it out.
    @AccessibilityFocusState private var titleFocused: Bool

    var body: some View {
        ZStack(alignment: .bottom) {
            Color.black.opacity(0.35)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                // Swallow taps meant for the app behind.
                .onTapGesture { }
                .accessibilityHidden(true)

            card
                .padding(20)
                .frame(maxWidth: 480)
                // On the shape, not the card: otherwise its text casts one too.
                .background {
                    RoundedRectangle(cornerRadius: 16)
                        .fill(Color(.systemBackground))
                        .shadow(radius: 12)
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 72) // Clears the tab bar.
        }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape, onSkip)
        .onAppear { titleFocused = true }
        .onChange(of: position) { titleFocused = true }
    }

    @ViewBuilder private var card: some View {
        switch position {
        case .offer:
            VStack(alignment: .leading, spacing: 12) {
                text(title: "Take a quick tour?",
                     body: "We'll show you around Vibes in four short steps. You can skip it now and take it later from Settings.")
                HStack {
                    Button("Not Now", action: onSkip)
                        .accessibilityIdentifier("TutorialDeclineButton")
                    Spacer()
                    Button("Show Me Around", action: onStart)
                        .buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("TutorialStartButton")
                }
                .dynamicTypeSize(...Self.maxButtonTextSize)
            }
        case .step(let index):
            let step = TutorialStep.all[index]
            let isLast = index == TutorialStep.all.count - 1
            VStack(alignment: .leading, spacing: 12) {
                Text("Step \(index + 1) of \(TutorialStep.all.count)")
                    .font(.caption)
                    .foregroundColor(.secondary)
                text(title: step.title, body: step.body)
                HStack(spacing: 16) {
                    // On the last step too: Skip stays on this tab, Done leaves it.
                    Button("Skip", action: onSkip)
                        .accessibilityIdentifier("TutorialSkipButton")
                    Spacer()
                    if index > 0 {
                        Button("Back", action: onBack)
                            .accessibilityIdentifier("TutorialBackButton")
                    }
                    Button(isLast ? "Done" : "Next", action: isLast ? onFinish : onNext)
                        .buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("TutorialNextButton")
                }
                .dynamicTypeSize(...Self.maxButtonTextSize)
            }
        }
    }

    /// Scrolls only when it doesn't fit (large Dynamic Type sizes), so the
    /// buttons below always stay on screen.
    private func text(title: String, body: String) -> some View {
        ViewThatFits(in: .vertical) {
            textContent(title: title, body: body)
            ScrollView { textContent(title: title, body: body) }
        }
    }

    private func textContent(title: String, body: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .font(.headline)
                .accessibilityAddTraits(.isHeader)
                .accessibilityFocused($titleFocused)
                .accessibilityIdentifier("TutorialTitle")
            Text(body)
                .font(.subheadline)
                .foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Starts the tutorial again from Settings. Defaults to a no-op, like
/// `selectTab`, so a view rendered outside `HomeView` can't crash for want of it.
private struct StartTutorialKey: EnvironmentKey {
    static let defaultValue: () -> Void = { }
}

extension EnvironmentValues {
    var startTutorial: () -> Void {
        get { self[StartTutorialKey.self] }
        set { self[StartTutorialKey.self] = newValue }
    }
}

#Preview {
    TutorialOverlay(position: .step(1), onStart: { }, onBack: { }, onNext: { }, onSkip: { }, onFinish: { })
}
