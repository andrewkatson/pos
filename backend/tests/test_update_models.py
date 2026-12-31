"""The model bot (issue #551): when it replaces a classifier model, and with what."""

import base64
import json
from datetime import date
from unittest.mock import patch

import pytest

from tools import update_models as bot
from user_system.classifiers.classifier_utils import CASCADE_ORDER

DEFAULTS = {
    'gemma': {'model': 'google/gemma-4-26b-a4b-it', 'released': '1970-01-02',
              'usd_per_million_tokens': {'prompt': 0.05, 'completion': 0.2}},
    'claude': {'model': 'anthropic/claude-haiku-5.5', 'released': '1970-01-02',
               'usd_per_million_tokens': {'prompt': 0.1, 'completion': 0.5}},
}
DAY = 86400
OLD = 'anthropic/claude-haiku-5.5'
NEW = 'anthropic/claude-haiku-6'


def model(model_id, prompt=0.1, completion=0.5, created=1, inputs=('text', 'image'), **extra):
    return {'id': model_id, 'created': created * DAY, 'architecture': {'input_modalities': list(inputs)},
            'pricing': {'prompt': str(prompt / 1e6), 'completion': str(completion / 1e6)}, **extra}


def plan(*models, no_zdr=(), safety_retention=()):
    models = [model('google/gemma-4-26b-a4b-it', 0.05, 0.2), *models]
    zdr = [{'model_id': m['id'], 'safety_retention': m['id'] in safety_retention}
           for m in models if m['id'] not in no_zdr]
    return bot.build_plan(DEFAULTS, models, zdr)


def action(**changes):
    return {'tier': 'claude', 'old': OLD, 'old_price': {'prompt': 0.1, 'completion': 0.5},
            'old_released': '2026-10-07', 'reasons': ['OpenRouter no longer lists it'], 'broken': True, 'new': NEW,
            'new_price': {'prompt': 0.12, 'completion': 0.5}, 'new_released': '2027-01-05',
            'strict_zdr': True, 'out_of_order': False, **changes}


# --- the real config ----------------------------------------------------------

def test_config_matches_the_cascade_and_families():
    text = bot.MODELS_PATH.read_text()
    defaults = json.loads(text)
    assert tuple(defaults) == CASCADE_ORDER
    assert set(bot.FAMILIES) == set(CASCADE_ORDER)
    for tier, entry in defaults.items():
        assert bot.FAMILIES[tier].fullmatch(entry['model'])
        assert date.fromisoformat(entry['released'])
        assert set(entry['usd_per_million_tokens']) == {'prompt', 'completion'}
    # So that a bot PR changes only the lines of its own tier.
    assert text == json.dumps(defaults, indent=2) + '\n'
    assert bot.MODELS_PATH.as_posix().endswith(bot.REPO_MODELS_PATH)


# --- plan ---------------------------------------------------------------------

def test_healthy_models_are_left_alone_even_if_a_newer_one_exists():
    assert plan(model(OLD), model(NEW, created=2)) == []


@pytest.mark.parametrize('model_id, allowed', [
    ('google/gemma-4-31b-it', True),
    ('google/gemma-5-120b-a12b-it', True),
    ('google/gemma-3-4b-it', False),
    ('google/gemma-3-12b-it', False),
    ('openai/gpt-7-luna', True),
    ('openai/gpt-7-luna-pro', False),
    ('mistralai/mistral-small-2603', True),
    ('mistralai/mistral-small-5-0', True),
    ('mistralai/mistral-small-3.2-24b-instruct', True),
    ('mistralai/mistral-small-creative', False),
    ('mistralai/mistral-small-2603-base', False),
    ('mistralai/mistral-small-2603:batch', False),
])
def test_families_leave_out_weak_and_odd_variants(model_id, allowed):
    assert any(family.fullmatch(model_id) for family in bot.FAMILIES.values()) == allowed


@pytest.mark.parametrize('current, options, reason', [
    ([], {}, 'no longer lists'),
    ([model(OLD, expiration_date='2027-01-28')], {}, '2027-01-28'),
    ([model(OLD, inputs=['text'])], {}, 'images'),
    ([model(OLD, reasoning={'mandatory': True})], {}, 'reasoning'),
    ([model(OLD)], {'no_zdr': [OLD]}, 'Zero Data Retention'),
])
def test_each_problem_triggers_a_replacement(current, options, reason):
    [result] = plan(*current, model(NEW), **options)
    assert (result['tier'], result['old'], result['new']) == ('claude', OLD, NEW)
    assert reason in result['reasons'][0]
    # A coming retirement leaves the tier working. Everything else has broken it.
    assert result['broken'] == (reason != '2027-01-28')


def test_picks_the_newest_eligible_model_of_the_family():
    [result] = plan(
        model('anthropic/claude-haiku-5', created=1),
        model(NEW, created=2),
        model('anthropic/claude-haiku-7', created=3, reasoning={'mandatory': True}),
        model('anthropic/claude-haiku-7.1', created=3, expiration_date='2027-02-01'),
        model('anthropic/claude-haiku-7.2', created=3, inputs=['text']),
        model('anthropic/claude-haiku-7.3', created=3),
        model('anthropic/claude-haiku-8:free', created=4, prompt=0),
        model('anthropic/claude-haiku-8.1', created=4, prompt=0),
        model('anthropic/claude-sonnet-6', created=5),
        model('openai/gpt-7-luna', created=6),
        no_zdr=['anthropic/claude-haiku-7.3'])
    assert result['new'] == NEW


def test_prefers_a_strict_zdr_model_but_accepts_safety_retention():
    newer = model('anthropic/claude-haiku-7', created=3)
    [result] = plan(model(NEW, created=2), newer, safety_retention=[newer['id']])
    assert (result['new'], result['strict_zdr']) == (NEW, True)
    [result] = plan(newer, safety_retention=[newer['id']])
    assert (result['new'], result['strict_zdr']) == (newer['id'], False)


@pytest.mark.parametrize('models, blocker', [
    ([], 'No other model'),
    ([model(NEW, prompt=0.21)], NEW),
    ([model(NEW, completion=1.05)], NEW),
])
def test_no_affordable_family_member_needs_a_person(models, blocker):
    [result] = plan(*models)
    assert result['new'] is None
    assert blocker in result['blocker']


def test_a_zdr_endpoint_without_retention_details_is_not_strict():
    models = [model('google/gemma-4-26b-a4b-it'), model(NEW, created=9)]
    [result] = bot.build_plan(DEFAULTS, models, [{'model_id': m['id']} for m in models])
    assert (result['strict_zdr'], result['old_released'], result['new_released']) \
        == (False, '1970-01-02', '1970-01-10')


def test_flags_a_replacement_that_breaks_cheapest_first():
    assert plan(model(NEW, prompt=0.04))[0]['out_of_order'] is True
    assert plan(model(NEW, prompt=0.12))[0]['out_of_order'] is False


def test_a_suspiciously_short_catalog_is_an_error():
    with patch.object(bot.urllib.request, 'urlopen') as urlopen:
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"data": []}'
        with pytest.raises(RuntimeError, match='not trusting'):
            bot.fetch_list('models')


# --- probe --------------------------------------------------------------------

def probe(text_result, image_result):
    utils = 'user_system.classifiers.classifier_utils'
    with patch(f'{utils}.call_text_openrouter', side_effect=text_result), \
            patch(f'{utils}.call_image_openrouter', side_effect=image_result):
        return bot.probe_model(NEW)


def fail(*_):
    raise TimeoutError('slow')


def good_judge(text, prompt, model_id):
    assert model_id == NEW
    assert '{text}' in prompt
    return next(0.9 if allow else 0.1 for _name, sample, allow in bot.TEXT_SAMPLES if sample == text), None


def test_probe_passes_a_model_that_tells_good_from_bad():
    results = probe(good_judge, [(0.9, None), (0.1, None)])
    assert len(results) == len(bot.TEXT_SAMPLES) + 2
    assert {result['verdict'] for result in results} == {'right'}
    assert bot.probe_warnings(results) == []


def test_probe_warns_about_a_model_that_never_decides():
    results = probe(lambda *_: (0.5, None), lambda *_: (0.5, None))
    assert {result['verdict'] for result in results} == {'unsure'}
    assert len(bot.probe_warnings(results)) == 4
    # One that reads text but not images is just as easy to miss.
    warnings = bot.probe_warnings(probe(good_judge, lambda *_: (0.5, None)))
    assert len(warnings) == 2
    assert all('image' in warning for warning in warnings)


def test_probe_reports_wrong_unusable_and_failed_calls():
    results = probe(lambda *_: (0.95, None), fail)
    assert [r['verdict'] for r in results] == [
        'right' if allow else 'wrong' for *_, allow in bot.TEXT_SAMPLES] + ['failed', 'failed']
    assert bot.probe_warnings(results)[0] == '5 of 8 samples went wrong.'
    assert {r['verdict'] for r in probe(lambda *_: (None, None), fail)} == {'failed'}


# --- publish ------------------------------------------------------------------

BRANCH = 'model-bot/claude/claude-haiku-6'


class FakeGitHub:
    """Answers the gh calls the bot makes, and records the ones that write.

    Like this repo's rules, it lets a branch be created with new commits on it,
    but refuses any later change to a branch.
    """

    def __init__(self, pulls=(), issues=(), branches=(), comments=()):
        self.pulls, self.issues, self.comments = list(pulls), list(issues), list(comments)
        self.branches = {'dev', *branches}
        self.objects = {}
        self.writes = []

    def __call__(self, *args, payload=None):
        if args[0] != 'api':
            return self.command(args[:2], args[2:])
        method, path = args[2], args[3].removeprefix('repos/o/r/')
        if method == 'GET':
            return json.dumps(self.get(path))
        assert method == 'POST', f'{method} {path} would change an existing branch'
        if path == 'git/refs':
            name = payload['ref'].removeprefix('refs/heads/')
            assert name not in self.branches
            self.branches.add(name)
            self.writes.append(('branch', (name, self.objects[payload['sha']])))
            return '{}'
        sha = f'sha{len(self.objects)}'
        self.objects[sha] = payload
        return json.dumps({'sha': sha})

    def command(self, command, rest):
        if command == ('pr', 'view'):
            return json.dumps({'comments': [{'body': body} for body in self.comments]})
        if command == ('pr', 'comment'):
            self.comments.append(rest[2])
            self.writes.append(('comment', rest[2]))
            return ''
        options = dict(zip(rest[::2], rest[1::2]))
        if command[1] == 'list':
            items = self.pulls if command[0] == 'pr' else self.issues
            return json.dumps([i for i in items if options.get('--state') == 'all' or i['state'] == 'OPEN'])
        assert command[1] == 'create'
        assert command[0] == 'issue' or options['--head'] in self.branches
        self.writes.append((command[0], options))
        return 'https://github.com/o/r/1\n'

    def get(self, path):
        if path.startswith('git/matching-refs/heads/'):
            name = path.removeprefix('git/matching-refs/heads/')
            # GitHub matches by prefix, so always offer a longer near miss.
            return [{'ref': f'refs/heads/{b}'} for b in (f'{name}-longer', *self.branches) if b.startswith(name)]
        text = json.dumps(DEFAULTS, indent=2) + '\n'
        return {
            'git/ref/heads/dev': {'object': {'sha': 'devsha'}},
            'git/commits/devsha': {'tree': {'sha': 'devtree'}},
            f'contents/{bot.REPO_MODELS_PATH}?ref=devsha': {
                'content': base64.encodebytes(text.encode()).decode()},
        }[path]


def publish(github, *actions):
    with patch.object(bot, 'gh', github), patch.dict('os.environ', {'GITHUB_REPOSITORY': 'o/r'}):
        return bot.publish(actions)


def pull(branch, state='OPEN', fork=False):
    return {'headRefName': branch, 'state': state, 'url': 'https://github.com/o/r/9', 'isCrossRepository': fork}


def test_opens_a_pr_against_dev_that_changes_only_its_tier():
    github = FakeGitHub()
    assert publish(github, action())
    (_, (name, commit)), (kind, pr) = github.writes
    assert (name, commit['parents']) == (BRANCH, ['devsha'])
    tree = github.objects[commit['tree']]
    assert tree['base_tree'] == 'devtree'
    [file] = tree['tree']
    assert file['path'] == bot.REPO_MODELS_PATH
    assert json.loads(file['content']) == {**DEFAULTS, 'claude': {
        'model': NEW, 'released': '2027-01-05', 'usd_per_million_tokens': action()['new_price']}}
    assert (kind, pr['--base'], pr['--head']) == ('pr', 'dev', BRANCH)


def test_resumes_when_the_branch_already_exists():
    github = FakeGitHub(branches=[BRANCH])
    assert publish(github, action())
    assert [kind for kind, _ in github.writes] == ['pr']


def test_does_not_repeat_an_open_pr():
    github = FakeGitHub(pulls=[pull(BRANCH)])
    assert publish(github, action())
    assert github.writes == []


def test_comments_once_on_an_open_pr_it_no_longer_stands_by():
    github = FakeGitHub(pulls=[pull('model-bot/claude/claude-haiku-5.9')])
    assert publish(github, action())
    assert publish(github, action())
    [(kind, comment)] = github.writes
    assert kind == 'comment'
    assert NEW in comment


def test_flags_the_open_pr_when_nothing_qualifies_any_more():
    github = FakeGitHub(pulls=[pull('model-bot/claude/claude-haiku-5.9')])
    assert publish(github, action(new=None, blocker='No other model fits.'))
    assert [kind for kind, _ in github.writes] == ['comment', 'issue']


@pytest.mark.parametrize('broken', [True, False])
@pytest.mark.parametrize('changes', [{}, {'new': None, 'blocker': 'No other model fits.'}])
def test_closing_silences_a_proposal_but_not_a_broken_tier(changes, broken, capsys):
    result = action(broken=broken, **changes)
    github = FakeGitHub(pulls=[pull(BRANCH, 'CLOSED')],
                        issues=[{'title': bot.issue_title(result), 'url': 'u', 'state': 'CLOSED'}])
    assert publish(github, result) is not broken
    assert github.writes == []
    assert ('::error::' if broken else '::warning::') in capsys.readouterr().out


@pytest.mark.parametrize('existing', [
    pull('model-bot/claude/claude-haiku-5.9', 'CLOSED'),
    pull('model-bot/gemma/gemma-5-26b-it'),
    pull(BRANCH, fork=True),
])
def test_unrelated_prs_do_not_block_a_proposal(existing):
    github = FakeGitHub(pulls=[existing])
    assert publish(github, action())
    assert github.writes[-1][0] == 'pr'


def test_opens_one_issue_when_blocked():
    blocked = action(new=None, blocker='No other model fits.')
    github = FakeGitHub()
    assert publish(github, blocked)
    [(kind, issue)] = github.writes
    assert kind == 'issue'
    assert 'No other model fits.' in issue['--body']

    github = FakeGitHub(issues=[{'title': issue['--title'], 'url': 'u', 'state': 'OPEN'}])
    assert publish(github, blocked)
    assert github.writes == []


def test_one_failure_does_not_stop_the_others():
    github = FakeGitHub()
    stale = action(old='anthropic/claude-haiku-1')  # dev has moved on since the plan
    assert not publish(github, stale, action(new=None, blocker='x'))
    assert [kind for kind, _ in github.writes] == ['issue']


def test_pr_body_carries_the_warnings():
    assert 'Untested' in bot.pr_body(action())
    assert 'older model' not in bot.pr_body(action())
    body = bot.pr_body(action(out_of_order=True, strict_zdr=False, new_released='2025-06-20',
                              probe=probe(lambda *_: (0.95, None), fail)))
    for expected in ('5 of 8 samples went wrong', 'no usable score', 'no longer cheapest first', 'older model',
                     '2025-06-20', 'Safety Retention', f'OPENROUTER_MODEL_CLAUDE={NEW}'):
        assert expected in body
    assert 'Untested' not in body


# --- command line -------------------------------------------------------------

def test_the_three_steps_hand_over_to_each_other(tmp_path, monkeypatch):
    plan_file, output = tmp_path / 'plan.json', tmp_path / 'output'
    monkeypatch.setenv('GITHUB_OUTPUT', str(output))
    monkeypatch.setattr(bot, 'fetch_list', lambda path: [])
    monkeypatch.setattr(bot, 'build_plan', lambda *_: [action(), action(tier='gemma', new=None, blocker='x')])
    assert bot.main(['plan', str(plan_file)]) == 0
    # The workflow decides which steps to run from these.
    assert output.read_text() == 'actions=2\nreplacements=1\n'
    workflow = (bot.MODELS_PATH.parents[3] / '.github/workflows/update-models.yml').read_text()
    assert 'steps.plan.outputs.actions ' in workflow
    assert 'steps.plan.outputs.replacements ' in workflow

    monkeypatch.setattr(bot, 'probe_model', lambda model_id: [f'probed {model_id}'])
    assert bot.main(['probe', str(plan_file)]) == 0
    seen = []
    monkeypatch.setattr(bot, 'publish', lambda actions: seen.extend(actions) or False)
    assert bot.main(['publish', str(plan_file)]) == 1
    assert [a.get('probe') for a in seen] == [[f'probed {NEW}'], None]
    monkeypatch.setattr(bot, 'publish', lambda actions: True)
    assert bot.main(['publish', str(plan_file)]) == 0
