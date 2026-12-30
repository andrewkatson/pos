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

# Splits text into runs of the characters an email's local part may hold, and
# single other characters. Every position matches, so it never backtracks: a
# pattern for a whole email address was flagged as slow on hostile input.
_TOKEN_RE = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+|[^\w.!#$%&'*+/=?^`{|}~-]")
# The characters a username is made of (Patterns.username).
_NAME_RE = re.compile(r'\w+')
# The start of a dotted domain, as in an email address.
_DOMAIN_RE = re.compile(r'[\w-]+\.[\w-]')


def _is_address(local, at, domain):
    """Whether three neighbouring tokens make up an email address."""
    return at == '@' and bool(_NAME_RE.search(local) and _DOMAIN_RE.match(domain))


def _mentioned_names(text):
    """Yield the name after each '@' in `text` that tags someone.

    The '@' must not follow a word character, '/' or another '@', so a profile
    URL (site.com/@sam) tags nobody. Nor does an email address, whose local part
    may end in punctuation (sam!@example.com), or a handle on another site
    (@sam@example.com). The local part needs a word character, so a sign-off
    like "-@sam" still counts.
    """
    tokens = ['', *_TOKEN_RE.findall(text), '', '', '']
    for before, at, after, next_at, domain in zip(*(tokens[i:] for i in range(5))):
        if at != '@' or before.endswith(('/', '@')) or _NAME_RE.match(before[-1:]):
            continue
        if _is_address(before, at, after) or _is_address(after, next_at, domain):
            continue
        name = _NAME_RE.match(after)
        if name:
            yield name.group()


def extract_mention_names(text):
    """The usernames tagged in `text`, deduplicated, in first-seen order.

    At most MAX_MENTIONS_PER_TEXT are returned, so one post or comment can't be
    used to notify a crowd. Names are matched exactly, case included, because
    usernames differing only in case can belong to different people.
    """
    names = []
    for name in _mentioned_names(text or ''):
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
