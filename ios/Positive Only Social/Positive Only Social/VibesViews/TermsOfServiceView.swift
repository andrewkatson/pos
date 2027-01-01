//
//  TermsOfServiceView.swift
//  Positive Only Social
//
//  The terms of service (issue #493) and privacy policy as scrollable sheets,
//  and the alert that asks the user to agree to both (issue #632). Same texts
//  as https://smiling.social/terms-of-service and /privacy-policy.
//

import SwiftUI

/// One of the two texts a member agrees to. `policyVersion` covers both.
enum PolicyDocument: String, Identifiable, CaseIterable {
    case terms, privacy

    var id: String { rawValue }

    var title: String {
        switch self {
        case .terms: "Terms of Service"
        case .privacy: "Privacy Policy"
        }
    }

    /// Prefix of the accessibility identifiers of its screen.
    var identifier: String {
        switch self {
        case .terms: "TermsOfService"
        case .privacy: "PrivacyPolicy"
        }
    }
}

/// The terms of service, as Settings and Register show them.
struct TermsOfServiceView: View {
    var body: some View { PolicyDocumentView(document: .terms) }
}

/// One of the texts in a scrollable sheet. `onReachedEnd` is called once the
/// end has been on screen, straight away for a text that fits without scrolling.
struct PolicyDocumentView: View {
    let document: PolicyDocument
    var onReachedEnd: () -> Void = {}

    @Environment(\.dismiss) private var dismiss
    @State private var contentHeight: CGFloat = 0
    @State private var viewportHeight: CGFloat = 0

    /// How close to the bottom counts as the end; offsets are fractional.
    private static let endTolerance: CGFloat = 24

    private var fitsWithoutScrolling: Bool {
        contentHeight > 0 && viewportHeight > 0 && contentHeight <= viewportHeight
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    switch document {
                    case .terms: termsText
                    case .privacy:
                        Text(GVOAppConstants.privacyPolicyText)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Text("End of the \(document.title)")
                        .font(.footnote)
                        .foregroundColor(.secondary)
                        .frame(maxWidth: .infinity)
                        .accessibilityIdentifier("\(document.identifier)End")
                }
                .padding()
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
            }
            .onGeometryChange(for: CGFloat.self) {
                $0.size.height - $0.safeAreaInsets.top - $0.safeAreaInsets.bottom
            } action: { viewportHeight = $0 }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentSize.height > 0
                    && geometry.visibleRect.maxY >= geometry.contentSize.height - Self.endTolerance
            } action: { _, isAtEnd in
                if isAtEnd { onReachedEnd() }
            }
            .onChange(of: fitsWithoutScrolling, initial: true) { _, fits in
                if fits { onReachedEnd() }
            }
            .accessibilityIdentifier("\(document.identifier)ScrollView")
            .navigationTitle(document.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .accessibilityIdentifier("\(document.identifier)DoneButton")
                }
            }
        }
        .accessibilityIdentifier("\(document.identifier)View")
    }

    @ViewBuilder
    private var termsText: some View {
        Text("Last updated \(GVOAppConstants.termsOfServiceLastUpdated)")
            .font(.footnote)
            .foregroundColor(.secondary)

        ForEach(GVOAppConstants.termsOfServiceSections) { section in
            VStack(alignment: .leading, spacing: 6) {
                Text(section.heading)
                    .font(.headline)
                Text(section.body)
                    .font(.body)
                    .foregroundColor(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Asks the user to agree to the terms of service and privacy policy (issue
/// #632): Register's confirmation, the Google sign-up consent and the re-accept
/// prompt (#620). Each text opens from its own button, and agreeing is only
/// possible once both have been scrolled to the end.
///
/// There is no way to dismiss it without choosing: the alert's setter ignores
/// SwiftUI's dismissal, so `onAgree` and `onDecline` must make `isPresented`
/// false.
struct PolicyAgreementPrompt: ViewModifier {
    let title: String
    let message: String
    let agreeLabel: String
    let declineLabel: String
    let isPresented: Bool
    let onAgree: () -> Void
    let onDecline: () -> Void

    @State private var read: Set<PolicyDocument> = []
    @State private var openDocument: PolicyDocument?
    // SwiftUI clears `openDocument` as the sheet starts closing, too early to
    // present the alert again, so this holds the alert back until the sheet
    // has gone.
    @State private var isReading = false

    func body(content: Content) -> some View {
        content
            .alert(title, isPresented: Binding(
                get: { isPresented && !isReading },
                set: { _ in }
            )) {
                ForEach(PolicyDocument.allCases) { document in
                    Button("Read \(document.title)" + (read.contains(document) ? " ✓" : "")) {
                        isReading = true
                        openDocument = document
                    }
                    .accessibilityIdentifier("Read\(document.identifier)Button")
                }
                Button(agreeLabel, action: onAgree)
                    .disabled(read.count < PolicyDocument.allCases.count)
                    .accessibilityIdentifier("AgreePoliciesButton")
                Button(declineLabel, role: .cancel, action: onDecline)
                    .accessibilityIdentifier("DeclinePoliciesButton")
            } message: {
                Text(message)
            }
            .sheet(item: $openDocument, onDismiss: { isReading = false }) { document in
                PolicyDocumentView(document: document) { read.insert(document) }
            }
            // The modifier outlives the prompt, so a cancelled one must not
            // leave the next one already unlocked.
            .onChange(of: isPresented) { _, isPresented in
                if !isPresented { read = [] }
            }
    }
}

#Preview {
    TermsOfServiceView()
}
