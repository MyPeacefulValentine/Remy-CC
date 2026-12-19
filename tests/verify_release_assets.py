"""Read-only gate for a GitHub Release. Never extract or run downloaded files."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


TARGETS = {
    'x86_64-pc-windows-msvc': 'zip',
    'x86_64-unknown-linux-musl': 'tar.gz',
    'aarch64-apple-darwin': 'tar.gz',
    'x86_64-apple-darwin': 'tar.gz',
}


def check_assets(release, tag, draft, download):
    if release['tag_name'] != tag or release['draft'] is not draft or release['prerelease']:
        raise ValueError('Unexpected release identity or publication state')
    packages = [f'remy-cc-{tag}-{target}.{ext}' for target, ext in TARGETS.items()]
    wanted = set(packages) | {f'{p}.sha256' for p in packages}
    assets = {a['name']: a for a in release['assets']}
    if len(release['assets']) != len(wanted) or set(assets) != wanted:
        raise ValueError(f'Expected exactly four packages and four checksums: {sorted(assets)}')
    for item in assets.values():
        if item['state'] != 'uploaded' or item['size'] <= 0:
            raise ValueError(f"Incomplete asset: {item['name']}")
    for name in packages:
        payload = download(assets[name])
        checksum = download(assets[name + '.sha256'])
        digest = hashlib.sha256(payload).hexdigest()
        if checksum.decode('ascii').split() != [digest, name]:
            raise ValueError(f'Checksum mismatch: {name}')
        print(f'{digest}  {name}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--id', type=int, required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--draft', action='store_true')
    args = parser.parse_args()
    api = f'repos/{args.repo}/releases'

    def metadata():
        return json.loads(subprocess.check_output(['gh', 'api', f'{api}/{args.id}'], timeout=60))

    def download(item):
        with tempfile.TemporaryDirectory(prefix='remy_asset_') as scratch:
            path = Path(scratch) / 'asset'
            with path.open('xb') as out:
                subprocess.run(['gh', 'api', '-H', 'Accept: application/octet-stream',
                                f"{api}/assets/{int(item['id'])}"], stdout=out, check=True, timeout=180)
            data = path.read_bytes()
            if len(data) != item['size']:
                raise ValueError(f"Unexpected size: {item['name']}")
            if item.get('digest') and item['digest'] != 'sha256:' + hashlib.sha256(data).hexdigest():
                raise ValueError(f"Unexpected digest: {item['name']}")
            return data

    release = metadata()
    check_assets(release, args.tag, args.draft, download)
    after = metadata()
    if any(release[k] != after[k] for k in ('draft', 'tag_name', 'prerelease', 'body')):
        raise ValueError('Release changed during verification')
    if {a['id'] for a in after['assets']} != {a['id'] for a in release['assets']}:
        raise ValueError('Asset set changed during verification')


if __name__ == '__main__':
    main()
