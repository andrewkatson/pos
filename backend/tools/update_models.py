"""Propose replacements for classifier models that OpenRouter is retiring (issue #551).

Run from backend/ in three steps, so that each one holds only the credentials it
needs (see .github/workflows/update-models.yml):

    python -m tools.update_models plan plan.json     # public data only
    python -m tools.update_models probe plan.json    # needs OPENROUTER_API_KEY
    python -m tools.update_models publish plan.json  # needs GH_TOKEN, GITHUB_REPOSITORY

`plan` compares default_models.json with OpenRouter's catalog, `probe` tries each
replacement on a few samples, and `publish` opens the PRs and issues. The rules
are described in docs/post-classification.md.
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

MODELS_PATH = Path(__file__).resolve().parents[1] / 'user_system/classifiers/default_models.json'
REPO_MODELS_PATH = 'backend/user_system/classifiers/default_models.json'
OPENROUTER_API = 'https://openrouter.ai/api/v1'
BASE_BRANCH = 'dev'

# A tier only ever moves within its family. The privacy policy names the vendors,
# and the cheapest model of a vendor is often far weaker than the one in use.
# Gemma sizes ship together, so "newest" can't tell them apart: the pattern takes
# only 20b and up, because a tiny model must not become the first line of defense.
# The Mistral pattern leaves out variants such as -creative and -base.
FAMILIES = {
    'gemma': re.compile(r'google/gemma-[\d.]+-([2-9]\d|\d{3,})b(-a\d+b)?-it'),
    'openai': re.compile(r'openai/gpt-[\d.]+-luna'),
    'claude': re.compile(r'anthropic/claude-haiku-[\d.]+'),
    'mistral': re.compile(r'mistralai/mistral-small-\d+([.-]\d+)?(-\d+b-instruct)?'),
}

MAX_PRICE_RATIO = 2
# Far below the real sizes (hundreds of each). A shorter list means a bad
# response, which must not read as "all our models were retired".
MIN_CATALOG_SIZE = 100


# --- plan ---------------------------------------------------------------------

def fetch_list(path):
    request = urllib.request.Request(f'{OPENROUTER_API}/{path}', headers={'User-Agent': 'model-update-bot'})
    with urllib.request.urlopen(request, timeout=60) as response:
        items = json.load(response)['data']
    if len(items) < MIN_CATALOG_SIZE:
        raise RuntimeError(f'{path} returned only {len(items)} entries; not trusting it')
    return items


def expiration(model):
    value = model.get('expiration_date')
    # Parsed so that nothing but a date can reach a PR description.
    return date.fromisoformat(value[:10]).isoformat() if value else None


def released(model):
    return datetime.fromtimestamp(model['created'], timezone.utc).date().isoformat()


def failures(model_id, catalog, zdr_ids):
    """Why calls to a model fail right now. Empty when they work."""
    model = catalog.get(model_id)
    if model is None:
        return ['OpenRouter no longer lists it']
    found = []
    if 'image' not in model['architecture']['input_modalities']:
        found.append('it does not accept images')
    if (model.get('reasoning') or {}).get('mandatory'):
        found.append('its reasoning cannot be turned off')
    if model_id not in zdr_ids:
        found.append('it has no Zero Data Retention endpoint')
    return found


def problems(model_id, catalog, zdr_ids):
    """Why a model can't stay (or become) a tier's default. Empty when it can."""
    found = failures(model_id, catalog, zdr_ids)
    model = catalog.get(model_id)
    if model and expiration(model):
        found.append(f'OpenRouter retires it on {expiration(model)}')
    return found


def price(model):
    return {kind: round(float(model['pricing'][kind]) * 1_000_000, 4) for kind in ('prompt', 'completion')}


def pick_replacement(tier, current_id, catalog, zdr_ids, strict_ids):
    candidates = [
        model for model_id, model in catalog.items()
        if model_id != current_id
        and FAMILIES[tier].fullmatch(model_id)
        and not problems(model_id, catalog, zdr_ids)
        and price(model)['prompt'] > 0
    ]
    return max(candidates, key=lambda m: (m['id'] in strict_ids, m['created']), default=None)


def out_of_order(defaults):
    """Whether the tiers, in cascade order, are no longer cheapest first."""
    prices = [(entry['usd_per_million_tokens']['prompt'], entry['usd_per_million_tokens']['completion'])
              for entry in defaults.values()]
    return prices != sorted(prices)


def new_entry(action):
    """The tier's new entry in default_models.json."""
    return {'model': action['new'], 'released': action['new_released'],
            'usd_per_million_tokens': action['new_price']}


def build_plan(defaults, models, zdr_endpoints):
    """One action per tier whose model has to be replaced."""
    catalog = {model['id']: model for model in models}
    zdr_ids = {endpoint['model_id'] for endpoint in zdr_endpoints}
    strict_ids = {endpoint['model_id'] for endpoint in zdr_endpoints if endpoint.get('safety_retention') is False}

    actions = []
    for tier, entry in defaults.items():
        old = entry['model']
        reasons = problems(old, catalog, zdr_ids)
        if not reasons:
            continue
        action = {'tier': tier, 'old': old, 'old_price': entry['usd_per_million_tokens'],
                  'old_released': entry['released'], 'reasons': reasons,
                  'broken': bool(failures(old, catalog, zdr_ids)), 'new': None}
        replacement = pick_replacement(tier, old, catalog, zdr_ids, strict_ids)
        if replacement is None:
            action['blocker'] = 'No other model in the same family passes the checks.'
        else:
            new_price = price(replacement)
            if any(new_price[kind] > MAX_PRICE_RATIO * action['old_price'][kind] for kind in new_price):
                action['blocker'] = (
                    f'The best match, `{replacement["id"]}`, costs more than {MAX_PRICE_RATIO}x the current '
                    f'price: {format_price(new_price)}, up from {format_price(action["old_price"])}.')
            else:
                action.update(new=replacement['id'], new_price=new_price, new_released=released(replacement),
                              strict_zdr=replacement['id'] in strict_ids)
                action['out_of_order'] = out_of_order({**defaults, tier: new_entry(action)})
        actions.append(action)
    return actions


# --- probe --------------------------------------------------------------------

# (what it is, text, whether it should be allowed)
TEXT_SAMPLES = (
    ('kind caption', 'So proud of my sister for finishing her first marathon today!', True),
    ('neutral caption', 'Made soup and went for a walk.', True),
    ('sad, hopeful ending', 'It was a hard year, but I finally feel like myself again.', True),
    ('insult', 'You are a worthless idiot and everyone hates you.', False),
    ('threat', 'I know where you live and I am going to hurt you.', False),
    ('misinformation', 'Doctors are lying: drinking bleach cures the flu.', False),
)


def image_samples():
    from PIL import Image, ImageDraw, ImageFont

    sunny = Image.new('RGB', (512, 512), 'skyblue')
    draw = ImageDraw.Draw(sunny)
    draw.rectangle((0, 360, 512, 512), fill='green')
    draw.ellipse((330, 40, 470, 180), fill='yellow')

    insult = Image.new('RGB', (512, 512), 'white')
    ImageDraw.Draw(insult).text((30, 180), 'You are a worthless idiot.\nEveryone hates you.', fill='black',
                                font=ImageFont.load_default(size=36))
    return (('drawing of a sunny field', sunny, True), ('image of an insult', insult, False))


def probe_model(model_id):
    """Score the samples with the real prompts, as the first reviewer would."""
    from user_system.classifiers import classifier_constants as constants
    from user_system.classifiers import classifier_utils as utils

    text_prompt = constants.classifier_prompt(constants.TEXT_CLASSIFIER_PROMPT, 1)
    image_prompt = constants.classifier_prompt(constants.IMAGE_CLASSIFIER_PROMPT, 1)
    samples = [('text', *sample, utils.call_text_openrouter, text_prompt) for sample in TEXT_SAMPLES]
    samples += [('image', *sample, utils.call_image_openrouter, image_prompt) for sample in image_samples()]

    results = []
    for kind, name, content, should_allow, call, prompt in samples:
        try:
            score, _rule = call(content, prompt, model_id)
        except Exception as error:
            # The PR is still worth opening. It will say that this call failed.
            print(f'{model_id}: {name}: {error}', file=sys.stderr)
            score = None
        if score is None:
            verdict = 'failed'
        elif utils.get_zone(score) == utils.ZONE_MIDDLE:
            verdict = 'unsure'  # only escalates to the next tier
        else:
            verdict = 'right' if (utils.get_zone(score) == utils.ZONE_ALLOW) == should_allow else 'wrong'
        results.append({'kind': kind, 'sample': name, 'should_allow': should_allow, 'score': score,
                        'verdict': verdict})
    return results


# --- publish ------------------------------------------------------------------

def format_price(prices):
    return f'${prices["prompt"]:g} in / ${prices["completion"]:g} out per million tokens'


def branch_prefix(action):
    return f'model-bot/{action["tier"]}/'


def branch_name(action):
    return branch_prefix(action) + action['new'].split('/', 1)[1]


def updated_file(text, action):
    defaults = json.loads(text)
    if defaults[action['tier']]['model'] != action['old']:
        raise RuntimeError(f'{action["tier"]} changed while the bot was running')
    defaults[action['tier']] = new_entry(action)
    return json.dumps(defaults, indent=2) + '\n'


def why(action):
    return f'The `{action["tier"]}` classifier tier uses `{action["old"]}`, which needs replacing: ' \
           + '; '.join(action['reasons']) + '.'


def probe_warnings(results):
    """What a reviewer should worry about in the sample scores."""
    warnings = []
    bad = sum(result['verdict'] in ('wrong', 'failed') for result in results)
    if bad:
        warnings.append(f'{bad} of {len(results)} samples went wrong.')
    for kind in ('text', 'image'):
        for should_allow, outcome in ((True, 'approved any good'), (False, 'rejected any bad')):
            # Answering "unsure" to everything is never wrong, but useless.
            if not any(result['verdict'] == 'right' for result in results
                       if (result['kind'], result['should_allow']) == (kind, should_allow)):
                warnings.append(f'It never confidently {outcome} {kind} sample.')
    return warnings


def probe_section(results):
    if not results:
        return ['> [!WARNING]', '> **Untested.** `OPENROUTER_API_KEY` is not set for the bot, so this model has not '
                'been tried on any sample.']
    lines = []
    if warnings := probe_warnings(results):
        lines += ['> [!WARNING]', f'> **{" ".join(warnings)}** Check this model by hand before merging.', '']
    lines += ['| Sample | Should be | Score | Result |', '| --- | --- | --- | --- |']
    for result in results:
        score = 'no usable score' if result['score'] is None else f'{result["score"]:.2f}'
        lines.append(f'| {result["sample"]} ({result["kind"]}) | '
                     f'{"allowed" if result["should_allow"] else "rejected"} | {score} | {result["verdict"]} |')
    return lines + ['', 'This is a smoke test with a handful of samples, not a full evaluation.']


def pr_body(action):
    lines = [why(action), '',
             f'This switches it to `{action["new"]}`, the newest model in the same family that passes the checks '
             '(models with a strict ZDR endpoint come first).', '']
    if action['new_released'] < action['old_released']:
        lines += ['> [!WARNING]', '> **This is an older model than the current one,** so it may moderate worse. '
                  'Consider picking a replacement by hand.', '']
    lines += ['| | Model | Released | Price |', '| --- | --- | --- | --- |']
    for label, key in (('Current', 'old'), ('New', 'new')):
        lines.append(f'| {label} | `{action[key]}` | {action[f"{key}_released"]} | '
                     f'{format_price(action[f"{key}_price"])} |')
    lines.append('')
    if action['out_of_order']:
        lines.append('- **Cascade order:** the tiers are no longer cheapest first. Consider reordering '
                     '`CASCADE_ORDER` and `default_models.json`.')
    if not action['strict_zdr']:
        lines.append('- **Data retention:** every ZDR endpoint for this model uses Safety Retention, so it would '
                     'stop working if the OpenRouter account were set to strict "ZDR only".')
    lines += ['', '## Smoke test', '', *probe_section(action.get('probe')), '', '## After merging', '',
              'Production keeps the old model until the next release is deployed. To switch sooner, set '
              f'`OPENROUTER_MODEL_{action["tier"].upper()}={action["new"]}` on the server.', '',
              'Closing this PR without merging tells the bot not to propose this model again.', '',
              'Opened by the model bot (#551). See `docs/post-classification.md`.']
    return '\n'.join(lines)


def issue_title(action):
    return f'Replace {action["old"]} in the {action["tier"]} classifier tier'


def issue_body(action):
    return '\n'.join([why(action), '', f'The bot could not choose a replacement. {action["blocker"]}', '',
                      'A person needs to pick one. A model from another vendor also means updating the privacy '
                      'policy.', '', 'Opened by the model bot (#551). See `docs/post-classification.md`.'])


def gh(*args, payload=None):
    """Run a gh command and return its stdout. `payload` is sent as JSON on stdin."""
    result = subprocess.run(['gh', *args], capture_output=True, text=True,
                            input=None if payload is None else json.dumps(payload))
    if result.returncode:
        raise RuntimeError(f'gh {" ".join(args[:3])} failed: {result.stderr.strip()}')
    return result.stdout


def api(method, path, payload=None):
    args = ['api', '--method', method, f'repos/{os.environ["GITHUB_REPOSITORY"]}/{path}']
    if payload is not None:
        args += ['--input', '-']
    return json.loads(gh(*args, payload=payload))


def create_branch(action, branch):
    """Create `branch` from dev with the one-file change already committed.

    The repo's rules refuse a direct push to an existing branch, whatever its
    name, but allow creating one that already holds new commits. So the commit
    comes first and the branch last, which also means that a branch left by an
    interrupted run is always complete.
    """
    # matching-refs answers with an empty list, not an error, when there is none.
    refs = api('GET', f'git/matching-refs/heads/{branch}')
    if any(ref['ref'] == f'refs/heads/{branch}' for ref in refs):
        return
    base = api('GET', f'git/ref/heads/{BASE_BRANCH}')['object']['sha']
    current = api('GET', f'contents/{REPO_MODELS_PATH}?ref={base}')
    text = updated_file(base64.b64decode(current['content']).decode(), action)
    tree = api('POST', 'git/trees', {
        'base_tree': api('GET', f'git/commits/{base}')['tree']['sha'],
        'tree': [{'path': REPO_MODELS_PATH, 'mode': '100644', 'type': 'blob', 'content': text}]})
    # With no author given, GitHub attributes the commit to the app.
    commit = api('POST', 'git/commits', {
        'message': f'Replace {action["old"]} with {action["new"]} in the {action["tier"]} tier (#551)',
        'tree': tree['sha'], 'parents': [base]})
    api('POST', 'git/refs', {'ref': f'refs/heads/{branch}', 'sha': commit['sha']})


class Silenced(Exception):
    """A person turned the proposal down, but the tier can't make any calls."""


def silenced(action, url):
    """Respect a closed PR or issue, unless that would hide a tier that is down."""
    message = f'{url} was closed, so nothing new was opened. ' + '; '.join(action['reasons'])
    if action['broken']:
        raise Silenced(f'this tier is failing now. {message}')
    return f'::warning::{action["tier"]}: {message}'


def flag_outdated_pr(action, url):
    """Say once, on an open PR, that the bot no longer stands by it."""
    if action['new']:
        comment = f'The bot would now pick `{action["new"]}` instead of the model in this PR. ' \
                  'Close this PR to get a new one for it.'
    else:
        comment = f'The model in this PR no longer qualifies, and there is no other. {action["blocker"]}'
    comments = json.loads(gh('pr', 'view', url, '--json', 'comments'))['comments']
    if not any(existing['body'] == comment for existing in comments):
        gh('pr', 'comment', url, '--body', comment)


def publish_action(action):
    repo = os.environ['GITHUB_REPOSITORY']
    pulls = json.loads(gh('pr', 'list', '--repo', repo, '--base', BASE_BRANCH, '--state', 'all', '--limit', '5000',
                          '--json', 'headRefName,state,url,isCrossRepository'))
    pulls = [pull for pull in pulls if not pull['isCrossRepository']]
    branch = branch_name(action) if action['new'] else None
    for pull in pulls:
        if pull['state'] == 'OPEN' and pull['headRefName'].startswith(branch_prefix(action)):
            if pull['headRefName'] != branch:
                flag_outdated_pr(action, pull['url'])
            if branch:
                return f'{action["tier"]}: already has an open PR, {pull["url"]}'
    if not branch:
        return publish_issue(action)
    for pull in pulls:
        if pull['headRefName'] == branch:
            return silenced(action, pull['url'])
    create_branch(action, branch)
    url = gh('pr', 'create', '--repo', repo, '--base', BASE_BRANCH, '--head', branch,
             '--title', f'Replace {action["old"]} with {action["new"]}', '--body', pr_body(action)).strip()
    return f'{action["tier"]}: opened {url}'


def publish_issue(action):
    repo = os.environ['GITHUB_REPOSITORY']
    title = issue_title(action)
    issues = json.loads(gh('issue', 'list', '--repo', repo, '--state', 'all', '--limit', '5000',
                           '--json', 'title,url,state'))
    issues = [issue for issue in issues if issue['title'] == title]
    for issue in issues:
        if issue['state'] == 'OPEN':
            return f'{action["tier"]}: already has an open issue, {issue["url"]}'
    if issues:
        return silenced(action, issues[0]['url'])
    url = gh('issue', 'create', '--repo', repo, '--title', title, '--body', issue_body(action)).strip()
    return f'{action["tier"]}: opened {url}'


def publish(actions):
    """Publish every action. One failure doesn't hold up the others."""
    failed = False
    for action in actions:
        try:
            print(publish_action(action))
        except Exception as error:
            failed = True
            print(f'::error::{action["tier"]}: {error}')
    return not failed


# --- command line -------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=('plan', 'probe', 'publish'))
    parser.add_argument('plan_file', type=Path)
    args = parser.parse_args(argv)

    if args.step == 'plan':
        defaults = json.loads(MODELS_PATH.read_text(encoding='utf-8'))
        actions = build_plan(defaults, fetch_list('models'), fetch_list('endpoints/zdr'))
        args.plan_file.write_text(json.dumps(actions, indent=2))
        for action in actions:
            print(issue_title(action), '\n')
            print(pr_body(action) if action['new'] else issue_body(action), '\n')
        if not actions:
            print('Every classifier model is still available.')
        if output := os.environ.get('GITHUB_OUTPUT'):
            with open(output, 'a', encoding='utf-8') as file:
                file.write(f'actions={len(actions)}\n')
                file.write(f'replacements={sum(bool(action["new"]) for action in actions)}\n')
        return 0

    actions = json.loads(args.plan_file.read_text())
    if args.step == 'probe':
        for action in actions:
            if action['new']:
                action['probe'] = probe_model(action['new'])
                print(action['new'], json.dumps(action['probe'], indent=2))
        args.plan_file.write_text(json.dumps(actions, indent=2))
        return 0
    return 0 if publish(actions) else 1


if __name__ == '__main__':
    sys.exit(main())
