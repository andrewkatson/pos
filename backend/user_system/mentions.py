"""@username mentions in captions and comments (issue #635).

Mentions are not stored: they are parsed out of the text when a push job needs
to know who was tagged. Like hashtags (tags.py), parsing is forgiving — a name
that belongs to nobody is simply ignored.
"""
import re

from django.contrib.auth import get_user_model
from django.utils import timezone

from .constants import MAX_MENTIONS_PER_TEXT, MAX_USERNAME_LENGTH
from .models import UsernameHold

# An '@' followed by the characters a username is made of (Patterns.username).
# The '@' must not follow a word character, '/' or another '@', so a profile
# URL (site.com/@sam) tags nobody.
_MENTION_RE = re.compile(r'(?<![\w/@])@(\w+)')

# A whole email address, dropped before looking for mentions: its local part may
# end in punctuation (sam-@example.com), which _MENTION_RE alone would accept.
# The local part needs a word character, so a sign-off like "-@sam" still counts.
_EMAIL_RE = re.compile(r"(?<![\w.+%'-])(?=[.+%'-]*\w)[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+")


def extract_mention_names(text):
    """The usernames tagged in `text`, deduplicated, in first-seen order.

    At most MAX_MENTIONS_PER_TEXT are returned, so one post or comment can't be
    used to notify a crowd. Names are matched exactly, case included, because
    usernames differing only in case can belong to different people.
    """
    names = []
    for name in _MENTION_RE.findall(_EMAIL_RE.sub(' ', text or '')):
        if len(name) > MAX_USERNAME_LENGTH or name in names:
            continue
        names.append(name)
        if len(names) >= MAX_MENTIONS_PER_TEXT:
            break
    return names


def users_for_mention_names(names):
    """The distinct accounts `names` refer to, in at most two queries.

    As with a profile link (views.get_user_by_handle), a name given up in a
    rename still means its former owner while it is held for them.
    """
    if not names:
        return []
    users = {user.username: user for user in get_user_model().objects.filter(username__in=names)}
    missing = [name for name in names if name not in users]
    if missing:
        for hold in UsernameHold.objects.select_related('user').filter(
                username__in=missing, expires__gt=timezone.now()):
            users[hold.username] = hold.user
    return list({users[name].pk: users[name] for name in names if name in users}.values())
