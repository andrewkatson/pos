//
//  Positive_Only_SocialUITests.swift
//  Positive Only SocialUITests
//
//  Created by Andrew Katson on 8/29/25.
//

import XCTest

final class Positive_Only_SocialUITests: XCTestCase {
    
    var app: XCUIApplication!
    var testUsername: String = ""
    var otherTestUsername: String = ""
    var newTestUsername: String = ""
    /// Deliberately NOT pre-seeded, so the tests that walk the registration
    /// form still exercise the stub's real "create a brand new account" path
    /// rather than the seeded-account adoption shortcut (issue #377).
    var unseededTestUsername: String = ""
    let strongPassword: String = "StrongPassword123-"
    let newStrongPassword: String = "NewStrongPassword456-"

    override func setUpWithError() throws {
        try super.setUpWithError()
        // Force to portrait so that we don't squish things and fail the tests
        XCUIDevice.shared.orientation = .portrait
        
        // In UI tests it is usually best to stop immediately when a failure occurs.
        continueAfterFailure = false
        
        app = XCUIApplication()
        app.launchArguments.append("--ui_testing")
        // get the name and remove the opening bracket and closing bracket,
        // then replace spaces (between class name and method name) with underscores
        // so the resulting username contains only word characters.
        var baseName = self.name.replacingOccurrences(of: "-[", with: "")
        baseName = baseName.replacingOccurrences(of: "]", with: "")
        baseName = baseName.replacingOccurrences(of: " ", with: "_")
        
        app.launchEnvironment["test-name"] = baseName

        // In UI tests it’s important to set the initial state - such as interface orientation - required for your tests before they run. The setUp method is a good place to do this.
        testUsername = "\(baseName)_user"
        otherTestUsername = "\(baseName)_other_user"
        newTestUsername = "\(baseName)_new_user"
        unseededTestUsername = "\(baseName)_fresh_user"

        // Pre-seed the three accounts these tests use into the stub's in-memory
        // database (issue #377). Walking the registration form was by far the
        // most expensive part of every flow — several fields typed per account,
        // up to three accounts per test — and almost no test is actually
        // asserting registration. `loginUser` now signs in directly against
        // these; the tests that *do* exercise the register form still work,
        // because the stub lets the first register call adopt the seeded row.
        app.launchEnvironment["seed-usernames"] = [testUsername, otherTestUsername, newTestUsername]
            .joined(separator: ";")
        app.launchEnvironment["seed-secret"] = strongPassword

        app.launch()

        // Automatically dismiss any "Save Password" / "Update Password" system
        // dialogs (presented by SpringBoard, not the app) that would otherwise
        // block interactions. The monitor fires the next time the test tries to
        // interact with a UI element while the system dialog is in front.
        // "Choose My Own Password" / "Don't Use" cover the Strong Password variant
        // when iOS surfaces it as a system-level interrupt rather than an in-app sheet.
        addUIInterruptionMonitor(withDescription: "Password dialog") { alert -> Bool in
            for title in ["Not Now", "Never for This Website", "Cancel",
                          "Choose My Own Password", "Choose My Own…", "Don't Use"] {
                if alert.buttons[title].exists {
                    alert.buttons[title].tap()
                    return true
                }
            }
            return false
        }
    }

    override func tearDownWithError() throws {
        // We want the test to teardown properly even if it fails midway through.
        // Optional-chained because setUp can be interrupted before `app` is
        // assigned: an Accessibility IPC timeout while setting the orientation
        // skips straight here, and force-unwrapping nil would kill the test
        // runner - taking the in-process retry down with it and leaving
        // xcodebuild hung until the CI step timeout.
        app?.terminate()
        
        try super.tearDownWithError()
    }
    
    // MARK: Helpers
    private func yield(duration: Duration = .seconds(TestConstants.shortTimeout)) async {
        try? await Task.sleep(for: duration)
    }
    
    /// Spins the run loop in short slices until `condition` holds or `timeout`
    /// elapses, returning whether it held. Polling rather than sleeping a fixed
    /// interval means the happy path costs one slice instead of the full wait —
    /// these helpers run dozens of times per test, so the fixed sleeps they
    /// replaced dominated the suite's runtime (issue #377).
    @discardableResult
    private func poll(
        timeout: TimeInterval = TestConstants.shortTimeout,
        interval: TimeInterval = 0.1,
        until condition: () -> Bool
    ) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if condition() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(interval))
        }
        return condition()
    }

    private func dismissKeyboardIfPresent(_ app: XCUIApplication) {
        let returnKey = app.keyboards.buttons["Return"]
        // Deliberately a short timeout, not the 3 s default: this is called in
        // states where no keyboard is up at all, and that case would otherwise
        // pay the full default wait every time for nothing. If a keyboard is
        // up, its Return key is already in the tree — there is nothing to wait
        // for beyond a render.
        guard poll(timeout: 0.5, until: { returnKey.exists }) else { return }
        // In the tree is not yet in place: the key is there while the keyboard
        // is still sliding up. A tap aimed at a moving key can land on another
        // one and type into the field, which turned a password into a wrong one
        // (issue #705). So wait until the key is on screen and has stopped.
        var lastFrame = CGRect.null
        let hasSettled = poll(until: {
            guard returnKey.exists && returnKey.isHittable else { return false }
            let frame = returnKey.frame
            defer { lastFrame = frame }
            return frame == lastFrame
        })
        // Never in reach means no keyboard is covering anything.
        guard hasSettled else { return }
        returnKey.tap()
        // Let the dismissal animation finish so a following tap isn't swallowed
        // by the keyboard on its way out.
        poll(until: { app.keyboards.count == 0 })
    }

    /// Dismisses the iOS "Use Strong Password" AutoFill panel/sheet if showing.
    ///
    /// This is the primary defence, not a fallback. The app drops the
    /// credential content type on these fields under UI testing, which makes
    /// the panel less likely but does not prevent it — 2f07f7b recorded that
    /// suppression alone is unreliable inside a Form/Section, which is why this
    /// helper exists. Declaring `.oneTimeCode` to opt out of AutoFill outright
    /// was tried for issue #377 and abandoned: it stopped secure fields taking
    /// keyboard focus at all in CI. Dismissing the panel is what works.
    ///
    /// Each call is a single immediate probe with no waiting, unlike the old
    /// multi-second `waitForExistence` chain: the panel appears asynchronously,
    /// so `typeText` calls this again on every focus-retry attempt and the
    /// waiting happens in that loop's `poll`. Waiting here instead would charge
    /// every field for a panel that normally never appears.
    private func dismissStrongPasswordIfPresent(for element: XCUIElement) {
        // Only secure fields raise the password panel, and this must not run
        // anywhere else: "Close" and "xmark" are generic enough to match an
        // unrelated control, and tapping one cancels whatever the test was
        // doing. That is not hypothetical - searching for a user tapped a
        // "Close" button on the search screen once per retry, undoing the
        // focus the tap had just established, and the field could never be
        // typed into.
        guard element.elementType == .secureTextField else { return }

        // Newer iOS: floating AutoFill panel with an X / xmark close button.
        // Older iOS: an action sheet with text buttons.
        for title in ["xmark", "Close", "close",
                      "Choose My Own Password", "Choose My Own…", "Don't Use"] {
            let button = app.buttons[title]
            // Hittable, not merely existing: a panel that is still animating in
            // is in the tree but not yet interactable, and tapping it then is a
            // hard failure rather than a no-op. There is no need to gamble on
            // the timing, because typeText calls this again on every retry — so
            // a panel that is not ready yet is simply caught on the next pass.
            if button.exists && button.isHittable {
                button.tap()
                return
            }
        }
    }

    /// Whether the cursor is in `element`, so that typed text would go to it.
    ///
    /// Not `hasFocus`: on iOS that is the focus used to navigate with a hardware
    /// keyboard, and it stays false for a text field even while it is being
    /// typed into. No public API reports keyboard focus, hence the lookup by
    /// key; it is the property XCTest's own `typeText` checks before typing.
    private func hasKeyboardFocus(_ element: XCUIElement) -> Bool {
        (element.value(forKey: "hasKeyboardFocus") as? Bool) ?? false
    }

    private func typeText(element: XCUIElement, text: String) {
        // A field normally takes focus on the first tap; the retry budget stays
        // as a safety net for a loaded CI simulator dropping a tap, but each
        // attempt polls rather than sleeping a fixed second (issue #377).
        let maxAttempts = 10
        var attempt = 0

        // Most callers have just tapped the field, so give that tap a moment to
        // take effect. A second tap on a field that is only just getting focus
        // opens its Paste/AutoFill menu, and the focus can be lost with it
        // (issue #705).
        if !poll(timeout: 1.0, until: { hasKeyboardFocus(element) }) {
            element.tap()
        }

        dismissStrongPasswordIfPresent(for: element)

        // Require focus *and* a keyboard. A keyboard alone is not enough: it is
        // usually still up from the previous field, so it does not show that
        // focus has moved to this one. Focus alone is not enough either: the
        // keyboard can lag behind it, or the "Use Strong Password" panel can
        // take its place, and typing without a keyboard drops characters.
        //
        // The budget is deliberately generous. Because `poll` returns the
        // instant the condition holds, waiting longer is free whenever the
        // field is ready quickly - it only costs time in the case that used to
        // fail outright. It needs to be generous: seeding removed the
        // registration walk, so the login form is now the *first* field typed
        // into after launch, and the first keyboard presentation of a process
        // is the slowest. An earlier revision trimmed this budget from roughly
        // twelve seconds to five and that is precisely what broke - tests
        // failed here on "did not gain keyboard focus" with no keyboard ever
        // appearing.
        let isReady = { self.hasKeyboardFocus(element) && self.app.keyboards.count > 0 }
        while !poll(timeout: 2.0, until: isReady) && attempt < maxAttempts {
            element.tap()
            dismissStrongPasswordIfPresent(for: element)
            attempt += 1
        }

        // The same condition again, not a looser one: a field that never became
        // ready should fail here rather than later, on the text it is missing.
        XCTAssertTrue(isReady(), "Element did not gain keyboard focus "
            + "(focused: \(hasKeyboardFocus(element)), keyboards up: \(app.keyboards.count)).")

        // Clear any pre-existing content so that a retry never appends to
        // stale text.  Triple-tap selects all text in a field on iOS; the
        // following typeText call then replaces the selection.
        //
        // An empty field reports its placeholder as its value, so that doesn't
        // count as content. Triple-tapping an empty field is not just wasted
        // time: the keyboard may still be sliding the form up, and the taps
        // then land on the field below and take the focus there (issue #705).
        let existing = (element.value as? String) ?? ""
        if !existing.isEmpty && existing != element.placeholderValue {
            element.tap(withNumberOfTaps: 3, numberOfTouches: 1)
            // Let the selection settle before typing over it. This branch only
            // runs on a retry, so the short fixed wait costs nothing on the
            // happy path and keeps the replace reliable.
            RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        }

        element.typeText(text)
    }
    
    private func assertOnWelcomeView(app: XCUIApplication) {
        // We wait until the "Welcome! 👋" text (which is in NeedsAuthView) appears.
        let welcomeText = app.staticTexts["Welcome! 👋"]

        // Clears system alerts while waiting: reaching Welcome usually follows
        // a logout, a delete or a failed sign-in, and the Save Password prompt
        // lands asynchronously after any of them — covering this screen rather
        // than preventing it, so a plain wait times out on a screen that is
        // actually there.
        XCTAssertTrue(
            waitForExistenceClearingSystemAlerts(welcomeText, timeout: TestConstants.timeout),
            "The Welcome! 👋 text (NeedsAuthView) did not appear in time.")

        XCTAssertTrue(app.buttons["RegisterText"].waitForExistence(timeout: TestConstants.shortTimeout), "Register button not present")
        XCTAssertTrue(app.buttons["LoginText"].waitForExistence(timeout: TestConstants.shortTimeout), "Login button not present")
    }
    
    /// Dismisses the system Save Password prompt if it is on screen, reporting
    /// whether it did. Returns immediately when there is nothing to dismiss, so
    /// it is safe inside loops that are already retrying something else. When it
    /// returns true the prompt is off the screen, so the next tap reaches the app.
    ///
    /// iOS raises this prompt asynchronously some time after a password is
    /// submitted — often after whatever window a one-shot dismissal gave it,
    /// and observed arriving only once a later screen had already been
    /// reached. Being a SpringBoard alert, it leaves the app's elements in the
    /// tree while making them untappable, so the symptom is never "alert
    /// present"; it is an element that exists but cannot be hit, or a screen
    /// that never seems to arrive. Hence checking at the point of use rather
    /// than at one fixed moment.
    @discardableResult
    private func dismissSavePasswordNow() -> Bool {
        let notNowButton = app.buttons["Not Now"]
        // Nothing there: leave at once. This is the common case and runs inside
        // polling loops, so it must not cost a wait.
        guard notNowButton.exists else { return false }

        // Tap until the button has gone, not just once: a button that is
        // hittable is not necessarily listening yet. iOS ignores touches on the
        // prompt for about its first half second on screen, while XCUITest
        // already reports the button as hittable. A tap that early is lost
        // without an error, and the caller's next tap then goes to the prompt
        // instead of the app.
        let dismissed = poll(timeout: TestConstants.timeout) {
            guard notNowButton.exists else { return true }
            // Tapping a control that is not hittable is a hard failure.
            guard notNowButton.isHittable else { return false }
            notNowButton.tap()
            // The button leaves the tree as soon as a tap works, so if it is
            // still there after a second, the tap was lost.
            return poll(timeout: 1, until: { !notNowButton.exists })
        }
        guard dismissed else { return false }

        // Out of the tree is not off the screen: the prompt takes up to another
        // second to close and swallows every tap until it has. There is nothing
        // to poll for, because the elements under it read as hittable before it
        // is done. So wait it out, with some room for a slow CI simulator.
        RunLoop.current.run(until: Date().addingTimeInterval(1.5))
        return true
    }

    /// Waits for `element`, clearing a Save Password prompt that appears
    /// part-way through the wait. A plain `waitForExistence` can time out
    /// against a screen that is genuinely there but covered.
    private func waitForExistenceClearingSystemAlerts(
        _ element: XCUIElement,
        timeout: TimeInterval
    ) -> Bool {
        poll(timeout: timeout) {
            // Clear first, then check. Checking first and returning early would
            // defeat the purpose: the prompt leaves elements in the tree, so
            // the element can "exist" while the alert is still covering it, and
            // the caller would proceed to a tap that goes to the alert. Doing
            // it in this order means that whenever this returns true, any
            // prompt has just been dismissed.
            dismissSavePasswordNow()
            return element.exists
        }
    }

    /// Taps `element` after clearing any system prompt that would intercept it.
    ///
    /// A SpringBoard alert swallows the tap silently — the control stays in the
    /// tree, the tap reports success, and the screen simply never changes — so
    /// every tap that follows a password submission goes through here rather
    /// than relying on the alert having been dismissed earlier.
    private func tapClearingSystemAlerts(_ element: XCUIElement) {
        dismissSavePasswordNow()
        element.tap()
    }

    /// Taps where `element` is, without failing the test if something covers it.
    ///
    /// For the alerts that follow a sign-in, which is when the Save Password
    /// prompt arrives. The prompt can land between checking that a button is
    /// hittable and tapping it, and `tap()` on a covered button fails the test
    /// on the spot (issue #705). A tap by coordinate just lands on the prompt,
    /// so call this in a loop that clears the prompt and tries again.
    ///
    /// Left of centre, because the prompt's "Not Now" is on the left and "Save"
    /// on the right: a tap the prompt takes can then never save the password.
    private func tapAllowingCover(_ element: XCUIElement) {
        guard element.exists && element.isHittable else { return }
        element.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.5)).tap()
    }

    private func assertOnRegisterView(app: XCUIApplication) {
        // The first check doubles as the "did we arrive?" wait, so it gets the
        // longer timeout and clears system alerts while waiting: it has to
        // cover a navigation push, and testDeleteAccount arrives here right
        // after a failed sign-in, which is when iOS raises the Save Password
        // prompt. That prompt was observed appearing only after the back
        // navigation had completed, covering this screen so it read as never
        // having arrived. The checks below stay short — once the screen is up,
        // its fields are all there at once.
        XCTAssertTrue(
            waitForExistenceClearingSystemAlerts(app.textFields["UsernameTextField"],
                                                 timeout: TestConstants.timeout),
            "Username field not present")
        XCTAssertTrue(app.textFields["EmailTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Email field not present")
        XCTAssertTrue(app.secureTextFields["PasswordSecureField"].waitForExistence(timeout: TestConstants.shortTimeout), "Password field not present")
        XCTAssertTrue(app.secureTextFields["ConfirmPasswordSecureField"].waitForExistence(timeout: TestConstants.shortTimeout), "Confirm Password field not present")
        XCTAssertTrue(app.datePickers["DateOfBirthPicker"].waitForExistence(timeout: TestConstants.shortTimeout), "Date of birth picker not present")
        XCTAssertTrue(app.buttons["RegisterButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Register button not present")
    }
    
    private func assertOnLoginView(app: XCUIApplication) {
        XCTAssertTrue(app.staticTexts["Login"].waitForExistence(timeout: TestConstants.shortTimeout), "Login text did not appear in time.")

        XCTAssertTrue(app.textFields["UsernameOrEmailTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Username or email field not present")
        XCTAssertTrue(app.secureTextFields["PasswordSecureField"].waitForExistence(timeout: TestConstants.shortTimeout), "Password field not present")
        XCTAssertTrue(app.buttons["LoginButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Login button not present")
        XCTAssertTrue(app.switches["RememberMeToggle"].waitForExistence(timeout: TestConstants.shortTimeout), "Remember me toggle not present")
        XCTAssertTrue(app.buttons["ForgotPasswordButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Forgot password button not present")
    }
    
    private func assertOnCheckEmailView(app: XCUIApplication) {
        XCTAssertTrue(app.staticTexts["CheckEmailInstructions"].waitForExistence(timeout: TestConstants.shortTimeout), "Check-email instructions not present")
        XCTAssertTrue(app.buttons["ResendVerificationEmailButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Resend verification email button not present")
        XCTAssertTrue(app.buttons["GoToLoginButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Go to login button not present")
    }

    private func assertOnHomeView(app: XCUIApplication) {
        XCTAssertTrue(app.buttons["Profile"].waitForExistence(timeout: TestConstants.shortTimeout), "Profile tab not present")
        XCTAssertTrue(app.buttons["Feed"].waitForExistence(timeout: TestConstants.shortTimeout), "Feed tab not present")
        XCTAssertTrue(app.buttons["Post"].waitForExistence(timeout: TestConstants.shortTimeout), "New post tab not present")
        XCTAssertTrue(app.buttons["Settings"].waitForExistence(timeout: TestConstants.shortTimeout), "Settings tab not present")
    }
    
    /// Reads both texts from an agreement alert, which unlocks its agree button
    /// (issue #632). Each opens in a sheet and leads back to the alert.
    private func readBothPolicies(app: XCUIApplication, alert: XCUIElement, agree: String) {
        let agreeButton = alert.buttons[agree].firstMatch
        XCTAssertTrue(waitForExistenceClearingSystemAlerts(agreeButton, timeout: TestConstants.timeout), "Agreement alert not present")
        XCTAssertFalse(agreeButton.isEnabled, "Agreeing must wait until both texts are read")
        for (document, label) in [("TermsOfService", "Read Terms of Service"), ("PrivacyPolicy", "Read Privacy Policy")] {
            // By label: an alert shown as the app launches can lack the
            // identifiers of its buttons.
            let read = alert.buttons[label].firstMatch
            let done = app.buttons["\(document)DoneButton"].firstMatch
            XCTAssertTrue(
                poll(timeout: TestConstants.timeout, interval: 0.5, until: {
                    if done.exists { return true }
                    dismissSavePasswordNow()
                    tapAllowingCover(read)
                    return done.exists
                }),
                "\(document) did not open")
            // The marker sits below the text, so seeing it means the end is up.
            // All of it has to be above the home indicator: it already counts as
            // hittable when it only touches the bottom edge, which is too early
            // for the app to count the text as read (issue #705). Scrolled to
            // the end, the marker rests well clear of the indicator.
            let homeIndicatorHeight: CGFloat = 34
            let end = app.descendants(matching: .any)["\(document)End"].firstMatch
            let isAtEnd = {
                end.exists && end.isHittable && end.frame.maxY <= app.frame.maxY - homeIndicatorHeight
            }
            var swipes = 0
            while !isAtEnd() && swipes < 15 {
                // The Save Password prompt can land on the sheet too, and
                // swallows the swipes.
                dismissSavePasswordNow()
                app.swipeUp(velocity: .fast)
                swipes += 1
            }
            XCTAssertTrue(
                poll(timeout: TestConstants.timeout, interval: 0.5, until: {
                    guard done.exists else { return true }
                    dismissSavePasswordNow()
                    tapAllowingCover(done)
                    return !done.exists
                }),
                "\(document) did not close")
            XCTAssertTrue(
                waitForExistenceClearingSystemAlerts(agreeButton, timeout: TestConstants.timeout),
                "Agreement alert should return after reading \(document)")
        }
        XCTAssertTrue(agreeButton.isEnabled, "Reading both texts should allow agreeing")
    }

    /// Accepts the privacy-policy re-accept alert (issue #620).
    ///
    /// It comes up after a sign-in, or a launch that restores a session, until
    /// the account's acceptance of the current version is on record. Every test
    /// launches a fresh stub, whose accounts have nothing on record, so the
    /// first sign-in of each account in a run is asked and later ones aren't.
    /// The Save Password prompt can land on top of it, so both the wait and the
    /// tap clear that first.
    private func acceptPrivacyPolicyUpdate(app: XCUIApplication) {
        let alert = app.alerts["Terms and Privacy Policy Updated"]
        // SwiftUI exposes this alert's buttons more than once in the tree (the
        // same reason ConfirmLogoutButton needs .firstMatch), hence firstMatch.
        let acceptButton = alert.buttons["Accept"].firstMatch
        XCTAssertTrue(
            waitForExistenceClearingSystemAlerts(acceptButton, timeout: TestConstants.timeout),
            "Privacy policy re-accept alert not present")
        readBothPolicies(app: app, alert: alert, agree: "Accept")
        // Keep tapping until the alert is really gone: a Save Password prompt
        // landing mid-tap swallows the touch silently, leaving the alert up.
        XCTAssertTrue(
            poll(timeout: TestConstants.timeout, interval: 0.5, until: {
                guard alert.exists else { return true }
                dismissSavePasswordNow()
                tapAllowingCover(acceptButton)
                return !alert.exists
            }),
            "Privacy policy re-accept alert did not close after accepting")
    }

    /// Declines the privacy-policy re-accept alert with Log Out (issue #620).
    ///
    /// Retries the same way `acceptPrivacyPolicyUpdate` does: the Save Password
    /// prompt follows a sign-in, and a tap made while it is still animating
    /// away is swallowed silently (seen in CI), leaving the alert up.
    private func declinePrivacyPolicyUpdate(app: XCUIApplication) {
        let alert = app.alerts["Terms and Privacy Policy Updated"]
        let logOutButton = alert.buttons["Log Out"].firstMatch
        XCTAssertTrue(
            poll(timeout: TestConstants.timeout, interval: 0.5, until: {
                guard alert.exists else { return true }
                dismissSavePasswordNow()
                tapAllowingCover(logOutButton)
                return !alert.exists
            }),
            "Privacy policy re-accept alert did not close after Log Out")
    }

    private func assertOnSettingsView(app: XCUIApplication) {
        // Logout is near the top and always on screen, so it's the reliable
        // marker that we're on Settings. Delete Account is deliberately not
        // asserted here any more: Settings now runs past one screen (Blocked
        // Users, Security) and SwiftUI's List only materializes rows near the
        // viewport, so that row may not exist yet. It is asserted where it is
        // used, after being scrolled into view.
        XCTAssertTrue(app.buttons["LogoutButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Logout button not present")
    }
    
    private func assertOnProfileView(app: XCUIApplication) {
        XCTAssertTrue(app.buttons["FollowButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Follow button not present")
        XCTAssertTrue(app.staticTexts["Following"].waitForExistence(timeout: TestConstants.shortTimeout), "Following stat item not present")
        XCTAssertTrue(app.staticTexts["Followers"].waitForExistence(timeout: TestConstants.shortTimeout), "Followers stat item not present")
        XCTAssertTrue(app.staticTexts["Posts"].waitForExistence(timeout: TestConstants.shortTimeout), "Posts stat item not present")
    }
    
    private func assertOnNewPostView(app: XCUIApplication) {
        // The composer opens on the Text tab (issue #520), so the photo picker
        // isn't on screen yet; the post-type switch is the reliable marker.
        XCTAssertTrue(app.segmentedControls["PostTypePicker"].waitForExistence(timeout: TestConstants.shortTimeout), "Post type picker not present")
        XCTAssertTrue(app.textViews["CaptionTextEditor"].waitForExistence(timeout: TestConstants.shortTimeout), "Caption text editor not present")
        XCTAssertTrue(app.buttons["SharePostButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Share post button not present")
    }
    
    private func assertOnFeedView(app: XCUIApplication) {
        XCTAssertTrue(app.segmentedControls["FeedTypePicker"].waitForExistence(timeout: TestConstants.shortTimeout), "Feed type picker not present")
    }
    
    private func assertOnPostDetailView(app: XCUIApplication) {
        XCTAssertTrue(app.buttons["PostImage"].waitForExistence(timeout: TestConstants.shortTimeout), "Post image not present in time")
        XCTAssertTrue(app.buttons["AddACommentButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Add a comment button not present")
    }
    
    /// Gets back to the Welcome view when the app launched already signed in.
    ///
    /// The keychain session outlives the app process and is keyed by test name,
    /// so a retried test (either xcodebuild's `-test-iterations` or the
    /// workflow's whole-run retry) relaunches into Home rather than Welcome.
    ///
    /// This logs out rather than deleting the account. Deleting used to be
    /// fine because every caller followed it by *registering* the account it
    /// needed; now that callers sign in to a pre-seeded account instead
    /// (issue #377), deleting would destroy the very account the following
    /// `loginUser` depends on and the retry could never pass. Logging out
    /// clears the persisted session and leaves the seeded account intact — and
    /// it needs no scrolling, so it is quicker too. Nothing else needs
    /// resetting: the stub's database is in-memory and is rebuilt, reseeded,
    /// on every launch.
    private func returnToWelcomeIfSignedIn(app: XCUIApplication) throws {
        // Wait for whichever screen the launch settles on, rather than only for
        // the signed-in one. Polling for Home alone would mean the common
        // signed-out case never satisfies the condition and always pays the
        // full timeout — a per-test cost on a suite whose point is runtime.
        // Waiting for either signal returns as soon as the app renders.
        //
        // A plain `exists` would instead race the launch and mis-read a
        // still-launching app as signed out, so the wait itself is needed; app
        // launch has been observed taking double-digit seconds on a loaded CI
        // runner, hence longTimeout, which is only ever paid when the app fails
        // to show either screen (already a failure).
        let profileTab = app.buttons["Profile"]
        let welcomeText = app.staticTexts["Welcome! 👋"]
        // Assert rather than discard the result: if the app reaches neither
        // screen, saying so here points at the launch, which is where the
        // problem actually is. Falling through instead would surface as a
        // confusing "Welcome did not appear" from whatever the caller does
        // next — and a slow or stuck launch is precisely the failure this
        // suite has hit on a loaded runner.
        XCTAssertTrue(
            poll(timeout: TestConstants.longTimeout,
                 until: { profileTab.exists || welcomeText.exists }),
            "App showed neither Home nor Welcome within \(TestConstants.longTimeout)s of launching."
        )

        if profileTab.exists {
            // A restored session opens behind the privacy-policy re-accept
            // alert (issue #620), which covers the Settings tab; its Log Out
            // button is the quicker way back to Welcome anyway.
            let declineButton = app.alerts["Terms and Privacy Policy Updated"].buttons["Log Out"].firstMatch
            if waitForExistenceClearingSystemAlerts(declineButton, timeout: TestConstants.shortTimeout) {
                declinePrivacyPolicyUpdate(app: app)
                assertOnWelcomeView(app: app)
            } else {
                try logoutUserFromHome(app: app)
            }
        }
    }
    
    private func registerUser(app: XCUIApplication, username: String, password: String) throws {
        // Use the shared assertion rather than repeating the Welcome check
        // here: this copy waited a plain shortTimeout and did not clear system
        // alerts, so it missed the Save Password prompt that the shared one
        // handles. Every route onto Welcome runs through one behaviour now.
        assertOnWelcomeView(app: app)

        let registerButton = app.buttons["RegisterText"]
        XCTAssertTrue(registerButton.waitForExistence(timeout: TestConstants.shortTimeout))
        // Clear a prompt that landed between arriving and tapping. Without
        // this the tap goes to the alert instead, the push never happens, and
        // the failure surfaces as the register screen "not appearing" — which
        // is how testDeleteAccount presented.
        tapClearingSystemAlerts(registerButton)

        assertOnRegisterView(app: app)
        
        dismissKeyboardIfPresent(app)
        
        let usernameField = app.textFields["UsernameTextField"]
        XCTAssertTrue(usernameField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameField.tap()
        typeText(element: usernameField, text: username)
        
        let emailField = app.textFields["EmailTextField"]
        XCTAssertTrue(emailField.waitForExistence(timeout: TestConstants.shortTimeout))
        emailField.tap()
        typeText(element: emailField, text: "\(username)@test.com")
        
        let passwordField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(passwordField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordField.tap()
        typeText(element: passwordField, text: password)
        
        let confirmPasswordField = app.secureTextFields["ConfirmPasswordSecureField"]
        XCTAssertTrue(confirmPasswordField.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmPasswordField.tap()
        typeText(element: confirmPasswordField, text: password)

        // The keyboard can obscure the "Register" button at the bottom of the
        // screen, so dismiss it before trying to tap the button.
        dismissKeyboardIfPresent(app)

        let otherRegisterButton = app.buttons["RegisterButton"]
        XCTAssertTrue(otherRegisterButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(otherRegisterButton)
        
        let policiesAlert = app.alerts["Terms and Privacy Policy"]
        XCTAssertTrue(policiesAlert.waitForExistence(timeout: TestConstants.shortTimeout))
        readBothPolicies(app: app, alert: policiesAlert, agree: "Agree")
        let agreeButton = policiesAlert.buttons["Agree"].firstMatch
        XCTAssertTrue(agreeButton.waitForExistence(timeout: TestConstants.shortTimeout))
        agreeButton.tap()

        // A brand new account is greeted with its membership number (issue
        // #198). Dismiss the welcome alert before continuing.
        let welcomeAlert = app.alerts["Welcome! 🎉"]
        XCTAssertTrue(welcomeAlert.waitForExistence(timeout: TestConstants.shortTimeout), "Welcome membership alert not present")
        welcomeAlert.buttons["OK"].tap()

        // Registration parks the user on the "check your email" screen
        // (issue #237). The stub API pre-verifies accounts, so continue to
        // Login and sign in to reach Home.
        assertOnCheckEmailView(app: app)

        let goToLoginButton = app.buttons["GoToLoginButton"]
        XCTAssertTrue(goToLoginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        goToLoginButton.tap()

        assertOnLoginView(app: app)

        dismissKeyboardIfPresent(app)

        let usernameOrEmailTextField = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField, text: username)

        let loginPasswordField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(loginPasswordField.waitForExistence(timeout: TestConstants.shortTimeout))
        loginPasswordField.tap()
        typeText(element: loginPasswordField, text: password)

        dismissKeyboardIfPresent(app)

        let loginButton = app.buttons["LoginButton"]
        XCTAssertTrue(loginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton)

        acceptPrivacyPolicyUpdate(app: app)

        assertOnHomeView(app: app)

        dismissSavePassword(app: app)
    }
    
    /// Waits briefly for the system "Save Password" prompt and dismisses it.
    ///
    /// The prompt is common, not incidental: iOS raises it after a password is
    /// submitted, and the auth screens no longer suppress it. Declaring
    /// `.oneTimeCode` did suppress it, but stopped secure fields taking
    /// keyboard focus at all, so that was reverted.
    ///
    /// The full window is deliberate. It was once trimmed to 1.5s on the
    /// reasoning that nothing ever appeared here, and that directly caused
    /// testDeleteAccount to fail — the prompt landed just after the shortened
    /// window closed and then covered the screen. The wait is short in practice
    /// whenever the prompt does appear, because polling stops the moment it is
    /// dismissed; the full cost is only paid when there is nothing to dismiss.
    ///
    /// This is not the only defence. The prompt can arrive later still, after
    /// this has already returned, so `scrollIntoView` and the screen-arrival
    /// checks clear it at the point of use as well.
    private func dismissSavePassword(app: XCUIApplication) {
        // Delegates the tap so both paths share one rule about when the button
        // is safe to touch: the alert can be in the tree while still animating
        // in, and tapping a control that is not yet hittable is a hard failure.
        poll(timeout: TestConstants.shortTimeout, until: { dismissSavePasswordNow() })
    }

    /// Signs in through the login form, starting from the Welcome view.
    ///
    /// The account is expected to already exist — `setUpWithError` seeds the
    /// three usernames these tests use into the stub (issue #377). This used to
    /// register the account through the full UI first (and, for remember-me,
    /// then log out and back in), which cost several typed fields per account
    /// and dominated the suite's runtime. Tests that specifically exercise
    /// registration still call `registerUser` directly.
    private func loginUser(app: XCUIApplication, username: String, password: String, rememberMe: Bool) throws {
        assertOnWelcomeView(app: app)

        let loginButton = app.buttons["LoginText"]
        XCTAssertTrue(loginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton)

        assertOnLoginView(app: app)

        dismissKeyboardIfPresent(app)

        let usernameOrEmailTextField = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField, text: username)

        let passwordSecureField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(passwordSecureField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordSecureField.tap()
        typeText(element: passwordSecureField, text: password)

        if (rememberMe) {
            dismissKeyboardIfPresent(app)

            let rememberMeSwitch = app.switches["RememberMeToggle"]
            if let value = rememberMeSwitch.value as? String, value == "0" {
                // We don't always get the tap to work so we have to do this
                let knob = rememberMeSwitch.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5))
                knob.tap()
            }

            XCTAssertEqual(rememberMeSwitch.value as? String, "1", "Remember me toggle should now be on")
        }

        dismissKeyboardIfPresent(app)

        let loginButton2 = app.buttons["LoginButton"]
        XCTAssertTrue(loginButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton2)

        acceptPrivacyPolicyUpdate(app: app)

        assertOnHomeView(app: app)

        dismissSavePassword(app: app)
    }
    
    private func logoutUserFromHome(app: XCUIApplication) throws {
        let settingsTab = app.buttons["Settings"]
        XCTAssertTrue(settingsTab.waitForExistence(timeout: TestConstants.shortTimeout))
        settingsTab.tap()
        
        assertOnSettingsView(app: app)
        
        let logoutButton = app.buttons["LogoutButton"]
        XCTAssertTrue(logoutButton.waitForExistence(timeout: TestConstants.shortTimeout))
        logoutButton.tap()
        
        /// Don't know why but there is a hierarchy of confirm logout buttons
        let confirmLogoutButton = app.buttons["ConfirmLogoutButton"].firstMatch
        XCTAssertTrue(confirmLogoutButton.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmLogoutButton.tap()
        
        assertOnWelcomeView(app: app)
    }
    
    /// Scrolls a scrollable container until `element` is hittable.
    ///
    /// `waitForExistence` succeeds for rows that are in the accessibility tree
    /// but scrolled out of view, and tapping those silently does nothing — so
    /// screens taller than the device need this before interacting with a lower
    /// row. Asserts the element really is hittable at the end rather than
    /// falling through after `maxSwipes`, so a layout change surfaces as a clear
    /// failure here instead of a no-op tap and a confusing downstream timeout.
    private func scrollIntoView(
        app: XCUIApplication,
        element: XCUIElement,
        maxSwipes: Int = 5,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        var swipes = 0
        while !element.isHittable && swipes < maxSwipes {
            // A Save Password prompt sitting over the screen leaves everything
            // beneath it in the accessibility tree but untappable, so the row
            // reads as present-but-unreachable and no amount of swiping helps.
            // Clear it first, and don't spend a swipe doing so.
            if dismissSavePasswordNow() { continue }
            app.swipeUp()
            swipes += 1
        }
        XCTAssertTrue(
            element.exists && element.isHittable,
            "Element was still not hittable after \(maxSwipes) swipes (exists: \(element.exists)); "
                + "the screen may have grown or the identifier may have changed.",
            file: file,
            line: line
        )
    }

    private func deleteAccountFromHome(app: XCUIApplication) throws {
        let settingsTab = app.buttons["Settings"]
        XCTAssertTrue(settingsTab.waitForExistence(timeout: TestConstants.shortTimeout))
        settingsTab.tap()
        
        assertOnSettingsView(app: app)
        
        // Settings now runs past a single screen (Blocked Users, Security), and
        // Delete Account is in the last section. SwiftUI's List only
        // materializes rows near the viewport, so scroll first — the row may
        // not exist (or be hittable) until then.
        let deleteAccountButton = app.buttons["DeleteAccountButton"]
        scrollIntoView(app: app, element: deleteAccountButton)
        XCTAssertTrue(deleteAccountButton.waitForExistence(timeout: TestConstants.shortTimeout))
        deleteAccountButton.tap()
        
        let confirmDeleteAccountButton = app.buttons["ConfirmDeleteAccountButton"].firstMatch
        XCTAssertTrue(confirmDeleteAccountButton.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmDeleteAccountButton.tap()
        
        assertOnWelcomeView(app: app)
    }
    
    /// Assumes the user is logged in and we are on HomeView.
    private func makePost(app: XCUIApplication, postText: String) throws {
        assertOnHomeView(app: app)
        
        let newPostTab = app.buttons["Post"]
        XCTAssertTrue(newPostTab.waitForExistence(timeout: TestConstants.shortTimeout))
        newPostTab.tap()
        
        assertOnNewPostView(app: app)
        
        let captionTextEditor = app.textViews["CaptionTextEditor"]
        XCTAssertTrue(captionTextEditor.waitForExistence(timeout: TestConstants.shortTimeout))
        captionTextEditor.tap()
        typeText(element: captionTextEditor, text: postText)
        
        // Switch to an image post (issue #520); the photo picker only exists
        // on the Image tab.
        let postTypePicker = app.segmentedControls["PostTypePicker"]
        XCTAssertTrue(postTypePicker.waitForExistence(timeout: TestConstants.shortTimeout))
        let imageSegment = postTypePicker.buttons["Image"]
        XCTAssertTrue(imageSegment.waitForExistence(timeout: TestConstants.shortTimeout))
        imageSegment.tap()

        // Find the photo picker's main view (identifier may vary)
        let picker = app.buttons["SelectAPhotoPicker"]
        XCTAssertTrue(picker.waitForExistence(timeout: TestConstants.shortTimeout))
        picker.tap()

        // In UI tests the picker button also puts the caption's keyboard away
        // (see NewPostView.photoControls). Don't scroll until it has gone:
        // scrolling while it slides off sometimes freezes CI's whole simulator,
        // which fails every test after this one too (#570).
        let selectedPhoto = app.images["SelectedPhotoImage"]
        XCTAssertTrue(selectedPhoto.waitForExistence(timeout: TestConstants.shortTimeout),
                      "Picked photo should be shown above the picker")
        XCTAssertTrue(poll(timeout: TestConstants.timeout, until: { app.keyboards.count == 0 }),
                      "Choosing a photo should put the keyboard away in UI tests")

        // The post-type switch and the photo push the Share button off the
        // bottom of the screen, and Form is a lazy list, so the row may not
        // even be in the accessibility tree yet (#520). Drag on the photo: a
        // plain image row hands the pan to the Form, while the caption
        // TextEditor would swallow it. scrollIntoView then only has to nudge
        // the button, if at all.
        selectedPhoto.swipeUp()
        let sharePostButton = app.buttons["SharePostButton"]
        scrollIntoView(app: app, element: sharePostButton)
        sharePostButton.tap()

        // Sharing shows a "Success!" alert; its OK button is what returns the
        // app to the Home tab, and the alert blocks all taps until dismissed,
        // so every caller needs it gone before doing anything else.
        // SwiftUI exposes the alert button as a nested Button with the same
        // identifier, so scope to the alert and take firstMatch to avoid an
        // ambiguous "multiple matching elements" failure.
        let okButton = app.alerts.buttons["OkButtonSuccess"].firstMatch
        XCTAssertTrue(okButton.waitForExistence(timeout: TestConstants.shortTimeout),
                      "Success alert should appear after sharing a post")
        okButton.tap()

        assertOnHomeView(app: app)
    }
    
    /// Makes a comment on the first post found in the For You Feed. Assumes the user is logged in and we are on HomeView and a post was made already.
    /// Note the For You feed excludes the signed-in user's own posts, so the
    /// post being commented on must belong to ANOTHER user; to comment on the
    /// user's own post, use openOwnPostFromHomeGrid + addCommentToOpenPost.
    /// Ends on the PostDetailView.
    private func makeCommentOnPost(app: XCUIApplication, commentText: String) {
        assertOnHomeView(app: app)

        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()

        assertOnFeedView(app: app)

        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()

        assertOnPostDetailView(app: app)

        addCommentToOpenPost(app: app, commentText: commentText)

        assertOnPostDetailView(app: app)
    }

    /// Opens the signed-in user's own first post from the Home grid, ending on
    /// the PostDetailView. The For You feed excludes the user's own posts, so
    /// tests that operate on an own post must navigate through the Home grid.
    private func openOwnPostFromHomeGrid(app: XCUIApplication) {
        assertOnHomeView(app: app)

        let myPosts = app.buttons.matching(identifier: "MyPostImage")
        expectation(for: NSPredicate(format: "count >= 1"), evaluatedWith: myPosts, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        let firstPost = myPosts.element(boundBy: 0)
        XCTAssertTrue(firstPost.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPost.tap()

        assertOnPostDetailView(app: app)
    }

    /// Types and posts a comment on the currently open PostDetailView, then
    /// waits for it to appear as the only comment.
    private func addCommentToOpenPost(app: XCUIApplication, commentText: String) {
        // Open the shared comment composer sheet.
        let addACommentButton = app.buttons["AddACommentButton"]
        XCTAssertTrue(addACommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        addACommentButton.tap()

        // The composer presents a TextEditor (a textView in the accessibility
        // hierarchy), queried by its identifier so it can't match a stray textView.
        let commentTextEditor = app.textViews["CommentComposerTextEditor"]
        XCTAssertTrue(commentTextEditor.waitForExistence(timeout: TestConstants.shortTimeout))
        commentTextEditor.tap()
        typeText(element: commentTextEditor, text: commentText)

        // Submitting dismisses the sheet immediately.
        let postCommentButton = app.buttons["PostCommentButton"]
        XCTAssertTrue(postCommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        postCommentButton.tap()

        dismissKeyboardIfPresent(app)

        // Should be one comment total
        let commentElements = app.staticTexts.matching(identifier: "CommentText")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: commentElements, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        XCTAssert(commentElements.count == 1, "Expected to find 1 comment, but found \(commentElements.count)")
    }

    /// Makes a comment on the first comment thread found on the first post found in the For You Feed. Assumes the user is logged in and we are on
    /// HomeView and a post was made already. Ends on the PostDetailView.
    private func makeCommentOnThread(app: XCUIApplication, commentText: String) {
        assertOnHomeView(app: app)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)
        
        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()
        
        assertOnPostDetailView(app: app)
        
        // Wait for comments to load
        let replyButton = app.buttons["ReplyToCommentThreadButton"]
        XCTAssertTrue(replyButton.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // Tap the Reply button to open the sheet
        replyButton.tap()
        
        // Wait for the reply sheet to appear
        let replySheet = app.navigationBars["Post Reply"]
        XCTAssertTrue(replySheet.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // Find the TextEditor in the sheet, queried by its identifier so it
        // can't match a stray textView elsewhere on screen.
        let replyTextEditor = app.textViews["CommentComposerTextEditor"]
        XCTAssertTrue(replyTextEditor.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // Tap and type the reply
        replyTextEditor.tap()
        typeText(element: replyTextEditor, text: commentText)

        // Tap the Post button (the shared composer's confirm action)
        let postButton = app.buttons["PostCommentButton"]
        XCTAssertTrue(postButton.waitForExistence(timeout: TestConstants.shortTimeout))
        XCTAssertTrue(postButton.isEnabled)
        postButton.tap()
        
        // Should be two comments total
        let commentElements = app.staticTexts.matching(identifier: "CommentText")
        expectation(for: NSPredicate(format: "count == 2"), evaluatedWith: commentElements, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        XCTAssert(commentElements.count == 2, "Expected to find 2 comments, but found \(commentElements.count)")
        
        assertOnPostDetailView(app: app)
    }
    
    /// Waits for an element's accessibility label to equal the expected value. Like/unlike updates
    /// are applied optimistically on the SwiftUI run loop, and XCUITest reads the accessibility label
    /// from a separate process, so a plain `XCTAssertEqual` can race the re-render. Waiting on a
    /// predicate makes the check robust, matching how the rest of this file handles async values.
    private func waitForLabel(_ element: XCUIElement, toEqual expected: String) {
        let predicate = NSPredicate(format: "label == %@", expected)
        expectation(for: predicate, evaluatedWith: element, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
    }

    // MARK: Tests

    /// Issue #205: tapping anywhere outside a text field should dismiss the
    /// keyboard so the buttons it was covering (Register, Login, …) become
    /// reachable again. Exercised on the Register screen; the dismissal itself
    /// is purely a UI behavior, though the test first clears any signed-in
    /// state via `returnToWelcomeIfSignedIn` to reach the Welcome → Register flow.
    @MainActor
    func testTappingOutsideFieldDismissesKeyboard() throws {
        try returnToWelcomeIfSignedIn(app: app)

        // Navigate to the Register screen. Same shared assertion and
        // alert-clearing as registerUser: this test reaches Welcome after a
        // possible logout, so the Save Password prompt can land here too.
        assertOnWelcomeView(app: app)
        let registerButton = app.buttons["RegisterText"]
        XCTAssertTrue(registerButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(registerButton)
        assertOnRegisterView(app: app)

        // Focus a field so the keyboard appears. The simulator occasionally
        // fails to present the software keyboard on the first focus, so retry
        // the tap once before treating it as a failure.
        let usernameField = app.textFields["UsernameTextField"]
        XCTAssertTrue(usernameField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameField.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: TestConstants.shortTimeout) {
            usernameField.tap()
        }
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: TestConstants.shortTimeout),
                      "Keyboard should appear when a text field is focused")

        // Tap empty space outside any field — the gap just above the username
        // field. A coordinate (resolved relative to the field at tap time) is
        // used instead of a static element because the AutoFill accessory bar
        // can appear asynchronously and grow the keyboard, shifting the whole
        // layout up; a fixed element like the screen title can end up under
        // the navigation bar where taps no longer reach the screen's content.
        usernameField.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: -0.3)).tap()

        let keyboardGone = NSPredicate(format: "count == 0")
        expectation(for: keyboardGone, evaluatedWith: app.keyboards, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
    }

    @MainActor
    func testAutomaticLoginAfterRememberMe() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: true)
        
        app.launch()
        
        // If we end the app and relaunch after remember me we should automatically be on the HomeView
        // — behind the privacy-policy re-accept alert, which reopening the app
        // brings up again (issue #620).
        acceptPrivacyPolicyUpdate(app: app)
        assertOnHomeView(app: app)
    }

    @MainActor
    func testDecliningPrivacyPolicyUpdateLogsOut() throws {

        try returnToWelcomeIfSignedIn(app: app)

        // Sign in without going through loginUser, which accepts the alert.
        assertOnWelcomeView(app: app)
        tapClearingSystemAlerts(app.buttons["LoginText"])
        assertOnLoginView(app: app)
        dismissKeyboardIfPresent(app)

        let usernameOrEmailTextField = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField, text: testUsername)

        let passwordSecureField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(passwordSecureField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordSecureField.tap()
        typeText(element: passwordSecureField, text: strongPassword)

        dismissKeyboardIfPresent(app)
        tapClearingSystemAlerts(app.buttons["LoginButton"])

        // The re-accept alert comes up over Home; Log Out declines it.
        let declineButton = app.alerts["Terms and Privacy Policy Updated"].buttons["Log Out"].firstMatch
        XCTAssertTrue(
            waitForExistenceClearingSystemAlerts(declineButton, timeout: TestConstants.timeout),
            "Privacy policy re-accept alert not present")

        // Reading both leads back to the alert, not past it (issue #632).
        readBothPolicies(app: app, alert: app.alerts["Terms and Privacy Policy Updated"], agree: "Accept")

        declinePrivacyPolicyUpdate(app: app)

        assertOnWelcomeView(app: app)
    }
    
    /// A first Google sign-in from the login screen must not create an account
    /// until the user agrees to the privacy policy and terms (PR #622). Under
    /// UI tests the Google step is stubbed (StubbedGoogleSignIn) and the
    /// stubbed backend applies the same consent gate as login_user_google.
    @MainActor
    func testGoogleSignUpFromLoginAsksForConsentFirst() throws {
        try returnToWelcomeIfSignedIn(app: app)
        assertOnWelcomeView(app: app)
        tapClearingSystemAlerts(app.buttons["LoginText"])
        assertOnLoginView(app: app)

        let googleButton = app.buttons["GoogleSignInButton"]
        XCTAssertTrue(googleButton.waitForExistence(timeout: TestConstants.shortTimeout), "Google sign-in button not present")
        googleButton.tap()

        // Nobody holds the stub's Google account yet, so the app asks first.
        let consent = app.alerts["Create your account"]
        XCTAssertTrue(consent.waitForExistence(timeout: TestConstants.timeout), "Consent alert did not appear")
        XCTAssertFalse(app.alerts["Login Failed"].exists, "Asking for consent is not a failure")

        // Declining creates nothing and leaves the user on the login screen.
        // firstMatch: an alert's buttons can show up twice in the
        // accessibility tree.
        consent.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(waitForNonExistence(consent), "Consent alert should close on Cancel")
        assertOnLoginView(app: app)

        // Reading the texts goes through sheets and comes back to the alert,
        // with the Google token still held.
        googleButton.tap()
        XCTAssertTrue(consent.waitForExistence(timeout: TestConstants.timeout), "Consent alert did not reappear")
        readBothPolicies(app: app, alert: consent, agree: "Agree and Create Account")

        // Agreeing creates the account and signs straight in.
        consent.buttons["Agree and Create Account"].firstMatch.tap()
        assertOnHomeView(app: app)
        // Having just agreed, they aren't asked to re-accept on landing (#620).
        XCTAssertFalse(app.alerts["Terms and Privacy Policy Updated"].waitForExistence(timeout: TestConstants.shortTimeout),
                       "Re-accept prompt shown right after agreeing in the consent dialog")

        // A brand-new member is offered the tour (issue #589). It walks the
        // tabs and finishes back on Profile.
        let start = app.buttons["TutorialStartButton"]
        XCTAssertTrue(start.waitForExistence(timeout: TestConstants.timeout), "Tutorial was not offered to a new member")
        start.tap()
        let title = app.staticTexts["TutorialTitle"]
        let next = app.buttons["TutorialNextButton"]
        for expected in ["Your profile", "Your feed", "Share something positive", "Make it yours"] {
            XCTAssertTrue(poll(timeout: TestConstants.shortTimeout, until: { title.exists && title.label == expected }),
                          "Tutorial step '\(expected)' did not appear")
            next.tap()
        }
        XCTAssertTrue(waitForNonExistence(title), "Tutorial should close after its last step")
        XCTAssertTrue(app.buttons["Profile"].isSelected, "Tutorial should finish on the Profile tab")
    }

    /// Waits for an element to disappear, as XCUIElement.waitForNonExistence
    /// does on newer SDKs.
    private func waitForNonExistence(_ element: XCUIElement, timeout: TimeInterval = TestConstants.shortTimeout) -> Bool {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
        return XCTWaiter().wait(for: [gone], timeout: timeout) == .completed
    }

    @MainActor
    func testDeleteAccount() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        // Remember me is true here so we can test that the deleting clears the token
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: true)

        // The same Settings → scroll → Delete → confirm walk the helper does.
        try deleteAccountFromHome(app: app)

        let loginButton = app.buttons["LoginText"]
        XCTAssertTrue(loginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton)
        
        assertOnLoginView(app: app)
        
        let usernameOrEmailTextField = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField, text: testUsername)
        
        let passwordSecureField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(passwordSecureField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordSecureField.tap()
        typeText(element: passwordSecureField, text: strongPassword)
        
        let loginButton2 = app.buttons["LoginButton"]
        XCTAssertTrue(loginButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton2)
        
        XCTAssertTrue(app.buttons["LoginFailedOkButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Login should have failed")
        
        XCTAssertTrue(app.buttons["LoginFailedOkButton"].firstMatch.waitForExistence(timeout: TestConstants.shortTimeout))
        app.buttons["LoginFailedOkButton"].firstMatch.tap()
        
        dismissSavePassword(app: app)
        
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        dismissSavePassword(app: app)

        // Register an account that was NOT pre-seeded, so this still covers
        // creating a genuinely new account end to end.
        try registerUser(app: app, username: unseededTestUsername, password: strongPassword)
    }

    @MainActor
    func testResetPassword() throws {
        
        try returnToWelcomeIfSignedIn(app: app)

        // The account is seeded (issue #377), so go straight to the login form
        // and start the forgot-password flow from there.
        assertOnWelcomeView(app: app)

        let loginButton = app.buttons["LoginText"]
        XCTAssertTrue(loginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton)

        assertOnLoginView(app: app)

        let forgotPasswordButton = app.buttons["ForgotPasswordButton"]
        XCTAssertTrue(forgotPasswordButton.waitForExistence(timeout: TestConstants.shortTimeout))
        forgotPasswordButton.tap()
        
        // Assert we are on request reset view
        XCTAssertTrue(app.buttons["RequestResetButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Request reset button should exist")
        XCTAssertTrue(app.textFields["UsernameOrEmailTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Username or email text field should exist")
        
        let usernameOrEmailTextField = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField, text: testUsername)
        
        let requestResetButton = app.buttons["RequestResetButton"]
        XCTAssertTrue(requestResetButton.waitForExistence(timeout: TestConstants.shortTimeout))
        requestResetButton.tap()
        
        // Assert we are on the verify reset view
        XCTAssertTrue(app.buttons["VerifyButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Verify button should exist")
        XCTAssertTrue(app.textFields["VerificationTokenTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Verification token field should exist")

        let verificationTokenTextField = app.textFields["VerificationTokenTextField"]
        XCTAssertTrue(verificationTokenTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        verificationTokenTextField.tap()
        // The stub value is set in StatefulStubbedAPI.requestPasswordReset
        typeText(element: verificationTokenTextField, text: "stub_verification_token_\(testUsername)")
        
        let verifyButton = app.buttons["VerifyButton"]
        XCTAssertTrue(verifyButton.waitForExistence(timeout: TestConstants.shortTimeout))
        verifyButton.tap()
        
        // Assert we are on the reset password view
        XCTAssertTrue(app.buttons["ResetPasswordAndLoginButton"].waitForExistence(timeout: TestConstants.shortTimeout), "Reset password and login button should exist")
        XCTAssertTrue(app.textFields["UsernameTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Username text field should exist")
        XCTAssertTrue(app.textFields["EmailTextField"].waitForExistence(timeout: TestConstants.shortTimeout), "Email text field should exist")
        XCTAssertTrue(app.secureTextFields["NewPasswordSecureField"].waitForExistence(timeout: TestConstants.shortTimeout), "New password text field should exist")
        XCTAssertTrue(app.secureTextFields["ConfirmNewPasswordSecureField"].waitForExistence(timeout: TestConstants.shortTimeout), "Confirm new password text field should exist")

        let emailTextField = app.textFields["EmailTextField"]
        XCTAssertTrue(emailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        emailTextField.tap()
        typeText(element: emailTextField, text: "\(testUsername)@test.com")

        let passwordTextField = app.secureTextFields["NewPasswordSecureField"]
        XCTAssertTrue(passwordTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordTextField.tap()
        typeText(element: passwordTextField, text: newStrongPassword)

        let confirmNewPasswordTextField = app.secureTextFields["ConfirmNewPasswordSecureField"]
        XCTAssertTrue(confirmNewPasswordTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmNewPasswordTextField.tap()
        typeText(element: confirmNewPasswordTextField, text: newStrongPassword)

        // The keyboard can obscure the "Reset Password and Login" button at the
        // bottom of the screen, so dismiss it before trying to tap the button.
        dismissKeyboardIfPresent(app)

        let resetPasswordAndLoginButton = app.buttons["ResetPasswordAndLoginButton"]
        XCTAssertTrue(resetPasswordAndLoginButton.waitForExistence(timeout: TestConstants.shortTimeout))
        resetPasswordAndLoginButton.tap()
        
        dismissSavePassword(app: app)
        
        // Resetting signs the user in, which asks for the policy (issue #620).
        acceptPrivacyPolicyUpdate(app: app)

        assertOnHomeView(app: app)
        
        dismissSavePassword(app: app)
        
        try logoutUserFromHome(app: app)
        
        assertOnWelcomeView(app: app)
        
        let loginButton2 = app.buttons["LoginText"]
        XCTAssertTrue(loginButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton2)
        
        assertOnLoginView(app: app)
        
        let usernameOrEmailTextField2 = app.textFields["UsernameOrEmailTextField"]
        XCTAssertTrue(usernameOrEmailTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        usernameOrEmailTextField.tap()
        typeText(element: usernameOrEmailTextField2, text: testUsername)
        
        let passwordSecureField = app.secureTextFields["PasswordSecureField"]
        XCTAssertTrue(passwordSecureField.waitForExistence(timeout: TestConstants.shortTimeout))
        passwordSecureField.tap()
        typeText(element: passwordSecureField, text: newStrongPassword)
        
        let loginButton3 = app.buttons["LoginButton"]
        XCTAssertTrue(loginButton3.waitForExistence(timeout: TestConstants.shortTimeout))
        tapClearingSystemAlerts(loginButton3)
        
        dismissSavePassword(app: app)

        assertOnHomeView(app: app)
        // Accepting after the reset was recorded, so signing in again isn't
        // asked a second time (issue #620).
        XCTAssertFalse(app.alerts["Terms and Privacy Policy Updated"].waitForExistence(timeout: TestConstants.shortTimeout),
                       "Re-accept prompt shown again although the acceptance was recorded")
    }
    
    @MainActor
    func testFollowAndUnfollowFromSearch() throws {
        
        try returnToWelcomeIfSignedIn(app: app)

        // The other user is seeded (issue #377), so there is no need to create
        // it through the registration UI and log back out first.
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        let userSearchField = app.searchFields["Search for Users"]
        XCTAssertTrue(userSearchField.waitForExistence(timeout: TestConstants.shortTimeout))
        userSearchField.tap()
        typeText(element: userSearchField, text: otherTestUsername)
        
        let userLink = app.buttons[otherTestUsername]
        XCTAssertTrue(userLink.waitForExistence(timeout: TestConstants.shortTimeout))
        userLink.tap()
        
        assertOnProfileView(app: app)
        
        let followersLabel = app.staticTexts["FollowersCount"]
        let followButton = app.buttons["FollowButton"]
        
        // 1. Initial Check (Safe conversion from String to Int)
        // We use .label because that contains the actual text text displayed
        XCTAssertEqual(followersLabel.label, "0")
        
        // 2. Tap Follow
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()
        
        // 3. WAIT for the change (Async logic)
        // We create a predicate that checks if the label becomes "1"
        let existsPredicate = NSPredicate(format: "label == '1'")
        
        // Wait up to 5 seconds for the label to update
        expectation(for: existsPredicate, evaluatedWith: followersLabel, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        
        // 4. Tap Unfollow
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()
        
        // 5. WAIT for it to go back to "0"
        let zeroPredicate = NSPredicate(format: "label == '0'")
        expectation(for: zeroPredicate, evaluatedWith: followersLabel, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton.tap()
        }
        
        assertOnHomeView(app: app)
    }
    
    @MainActor
    func testFollowAndUnfollowFromPost() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        try makePost(app: app, postText: "Some Post Caption")
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // Make sure there is one post in For You and no posts in Following
        // 1. Find the Picker container
        let feedPicker = app.segmentedControls["FeedTypePicker"]
        XCTAssertTrue(feedPicker.waitForExistence(timeout: TestConstants.shortTimeout))

        // 2. Find the button INSIDE the picker
        let followingSegment = feedPicker.buttons["Keep Up With"]
        XCTAssertTrue(followingSegment.waitForExistence(timeout: TestConstants.shortTimeout))
        followingSegment.tap()
        
        let allPostsQuery = app.buttons.matching(identifier: "FollowingPostImage")
        expectation(for: NSPredicate(format: "count == 0"), evaluatedWith: allPostsQuery, handler: nil)
        waitForExpectations(timeout: TestConstants.shortTimeout, handler: nil)
        XCTAssertEqual(allPostsQuery.count, 0)
        
        let forYouPickerTab = feedPicker.buttons["For You"]
        XCTAssertTrue(forYouPickerTab.waitForExistence(timeout: TestConstants.shortTimeout))
        forYouPickerTab.tap()
        
        let allPostsQuery2 = app.buttons.matching(identifier: "ForYouPostImage")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: allPostsQuery2, handler: nil)
        waitForExpectations(timeout: TestConstants.shortTimeout, handler: nil)
        XCTAssertEqual(allPostsQuery2.count, 1)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostAuthorsQuery = app.buttons.matching(identifier: "PostAuthor")

        // Now, get the specific element at index 0 (the first one)
        let firstPostAuthorElement = allPostAuthorsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostAuthorElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostAuthorElement.tap()

        assertOnProfileView(app: app)
        
        let followersLabel = app.staticTexts["FollowersCount"]
        let followButton = app.buttons["FollowButton"]
        
        // 1. Initial Check (Safe conversion from String to Int)
        // We use .label because that contains the actual text text displayed
        XCTAssertEqual(followersLabel.label, "0")
        
        // 2. Tap Follow
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()
        
        // 3. WAIT for the change (Async logic)
        // We create a predicate that checks if the label becomes "1"
        let existsPredicate = NSPredicate(format: "label == '1'")
        
        // Wait up to 5 seconds for the label to update
        expectation(for: existsPredicate, evaluatedWith: followersLabel, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        
        // 4. Tap Unfollow
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()
        
        // 5. WAIT for it to go back to "0"
        let zeroPredicate = NSPredicate(format: "label == '0'")
        expectation(for: zeroPredicate, evaluatedWith: followersLabel, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        
        /// We refollow so that we can check that the post now shows up in the "Following" Feed
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()
        
        // Go back to FeedView
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        assertOnFeedView(app: app)
        
        // Make sure there is one post in For You and one post in Following
        // 1. Find the Picker container
        let feedPicker2 = app.segmentedControls["FeedTypePicker"]
        XCTAssertTrue(feedPicker2.waitForExistence(timeout: TestConstants.shortTimeout))

        // 2. Find the button INSIDE the picker
        let followingSegment2 = feedPicker2.buttons["Keep Up With"]
        XCTAssertTrue(followingSegment2.waitForExistence(timeout: TestConstants.shortTimeout))
        followingSegment2.tap()
        
        let allPostsQuery3 = app.buttons.matching(identifier: "FollowingPostImage")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: allPostsQuery3, handler: nil)
        waitForExpectations(timeout: TestConstants.shortTimeout, handler: nil)
        XCTAssertEqual(allPostsQuery3.count, 1)
        
        let forYouPickerTab2 = feedPicker2.buttons["For You"]
        XCTAssertTrue(forYouPickerTab2.waitForExistence(timeout: TestConstants.shortTimeout))
        forYouPickerTab2.tap()
        
        let allPostsQuery4 = app.buttons.matching(identifier: "ForYouPostImage")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: allPostsQuery4, handler: nil)
        waitForExpectations(timeout: TestConstants.shortTimeout, handler: nil)
        XCTAssertEqual(allPostsQuery4.count, 1)
        
        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton.tap()
        }
        
        assertOnHomeView(app: app)
    }
    
    @MainActor
    func testLikeAndUnlikePost() throws {
        
        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        try makePost(app: app, postText: "Some Post Caption")
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()

        assertOnPostDetailView(app: app)

        let postImage = app.buttons["PostImage"]
        XCTAssertTrue(postImage.waitForExistence(timeout: TestConstants.shortTimeout))

        let postLikesText = app.staticTexts["PostLikesText"]

        // --- New method: tap the heart button ---
        let likePostButton = app.buttons["Like post"]
        XCTAssertTrue(likePostButton.waitForExistence(timeout: TestConstants.shortTimeout))
        likePostButton.tap()
        waitForLabel(postLikesText, toEqual: "1 likes")

        let unlikePostButton = app.buttons["Unlike post"]
        XCTAssertTrue(unlikePostButton.waitForExistence(timeout: TestConstants.shortTimeout))
        unlikePostButton.tap()
        waitForLabel(postLikesText, toEqual: "0 likes")

        // --- Old method: double-tap the post image ---
        XCTAssertTrue(postImage.waitForExistence(timeout: TestConstants.shortTimeout))
        postImage.doubleTap()
        waitForLabel(postLikesText, toEqual: "1 likes")

        XCTAssertTrue(postImage.waitForExistence(timeout: TestConstants.shortTimeout))
        postImage.doubleTap()
        waitForLabel(postLikesText, toEqual: "0 likes")

        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()

        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton.tap()
        }

        assertOnHomeView(app: app)
    }
    
    /// A newly created post shows up in the Home grid in real time (without a
    /// manual refresh), and tapping it opens the post detail view.
    @MainActor
    func testOpenPostDetailFromHomeGrid() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        try makePost(app: app, postText: "Home Grid Post")

        // makePost dismissed the success alert, which returns to the Home tab.
        // The grid is refreshed as part of creating the post, so it appears live.
        assertOnHomeView(app: app)

        let myPosts = app.buttons.matching(identifier: "MyPostImage")
        expectation(for: NSPredicate(format: "count >= 1"), evaluatedWith: myPosts, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        // Your own posts have no heart beside the count, so it says what it
        // counts rather than showing a bare number (issue #476).
        let likeCount = app.staticTexts.matching(identifier: "PostListLikeCount").element(boundBy: 0)
        XCTAssertTrue(likeCount.waitForExistence(timeout: TestConstants.shortTimeout))
        waitForLabel(likeCount, toEqual: "0 likes")

        let firstPost = myPosts.element(boundBy: 0)
        XCTAssertTrue(firstPost.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPost.tap()

        assertOnPostDetailView(app: app)
    }

    /// Tapping a post in another user's Profile grid opens the post detail view.
    @MainActor
    func testOpenPostDetailFromProfileGrid() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        try makePost(app: app, postText: "Profile Grid Post")
        try logoutUserFromHome(app: app)

        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)

        // Search for the author and open their profile.
        let userSearchField = app.searchFields["Search for Users"]
        XCTAssertTrue(userSearchField.waitForExistence(timeout: TestConstants.shortTimeout))
        userSearchField.tap()
        typeText(element: userSearchField, text: testUsername)

        let userLink = app.buttons[testUsername]
        XCTAssertTrue(userLink.waitForExistence(timeout: TestConstants.shortTimeout))
        userLink.tap()

        assertOnProfileView(app: app)

        let profilePosts = app.buttons.matching(identifier: "ProfilePostImage")
        expectation(for: NSPredicate(format: "count >= 1"), evaluatedWith: profilePosts, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        let firstPost = profilePosts.element(boundBy: 0)
        XCTAssertTrue(firstPost.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPost.tap()

        assertOnPostDetailView(app: app)
    }

    /// Tapping a post in the Following feed opens the post detail view.
    @MainActor
    func testOpenPostDetailFromFollowingFeed() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        try makePost(app: app, postText: "Following Feed Post")
        try logoutUserFromHome(app: app)

        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)

        // Follow the author so their post shows up in the Following feed.
        let userSearchField = app.searchFields["Search for Users"]
        XCTAssertTrue(userSearchField.waitForExistence(timeout: TestConstants.shortTimeout))
        userSearchField.tap()
        typeText(element: userSearchField, text: testUsername)

        let userLink = app.buttons[testUsername]
        XCTAssertTrue(userLink.waitForExistence(timeout: TestConstants.shortTimeout))
        userLink.tap()

        assertOnProfileView(app: app)

        let followButton = app.buttons["FollowButton"]
        XCTAssertTrue(followButton.waitForExistence(timeout: TestConstants.shortTimeout))
        followButton.tap()

        let followersLabel = app.staticTexts["FollowersCount"]
        expectation(for: NSPredicate(format: "label == '1'"), evaluatedWith: followersLabel, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        // Go back to the feed and switch to the Keep Up With tab.
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()

        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()

        assertOnFeedView(app: app)

        let feedPicker = app.segmentedControls["FeedTypePicker"]
        XCTAssertTrue(feedPicker.waitForExistence(timeout: TestConstants.shortTimeout))
        let followingSegment = feedPicker.buttons["Keep Up With"]
        XCTAssertTrue(followingSegment.waitForExistence(timeout: TestConstants.shortTimeout))
        followingSegment.tap()

        let followingPosts = app.buttons.matching(identifier: "FollowingPostImage")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: followingPosts, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        let firstPost = followingPosts.element(boundBy: 0)
        XCTAssertTrue(firstPost.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPost.tap()

        assertOnPostDetailView(app: app)
    }

    @MainActor
    func testVerifyIdentity() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        let settingsTab = app.buttons["Settings"]
        XCTAssertTrue(settingsTab.waitForExistence(timeout: TestConstants.shortTimeout))
        settingsTab.tap()
        
        assertOnSettingsView(app: app)
        
        let verifyIdentityButton = app.buttons["VerifyIdentityButton"]
        XCTAssertTrue(verifyIdentityButton.waitForExistence(timeout: TestConstants.shortTimeout), "Verify Identity button should be present for new user")
        verifyIdentityButton.tap()
        
        let submitVerificationButton = app.buttons["SubmitVerificationButton"]
        XCTAssertTrue(submitVerificationButton.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // We just tap verify to send the default date (today)
        submitVerificationButton.tap()
        
        // Wait for success alert
        let successAlert = app.alerts["Identity Verified"]
        XCTAssertTrue(successAlert.waitForExistence(timeout: TestConstants.shortTimeout))
        XCTAssertTrue(successAlert.buttons["OK"].waitForExistence(timeout: TestConstants.shortTimeout))
        successAlert.buttons["OK"].tap()
        
        // Verify Identity submit button should be gone. This is a proxy for the dialog being gone.
        XCTAssertFalse(submitVerificationButton.exists, "Verify Identity submit button should disappear after verification")
        
        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton.tap()
        }
        
        assertOnHomeView(app: app)
    }

    @MainActor
    func testEnableTwoFactorAuthentication() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        let settingsTab = app.buttons["Settings"]
        XCTAssertTrue(settingsTab.waitForExistence(timeout: TestConstants.shortTimeout))
        settingsTab.tap()

        assertOnSettingsView(app: app)

        // The Security section is near the bottom of Settings, so scroll before
        // asserting: the row may not be materialized until then.
        let enableButton = app.buttons["EnableTwoFactorButton"]
        scrollIntoView(app: app, element: enableButton)
        XCTAssertTrue(enableButton.waitForExistence(timeout: TestConstants.shortTimeout), "Enable 2FA button should be present")
        enableButton.tap()

        // The enrollment sheet loads a (stubbed) secret, then shows the code field.
        let codeField = app.textFields["TwoFactorConfirmCodeTextField"]
        XCTAssertTrue(codeField.waitForExistence(timeout: TestConstants.shortTimeout), "Confirm-code field should appear on the enrollment sheet")
        XCTAssertTrue(app.staticTexts["TwoFactorSecretText"].exists, "The scannable secret should be shown")
        // Type through the shared helper rather than calling typeText on the
        // element directly. These were the only two raw calls left in the file,
        // and they are why this test cannot pass as written: the helper is what
        // dismisses the "Use Strong Password" panel, and without it the panel
        // opens over the enrollment sheet and takes the focus. Confirmed from
        // the recorded run. The sheet is a Form/Section, which is exactly the
        // context where suppressing that panel through textContentType alone
        // was found unreliable (2f07f7b), so dismissing it is the fix that
        // holds.
        // The stubbed API accepts this fixed code (StatefulStubbedAPI.stubTotpCode).
        typeText(element: codeField, text: "123456")

        // Confirming also takes the account password, so a stolen session alone
        // cannot bind an authenticator to the account.
        let passwordField = app.secureTextFields["TwoFactorConfirmPasswordSecureField"]
        XCTAssertTrue(passwordField.waitForExistence(timeout: TestConstants.shortTimeout), "Confirm-password field should appear on the enrollment sheet")
        typeText(element: passwordField, text: strongPassword)

        app.buttons["ConfirmTwoFactorButton"].tap()

        // Confirming submits the account password, so iOS offers to save it.
        // That prompt is a SpringBoard alert drawn over the recovery-codes
        // screen: the Done button below is visible but not tappable until it is
        // gone, and a tap on it is simply swallowed. Dismiss it first.
        // This is why the test fails without it while testChangePassword passes
        // on the same screen with the same fields - that flow never submits a
        // password iOS considers worth offering to save.
        dismissSavePassword(app: app)

        // Recovery codes are shown once; finishing reports 2FA enabled.
        let finishButton = app.buttons["FinishTwoFactorEnrollmentButton"]
        XCTAssertTrue(finishButton.waitForExistence(timeout: TestConstants.shortTimeout), "Recovery-codes step with Done button should appear")
        finishButton.tap()

        let statusAlert = app.alerts["Two-Factor Authentication"]
        XCTAssertTrue(statusAlert.waitForExistence(timeout: TestConstants.shortTimeout), "Enabled confirmation alert should appear")
        statusAlert.buttons["OK"].tap()
    }

    @MainActor
    func testChangePassword() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        let settingsTab = app.buttons["Settings"]
        XCTAssertTrue(settingsTab.waitForExistence(timeout: TestConstants.shortTimeout))
        settingsTab.tap()

        assertOnSettingsView(app: app)

        // The signed-in user's own email now shows in the Contact Information
        // section (issue #194/#197), replacing the old hardcoded support address.
        XCTAssertTrue(app.staticTexts["\(testUsername)@test.com"].waitForExistence(timeout: TestConstants.shortTimeout),
                      "Contact Information should show the signed-in user's own email")

        // Change Password lives in the Security section near the bottom, so
        // scroll before asserting: the row may not be materialized until then.
        let changePasswordButton = app.buttons["ChangePasswordButton"]
        scrollIntoView(app: app, element: changePasswordButton)
        XCTAssertTrue(changePasswordButton.waitForExistence(timeout: TestConstants.shortTimeout), "Change Password button should be present")
        changePasswordButton.tap()

        let currentField = app.secureTextFields["ChangePasswordCurrentField"]
        XCTAssertTrue(currentField.waitForExistence(timeout: TestConstants.shortTimeout), "Current-password field should appear on the change-password sheet")
        typeText(element: currentField, text: strongPassword)

        let newField = app.secureTextFields["ChangePasswordNewField"]
        XCTAssertTrue(newField.waitForExistence(timeout: TestConstants.shortTimeout), "New-password field should appear")
        typeText(element: newField, text: newStrongPassword)

        let confirmField = app.secureTextFields["ChangePasswordConfirmField"]
        XCTAssertTrue(confirmField.waitForExistence(timeout: TestConstants.shortTimeout), "Confirm-password field should appear")
        typeText(element: confirmField, text: newStrongPassword)

        dismissKeyboardIfPresent(app)

        let confirmButton = app.buttons["ConfirmChangePasswordButton"]
        XCTAssertTrue(confirmButton.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmButton.tap()

        // A successful change closes the sheet and raises the confirmation alert.
        let statusAlert = app.alerts["Change Password"]
        XCTAssertTrue(statusAlert.waitForExistence(timeout: TestConstants.shortTimeout), "Password-changed confirmation alert should appear")
        statusAlert.buttons["OK"].tap()
    }

    @MainActor
    func testLikeAndUnlikeCommentOnPostAndThread() throws {
        
        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        try makePost(app: app, postText: "Some Post Caption")
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)
        
        makeCommentOnPost(app: app, commentText: "Comment On a Post")
        
        let firstBackButton = app.navigationBars.buttons.element(boundBy: 0)
        XCTAssertTrue(firstBackButton.waitForExistence(timeout: TestConstants.shortTimeout))
        firstBackButton.tap()
        
        assertOnFeedView(app: app)
        
        let homeButton = app.buttons["Profile"]
        XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
        homeButton.tap()
        
        assertOnHomeView(app: app)
        
        makeCommentOnThread(app: app, commentText: "Comment On a Thread")
        
        let backButton2 = app.navigationBars.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton2.tap()
        
        assertOnFeedView(app: app)
        
        let homeButton2 = app.buttons["Profile"]
        XCTAssertTrue(homeButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        homeButton2.tap()
        
        assertOnHomeView(app: app)
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: newTestUsername, password: strongPassword, rememberMe: false)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()

        assertOnPostDetailView(app: app)
        
        // --- Root comment ---
        let postCommentStackQuery = app.buttons.matching(identifier: "CommentStack")
        let postCommentStack = postCommentStackQuery.element(boundBy: 0)
        XCTAssertTrue(postCommentStack.waitForExistence(timeout: TestConstants.shortTimeout))

        let postCommentLikesTextQuery = app.staticTexts.matching(identifier: "CommentLikesCount")
        let postCommentLikesText = postCommentLikesTextQuery.element(boundBy: 0)

        // New method: tap the heart button
        let firstLikeCommentButton = app.buttons.matching(NSPredicate(format: "label == 'Like comment'")).element(boundBy: 0)
        XCTAssertTrue(firstLikeCommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        firstLikeCommentButton.tap()
        waitForLabel(postCommentLikesText, toEqual: "1 likes")

        let firstUnlikeCommentButton = app.buttons.matching(NSPredicate(format: "label == 'Unlike comment'")).element(boundBy: 0)
        XCTAssertTrue(firstUnlikeCommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        firstUnlikeCommentButton.tap()
        waitForLabel(postCommentLikesText, toEqual: "0 likes")

        // Old method: double-tap the comment row
        XCTAssertTrue(postCommentStack.waitForExistence(timeout: TestConstants.shortTimeout))
        postCommentStack.doubleTap()
        waitForLabel(postCommentLikesText, toEqual: "1 likes")

        XCTAssertTrue(postCommentStack.waitForExistence(timeout: TestConstants.shortTimeout))
        postCommentStack.doubleTap()
        waitForLabel(postCommentLikesText, toEqual: "0 likes")

        // --- Thread reply ---
        let postCommentStackQuery2 = app.buttons.matching(identifier: "CommentStack")
        let postCommentStack2 = postCommentStackQuery2.element(boundBy: 1)
        XCTAssertTrue(postCommentStack2.waitForExistence(timeout: TestConstants.shortTimeout))

        let postCommentLikesTextQuery2 = app.staticTexts.matching(identifier: "CommentLikesCount")
        let postCommentLikesText2 = postCommentLikesTextQuery2.element(boundBy: 1)

        // New method: tap the heart button on the reply
        // boundBy: 1 because root comment's heart is still at index 0 (not liked)
        let secondLikeCommentButton = app.buttons.matching(NSPredicate(format: "label == 'Like comment'")).element(boundBy: 1)
        XCTAssertTrue(secondLikeCommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        secondLikeCommentButton.tap()
        waitForLabel(postCommentLikesText2, toEqual: "1 likes")

        // After liking the reply, it becomes the only "Unlike comment" button
        let secondUnlikeCommentButton = app.buttons.matching(NSPredicate(format: "label == 'Unlike comment'")).element(boundBy: 0)
        XCTAssertTrue(secondUnlikeCommentButton.waitForExistence(timeout: TestConstants.shortTimeout))
        secondUnlikeCommentButton.tap()
        waitForLabel(postCommentLikesText2, toEqual: "0 likes")

        // Old method: double-tap the reply row
        XCTAssertTrue(postCommentStack2.waitForExistence(timeout: TestConstants.shortTimeout))
        postCommentStack2.doubleTap()
        waitForLabel(postCommentLikesText2, toEqual: "1 likes")

        XCTAssertTrue(postCommentStack2.waitForExistence(timeout: TestConstants.shortTimeout))
        postCommentStack2.doubleTap()
        waitForLabel(postCommentLikesText2, toEqual: "0 likes")
        
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        let homeButton3 = app.buttons["Profile"]
        if homeButton3.exists {
            XCTAssertTrue(homeButton3.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton3.tap()
        }
        
        assertOnHomeView(app: app)
    }
    
    @MainActor
    func testReportPost() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        try makePost(app: app, postText: "Some Post Caption")
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)
        
        makeCommentOnPost(app: app, commentText: "Comment On a Post")
        
        let backButton = app.navigationBars.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        assertOnFeedView(app: app)
        
        let homeButton = app.buttons["Profile"]
        XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
        homeButton.tap()
        
        assertOnHomeView(app: app)
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: newTestUsername, password: strongPassword, rememberMe: false)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()

        assertOnPostDetailView(app: app)
        
        let postImage = app.buttons["PostImage"]
        // 2 second press
        XCTAssertTrue(postImage.waitForExistence(timeout: TestConstants.shortTimeout))
        postImage.press(forDuration: 2)

        // The long-press now opens an action menu; choose Report Post (this
        // post belongs to another user, so the menu offers Report, not Delete).
        // Query by accessibilityIdentifier; SwiftUI exposes the dialog button as
        // a nested duplicate with the same identifier, so take firstMatch to
        // avoid an ambiguous "multiple matching elements" failure on tap().
        let reportPostAction = app.buttons["ReportPostActionButton"].firstMatch
        XCTAssertTrue(reportPostAction.waitForExistence(timeout: TestConstants.shortTimeout))
        reportPostAction.tap()

        let reasonTextField = app.textFields["ProvideAReasonTextField"]
        XCTAssertTrue(reasonTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        reasonTextField.tap()
        typeText(element: reasonTextField, text: "Report post")
        
        let reportButton = app.buttons["SubmitReportButton"]
        XCTAssertTrue(reportButton.waitForExistence(timeout: TestConstants.shortTimeout))
        reportButton.tap()
        
        let reportedCommentIcon = app.images["ReportedPostIcon"]
        XCTAssertTrue(reportedCommentIcon.waitForExistence(timeout: TestConstants.shortTimeout), "Reported post icon is missing")
        
        let backButton2 = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton2.tap()
        
        let homeButton2 = app.buttons["Profile"]
        if homeButton2.exists {
            XCTAssertTrue(homeButton2.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton2.tap()
        }
        
        assertOnHomeView(app: app)
    }

    /// Long-pressing your own post offers Delete (not Report); deleting it pops
    /// back to the feed and the post is gone.
    @MainActor
    func testDeleteOwnPost() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        try makePost(app: app, postText: "Post To Delete")

        // The For You feed excludes the user's own posts, so open the new post
        // from the Home grid instead.
        openOwnPostFromHomeGrid(app: app)

        let postImage = app.buttons["PostImage"]
        XCTAssertTrue(postImage.waitForExistence(timeout: TestConstants.shortTimeout))
        postImage.press(forDuration: 2)

        // It's the user's own post, so the action menu offers Delete, not Report.
        XCTAssertFalse(app.buttons["ReportPostActionButton"].exists, "Should not be able to report your own post")
        // firstMatch: the dialog button is exposed as a nested duplicate with the
        // same identifier, so a bare query matches multiple and tap() is ambiguous.
        let deletePostAction = app.buttons["DeletePostActionButton"].firstMatch
        XCTAssertTrue(deletePostAction.waitForExistence(timeout: TestConstants.shortTimeout))
        deletePostAction.tap()

        // Delete asks for confirmation first, since it can't be undone.
        // firstMatch: the alert's button is exposed twice, like the menu row's.
        let confirmDelete = app.alerts["Delete Post?"].buttons["Delete"].firstMatch
        XCTAssertTrue(confirmDelete.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmDelete.tap()

        // Deleting pops the Post Detail view back to the Home grid it was
        // opened from. The deletion round-trips through the API before the
        // pop, so wait for the view to go away rather than asserting instantly.
        let commentButton = app.buttons["AddACommentButton"]
        expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: commentButton, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)

        assertOnHomeView(app: app)
    }

    /// Long-pressing your own comment offers Delete (not Report); deleting it
    /// removes it from the thread.
    @MainActor
    func testDeleteOwnComment() throws {

        try returnToWelcomeIfSignedIn(app: app)

        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)

        try makePost(app: app, postText: "Some Post Caption")

        // Comment on the user's own post, ending on the Post Detail view. The
        // For You feed excludes the user's own posts, so navigate to the post
        // through the Home grid.
        openOwnPostFromHomeGrid(app: app)
        addCommentToOpenPost(app: app, commentText: "Comment To Delete")

        let commentStack = app.buttons.matching(identifier: "CommentStack").element(boundBy: 0)
        XCTAssertTrue(commentStack.waitForExistence(timeout: TestConstants.shortTimeout))
        commentStack.press(forDuration: 2)

        // It's the user's own comment, so the menu offers Delete, not Report.
        XCTAssertFalse(app.buttons["ReportCommentActionButton"].exists, "Should not be able to report your own comment")
        // firstMatch: the dialog button is exposed as a nested duplicate with the
        // same identifier, so a bare query matches multiple and tap() is ambiguous.
        let deleteCommentAction = app.buttons["DeleteCommentActionButton"].firstMatch
        XCTAssertTrue(deleteCommentAction.waitForExistence(timeout: TestConstants.shortTimeout))
        deleteCommentAction.tap()

        // Delete asks for confirmation first, since it can't be undone.
        // firstMatch: the alert's button is exposed twice, like the menu row's.
        let confirmDelete = app.alerts["Delete Comment?"].buttons["Delete"].firstMatch
        XCTAssertTrue(confirmDelete.waitForExistence(timeout: TestConstants.shortTimeout))
        confirmDelete.tap()

        // The comment is removed from the thread.
        let commentElements = app.staticTexts.matching(identifier: "CommentText")
        expectation(for: NSPredicate(format: "count == 0"), evaluatedWith: commentElements, handler: nil)
        waitForExpectations(timeout: TestConstants.timeout, handler: nil)
        XCTAssertEqual(commentElements.count, 0, "Expected the deleted comment to be gone")

        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()

        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            homeButton.tap()
        }

        assertOnHomeView(app: app)
    }

    @MainActor
    func testReportComment() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        try makePost(app: app, postText: "Some Post Caption")
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: otherTestUsername, password: strongPassword, rememberMe: false)
        
        makeCommentOnPost(app: app, commentText: "Comment On a Post")
        
        let backButton = app.navigationBars.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        assertOnFeedView(app: app)
        
        let homeButton = app.buttons["Profile"]
        XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
        homeButton.tap()
        
        assertOnHomeView(app: app)
        
        makeCommentOnThread(app: app, commentText: "Comment On a Thread")
        
        let backButton2 = app.navigationBars.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton2.tap()
        
        assertOnHomeView(app: app)
        
        try logoutUserFromHome(app: app)
        
        try loginUser(app: app, username: newTestUsername, password: strongPassword, rememberMe: false)
        
        let feedTab = app.buttons["Feed"]
        XCTAssertTrue(feedTab.waitForExistence(timeout: TestConstants.shortTimeout))
        feedTab.tap()
        
        assertOnFeedView(app: app)
        
        // First, get the query for all elements matching our identifier.
        // (NavigationLinks are 'buttons' in the accessibility tree)
        let allPostsQuery = app.buttons.matching(identifier: "ForYouPostImage")

        // Now, get the specific element at index 0 (the first one)
        let firstPostElement = allPostsQuery.element(boundBy: 0)

        XCTAssertTrue(firstPostElement.waitForExistence(timeout: TestConstants.shortTimeout))
        firstPostElement.tap()

        assertOnPostDetailView(app: app)
        
        let commentStackQuery = app.buttons.matching(identifier: "CommentStack")
        let commentStack = commentStackQuery.element(boundBy: 0)
        // 2 second press
        XCTAssertTrue(commentStack.waitForExistence(timeout: TestConstants.shortTimeout))
        commentStack.press(forDuration: 2)

        // The long-press opens an action menu; choose Report Comment (this
        // comment belongs to another user, so the menu offers Report).
        // firstMatch: the dialog button is exposed as a nested duplicate with the
        // same identifier, so a bare query matches multiple and tap() is ambiguous.
        let reportCommentAction = app.buttons["ReportCommentActionButton"].firstMatch
        XCTAssertTrue(reportCommentAction.waitForExistence(timeout: TestConstants.shortTimeout))
        reportCommentAction.tap()

        let reasonTextField = app.textFields["ProvideAReasonTextField"]
        XCTAssertTrue(reasonTextField.waitForExistence(timeout: TestConstants.shortTimeout))
        reasonTextField.tap()
        typeText(element: reasonTextField, text: "Report comment thread")
        
        let reportButton = app.buttons["SubmitReportButton"]
        XCTAssertTrue(reportButton.waitForExistence(timeout: TestConstants.shortTimeout))
        reportButton.tap()
        
        let reportedCommentIcon = app.images["ReportedCommentIcon"]
        XCTAssertTrue(reportedCommentIcon.waitForExistence(timeout: TestConstants.shortTimeout), "Reported comment icon is missing")
        
        
        let commentStackQuery2 = app.buttons.matching(identifier: "CommentStack")
        let commentStack2 = commentStackQuery2.element(boundBy: 1)
        // 2 second press
        XCTAssertTrue(commentStack2.waitForExistence(timeout: TestConstants.shortTimeout))
        commentStack2.press(forDuration: 2)

        let reportCommentAction2 = app.buttons["ReportCommentActionButton"].firstMatch
        XCTAssertTrue(reportCommentAction2.waitForExistence(timeout: TestConstants.shortTimeout))
        reportCommentAction2.tap()

        let reasonTextField2 = app.textFields["ProvideAReasonTextField"]
        XCTAssertTrue(reasonTextField2.waitForExistence(timeout: TestConstants.shortTimeout))
        reasonTextField2.tap()
        typeText(element: reasonTextField2, text: "Report comment reply")
        
        let reportButton2 = app.buttons["SubmitReportButton"]
        XCTAssertTrue(reportButton2.waitForExistence(timeout: TestConstants.shortTimeout))
        reportButton2.tap()
        
        let reportedCommentIcon2 = app.images.matching(identifier: "ReportedCommentIcon")
        expectation(for: NSPredicate(format: "count == 2"), evaluatedWith: reportedCommentIcon2, handler: nil)
        waitForExpectations(timeout: TestConstants.shortTimeout, handler: nil)
        XCTAssertEqual(reportedCommentIcon2.count, 2, "Expected 2 reported comment icons but only found \(reportedCommentIcon2.count)")
        
        let backButton3 = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton3.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton3.tap()
        
        let homeButton2 = app.buttons["Profile"]
        if homeButton2.exists {
            XCTAssertTrue(homeButton2.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton2.tap()
        }
        
        assertOnHomeView(app: app)
    }

    @MainActor
    func testLaunchPerformance() throws {
        // This measures how long it takes to launch your application.
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            app.launch()

            do {
                try returnToWelcomeIfSignedIn(app: app)
            } catch {
                XCTFail("returnToWelcomeIfSignedIn threw error: \(error)")
            }
            
        }
        
        // Not pre-seeded, so this exercises real account creation.
        try registerUser(app: app, username: unseededTestUsername, password: strongPassword)
        assertOnHomeView(app: app)
    }

    @MainActor
    func testBlockAndUnblockUser() throws {
        
        try returnToWelcomeIfSignedIn(app: app)
        
        // The other user is seeded (issue #377), so login as the main user directly.
        try loginUser(app: app, username: testUsername, password: strongPassword, rememberMe: false)
        
        // Search for user
        let userSearchField = app.searchFields["Search for Users"]
        XCTAssertTrue(userSearchField.waitForExistence(timeout: TestConstants.shortTimeout))
        userSearchField.tap()
        typeText(element: userSearchField, text: otherTestUsername)
        
        let userLink = app.buttons[otherTestUsername]
        XCTAssertTrue(userLink.waitForExistence(timeout: TestConstants.shortTimeout))
        userLink.tap()
        
        assertOnProfileView(app: app)
        
        // Initially "Block" button should be visible
        let blockButton = app.buttons["Block"]
        XCTAssertTrue(blockButton.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // Click Block
        blockButton.tap()
        
        // Verify changes to "Unblock"
        let unblockButton = app.buttons["Unblock"]
        XCTAssertTrue(unblockButton.waitForExistence(timeout: TestConstants.shortTimeout))
        
        // Click Unblock
        unblockButton.tap()
        
        // Verify changes back to "Block"
        XCTAssertTrue(blockButton.waitForExistence(timeout: TestConstants.shortTimeout))
        
        let backButton = app.navigationBars.firstMatch.buttons.element(boundBy: 0)
        XCTAssertTrue(backButton.waitForExistence(timeout: TestConstants.shortTimeout))
        backButton.tap()
        
        let homeButton = app.buttons["Profile"]
        if homeButton.exists {
            XCTAssertTrue(homeButton.waitForExistence(timeout: TestConstants.shortTimeout))
            homeButton.tap()
        }
        
        assertOnHomeView(app: app)
    }
}

