"""Bundle P3 original/diagnostic suites and exact source snapshots with hashes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('suites', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    manifest = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise ValueError('evidence archive already exists; choose a new filename')
    with zipfile.ZipFile(args.output, 'x', zipfile.ZIP_DEFLATED) as archive:
        for suite in args.suites:
            suite.resolve().relative_to((ROOT / 'outputs').resolve())
            for path in sorted(suite.rglob('*')):
                if not path.is_file():
                    continue
                path.resolve().relative_to(suite.resolve())
                content = path.read_bytes()
                if re.search(rb'(?:oc_sk_|sk-)[A-Za-z0-9_-]{20,}', content):
                    raise ValueError('credential pattern detected; archive not suitable for delivery')
                name = suite.name + '/' + path.relative_to(suite).as_posix()
                archive.writestr(name, content)
                manifest.append({'path': name, 'sha256': hashlib.sha256(content).hexdigest()})
        archive.writestr('MANIFEST.json', json.dumps(manifest, indent=2))
    with zipfile.ZipFile(args.output) as archive:
        assert archive.testzip() is None
        assert all(hashlib.sha256(archive.read(e['path'])).hexdigest() == e['sha256'] for e in manifest)
    print(args.output, 'files', len(manifest), 'bytes', args.output.stat().st_size)


if __name__ == '__main__':
    main()
