"""服务器配置的密钥、资源校验和跨配置实例管理契约；不创建真实云资源。"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import api as api_mod
from src.cloud import AliyunApiError, AliyunConfig, AliyunEcsClient
from src.cloud_resources import _paged, list_cloud_options, validate_cloud_resources
from src.cloud_settings import CloudSettingsConflict, CloudSettingsRepository


@pytest.fixture
def repository(tmp_path, monkeypatch):
    monkeypatch.setenv('CLOUD_SERVER_SETTINGS_PATH', str(tmp_path / 'cloud.json'))
    for key, value in {
        'ALIYUN_ACCESS_KEY_ID': 'legacy-account-id',
        'ALIYUN_ACCESS_KEY_SECRET': 'legacy-secret-value',
        'ALIYUN_REGION_ID': 'cn-shanghai', 'ALIYUN_ZONE_ID': 'cn-shanghai-l',
        'ALIYUN_INSTANCE_TYPE': 'ecs.c9i.large', 'ALIYUN_IMAGE_ID': 'img-base',
        'ALIYUN_IMAGE_ID_BILITICKET': 'img-bili', 'ALIYUN_IMAGE_ID_CPPTICKET': 'img-cpp',
        'ALIYUN_VSWITCH_ID': 'vsw-test', 'ALIYUN_SECURITY_GROUP_ID': 'sg-test',
        'ALIYUN_KEY_PAIR_NAME': '', 'CLOUD_BOOTSTRAP_URL': 'https://example.test/bootstrap',
        'CLOUD_REDIS_HOST': '192.0.2.8', 'CLOUD_REDIS_PASSWORD': 'redis-only-server',
        'BILITICKET_IMAGE_RUNTIME_SHA256': 'bili-hash',
        'CPPTICKET_IMAGE_RUNTIME_SHA256': 'cpp-hash',
        'CPPTICKET_IMAGE_BLOCKER_SHA256': 'blocker-hash',
    }.items():
        monkeypatch.setenv(key, value)
    return CloudSettingsRepository()


def save(repository, **changes):
    body = {'revision': repository.snapshot()['revision'], 'account_name': '测试阿里云', **changes}
    return repository.save(body, validate_resources=lambda _config: None)


def test_encrypted_storage_and_redacted_response(repository):
    result = save(repository, access_key_id='new-account-id', access_key_secret='new-secret-value')
    raw = repository.path.read_text()
    for secret in ['new-account-id', 'new-secret-value', 'legacy-secret-value', 'redis-only-server']:
        assert secret not in raw
        assert secret not in json.dumps(result)
    assert set(json.loads(raw)) == {'version', 'encrypted'}
    assert os.stat(repository.path).st_mode & 0o777 == 0o600
    assert os.stat(repository.key_path).st_mode & 0o777 == 0o600
    assert result['credentials_configured'] is True
    assert result['source'] == 'saved'
    assert result['revision']
    assert CloudSettingsRepository().snapshot() == result


def test_blank_credentials_preserve_and_new_id_requires_secret(repository):
    save(repository, access_key_id='new-id', access_key_secret='new-secret')
    save(repository, access_key_id='', access_key_secret='', settings={'internet_bandwidth_out': 5})
    config = AliyunConfig.from_env()
    assert (config.access_key_id, config.access_key_secret, config.internet_bandwidth_out) == ('new-id', 'new-secret', 5)
    with pytest.raises(ValueError, match='同时填写'):
        save(repository, access_key_id='another-id')


@pytest.mark.parametrize('settings', [
    {'system_disk_size': 19}, {'system_disk_size': 2049}, {'internet_bandwidth_out': 0},
    {'internet_bandwidth_out': 101}, {'internet_bandwidth_out': 2.5},
    {'system_disk_size': True}, {'spot_strategy': 'SpotWithPriceLimit'},
    {'region_id': ''}, {'repo_url': 'https://untrusted.test'},
])
def test_invalid_settings_are_not_saved(repository, settings):
    with pytest.raises((ValueError, TypeError)):
        save(repository, settings=settings)
    assert not repository.path.exists()


def test_failed_remote_validation_keeps_previous_configuration(repository):
    previous = save(repository)
    before = repository.path.read_bytes()
    def fail(_config):
        raise ValueError('安全组不属于同一 VPC')
    with pytest.raises(ValueError, match='VPC'):
        repository.save({'revision': previous['revision'], 'settings': {'region_id': 'cn-beijing'}}, validate_resources=fail)
    assert repository.path.read_bytes() == before
    assert repository.snapshot() == previous


def test_revision_prevents_overwriting_concurrent_changes(repository):
    first = save(repository)
    save(repository, settings={'internet_bandwidth_out': 8})
    with pytest.raises(CloudSettingsConflict):
        repository.save({'revision': first['revision']}, validate_resources=lambda _: None)
    assert repository.snapshot()['settings']['internet_bandwidth_out'] == 8


def test_corruption_and_missing_key_fail_closed(repository):
    save(repository)
    original = repository.path.read_bytes()
    repository.path.write_text('{"version":1,"encrypted":"tampered"}')
    with pytest.raises(RuntimeError, match='无法解密'):
        AliyunConfig.from_env()
    repository.path.write_bytes(original)
    repository.key_path.unlink()
    with pytest.raises(RuntimeError, match='无法解密'):
        AliyunEcsClient()


def test_changed_preloaded_images_clear_old_runtime_checksums(repository, monkeypatch):
    save(repository, settings={'biliticket_image_id': 'new-bili', 'cppticket_image_id': 'new-cpp'})
    monkeypatch.setenv('CLOUD_REDIS_HOST', '192.0.2.9')
    config = AliyunConfig.from_env()
    assert config.biliticket_image_runtime_sha256 == ''
    assert config.cppticket_image_runtime_sha256 == ''
    assert config.cppticket_image_blocker_sha256 == ''
    assert config.redis_host == '192.0.2.9'


@pytest.mark.parametrize('program,expected_image', [('biliticket', 'img-bili'), ('cppticket', 'img-cpp')])
def test_new_creation_uses_saved_settings_and_binds_instance(repository, monkeypatch, program, expected_image):
    revision = save(repository, settings={'internet_bandwidth_out': 6, 'system_disk_size': 80})['revision']
    monkeypatch.setattr('src.cloud._worker_bootstrap_script', lambda *_: 'echo test')
    client = AliyunEcsClient()
    calls = []
    client.request = lambda action, params: calls.append((action, params)) or {'InstanceIdSets': {'InstanceIdSet': ['i-new']}}
    result = client.run_worker_instance(task_id='task-one', worker_id='worker-one', program=program)
    assert result['configuration_id'] == revision
    assert repository.for_instance('i-new').configuration_id == revision
    assert calls[0][0] == 'RunInstances'
    assert calls[0][1]['ImageId'] == expected_image
    assert calls[0][1]['SystemDisk.Size'] == 80
    assert calls[0][1]['InternetMaxBandwidthOut'] == 6


def test_instance_binding_failure_reclaims_new_instance(repository, monkeypatch):
    save(repository)
    monkeypatch.setattr('src.cloud._worker_bootstrap_script', lambda *_: 'echo test')
    def fail(*_):
        raise RuntimeError('磁盘写入失败')
    monkeypatch.setattr(CloudSettingsRepository, 'bind_instance', fail)
    client = AliyunEcsClient()
    actions = []
    client.request = lambda action, params: actions.append((action, params)) or {'InstanceIdSets': {'InstanceIdSet': ['i-cleanup']}}
    with pytest.raises(RuntimeError, match='磁盘写入失败'):
        client.run_worker_instance(task_id='task', worker_id='worker', program='cppticket')
    assert actions[-1] == ('DeleteInstance', {'InstanceId': 'i-cleanup', 'Force': 'true'})


def test_old_and_legacy_instances_use_original_account_and_region(repository, monkeypatch):
    save(repository, access_key_id='account-one', access_key_secret='secret-one', settings={'region_id': 'cn-beijing'})
    repository.bind_instance('i-first', AliyunConfig.from_env())
    save(repository, access_key_id='account-two', access_key_secret='secret-two', settings={'region_id': 'cn-hangzhou'})
    repository.bind_instance('i-second', AliyunConfig.from_env())
    calls = []
    def request(client, action, params):
        calls.append((client.config.access_key_id, client.config.region_id, action, params))
        return {'Status': 'Running'}
    monkeypatch.setattr(AliyunEcsClient, 'request', request)
    client = AliyunEcsClient()
    client.stop_instance('i-first')
    client.start_instance('i-legacy')
    client.describe_instance_network('i-first')
    client.delete_instances(['i-first', 'i-legacy', 'i-second', 'i-first'])
    assert calls[0][:3] == ('account-one', 'cn-beijing', 'StopInstance')
    assert calls[1][:3] == ('legacy-account-id', 'cn-shanghai', 'StartInstance')
    assert calls[2][:3] == ('account-one', 'cn-beijing', 'DescribeInstanceAttribute')
    assert [row[:3] for row in calls[3:]] == [
        ('account-one', 'cn-beijing', 'DeleteInstances'),
        ('legacy-account-id', 'cn-shanghai', 'DeleteInstances'),
        ('account-two', 'cn-hangzhou', 'DeleteInstances'),
    ]
    assert all('InstanceId.2' not in row[3] for row in calls[3:])


def test_parallel_instance_bindings_are_not_lost(repository):
    save(repository)
    config = AliyunConfig.from_env()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: CloudSettingsRepository().bind_instance(f'i-{i}', config), range(24)))
    data = repository._read()
    assert len(data['instances']) == 24
    assert set(data['instances'].values()) == {config.configuration_id}


def add_account(repository, name, key_id, **settings):
    return save(repository, new_account=True, account_name=name,
                access_key_id=key_id, access_key_secret=f'{key_id}-secret',
                settings={**repository.snapshot()['settings'], **settings})


def test_old_single_account_is_visible_without_rewriting_storage(repository):
    result = save(repository, account_name='原账号')
    old = repository._read()
    old.pop('accounts')
    old.pop('active_account')
    repository._write(old)
    before = repository.path.read_bytes()
    snapshot = repository.snapshot()
    assert snapshot['revision'] == result['revision']
    assert snapshot['account_id'] == 'default'
    assert snapshot['accounts'][0]['name'] == '原账号'
    assert snapshot['accounts'][0]['active'] is True
    assert repository.path.read_bytes() == before


def test_new_accounts_keep_previous_accounts_and_their_settings(repository):
    first = add_account(repository, '账号一', 'account-first', region_id='cn-beijing',
                        v_switch_id='vsw-first', biliticket_image_id='img-first')
    second = add_account(repository, '账号二', 'account-second', region_id='cn-hangzhou',
                         v_switch_id='vsw-second', biliticket_image_id='img-second')
    assert len(second['accounts']) == 3
    assert first['account_id'] != second['account_id']
    assert second['accounts'][-1]['active'] is True
    checked = []
    restored = repository.activate({'account_id': first['account_id'], 'revision': second['revision']},
                                   validate_resources=lambda config: checked.append(config))
    assert restored['account_name'] == '账号一'
    assert restored['settings']['region_id'] == 'cn-beijing'
    assert restored['settings']['v_switch_id'] == 'vsw-first'
    assert restored['settings']['biliticket_image_id'] == 'img-first'
    assert checked[0].access_key_id == 'account-first'
    assert AliyunConfig.from_env().access_key_secret == 'account-first-secret'
    assert 'account-first-secret' not in json.dumps(restored)
    assert 'account-second-secret' not in json.dumps(restored)
    assert 'account-first' not in repository.path.read_text()


def test_switching_accounts_preserves_original_instance_credentials(repository, monkeypatch):
    first = add_account(repository, '账号一', 'account-first', region_id='cn-beijing')
    repository.bind_instance('i-first', AliyunConfig.from_env())
    second = add_account(repository, '账号二', 'account-second', region_id='cn-hangzhou')
    repository.bind_instance('i-second', AliyunConfig.from_env())
    repository.activate({'account_id': first['account_id'], 'revision': second['revision']}, validate_resources=lambda _: None)
    calls = []
    monkeypatch.setattr(AliyunEcsClient, 'request', lambda client, action, params:
                        calls.append((client.config.access_key_id, client.config.region_id, action)) or {})
    client = AliyunEcsClient()
    client.stop_instance('i-first')
    client.start_instance('i-second')
    client.start_instance('i-legacy')
    assert calls == [('account-first', 'cn-beijing', 'StopInstance'),
                     ('account-second', 'cn-hangzhou', 'StartInstance'),
                     ('legacy-account-id', 'cn-shanghai', 'StartInstance')]


def test_account_switch_failure_and_unknown_account_keep_active_configuration(repository):
    first = add_account(repository, '账号一', 'account-first')
    second = add_account(repository, '账号二', 'account-second')
    before = repository.path.read_bytes()
    def fail(_config):
        raise ValueError('镜像已删除')
    with pytest.raises(ValueError, match='镜像'):
        repository.activate({'account_id': first['account_id'], 'revision': second['revision']}, validate_resources=fail)
    with pytest.raises(ValueError, match='不存在'):
        repository.activate({'account_id': 'unknown', 'revision': second['revision']}, validate_resources=lambda _: None)
    assert repository.path.read_bytes() == before
    assert repository.snapshot() == second


def test_switch_back_does_not_revive_stale_form_revision(repository):
    first = add_account(repository, '账号一', 'account-first')
    second = add_account(repository, '账号二', 'account-second')
    restored = repository.activate({'account_id': first['account_id'], 'revision': second['revision']}, validate_resources=lambda _: None)
    assert restored['revision'] != first['revision']
    with pytest.raises(CloudSettingsConflict):
        repository.save({'account_id': first['account_id'], 'revision': first['revision']}, validate_resources=lambda _: None)
    with pytest.raises(CloudSettingsConflict):
        repository.activate({'account_id': second['account_id'], 'revision': second['revision']}, validate_resources=lambda _: None)


def test_new_account_does_not_inherit_credentials_or_private_resources(repository):
    first = add_account(repository, '账号一', 'account-first')
    add_account(repository, '账号二', 'account-second')
    inactive = repository.candidate({'account_id': first['account_id']})
    assert inactive.access_key_id == 'account-first'
    with pytest.raises(ValueError, match='请填写'):
        repository.candidate({'new_account': True})
    fresh = repository.candidate({'new_account': True, 'access_key_id': 'fresh-id', 'access_key_secret': 'fresh-secret'})
    assert fresh.access_key_id == 'fresh-id'
    for field in ('zone_id', 'instance_type', 'v_switch_id', 'security_group_id',
                  'biliticket_image_id', 'cppticket_image_id', 'key_pair_name',
                  'biliticket_image_runtime_sha256', 'cppticket_image_runtime_sha256'):
        assert getattr(fresh, field) == ''
    before = repository.path.read_bytes()
    with pytest.raises(ValueError, match='已保存'):
        add_account(repository, '重复账号', 'account-first')
    assert repository.path.read_bytes() == before


def test_resource_pagination_and_repeated_token_detection():
    pages = iter([{'Rows': {'Row': [{'id': 1}]}, 'NextToken': 'two'}, {'Rows': {'Row': [{'id': 2}]}}])
    client = SimpleNamespace(request=lambda *_: next(pages))
    assert _paged(client, 'Describe', {}, 'Rows', 'Row', token=True) == [{'id': 1}, {'id': 2}]
    client.request = lambda *_: {'Rows': {'Row': []}, 'NextToken': 'repeated'}
    with pytest.raises(ValueError, match='分页'):
        _paged(client, 'Describe', {}, 'Rows', 'Row', token=True)


def resource_response(_client, action, params):
    if action == 'DescribeVSwitches':
        return {'VSwitches': {'VSwitch': [{'VSwitchId': 'vsw-test', 'VpcId': 'vpc-test', 'ZoneId': 'cn-shanghai-l', 'Status': 'Available', 'AvailableIpAddressCount': 10}]}, 'TotalCount': 1}
    if action == 'DescribeSecurityGroups':
        return {'SecurityGroups': {'SecurityGroup': [{'SecurityGroupId': 'sg-test', 'VpcId': 'vpc-test'}]}}
    if action == 'DescribeInstanceTypes':
        return {'InstanceTypes': {'InstanceType': [{'InstanceTypeId': 'ecs.c9i.large', 'CpuArchitecture': 'X86', 'CpuCoreCount': 2, 'MemorySize': 4}, {'InstanceTypeId': 'ecs.arm.large', 'CpuArchitecture': 'ARM'}]}}
    if action == 'DescribeAvailableResource':
        resource = params['DestinationResource']
        rows = ([{'Value': 'ecs.c9i.large', 'Status': 'Available'}, {'Value': 'ecs.arm.large', 'Status': 'Available'}, {'Value': 'ecs.soldout', 'Status': 'SoldOut'}]
                if resource == 'InstanceType' else [{'Value': 'cloud_essd', 'Status': 'Available', 'Min': 20, 'Max': 2048}])
        return {'AvailableZones': {'AvailableZone': [{'ZoneId': 'cn-shanghai-l', 'AvailableResources': {'AvailableResource': [{'Type': resource, 'SupportedResources': {'SupportedResource': rows}}]}}]}}
    if action == 'DescribeImages':
        return {'Images': {'Image': [{'ImageId': params['ImageId'], 'Status': 'Available', 'OSType': 'linux', 'Architecture': 'x86_64', 'Size': 20}]}}
    raise AssertionError(action)


def test_resources_accept_x86_and_filter_unavailable_or_arm(repository, monkeypatch):
    monkeypatch.setattr(AliyunEcsClient, 'request', resource_response)
    config = AliyunConfig.from_env()
    validate_cloud_resources(config)
    assert [r['value'] for r in list_cloud_options(config, 'instance_types')] == ['ecs.c9i.large']


def test_image_menu_shows_latest_standard_ubuntu_and_keeps_preloaded_images(repository, monkeypatch):
    def image(image_id, name, owner='system', **extra):
        return {'ImageId': image_id, 'ImageName': name, 'ImageOwnerAlias': owner,
                'Architecture': 'x86_64', 'OSType': 'linux', 'Status': 'Available', 'Size': 20, **extra}
    standard = 'ubuntu_24_04_x64_20G_alibase_20260916.vhd'
    rows = [
        image('ubuntu_24_04_x64_20G_alibase_20260828.vhd', 'Ubuntu 24.04', CreationTime='2026-08-28'),
        image('ubuntu_24_04_x64_100G_with_gpu_driver_and_cuda_alibase.vhd', 'Ubuntu 24.04 GPU', CreationTime='2026-10-11'),
        image('ubuntu_24_04_x64_100G_with_open_source_gpu_driver_and_cuda_alibase.vhd', 'Ubuntu 24.04 Open Source GPU'),
        image(standard, standard, CreationTime='2026-09-16'),
        image('ubuntu_24_04_arm64.vhd', 'Ubuntu 24.04', Architecture='arm64'),
        image('ubuntu_22_04_x64.vhd', 'Ubuntu 22.04'),
        image('img-bili', 'Biliticket 运行环境', 'self'),
        image('img-cpp', 'CPP 运行环境', 'others'),
        image('img-duplicates', 'img-duplicates', 'self'),
    ]
    monkeypatch.setattr(AliyunEcsClient, 'request', lambda *_: {'Images': {'Image': rows}, 'TotalCount': len(rows)})
    options = list_cloud_options(AliyunConfig.from_env(), 'images')
    assert options == [
        {'value': standard, 'label': 'Ubuntu 24.04 64位', 'owner': 'system', 'size': 20},
        {'value': 'img-bili', 'label': 'Biliticket 运行环境', 'owner': 'self', 'size': 20},
        {'value': 'img-cpp', 'label': 'CPP 运行环境', 'owner': 'others', 'size': 20},
        {'value': 'img-duplicates', 'label': 'img-duplicates', 'owner': 'self', 'size': 20},
    ]
    # 自动创建与页面采用同一筛选，更新更晚的 GPU 镜像也不能被误选。
    assert AliyunEcsClient().resolve_public_image_id() == standard


def test_automatic_image_selection_rejects_gpu_only_results(repository, monkeypatch):
    rows = [{'ImageId': 'ubuntu_24_04_x64_with_gpu_driver_and_cuda.vhd', 'ImageName': 'Ubuntu 24.04 GPU'}]
    monkeypatch.setattr(AliyunEcsClient, 'request', lambda *_: {'Images': {'Image': rows}, 'TotalCount': 1})
    assert list_cloud_options(AliyunConfig.from_env(), 'images') == []
    with pytest.raises(RuntimeError, match='没有查询到'):
        AliyunEcsClient().resolve_public_image_id()


def test_preloaded_image_labels_distinguish_identical_names(repository, monkeypatch):
    rows = [{'ImageId': image_id, 'ImageName': '生产运行环境', 'ImageOwnerAlias': 'self'} for image_id in ['img-bili', 'img-cpp']]
    monkeypatch.setattr(AliyunEcsClient, 'request', lambda *_: {'Images': {'Image': rows}, 'TotalCount': 2})
    assert [row['label'] for row in list_cloud_options(AliyunConfig.from_env(), 'images')] == [
        '生产运行环境 · img-bili', '生产运行环境 · img-cpp',
    ]


@pytest.mark.parametrize('changes', [
    {'zone_id': 'wrong-zone'}, {'security_group_id': 'wrong-group'},
    {'instance_type': 'ecs.arm.large'}, {'system_disk_size': 19},
], ids=['zone', 'security-group', 'arm', 'disk'])
def test_resource_mismatches_rejected(repository, monkeypatch, changes):
    monkeypatch.setattr(AliyunEcsClient, 'request', resource_response)
    with pytest.raises(ValueError):
        validate_cloud_resources(replace(AliyunConfig.from_env(), **changes))


@pytest.fixture
def settings_api(repository, monkeypatch):
    class Auth:
        def verify_access(self, token):
            return {'id': 1, 'role': 'super_admin' if token == 'root' else 'admin'}
        def apply_perspective(self, user, perspective):
            return {**user, 'role': 'admin'} if perspective == 'level_one' else user
    monkeypatch.setattr(api_mod, '_admin_auth', Auth())
    app = FastAPI()
    app.middleware('http')(api_mod.auth_middleware)
    app.get('/admin/cloud/settings')(api_mod.get_cloud_server_settings)
    app.post('/admin/cloud/settings')(api_mod.save_cloud_server_settings)
    app.post('/admin/cloud/options')(api_mod.query_cloud_server_options)
    app.post('/admin/cloud/accounts/activate')(api_mod.activate_cloud_server_account)
    return TestClient(app)


def test_api_auth_and_perspective(settings_api):
    for method, path in [('get', '/admin/cloud/settings'), ('post', '/admin/cloud/settings'), ('post', '/admin/cloud/options'), ('post', '/admin/cloud/accounts/activate')]:
        call = getattr(settings_api, method)
        params = {'json': {}} if method == 'post' else {}
        assert call(path, **params).status_code == 401
        assert call(path, headers={'Authorization': 'Bearer agent'}, **params).status_code == 403
        assert call(path, headers={'Authorization': 'Bearer root', 'x-admin-perspective': 'level_one'}, **params).status_code == 403
    response = settings_api.get('/admin/cloud/settings', headers={'Authorization': 'Bearer root'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert 'legacy-secret-value' not in response.text


def test_api_save_audits_without_credentials(settings_api, monkeypatch):
    monkeypatch.setattr('src.cloud_resources.validate_cloud_resources', lambda _: None)
    audits = []
    monkeypatch.setattr(api_mod, '_record_admin_operation', lambda *args, **kwargs: audits.append((args, kwargs)))
    response = settings_api.post('/admin/cloud/settings', headers={'Authorization': 'Bearer root'}, json={'access_key_id': 'new-id', 'access_key_secret': 'new-secret'})
    assert response.status_code == 200
    assert audits[0][0][0] == 'cloud_settings_saved'
    assert 'new-secret' not in json.dumps(audits)
    assert 'new-id' not in response.text
    assert settings_api.post('/admin/cloud/settings', headers={'Authorization': 'Bearer root'}, json={}).status_code == 409


def test_api_account_switch_is_redacted_and_audited(repository, settings_api, monkeypatch):
    first = add_account(repository, '账号一', 'account-first')
    second = add_account(repository, '账号二', 'account-second')
    monkeypatch.setattr('src.cloud_resources.validate_cloud_resources', lambda _: None)
    audits = []
    monkeypatch.setattr(api_mod, '_record_admin_operation', lambda *args, **kwargs: audits.append((args, kwargs)))
    response = settings_api.post('/admin/cloud/accounts/activate', headers={'Authorization': 'Bearer root'},
                                 json={'account_id': first['account_id'], 'revision': second['revision']})
    assert response.status_code == 200
    assert response.json()['account_name'] == '账号一'
    assert response.headers['cache-control'] == 'no-store'
    assert audits[0][0][0] == 'cloud_account_activated'
    assert 'secret' not in response.text
    assert 'account-first' not in json.dumps(audits)


@pytest.mark.parametrize('error,code', [
    (AliyunApiError('Describe', 'Forbidden', 'includes-sensitive-signed-url'), 400),
    (httpx.ConnectError('includes-sensitive-signed-url'), 502),
])
def test_api_provider_errors_never_return_sensitive_details(settings_api, monkeypatch, error, code):
    def fail(*_, **__):
        raise error
    monkeypatch.setattr('src.cloud_resources.list_cloud_options', fail)
    response = settings_api.post('/admin/cloud/options', headers={'Authorization': 'Bearer root'}, json={'resource': 'regions'})
    assert response.status_code == code
    assert 'includes-sensitive' not in response.text
