"""管理端云服务器配置与实例创建配置的持久化边界。"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import secrets
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, fields, replace
from pathlib import Path

from Crypto.Cipher import AES

from .json_store import save_json_file
from .paths import CONFIG_DIR

CONFIG_FIELDS = (
    'region_id', 'zone_id', 'instance_type', 'image_id',
    'biliticket_image_id', 'cppticket_image_id', 'v_switch_id',
    'security_group_id', 'key_pair_name', 'internet_bandwidth_out',
    'system_disk_category', 'system_disk_size', 'spot_strategy',
)
REQUIRED_FIELDS = {
    'region_id': '地域', 'zone_id': '可用区', 'instance_type': '实例规格',
    'v_switch_id': '交换机', 'security_group_id': '安全组',
}


class CloudSettingsConflict(ValueError):
    pass


class CloudSettingsRepository:
    """凭据只在服务器端解密；各进程通过文件锁读取原子配置版本。"""

    def __init__(self, path: str | None = None):
        self.path = Path(path or os.environ.get('CLOUD_SERVER_SETTINGS_PATH') or
                         Path(CONFIG_DIR) / 'cloud_servers.json')
        self.key_path = Path(str(self.path) + '.key')

    @contextmanager
    def _write_lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _key(self, *, create: bool = False) -> bytes:
        if not self.key_path.exists() and create:
            try:
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(secrets.token_bytes(32))
                    stream.flush()
                    os.fsync(stream.fileno())
        try:
            key = self.key_path.read_bytes()
        except OSError as exc:
            raise RuntimeError('服务器配置密钥无法读取') from exc
        if len(key) != 32:
            raise RuntimeError('服务器配置密钥无效')
        return key

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text())
            if payload.get('version') != 1:
                raise ValueError('version')
            raw = base64.b64decode(payload['encrypted'], validate=True)
            cipher = AES.new(self._key(), AES.MODE_GCM, nonce=raw[:12])
            cipher.update(b'ticket-cloud-settings-v1')
            data = json.loads(cipher.decrypt_and_verify(raw[28:], raw[12:28]).decode())
            if not isinstance(data, dict) or not isinstance(data.get('configurations'), dict):
                raise ValueError('structure')
            return data
        except Exception as exc:
            raise RuntimeError('服务器配置无法解密，请检查配置文件及密钥') from exc

    def _write(self, data: dict):
        cipher = AES.new(self._key(create=True), AES.MODE_GCM, nonce=secrets.token_bytes(12))
        cipher.update(b'ticket-cloud-settings-v1')
        encrypted, tag = cipher.encrypt_and_digest(json.dumps(data, ensure_ascii=False).encode())
        save_json_file(str(self.path), {
            'version': 1,
            'encrypted': base64.b64encode(cipher.nonce + tag + encrypted).decode(),
        })
        os.chmod(self.path, 0o600)

    @staticmethod
    def _config(value: dict):
        from .cloud import AliyunConfig
        known = {field.name for field in fields(AliyunConfig)}
        return AliyunConfig(**{key: item for key, item in value.items() if key in known})

    def current(self, environment):
        return self._current(environment, self._read())

    def _current(self, environment, data):
        revision = data.get('current')
        if not revision:
            return environment
        saved = data['configurations'].get(revision)
        if not saved:
            raise RuntimeError('当前服务器配置版本不存在')
        # 运行包、Redis 和超时参数仍由部署环境管理，页面仅覆盖可编辑配置。
        allowed = (*CONFIG_FIELDS, 'access_key_id', 'access_key_secret',
                   'biliticket_image_runtime_sha256', 'cppticket_image_runtime_sha256',
                   'cppticket_image_blocker_sha256')
        return replace(environment, **{key: saved[key] for key in allowed if key in saved},
                       configuration_id=revision)

    def snapshot(self) -> dict:
        from .cloud import AliyunConfig
        environment = AliyunConfig.from_env(use_saved=False)
        data = self._read()
        return self._snapshot(environment, data)

    @staticmethod
    def _accounts(data: dict) -> dict:
        # 旧单账号配置按需映射；读取页面不会改写生产配置或实例绑定。
        if 'accounts' in data:
            return {key: dict(value) for key, value in data['accounts'].items()}
        return {'default': {
            'revision': data.get('current', ''),
            'name': data.get('account_name') or '当前阿里云账号',
            'updated_at': data.get('updated_at', 0),
        }}

    def _account_config(self, environment, data: dict, account: dict):
        revision = account.get('revision', '')
        if not revision:
            return environment
        return self._current(environment, {**data, 'current': revision})

    @staticmethod
    def _key_hint(config) -> str:
        return (config.access_key_id[:4] + '••••' + config.access_key_id[-4:]) if config.access_key_id else ''

    def _snapshot(self, environment, data: dict) -> dict:
        config = self._current(environment, data)
        accounts = self._accounts(data)
        active_account = data.get('active_account', 'default')
        if active_account not in accounts:
            raise RuntimeError('当前阿里云账号不存在')
        summaries = []
        for account_id, account in accounts.items():
            account_config = self._account_config(environment, data, account)
            summaries.append({
                'id': account_id, 'name': account['name'],
                'access_key_hint': self._key_hint(account_config),
                'credentials_configured': bool(account_config.access_key_id and account_config.access_key_secret),
                'active': account_id == active_account,
            })
        return {
            'revision': config.configuration_id,
            'source': 'saved' if config.configuration_id else 'environment',
            'account_id': active_account,
            'accounts': summaries,
            'account_name': accounts[active_account]['name'],
            'access_key_hint': self._key_hint(config),
            'credentials_configured': bool(config.access_key_id and config.access_key_secret),
            'updated_at': data.get('updated_at', 0),
            'settings': {key: getattr(config, key) for key in CONFIG_FIELDS},
        }

    def candidate(self, body: dict):
        from .cloud import AliyunConfig
        environment = AliyunConfig.from_env(use_saved=False)
        data = self._read()
        if body.get('new_account') is True:
            # 新账号不能继承另一个账号的密钥、专有网络或预装镜像。
            base = replace(environment, access_key_id='', access_key_secret='',
                           zone_id='', instance_type='', image_id='',
                           biliticket_image_id='', cppticket_image_id='',
                           v_switch_id='', security_group_id='', key_pair_name='',
                           biliticket_image_runtime_sha256='', cppticket_image_runtime_sha256='',
                           cppticket_image_blocker_sha256='', configuration_id='')
        elif body.get('account_id'):
            account = self._accounts(data).get(body['account_id'])
            if not account:
                raise ValueError('阿里云账号不存在，请刷新后重试')
            base = self._account_config(environment, data, account)
        else:
            base = self._current(environment, data)
        settings = body.get('settings') or {}
        if not isinstance(settings, dict):
            raise ValueError('服务器配置格式无效')
        unknown = set(settings) - set(CONFIG_FIELDS)
        if unknown:
            raise ValueError('包含不支持的服务器配置字段')
        values = {}
        for key, value in settings.items():
            if key in {'internet_bandwidth_out', 'system_disk_size'}:
                if isinstance(value, bool) or str(value).strip() != str(int(value)):
                    raise ValueError('带宽和磁盘容量必须是整数')
                values[key] = int(value)
            else:
                if not isinstance(value, str) or len(value) > 256:
                    raise ValueError('服务器配置字段格式无效')
                values[key] = value.strip()
        key_id = str(body.get('access_key_id') or '').strip()
        key_secret = str(body.get('access_key_secret') or '').strip()
        if key_id and key_id != base.access_key_id and not key_secret:
            raise ValueError('更换 AccessKey ID 时，请同时填写 AccessKey Secret')
        if key_secret and not key_id:
            key_id = base.access_key_id
        config = replace(base, **values,
                         access_key_id=key_id or base.access_key_id,
                         access_key_secret=key_secret or base.access_key_secret,
                         configuration_id='')
        if not config.access_key_id or not config.access_key_secret:
            raise ValueError('请填写阿里云 AccessKey ID 和 AccessKey Secret')
        if len(config.access_key_id) > 128 or len(config.access_key_secret) > 256:
            raise ValueError('AccessKey 格式无效')
        if config.biliticket_image_id != base.biliticket_image_id:
            config.biliticket_image_runtime_sha256 = ''
        if config.cppticket_image_id != base.cppticket_image_id:
            config.cppticket_image_runtime_sha256 = ''
            config.cppticket_image_blocker_sha256 = ''
        return config

    def validate(self, config):
        for key, label in REQUIRED_FIELDS.items():
            if not getattr(config, key):
                raise ValueError(f'请选择{label}')
        if not 1 <= config.internet_bandwidth_out <= 100:
            raise ValueError('公网带宽必须在 1–100 Mbps 之间')
        if not 20 <= config.system_disk_size <= 2048:
            raise ValueError('系统盘容量必须在 20–2048 GiB 之间')
        if config.spot_strategy not in {'NoSpot', 'SpotAsPriceGo'}:
            raise ValueError('请选择按量付费或抢占式实例')
        config.validate_for_create('bhyg')
        config.validate_for_create('biliticket')
        config.validate_for_create('cppticket')

    def save(self, body: dict, *, validate_resources):
        config = self.candidate(body)
        self.validate(config)
        validate_resources(config)
        name = str(body.get('account_name') or '当前阿里云账号').strip()
        if not name or len(name) > 80:
            raise ValueError('账号备注应为 1–80 个字符')
        with self._write_lock():
            data = self._read()
            if body.get('revision', '') != data.get('current', ''):
                raise CloudSettingsConflict('配置已被其他管理员修改，请刷新后重试')
            accounts = self._accounts(data)
            account_id = body.get('account_id') or data.get('active_account', 'default')
            if body.get('new_account') is True:
                account_id = uuid.uuid4().hex
                for account in accounts.values():
                    from .cloud import AliyunConfig
                    existing = self._account_config(AliyunConfig.from_env(use_saved=False), data, account)
                    if existing.access_key_id == config.access_key_id:
                        raise ValueError('此 AccessKey 已保存，请切换到已有账号')
            elif account_id not in accounts:
                raise ValueError('阿里云账号不存在，请刷新后重试')
            if not data:
                from .cloud import AliyunConfig
                legacy = AliyunConfig.from_env(use_saved=False)
                legacy.configuration_id = 'legacy'
                data = {'configurations': {'legacy': asdict(legacy)}, 'instances': {}}
                accounts['default']['revision'] = 'legacy'
            revision = uuid.uuid4().hex
            config.configuration_id = revision
            data['configurations'][revision] = asdict(config)
            accounts[account_id] = {'revision': revision, 'name': name, 'updated_at': time.time()}
            data.update(current=revision, active_account=account_id, accounts=accounts,
                        account_name=name, updated_at=time.time())
            self._write(data)
            from .cloud import AliyunConfig
            return self._snapshot(AliyunConfig.from_env(use_saved=False), data)

    def activate(self, body: dict, *, validate_resources):
        """重新检查账号资源后切换默认配置，保留所有旧实例的配置版本。"""
        from .cloud import AliyunConfig
        environment = AliyunConfig.from_env(use_saved=False)
        original = self._read()
        if body.get('revision', '') != original.get('current', ''):
            raise CloudSettingsConflict('配置已被其他管理员修改，请刷新后重试')
        account_id = body.get('account_id')
        account = self._accounts(original).get(account_id)
        if not account:
            raise ValueError('阿里云账号不存在，请刷新后重试')
        config = self._account_config(environment, original, account)
        self.validate(config)
        validate_resources(config)
        with self._write_lock():
            data = self._read()
            if body.get('revision', '') != data.get('current', ''):
                raise CloudSettingsConflict('配置已被其他管理员修改，请刷新后重试')
            if not data:
                legacy = replace(environment, configuration_id='legacy')
                data = {'configurations': {'legacy': asdict(legacy)}, 'instances': {}}
            accounts = self._accounts(data)
            # 每次切换生成新版本，避免切走又切回后旧表单覆盖中途修改。
            revision = uuid.uuid4().hex
            config.configuration_id = revision
            data['configurations'][revision] = asdict(config)
            accounts[account_id] = {**account, 'revision': revision}
            data.update(current=revision, active_account=account_id, accounts=accounts,
                        account_name=account['name'], updated_at=time.time())
            self._write(data)
            return self._snapshot(environment, data)

    def bind_instance(self, instance_id: str, config):
        if not config.configuration_id:
            return
        with self._write_lock():
            data = self._read()
            if config.configuration_id not in data.get('configurations', {}):
                raise RuntimeError('实例对应的服务器配置版本不存在')
            existing = data.setdefault('instances', {}).get(instance_id)
            if existing and existing != config.configuration_id:
                raise RuntimeError('实例已绑定其他配置版本')
            data['instances'][instance_id] = config.configuration_id
            self._write(data)

    def for_instance(self, instance_id: str):
        data = self._read()
        if not data:
            return None
        revision = data.get('instances', {}).get(instance_id, 'legacy')
        value = data['configurations'].get(revision)
        if not value:
            raise RuntimeError('实例对应的服务器配置版本不存在')
        return self._config(value)
