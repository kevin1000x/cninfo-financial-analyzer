import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import prepare_hf_release as prepare
import publish_hf_release as publish
import check_pages_target as pages


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


class ReleaseToolsTest(unittest.TestCase):
    def test_existing_pages_target_rejects_old_auto_builds_and_wrong_domain(self):
        project = {'name': pages.PROJECT, 'production_branch': 'main', 'domains': [pages.DOMAIN], 'source': {'config': {
            'production_deployments_enabled': False, 'preview_deployment_setting': 'none'}}}
        self.assertEqual(pages.validate_project(project)['old_git_production_builds'], 'disabled')
        bad = copy.deepcopy(project)
        bad['source']['config']['production_deployments_enabled'] = True
        with self.assertRaises(ValueError): pages.validate_project(bad)
        bad = copy.deepcopy(project)
        bad['domains'] = ['other.example.com']
        with self.assertRaises(ValueError): pages.validate_project(bad)

    def test_release_snapshot_is_reproducible_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'source'
            source.mkdir()
            git(source, 'init', '-q')
            for name in ('Dockerfile', '.dockerignore', 'LICENSE', 'src/main.py'):
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('public runtime\n')
            (source / 'release-lock.json').write_text(json.dumps({
                'finaudit': {'commit': 'a' * 40}, 'frontend_base': 'b' * 40}))
            git(source, 'add', '.')
            git(source, '-c', 'user.name=Release Test', '-c', 'user.email=test@example.com',
                'commit', '-qm', 'public fixture')
            readme = SCRIPTS.parent / 'runtime/hf-space.README.md'
            names = sorted(['Dockerfile', '.dockerignore', 'LICENSE', 'src/main.py', 'release-lock.json'])
            with patch.object(prepare, 'docker_sources', return_value=prepare.COPY_CONTRACT), \
                    patch.object(prepare, 'verify_finaudit'), patch.object(prepare, 'select_files', return_value=names):
                first = prepare.prepare(source, base / 'stage-a', readme, base / 'manifest-a.json')
                second = prepare.prepare(source, source / 'build/stage-b', readme, base / 'manifest-b.json')
                self.assertEqual(first['files'], second['files'])
                prepare.validate(base / 'stage-a', base / 'manifest-a.json', source)
                release = json.loads((base / 'stage-a/release.json').read_text())
                self.assertEqual(release['source_commit'], git(source, 'rev-parse', 'HEAD'))
                (base / 'stage-a/src/main.py').write_text('tampered')
                with self.assertRaisesRegex(ValueError, 'file changed'):
                    prepare.validate(base / 'stage-a', base / 'manifest-a.json', source)
                (source / 'src/main.py').write_text('uncommitted user change')
                with self.assertRaisesRegex(ValueError, 'Commit tracked'):
                    prepare.prepare(source, base / 'never-created', readme, base / 'never.json')
                self.assertFalse((base / 'never-created').exists())

    def test_known_secret_shape_stops_stage_without_printing_value(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            fake = 'hf_' + 'x' * 30
            (path / 'settings.py').write_text(fake)
            findings = prepare.scan(path)
            self.assertTrue(findings)
            self.assertNotIn(fake, json.dumps(findings))

    def test_publish_rejects_changed_plan_before_mutation(self):
        api = unittest.mock.Mock()
        with patch.object(publish, 'plan_release', return_value={'parent_commit': 'new'}):
            with self.assertRaisesRegex(ValueError, 'changed since'):
                publish.apply_release(api, Path('.'), {}, {'parent_commit': 'old'}, Path('unused'), dict)
        api.create_commit.assert_not_called()

    def test_publish_pins_parent_and_only_uploads_manifest_bytes(self):
        api = unittest.mock.Mock()
        api.create_commit.return_value.oid = 'd' * 40
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            data = b'public runtime'
            (stage / 'source.py').write_bytes(data)
            manifest = {'source_git_head': 'b' * 40, 'release_lock': {'finaudit': {'commit': 'a' * 40}},
                        'files': {'source.py': {'sha256': hashlib.sha256(data).hexdigest()}}}
            plan = {'parent_commit': 'c' * 40}
            with patch.object(publish, 'plan_release', return_value=plan):
                result = publish.apply_release(api, stage, manifest, plan, stage / 'receipt', dict)
            args = api.create_commit.call_args.kwargs
            self.assertEqual(args['parent_commit'], 'c' * 40)
            self.assertEqual(args['operations'], [{'path_in_repo': 'source.py', 'path_or_fileobj': data}])
            self.assertEqual(result['commit'], 'd' * 40)
            api.add_space_secret.assert_not_called()
            api.add_space_variable.assert_not_called()


if __name__ == '__main__':
    unittest.main()
