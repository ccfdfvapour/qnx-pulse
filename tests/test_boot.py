import pytest

from qnx_pulse.boot import BuildError, inspect_build


def test_boot_hazards_and_corrected_baseline(boot_data):
    broken, fixed, manifest = boot_data
    result = inspect_build(broken, manifest)
    kinds = [f['kind'] for f in result['findings']]
    assert kinds.count('boot_dependency') == 2
    assert kinds.count('boot_missing_library') == 1
    assert kinds.count('boot_foreground_daemon') == 1
    assert result['findings'][0]['evidence']['line'] == 10
    assert not inspect_build(fixed, manifest)['findings']


def test_comments_attributes_quoted_messages_and_inline_files():
    build = '''
[+script] my-startup = {
    display_msg "hello # not a comment"
    [cpu=0] app &
}
PATH=/proc/boot
app=/host/build/myapp
[type=link] /lib/libmath.so=/proc/boot/libmath.so.2
libmath.so.2
[type=dir] /data
/etc/settings = {
    some text
}
'''
    result = inspect_build(build, {'app': {'needed': ['libmath.so']}})
    assert result['commands'][0]['args'] == ['hello # not a comment']
    assert result['commands'][1]['attributes'] == 'cpu=0'
    assert result['commands'][1]['background']
    assert any(e['path'] == '/etc/settings' for e in result['entries'])
    assert not result['findings']


def test_optional_library_is_not_guaranteed_present():
    result = inspect_build('app\n[+optional] liboptional.so', {'app': {'needed': ['liboptional.so']}})
    assert result['findings'][0]['kind'] == 'boot_missing_library'


def test_transitive_dependencies_and_soname_symlinks():
    build = 'app\n/lib/liba.so.1=liba.so.1\n[type=link] /lib/liba.so=/lib/liba.so.1'
    result = inspect_build(build, {'app': {'needed': ['liba.so']}, 'liba.so': {'needed': ['libb.so']}})
    missing = [f for f in result['findings'] if f['kind'] == 'boot_missing_library']
    assert len(missing) == 1
    assert missing[0]['evidence']['chain'] == ['app', 'liba.so', 'libb.so']


def test_no_manifest_does_not_guess_dependencies():
    result = inspect_build('[+script] .script = {\n app &\n}\napp')
    assert not result['findings']
    assert any('coverage is unknown' in w for w in result['warnings'])


def test_missing_binary_and_unknown_device():
    result = inspect_build('[+script] .script = {\n waitfor /dev/external 4\n absent &\n}')
    assert result['findings'][0]['severity'] == 'warning'
    assert result['findings'][1]['kind'] == 'boot_missing_executable'


def test_runtime_symlink_is_only_available_after_its_command():
    build = '[+script] .script = {\n app &\n procmgr_symlink /proc/boot/tool /bin/app\n app &\n}\ntool'
    result = inspect_build(build)
    assert sum(f['kind'] == 'boot_missing_executable' for f in result['findings']) == 1


def test_environment_path_is_respected():
    build = '[virtual=x86_64,uefi] .boot = {\n PATH=/special\n LD_LIBRARY_PATH=/private\n procnto-smp-instr\n}\n[+script] .script = {\n app &\n}\n/special/app=app\n/private/libfoo.so=libfoo.so'
    assert not inspect_build(build, {'app': {'needed': ['libfoo.so']}})['findings']


def test_symlink_cycle_is_missing():
    result = inspect_build('app\n[type=link] /lib/liba.so=/lib/libb.so\n[type=link] /lib/libb.so=/lib/liba.so', {'app': {'needed': ['liba.so']}})
    assert result['findings'][0]['kind'] == 'boot_missing_library'


@pytest.mark.parametrize('build', ['}', '[+script] .script = {\n app', '[+script .script = {', 'file=', '[+script] .script = {\n display_msg "unterminated\n}'])
def test_invalid_build(build):
    with pytest.raises(BuildError):
        inspect_build(build)


@pytest.mark.parametrize('manifest', [[], {'app': []}, {'app': {'needed': 'libc.so'}}, {'app': {'daemon': 'yes'}}, {'app': {'unknown': []}}])
def test_invalid_manifest(manifest):
    with pytest.raises(BuildError):
        inspect_build('app', manifest)


def test_size_limit(monkeypatch):
    monkeypatch.setattr('qnx_pulse.boot.MAX_BUILD_BYTES', 3)
    with pytest.raises(BuildError, match='1 MiB'):
        inspect_build('abcd')


def test_inline_contents_are_not_shell_parsed_and_script_attribute_can_be_separate():
    build = '''/etc/settings = {
arbitrary " unmatched quote # not a comment
}
[+script]
.script = {
display_msg "hello"
}
'''
    result = inspect_build(build)
    assert result['commands'][0]['executable'] == 'display_msg'
    assert result['entries'][0]['path'] == '/etc/settings'
