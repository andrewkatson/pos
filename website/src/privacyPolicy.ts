/**
 * Version of the privacy policy below *and* the terms of service
 * (termsOfService.ts), as the date of the last material change to either. Sent
 * as `policy_version` whenever the user agrees to them, so the backend records
 * the version this build actually showed. Bump it with any material change to
 * either text, together with POLICY_VERSION in backend/user_system/constants.py
 * and the iOS and Android copies.
 */
export const POLICY_VERSION = '2027-01-02'

export const PRIVACY_POLICY_TEXT =
  'We collect your username, email address, and password for authentication; your password is stored as a salted hash, never in plain text. If you add a passkey, we store its public key and identifier, the name you give it, the ways your device can connect to use it, and when it was added and last used; its private key stays with your device or password manager, and we never receive your fingerprint, face scan, or PIN. We do not store your date of birth itself, only whether you are an adult and whether your identity has been verified, derived from it at signup. We store your posts, comments, and related metadata such as like counts and reports. We also track follower/following relationships and blocked users to maintain the social environment. We also store the IP address, browser or app details, and sign-in and last-active times of your login sessions, and the IP address, browser or app details, and a random app install ID of your known devices, so we can show you where you\'re signed in and alert you to logins from a new device. To enforce our content guidelines, the content you submit (post captions and images, comments, and your username, bio, a mood you write yourself, profile photo, and interests) is sent to third-party AI providers for automated moderation and topic categorization: Google (Gemma), OpenAI (ChatGPT), Anthropic (Claude), and Mistral AI (Mistral), reached through the OpenRouter gateway. Your email address, password, date of birth, and IP address are not attached to these requests, but the content is sent as written, so any personal information you include in it is sent too. If you sign up with Google, the username we generate from the part of your email address before the @ is checked the same way.'
