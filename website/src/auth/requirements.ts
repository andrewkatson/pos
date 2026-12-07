// Client-side mirrors of the backend validation patterns in
// backend/user_system/constants.py. Keeping these in one place lets the live
// requirement hints and the form-validity checks share a single source of
// truth so they can never drift apart.
//
//   password    = ^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])(?=\S+$).{8,}$
//   username    = ^\w{10,150}$   (150 is the username column's max_length)

export interface Requirement {
  label: string
  didMeetRequirement: boolean
  // Optional suggestions don't gate form validity (see allMet) and render in a
  // neutral state rather than as a pass/fail requirement.
  optional?: boolean
}

export function getPasswordRequirements(password: string): Requirement[] {
  return [
    { label: 'At least 8 characters', didMeetRequirement: password.length >= 8 },
    { label: 'At least one number', didMeetRequirement: /[0-9]/.test(password) },
    { label: 'At least one lowercase letter', didMeetRequirement: /[a-z]/.test(password) },
    { label: 'At least one uppercase letter', didMeetRequirement: /[A-Z]/.test(password) },
    {
      label: 'Adding special characters (like ! @ # $ % ^ & * - _) is suggested',
      // Any non-alphanumeric character counts (the backend accepts them all).
      // Unicode-aware so it doesn't flag accented letters as "special".
      didMeetRequirement: /[^\p{L}\p{N}\s]/u.test(password),
      optional: true,
    },
    { label: 'No spaces', didMeetRequirement: password.length > 0 && !/\s/.test(password) },
  ]
}

// Mirrors MIN_USERNAME_LENGTH / MAX_USERNAME_LENGTH in
// backend/user_system/constants.py. The maximum is the username column's
// max_length, so a longer name would fail at the database.
export const MIN_USERNAME_LENGTH = 10
export const MAX_USERNAME_LENGTH = 150

export function getUsernameRequirements(username: string): Requirement[] {
  const trimmed = username.trim()
  // Code points, like Python's len() — a supplementary-plane letter is one
  // character to the backend but two UTF-16 units to .length.
  const length = characterCount(trimmed)
  return [
    {
      label: `Between ${MIN_USERNAME_LENGTH} and ${MAX_USERNAME_LENGTH} characters`,
      didMeetRequirement: length >= MIN_USERNAME_LENGTH && length <= MAX_USERNAME_LENGTH,
    },
    {
      label: 'Letters, numbers, and underscores only',
      // Unicode-aware to mirror Python's \w (which matches Unicode word
      // characters for str patterns), unlike JavaScript's ASCII-only \w.
      didMeetRequirement: /^[\p{L}\p{N}_]+$/u.test(trimmed),
    },
  ]
}

export function allMet(requirements: Requirement[]): boolean {
  // Optional suggestions are advisory only and never block submission.
  return requirements.filter(r => !r.optional).every(r => r.didMeetRequirement)
}

// Maximum lengths for user-authored text, mirroring MAX_CAPTION_LENGTH /
// MAX_COMMENT_LENGTH / MAX_BIO_LENGTH / MAX_MOOD_LENGTH in
// backend/user_system/constants.py.
export const MAX_CAPTION_LENGTH = 125
export const MAX_COMMENT_LENGTH = 500
export const MAX_BIO_LENGTH = 500
export const MAX_MOOD_LENGTH = 40

// The preset moods (issue #628), mirroring MOOD_PRESETS in
// backend/user_system/constants.py. The server stores a preset without a
// classifier call; any other text is moderated like a bio, so a drifted list
// only costs a classification, never a wrong result.
export const MOOD_PRESETS: readonly string[] = [
  '😊 Happy',
  '🥰 Grateful',
  '😌 Calm',
  '🤩 Excited',
  '💪 Motivated',
  '😎 Chill',
  '🎉 Celebrating',
  '🤗 Loved',
  '🌱 Growing',
  '🌞 Sunny',
  '✨ Inspired',
  '🧘 Peaceful',
]

// The fraction of the limit at which the counter starts warning the user that
// they are getting close (mirrored across iOS and Android).
export const NEAR_LIMIT_FRACTION = 0.9

// Counts unicode code points rather than UTF-16 code units, so the count
// matches Python's len() on the backend (which is what the server enforces).
// e.g. "💚" is one code point here, like it is one character server-side, even
// though "💚".length is 2 in JavaScript.
export function characterCount(text: string): number {
  return [...text].length
}

export function isWithinLimit(text: string, max: number): boolean {
  return characterCount(text) <= max
}
