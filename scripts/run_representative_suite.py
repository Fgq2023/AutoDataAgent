"""Explicit P3 live experiment: two repeats of eight frozen synthetic workflows."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.representative_suite import prepare, grade_outputs, digest
from scripts.run_independent_suite import CountedClient, StrictPlanner, RequestBudgetExceeded
from scripts.independent_grader import GradingReferenceError
from agent.core.config import AgentConfig
from agent.core.task_spec import TaskSpec
from agent.core.orchestrator import Orchestrator
from agent.planning.replanner import FeedbackReplanner
from agent.state.manager import StateManager
from agent.tools import REGISTRY


class RecordingClient(CountedClient):
    def complete(self, system, user, **kwargs):
        record = {'system': system, 'user': json.loads(user)}
        number = len(list(self.folder.glob('model_call_*.json'))) + 1
        try:
            raw = super().complete(system, user, **kwargs)
            record['response'] = raw
            return raw
        except BaseException as exc:
            record['error'] = f'{type(exc).__name__}: {exc}'
            raise
        finally:
            record['metadata'] = self.last_call
            content = json.dumps(record, ensure_ascii=False, indent=2).replace(self.api_key, '[REDACTED]')
            (self.folder / f'model_call_{number}.json').write_text(content, encoding='utf8')


class EvaluationIntegrityError(GradingReferenceError):
    """Frozen experiment inputs changed; stop without assigning model error."""


def validate_frozen(base, manifest, manifest_hash=None):
    try:
        if manifest_hash and digest(base / 'manifest.json') != manifest_hash:
            raise ValueError('frozen manifest changed')
        for relative, expected in manifest['files_sha256'].items():
            path = (base / relative).resolve()
            path.relative_to(base.resolve())
            if digest(path) != expected:
                raise ValueError(f'frozen suite changed: {relative}')
    except (OSError, ValueError) as exc:
        raise EvaluationIntegrityError(str(exc)) from exc


def validate_history(base, manifest_hash):
    prior = []
    for file in base.glob('batch_*/results.json'):
        batch = json.loads(file.read_text(encoding='utf8'))
        if batch['suite_manifest_sha256'] != manifest_hash:
            raise EvaluationIntegrityError('continuation manifest differs from prior batch')
        prior.extend(batch['results'])
    return prior


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--suite', type=Path)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--limit', type=int, default=16)
    parser.add_argument('--batch-requests', type=int, default=24)
    args = parser.parse_args()
    if args.offset < 0 or args.limit < 1 or not 1 <= args.batch_requests <= 24:
        parser.error('require offset>=0, limit>0, and batch requests 1..24')
    (ROOT / 'outputs').mkdir(exist_ok=True)
    base = args.suite.resolve() if args.suite else Path(tempfile.mkdtemp(prefix='representative_', dir=ROOT / 'outputs'))
    if not (base / 'manifest.json').exists():
        prepare(base)
    manifest = json.loads((base / 'manifest.json').read_text(encoding='utf8'))
    manifest_hash = digest(base / 'manifest.json')
    validate_frozen(base, manifest, manifest_hash)
    if args.prepare_only:
        print(base)
        return 0
    client = RecordingClient(args.batch_requests)
    if not client.is_live:
        parser.error('configure live model environment; mock fallback is forbidden')
    image = subprocess.check_output(['docker', 'image', 'inspect', 'autodataagent-sandbox:local',
                                     '--format', '{{.Id}}'], text=True, timeout=15).strip()
    attempts = [(case, repeat) for repeat in (1, 2) for case in manifest['cases']]
    if args.offset >= len(attempts):
        parser.error('offset outside frozen attempts')
    prior = validate_history(base, manifest_hash)
    selected = attempts[args.offset:args.offset + args.limit]
    if any(r['attempt_index'] in range(args.offset, args.offset + len(selected)) for r in prior):
        parser.error('selected attempts already exist; use the saved next_offset')
    output = Path(tempfile.mkdtemp(prefix='batch_', dir=base))
    source_hashes = {p.relative_to(ROOT).as_posix(): digest(p) for folder in ('agent', 'scripts')
                     for p in (ROOT / folder).rglob('*.py')}
    rows = []
    stop_reason = None
    for index, (case, repeat) in enumerate(selected, start=args.offset):
        if client.total >= client.batch_limit:
            stop_reason = 'batch_request_limit'
            break
        folder = output / f"{case['case_id']}_r{repeat}"
        folder.mkdir()
        client.folder = folder
        client.calls = []
        client.session_id = uuid.uuid4().hex
        item = {'attempt_index': index, 'case_id': case['case_id'], 'repeat': repeat,
                'category': case['category'], 'answer_correct': False}
        try:
            validate_frozen(base, manifest, manifest_hash)
            config = AgentConfig(data_root=str(base / 'inputs' / case['case_id']),
                                 outputs_root=str(folder), mode='llm', sandbox_backend='docker')
            summary = Orchestrator(StrictPlanner(client), FeedbackReplanner(client), REGISTRY,
                                   StateManager.new_run, config).run(TaskSpec(**case['spec']))
            item['summary'] = summary.to_dict()
            validate_frozen(base, manifest, manifest_hash)
            grade = grade_outputs(case, item['summary'], base)
            item['grade'] = grade
            item['answer_correct'] = grade['passed']
            if not grade['passed']:
                item['failure_stage'] = 'answer_or_report'
                if summary.status != 'finished':
                    events = json.loads(Path(summary.trace_path).read_text(encoding='utf8'))
                    errors = [e['payload']['classification'] for e in events if e['event'] == 'step_attempt_failed']
                    item['failure_stage'] = errors[-1] if errors else 'run_stopped'
        except KeyboardInterrupt:
            item['failure_stage'] = 'cancelled'
            stop_reason = 'cancelled'
        except GradingReferenceError as exc:
            item.update(failure_stage='evaluation_error', error=str(exc))
            stop_reason = 'evaluation_error'
        except RequestBudgetExceeded as exc:
            item.update(failure_stage='request_budget', error=str(exc))
        except Exception as exc:
            item.update(failure_stage=getattr(exc, 'evaluation_stage', 'model_or_runtime'),
                        error=f'{type(exc).__name__}: {exc}'.replace(client.api_key, '[REDACTED]'))
            if hasattr(exc, 'run_dir'):
                item['failed_run_dir'] = exc.run_dir
        if client.provider_stop:
            item['failure_stage'] = stop_reason = client.provider_stop
        item['model_requests'] = len(client.calls)
        rows.append(item)
        next_offset = index + 1 if index + 1 < 16 else None
        if not stop_reason and client.total >= client.batch_limit and next_offset is not None:
            stop_reason = 'batch_request_limit'
        payload = {'regime': 'user_confirmed_spec', 'data_origin': manifest['origin'],
                   'model': client.model, 'endpoint': client.base_url, 'sandbox_image': image,
                   'suite_manifest_sha256': manifest_hash, 'source_sha256': source_hashes,
                   'batch_requests_used': client.total, 'batch_request_limit': client.batch_limit,
                   'next_offset': next_offset, 'stop_reason': stop_reason, 'results': rows,
                   'metrics': {'attempts': len(rows), 'correct': sum(r['answer_correct'] for r in rows),
                               'wrong_accepts': sum(r.get('summary', {}).get('status') == 'finished'
                                   and not r['answer_correct'] and r.get('failure_stage') != 'evaluation_error' for r in rows)}}
        (output / 'results.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf8')
        print(case['case_id'], repeat, item['answer_correct'], item.get('failure_stage', '-'),
              'requests', item['model_requests'], flush=True)
        if stop_reason:
            break
    print(output, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
