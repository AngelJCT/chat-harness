"""Synthetic guest setup/cleanup; all operating-system commands are stand-ins."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools/preview_cpu"
sys.path.insert(0, str(TOOL))
try:
    prepare = importlib.import_module("prepare")
    setup = importlib.import_module("setup_stage")
    resources = importlib.import_module("resources")
finally:
    sys.path.remove(str(TOOL))


def guest_fixture(root, name, *, fail="", lean=False, filesystem="ext4", fault=""):
    bins = root / "bin"
    bins.mkdir()
    console = root / "console"
    console.touch()
    opt = root / "opt"
    opt.mkdir()
    seed = root / "seed"
    seed.mkdir()
    (seed / "mode.txt").write_text("experiment")
    (seed / "guest.py").write_text("raise SystemExit(0)\n")
    network = root / "net"
    network.mkdir()
    (network / "lo").mkdir()
    calls = root / "calls.jsonl"
    stub = f'''#!{sys.executable}
import os,sys,json,pathlib,subprocess,shutil
import time
name=pathlib.Path(sys.argv[0]).name
args=sys.argv[1:]
with open(os.environ['CALLS'],'a') as f: f.write(json.dumps({{'name':name,'args':args,'tmpdir':os.environ.get('TMPDIR')}})+'\\n')
if name==os.environ.get('FAIL'): raise SystemExit(42)
if name==os.environ.get('HANG'): time.sleep(3)
if name=='timeout':
 try: result=subprocess.run(args[3:],timeout=0.5)
 except subprocess.TimeoutExpired: raise SystemExit(124)
 raise SystemExit(result.returncode)
if name=='systemctl' and args[0]=='is-active': raise SystemExit(3)
if name=='findmnt': print(os.environ['FS'])
if name=='mkdir':
 for arg in args:
  if arg.startswith(os.environ['ROOT']): pathlib.Path(arg).mkdir(parents=True,exist_ok=True)
if name=='rm':
 for arg in args:
  if arg.startswith(os.environ['ROOT']) and pathlib.Path(arg).exists(): shutil.rmtree(arg)
if name=='dpkg-query': print('synthetic-package\\t1\\tarm64')
if name=='chromium': print('synthetic-browser')
if name=='uname': print('synthetic-kernel')
'''
    for command in ('timeout', 'sync', 'poweroff', 'apt-get', 'systemctl', 'findmnt', 'mkdir',
                    'rm', 'mount', 'useradd', 'chmod', 'touch', 'dpkg-query', 'chromium', 'uname'):
        path = bins / command
        path.write_text(stub)
        path.chmod(0o700)
    mapping = {'/dev/hvc0': str(console), '/dev/hvc1': '/dev/null', '/opt/t59': str(opt),
               '/run/t59-seed': str(seed), '/sys/class/net': str(network),
               '/var/tmp/t59-provision': str(root / 'temp'), '/usr/bin/python3': sys.executable}
    def mapped(text):
        # A regular synthetic file must append to emulate a character console.
        text = text.replace('> /dev/hvc0', '>> /dev/hvc0')
        for before, after in mapping.items():
            text = text.replace(before, after)
        return text
    helper = (TOOL / 'setup_stage.py').read_text()
    (opt / 'setup_stage.py').write_text(mapped(helper))
    config = prepare.provisioning_config(lean=lean)
    paths = [entry['path'] for entry in config['write_files']]
    assert len(paths) == len(set(paths))
    deployed_name = 't59-provision.sh' if name == 'provision.sh' else name
    entry = next(entry for entry in config['write_files'] if entry['path'].endswith('/' + deployed_name))
    script = root / name
    script.write_text(mapped(entry['content']))
    if fault == 'helper':
        (opt / 'setup_stage.py').unlink()
    elif fault == 'seed-mode':
        (seed / 'mode.txt').write_text('not-an-experiment')
    elif fault == 'network':
        (network / 'synthetic-nic').mkdir()
    elif fault == 'protocol':
        script.write_text(script.read_text().replace('test -c /dev/null', 'test -c ' + str(root / 'missing-port')))
    elif fault == 'driver':
        (seed / 'guest.py').write_text('raise SystemExit(7)\n')
    env = {'PATH': str(bins) + ':/usr/bin:/bin', 'ROOT': str(root), 'CALLS': str(calls), 'FAIL': fail,
           'FS': filesystem, 'HANG': 'poweroff' if fault == 'hung-poweroff' else ''}
    args = ["/bin/sh", str(script)] + (["lean" if lean else "standard"] if name == 'provision.sh' else [])
    result = subprocess.run(args, capture_output=True, text=True, env=env, timeout=20)
    return result, console.read_text(), [json.loads(line) for line in calls.read_text().splitlines()], opt


@pytest.mark.parametrize('name,fail,stage', [('provision.sh', 'apt-get', 'apt-update'),
                                          ('provision.sh', 'useradd', 'preview-user'),
                                          ('boot.sh', 'mount', 'seed-mount')])
def test_setup_failure_reports_stage_and_status_and_powers_off(tmp_path, name, fail, stage):
    result, console, calls, _ = guest_fixture(tmp_path, name, fail=fail)
    assert result.returncode == 42, result.stderr
    assert f'FAILED stage={stage} status=42' in console
    assert 'T59_PROVISION_COMPLETE' not in console
    assert [c['name'] for c in calls].count('poweroff') == 1
    assert any(c['name'] == 'sync' for c in calls)


@pytest.mark.parametrize('lean', [False, True])
def test_successful_provisioning_preserves_packages_and_records_opt_in_steps(tmp_path, lean):
    result, console, calls, opt = guest_fixture(tmp_path, 'provision.sh', lean=lean)
    assert result.returncode == 0, result.stderr
    assert console.splitlines().count('T59_PROVISION_COMPLETE') == 1
    assert 'T59_PROVISION_FAILED' not in console
    assert (opt / 'packages.tsv').read_text() == 'synthetic-package\t1\tarm64\n'
    apt = [c for c in calls if c['name'] == 'apt-get']
    assert len(apt) == (4 if lean else 2)
    installs = [c for c in apt if 'install' in c['args']]
    assert all('chromium-sandbox' in c['args'] and '--no-install-recommends' in c['args'] for c in installs)
    assert any('Acquire::Languages=none' in c['args'] for c in apt) is lean
    if lean:
        assert '--download-only' in installs[0]['args'] and '--no-download' in installs[1]['args']
        assert all(c['tmpdir'] == str(tmp_path / 'temp') for c in installs)
        assert not (tmp_path / 'temp').exists()
        early = [c for c in calls[:next(i for i,c in enumerate(calls) if c['name']=='apt-get')] if c['name']=='systemctl']
        assert any(c['args'][0] == 'mask' and '--runtime' in c['args'] for c in early)
        assert not any(c['args'][0] in ('stop', 'kill') for c in early)
    else:
        assert all(c['tmpdir'] is None for c in apt)


def test_lean_provisioning_refuses_memory_backed_tmp_before_installing(tmp_path):
    result, console, calls, _ = guest_fixture(tmp_path, 'provision.sh', lean=True, filesystem='tmpfs')
    assert result.returncode != 0 and 'FAILED stage=temporary-filesystem' in console
    assert not any(c['name'] == 'apt-get' for c in calls)
    assert any(c['name'] == 'poweroff' for c in calls)


@pytest.mark.parametrize('failure', ['sync', 'poweroff'])
def test_cleanup_failure_is_visible_and_cannot_look_like_success(tmp_path, failure):
    result, console, _, _ = guest_fixture(tmp_path, 'provision.sh', fail=failure)
    assert result.returncode == 42 and f'FAILED stage={failure} status=42' in console
    if failure == 'sync':
        assert 'T59_PROVISION_COMPLETE' not in console


def test_boot_success_shuts_down_and_does_not_emit_provision_success(tmp_path):
    result, console, calls, _ = guest_fixture(tmp_path, 'boot.sh')
    assert result.returncode == 0, result.stderr
    assert 'FAILED' not in console and 'T59_PROVISION_COMPLETE' not in console
    assert [c['name'] for c in calls].count('poweroff') == 1


@pytest.mark.parametrize('fault,stage', [('helper','seed-directory'),('seed-mode','seed-mode'),
                                        ('network','network-guard'),('protocol','protocol-device'),
                                        ('driver','guest-driver')])
def test_boot_refusals_and_missing_helper_use_shutdown_trap(tmp_path, fault, stage):
    result, console, calls, _ = guest_fixture(tmp_path, 'boot.sh', fault=fault)
    assert result.returncode != 0 and f'T59_BOOT_FAILED stage={stage}' in console
    assert any(c['name'] == 'poweroff' for c in calls)
    assert 'T59_PROVISION_COMPLETE' not in console


def test_unresponsive_poweroff_is_bounded_and_reported(tmp_path):
    result, console, calls, _ = guest_fixture(tmp_path, 'boot.sh', fault='hung-poweroff')
    assert result.returncode == 124 and 'FAILED stage=poweroff status=124' in console
    assert [c['name'] for c in calls].count('poweroff') == 1


def test_console_failure_during_stage_stops_only_its_owned_child(tmp_path):
    pid = tmp_path / 'pid'
    code = f"import os,time,pathlib;pathlib.Path({str(pid)!r}).write_text(str(os.getpid()));print('synthetic',flush=True);time.sleep(30)"
    def broken(record):
        if record['event'] == 'output':
            raise TimeoutError('synthetic blocked console')
    assert setup.run_stage('synthetic', [sys.executable, '-c', code], output=broken,
                           snapshot=lambda: {}, seconds=3) == 1
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_waiting_for_active_apt_jobs_never_stops_them(monkeypatch):
    calls = []
    statuses = iter([0, 3, 3, 3])
    def active(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, next(statuses))
    monkeypatch.setattr(setup.subprocess, 'run', active)
    monkeypatch.setattr(setup.time, 'sleep', lambda seconds: None)
    setup.wait_apt()
    assert len(calls) == 4 and all(c[1:3] == ['is-active','--quiet'] for c in calls)


def test_stage_log_flood_is_truncated_but_terminal_status_is_retained():
    records = []
    result = setup.run_stage('synthetic', [sys.executable, '-c', "print('x'*100000);print('synthetic final error');raise SystemExit(7)"],
                             output=records.append, snapshot=lambda: {'memory_unavailable': True}, seconds=5)
    assert result == 7 and records[-1]['status'] == 7 and records[-1]['output_truncated']
    assert sum(len(r.get('text', '').encode()) for r in records) <= setup.OUTPUT_LIMIT
    assert any(r['event'] == 'memory' for r in records)
    assert 'synthetic final error' in records[-1]['output_tail']


def test_stage_closed_pipes_cannot_bypass_deadline(tmp_path):
    pid = tmp_path / 'pid'
    code = f"import os,time,pathlib;pathlib.Path({str(pid)!r}).write_text(str(os.getpid()));os.close(1);os.close(2);time.sleep(30)"
    records = []
    assert setup.run_stage('synthetic', [sys.executable, '-c', code], output=records.append,
                            snapshot=lambda: {}, seconds=0.3) == 1
    assert records[-1]['event'] == 'stage_error'
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_memory_telemetry_reads_only_bounded_status_fields(tmp_path):
    (tmp_path/'meminfo').write_text('MemAvailable: 123 kB\nDirty: 4 kB\nUnknown: 99 kB\n')
    for i in range(8):
        directory = tmp_path / str(i)
        directory.mkdir()
        (directory/'status').write_text(f'Name:\tsynthetic-{i}\nVmRSS:\t{i} kB\n')
        (directory/'environ').write_text('SYNTHETIC_SECRET_DO_NOT_READ')
    result = setup.memory_snapshot(tmp_path)
    assert result['memory_kib'] == {'MemAvailable': 123, 'Dirty': 4}
    assert len(result['largest_sampled_processes']) == 5
    assert 'SECRET' not in json.dumps(result)


@pytest.mark.parametrize('memory,cache', [(True,'runtime-default'),(511,'runtime-default'),(2049,'runtime-default'),(1024.5,'runtime-default'),(1024,'cached')])
def test_invalid_resources_refuse_before_preparing_any_inputs(tmp_path, memory, cache):
    with pytest.raises(ValueError):
        prepare.prepare(tmp_path, memory_mib=memory, disk_cache=cache)
    assert list(tmp_path.iterdir()) == []
