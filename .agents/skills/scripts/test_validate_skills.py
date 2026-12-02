"""Focused tests for the encoding handling in validate_skills.py.

Run from the workspace root:
    python -m pytest .agents/skills/scripts/test_validate_skills.py
"""

import builtins
import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPT_PATH = os.path.join(SCRIPTS_DIR, 'validate_skills.py')

_spec = importlib.util.spec_from_file_location('validate_skills', SCRIPT_PATH)
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)

SKILL_TEMPLATE = (
    "---\n"
    "name: {name}\n"
    "description: {description}\n"
    "languages: JavaScript\n"
    "category: unit-testing\n"
    "license: MIT\n"
    "metadata:\n"
    "  author: TestMu AI\n"
    "  version: 1.0.0\n"
    "---\n"
    "\n"
    "# {title}\n"
    "\n"
    "{body}\n"
    "\n"
    "See reference/playbook.md for debugging steps.\n"
)

SAMPLES = {
    'ascii': ('Generates plain unit tests.', 'Plain ASCII body text.'),
    'vietnamese': ('Tạo kiểm thử tự động cho ứng dụng web.', 'Hỗ trợ tiếng Việt: kiểm tra, báo cáo.'),
    'japanese': ('ブラウザ自動化のテストを生成します。', '日本語の説明と手順。'),
}


@pytest.fixture
def skills_root(tmp_path, monkeypatch):
    """Point the validator at an empty temporary repository with fresh result lists."""
    monkeypatch.setattr(validator, 'REPO_ROOT', str(tmp_path))
    monkeypatch.setattr(validator, 'errors', [])
    monkeypatch.setattr(validator, 'warnings', [])
    monkeypatch.setattr(validator, 'skills_found', 0)
    return tmp_path


def skill_text(sample):
    description, body = SAMPLES[sample]
    return SKILL_TEMPLATE.format(name=f'{sample}-skill', description=description, title=sample, body=body)


def write_skill(root, name, skill_bytes):
    skill_dir = root / name
    (skill_dir / 'reference').mkdir(parents=True, exist_ok=True)
    (skill_dir / 'SKILL.md').write_bytes(skill_bytes)
    return skill_dir


@pytest.mark.parametrize('sample', sorted(SAMPLES))
def test_utf8_skill_validates_without_errors(skills_root, sample):
    text = skill_text(sample)
    skill_dir = write_skill(skills_root, f'{sample}-skill', text.encode('utf-8'))
    (skill_dir / 'reference' / 'playbook.md').write_bytes(
        f"# Debugging\n{SAMPLES[sample][1]}\n".encode('utf-8'))

    validator.validate_skill(f'{sample}-skill')

    assert validator.skills_found == 1
    assert validator.errors == []
    assert validator.read_utf8_text(str(skill_dir / 'SKILL.md')) == text


def test_reads_do_not_depend_on_default_locale(skills_root, monkeypatch):
    real_open = builtins.open

    def cp1252_default_open(file, mode='r', *args, encoding=None, **kwargs):
        # Simulate a Windows machine whose locale default is cp1252.
        if 'b' not in mode and encoding is None:
            encoding = 'cp1252'
        return real_open(file, mode, *args, encoding=encoding, **kwargs)

    monkeypatch.setattr(validator, 'open', cp1252_default_open, raising=False)

    for sample in ('vietnamese', 'japanese'):
        text = skill_text(sample)
        skill_dir = write_skill(skills_root, f'{sample}-skill', text.encode('utf-8'))
        path = str(skill_dir / 'SKILL.md')

        # Sanity check: the simulated default must not yield this text (it either
        # mis-decodes or fails outright), so the test really exercises the UTF-8 path.
        try:
            misdecoded = real_open(path, encoding='cp1252').read()
        except UnicodeDecodeError:
            misdecoded = None
        assert misdecoded != text

        assert validator.read_utf8_text(path) == text
        validator.validate_skill(f'{sample}-skill')

    assert validator.errors == []


def test_cli_passes_without_utf8_mode_or_pythonutf8(tmp_path):
    scripts_dir = tmp_path / '.agents' / 'skills' / 'scripts'
    scripts_dir.mkdir(parents=True)
    shutil.copy(SCRIPT_PATH, scripts_dir / 'validate_skills.py')
    for sample in sorted(SAMPLES):
        write_skill(tmp_path / '.agents' / 'skills', f'{sample}-skill', skill_text(sample).encode('utf-8'))

    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONUTF8', 'PYTHONIOENCODING')}
    result = subprocess.run(
        [sys.executable, '-X', 'utf8=0', str(scripts_dir / 'validate_skills.py')],
        env=env, capture_output=True,
    )

    assert result.returncode == 0, result.stdout.decode('ascii', 'backslashreplace') + result.stderr.decode('ascii', 'backslashreplace')
    assert b'PASS: All skills pass validation!' in result.stdout


def test_utf8_bom_is_accepted(skills_root):
    path = skills_root / 'bom.md'
    path.write_bytes(b'\xef\xbb\xbf# Title\n')

    assert validator.read_utf8_text(str(path)) == '# Title\n'
    assert validator.errors == []


INVALID_UTF8 = b"---\nname: broken\ndescription: caf\xe9 \xff\n---\n"


def test_invalid_utf8_skill_md_reports_path(skills_root):
    write_skill(skills_root, 'broken-skill', INVALID_UTF8)

    validator.validate_skill('broken-skill')

    assert len(validator.errors) == 1
    message = validator.errors[0]
    assert os.path.join('broken-skill', 'SKILL.md') in message
    assert 'not valid UTF-8' in message
    assert 'caf' not in message  # file content is never echoed


def test_invalid_utf8_playbook_reports_path(skills_root):
    skill_dir = write_skill(skills_root, 'broken-playbook-skill', skill_text('ascii').encode('utf-8'))
    (skill_dir / 'reference' / 'playbook.md').write_bytes(b"# Debugging\n\xff\xfe\n")

    validator.validate_skill('broken-playbook-skill')

    assert len(validator.errors) == 1
    message = validator.errors[0]
    assert os.path.join('broken-playbook-skill', 'reference', 'playbook.md') in message
    assert 'not valid UTF-8' in message


def test_invalid_utf8_skills_index_reports_path(skills_root):
    (skills_root / 'skills_index.json').write_bytes(b'{"skills": [\xff]}')

    validator.validate_skills_index()

    assert len(validator.errors) == 1
    assert 'skills_index.json' in validator.errors[0]
    assert 'not valid UTF-8' in validator.errors[0]
