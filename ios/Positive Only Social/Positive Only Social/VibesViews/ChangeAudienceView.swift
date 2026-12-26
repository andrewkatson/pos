//
//  ChangeAudienceView.swift
//  Positive Only Social
//
//  Changes who can see one of your own posts or comments after it was shared
//  (issue #650).
//

import SwiftUI

/// The sheet behind "Change Audience" in a post's or comment's three-dots menu
/// (issue #650). Opens on the current audience; nothing changes until Save.
struct ChangeAudienceView: View {
    let onSave: (PostAudience) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var selected: PostAudience

    /// - Parameter audience: the raw backend audience; nil (older responses)
    ///   reads as public, as on the badge.
    init(audience: String?, onSave: @escaping (PostAudience) -> Void) {
        self.onSave = onSave
        _selected = State(initialValue: PostAudience.badgeTier(for: audience))
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Who can see this?") {
                    ForEach(PostAudience.allCases) { audience in
                        Button {
                            selected = audience
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(audience.displayName)
                                        .foregroundColor(.primary)
                                    Text(audience.badgeDescription)
                                        .font(.caption)
                                        .foregroundColor(.secondary)
                                }
                                Spacer()
                                if audience == selected {
                                    Image(systemName: "checkmark")
                                }
                            }
                            .contentShape(Rectangle())
                        }
                        .accessibilityAddTraits(audience == selected ? .isSelected : [])
                        .accessibilityIdentifier("AudienceOption_\(audience.rawValue)")
                    }
                }
            }
            .navigationTitle("Change Audience")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        onSave(selected)
                        dismiss()
                    }
                    .accessibilityIdentifier("SaveAudienceButton")
                }
            }
        }
        .presentationDetents([.medium, .large])
    }
}

#Preview {
    ChangeAudienceView(audience: "friends") { _ in }
}
