"""Wait for a specific HF runtime commit, then verify public readiness/auth boundaries."""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import urlencode


def main():
    import httpx2
    from huggingface_hub import HfApi
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--wait-seconds', type=int, default=0)
    args = parser.parse_args()
    receipt = json.loads(args.receipt.read_text())
    expected = receipt['commit']
    if not expected:
        raise SystemExit('Receipt has no confirmed commit; reconcile the live Space before retrying a release')
    deadline = time.monotonic() + args.wait_seconds
    api = HfApi()
    while True:
        info = api.space_info(receipt['space'])
        state = {'repo_commit': info.sha, 'runtime_commit': info.runtime.raw.get('sha'),
                 'stage': info.runtime.stage}
        print(json.dumps(state), flush=True)
        if info.sha != expected:
            raise SystemExit('Space HEAD differs from this release receipt; a concurrent release needs review')
        if state['stage'] in {'BUILD_ERROR', 'RUNTIME_ERROR', 'CONFIG_ERROR'}:
            raise SystemExit('HF failed: ' + state['stage'])
        if state['stage'] == 'RUNNING' and state['runtime_commit'] == expected:
            break
        if time.monotonic() >= deadline:
            raise SystemExit('Expected runtime commit is not running yet')
        time.sleep(min(30, max(0, deadline - time.monotonic())))
    base = 'https://rgt07-cninfo-financial-analyzer.hf.space'
    probes = [('/readyz', 200), ('/stocks?' + urlencode({'q': '茅台'}), 200),
              ('/jobs/unknown', 401), ('/audit/coverage', 401)]
    results = []
    with httpx2.Client(timeout=25) as client:
        for path, wanted in probes:
            response = client.get(base + path)
            assert response.status_code == wanted, f'{path}: expected {wanted}, got {response.status_code}'
            if path == '/readyz':
                assert response.json().get('ready') is True, 'Backend reports not ready'
            if path.startswith('/stocks'):
                assert any(item.get('code') == '600519' and item.get('supported')
                           for item in response.json().get('items', [])), 'CNINFO search result missing'
            results.append({'path': path, 'status': response.status_code})
    print(json.dumps({'commit': expected, 'probes': results, 'passed': True}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
