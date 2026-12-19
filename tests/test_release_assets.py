"""No credentials, network or release writes: exercise the draft gate in memory."""
import hashlib
import runpy
from pathlib import Path

import pytest


check_assets = runpy.run_path(str(Path(__file__).with_name('verify_release_assets.py')))['check_assets']


def sample():
    names = ('x86_64-pc-windows-msvc.zip', 'aarch64-apple-darwin.tar.gz',
             'x86_64-apple-darwin.tar.gz', 'x86_64-unknown-linux-musl.tar.gz')
    files = {}
    for target in names:
        name = 'remy-cc-v2.4.0-' + target
        blob = target.encode()
        files[name] = blob
        files[name + '.sha256'] = f'{hashlib.sha256(blob).hexdigest()}  {name}\r\n'.encode()
    assets = [{'name': n, 'state': 'uploaded', 'size': len(v)} for n, v in files.items()]
    return {'tag_name': 'v2.4.0', 'draft': True, 'prerelease': False, 'assets': assets}, files


def test_complete_draft():
    release, files = sample()
    check_assets(release, 'v2.4.0', True, lambda a: files[a['name']])


@pytest.mark.parametrize('fault', ['missing', 'duplicate', 'empty', 'uploading', 'tag', 'published', 'damaged', 'wrong_name'])
def test_incomplete_or_damaged_draft(fault):
    release, files = sample()
    assets = release['assets']
    if fault == 'missing':
        assets.pop()
    elif fault == 'duplicate':
        assets.append(assets[0])
    elif fault == 'empty':
        assets[0]['size'] = 0
    elif fault == 'uploading':
        assets[0]['state'] = 'starter'
    elif fault == 'tag':
        release['tag_name'] = 'v2.3.2'
    elif fault == 'published':
        release['draft'] = False
    elif fault == 'damaged':
        files[assets[0]['name']] += b'!'
    else:
        files[assets[1]['name']] = files[assets[1]['name']].replace(b'.zip', b'.tar.gz')
    with pytest.raises(ValueError):
        check_assets(release, 'v2.4.0', True, lambda a: files[a['name']])
