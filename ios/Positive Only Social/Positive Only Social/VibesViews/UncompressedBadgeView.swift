//
//  UncompressedBadgeView.swift
//  Positive Only Social
//

import SwiftUI

/// Marks a post whose photo was kept uncompressed (issue #651).
struct UncompressedBadgeView: View {
    /// Icon only, for the narrow profile-grid tiles; the description still
    /// reaches VoiceOver.
    var compact: Bool = false
    /// Where the full-quality photo is. Given, the badge opens it: lists and the
    /// post itself show the small copy, so the original loads only on demand.
    var originalURL: URL? = nil

    var body: some View {
        if let originalURL {
            Link(destination: originalURL) { badge }
                .accessibilityLabel("Uncompressed photo, open full quality")
                .accessibilityIdentifier("UncompressedBadge")
        } else {
            badge
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Uncompressed photo")
                .accessibilityIdentifier("UncompressedBadge")
        }
    }

    private var badge: some View {
        HStack(spacing: 3) {
            Image(systemName: "diamond.fill")
            if !compact {
                Text("Uncompressed")
            }
        }
        .font(.caption2)
        .foregroundColor(.secondary)
        .padding(.horizontal, compact ? 4 : 6)
        .padding(.vertical, 2)
        .background(Color.secondary.opacity(0.15), in: Capsule())
    }
}
