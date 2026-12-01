"""Archive the audited M1/M3/M4 evidence without replacing historical files."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ('independent_eval_nzn7e2bi', 'independent_eval_k213ocwn',
           'independent_eval_zq4bkbme', 'independent_eval_szr8mgac',
           'm3_acceptance_kl5ki8zq', 'm4_live_h7jo5kpy', 'm4_live_ltwkf9qu')


def main():
    sources = []
    for folder in FOLDERS:
        path = ROOT / 'outputs' / folder
        if not (path / 'results.json').is_file():
            raise ValueError(f'missing cited evidence {folder}')
        sources.extend(p for p in path.rglob('*') if p.is_file() and not p.is_symlink())
    for prefix in ('independent_regrade_', 'reference_audit_'):
        # Include every re-evaluation; never choose only a favourable result.
        sources.extend(p for folder in (ROOT / 'outputs').glob(prefix + '*')
                       for p in folder.rglob('*') if p.is_file() and not p.is_symlink())
    destination = ROOT / 'docs/evidence/reliability-baseline.zip'
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.tmp')
    manifest = []
    try:
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
            for source in sorted(set(sources)):
                source.resolve().relative_to((ROOT / 'outputs').resolve())
                content = source.read_bytes()
                if re.search(rb'(?:oc_sk_|sk-)[A-Za-z0-9_-]{20,}', content):
                    raise ValueError(f'credential pattern in {source.name}')
                name = source.relative_to(ROOT).as_posix()
                archive.writestr(name, content)
                manifest.append({'path': name, 'sha256': hashlib.sha256(content).hexdigest()})
            revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
            archive.writestr('MANIFEST.json', json.dumps({'base_commit': revision,
                'note': 'Source evidence retains its own historical code fingerprints; packaging is not a new experiment.',
                'packaging_source_sha256': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                           for folder in ('agent', 'scripts') for p in (ROOT / folder).rglob('*.py')},
                'files': manifest}, indent=2))
        with zipfile.ZipFile(temporary) as archive:
            assert archive.testzip() is None
            for entry in manifest:
                assert hashlib.sha256(archive.read(entry['path'])).hexdigest() == entry['sha256']
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    print(destination, 'files', len(manifest), 'bytes', destination.stat().st_size)


if __name__ == '__main__':
    main()
