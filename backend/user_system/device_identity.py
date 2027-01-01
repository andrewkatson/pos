"""What a login request says about the device behind it.

Used by the new-device login email, both to name the device and to decide
whether it has been seen before (see docs/authentication.md).
"""

import re
import uuid

# The start of the User-Agent each app sends. Keep in sync with
# DeviceUserAgent.kt (Android) and DeviceUserAgent in RealAPI.swift (iOS).
ANDROID_APP = 'vibes-android/'
IOS_APP = 'vibes-ios/'

# App versions that predate those send their HTTP library's default instead:
# OkHttp's on Android, URLSession's ("<app>/8 CFNetwork/1498 Darwin/23") on iOS.
# Neither names the platform.
ANDROID_LIBRARY = 'okhttp/'
IOS_LIBRARY = 'cfnetwork/'

_PRODUCT_VERSION = re.compile(r'/[^\s;)]+')
_OS_VERSION = re.compile(r'\b(android|windows nt|os x|os|ios|cros \w+|rv:) ?\d[\d._]*')


def parse_device_id(value):
    """The canonical form of the install ID an app sent, or '' if there isn't a
    usable one. Never an error: a bad ID must not stop anyone logging in."""
    if not isinstance(value, str):
        return ''
    try:
        device_id = str(uuid.UUID(value))
    except ValueError:
        return ''
    # UUID() also takes braces, missing hyphens and hyphens in the wrong place.
    return device_id if device_id == value.lower() else ''


def get_device_type(user_agent):
    """The platform name shown to the user in the login email."""
    user_agent = user_agent.lower()

    if 'android' in user_agent or ANDROID_LIBRARY in user_agent:
        return 'Android'
    # Before macOS: an iPhone's browser says "like Mac OS X".
    if IOS_APP in user_agent or IOS_LIBRARY in user_agent \
            or 'iphone' in user_agent or 'ipad' in user_agent or 'ipod' in user_agent:
        return 'iOS'
    if 'windows' in user_agent:
        return 'Windows'
    if 'macintosh' in user_agent or 'mac os x' in user_agent:
        return 'macOS'
    # A whole word, because "microsoft" contains "cros".
    if re.search(r'\bcros\b', user_agent):
        return 'ChromeOS'
    if 'linux' in user_agent:
        return 'Linux'

    return 'Unknown device'


def get_device_key(user_agent):
    """`user_agent` without its version numbers.

    Without an install ID to go by, two logins with the same key are the same
    device as far as we can tell, so
    updating a browser, an app or an OS does not make a device look new. Model
    names keep their numbers: a Pixel 7 and a Pixel 8 are different devices.
    """
    key = _PRODUCT_VERSION.sub('', user_agent.lower())
    return _OS_VERSION.sub(r'\1', key)


def is_superseded_by(old_user_agent, new_user_agent):
    """Whether `old_user_agent` could be the same device as `new_user_agent`,
    recorded before we could tell devices apart.

    That is a blank one (recorded before User-Agents were), or the HTTP library
    default of an app that has since been updated to name its device.
    """
    old, new = old_user_agent.lower(), new_user_agent.lower()
    if not new:
        return False
    return (
        not old
        or (new.startswith(ANDROID_APP) and old.startswith(ANDROID_LIBRARY))
        or (new.startswith(IOS_APP) and IOS_LIBRARY in old)
    )
