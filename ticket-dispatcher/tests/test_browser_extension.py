"""扩展密文互通、账号权限和下载产物验证，使用虚构账号。"""
import base64
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import zipfile

from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from src import api as api_mod
from src.browser_extension import ARCHIVE_FILES, CAPSULE_AAD, encrypt_extension_launch, extension_archive

ROOT = Path(__file__).resolve().parents[1]
CHALLENGE = 'a' * 64


@pytest.fixture(scope='module')
def pair():
    private = RSA.generate(2048)
    return private, base64.b64encode(private.public_key().export_key(format='DER')).decode()


def decode(value):
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


def decrypt(capsule, private):
    key = PKCS1_OAEP.new(private, hashAlgo=SHA256).decrypt(decode(capsule['wrapped_key']))
    cipher = AES.new(key, AES.MODE_GCM, nonce=decode(capsule['iv']))
    cipher.update(CAPSULE_AAD)
    raw = decode(capsule['ciphertext'])
    return json.loads(cipher.decrypt_and_verify(raw[:-16], raw[-16:]))


def test_python_capsule_decrypts_in_browser_webcrypto(pair):
    private, public = pair
    payload = {
        'account': {'id': 'bili_42'}, 'start_url': 'https://www.bilibili.com/',
        'cookies': [{'name': 'SESSDATA', 'value': 'fictional-session', 'domain': '.bilibili.com', 'path': '/', 'secure': True, 'httpOnly': True}],
    }
    capsule = encrypt_extension_launch(payload, public_key=public, challenge=CHALLENGE, now=100)
    assert 'fictional-session' not in json.dumps(capsule)
    script = """
      import { webcrypto } from 'node:crypto';
      import { readFileSync } from 'node:fs';
      import { decryptLaunch } from './browser-extension/edge/capsule.js';
      const input = JSON.parse(readFileSync(0, 'utf8'));
      const key = await webcrypto.subtle.importKey('pkcs8', Buffer.from(input.key, 'base64'), { name: 'RSA-OAEP', hash: 'SHA-256' }, false, ['decrypt']);
      const payload = await decryptLaunch(input.capsule, key, input.challenge, webcrypto, 101000);
      if (payload.cookies[0].value !== 'fictional-session' || payload.expires_at !== 160000) process.exit(1);
    """
    result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=ROOT, input=json.dumps({
        'key': base64.b64encode(private.export_key(format='DER', pkcs=8)).decode(), 'capsule': capsule, 'challenge': CHALLENGE,
    }), text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('challenge', ['', 'short', 'x' * 129, '../' * 20])
def test_capsule_rejects_invalid_challenge(pair, challenge):
    with pytest.raises(ValueError, match='握手'):
        encrypt_extension_launch({}, public_key=pair[1], challenge=challenge)


def test_capsule_rejects_invalid_or_private_key(pair):
    for public in ['invalid', base64.b64encode(pair[0].export_key(format='DER')).decode()]:
        with pytest.raises(ValueError, match='公钥'):
            encrypt_extension_launch({}, public_key=public, challenge=CHALLENGE)


def account():
    return SimpleNamespace(uid=42, username='测试账号', owner_admin_id=7, cookie_status='valid', cookie={'sess_data': 'fictional-session', 'bili_jct': 'fictional-csrf', 'DedeUserID': '42'})


def test_authorized_launch_returns_only_encrypted_cookie_and_no_cache(monkeypatch, pair):
    monkeypatch.setattr('src.config.load_account', lambda _id: account())
    monkeypatch.setattr(api_mod, 'require_account_access', lambda _req, _id: {'id': 7})
    response = api_mod.issue_account_extension_launch('bili_42', {'public_key': pair[1], 'challenge': CHALLENGE}, SimpleNamespace())
    assert b'fictional-session' not in response.body
    assert response.headers['cache-control'] == 'no-store'
    payload = decrypt(json.loads(response.body), pair[0])
    assert payload['account']['id'] == 'bili_42'
    assert payload['challenge'] == CHALLENGE
    assert payload['expires_at'] - payload['issued_at'] == 60000
    assert {c['name'] for c in payload['cookies']} == {'SESSDATA', 'bili_jct', 'DedeUserID'}
    assert all(c['domain'] == '.bilibili.com' and c['secure'] for c in payload['cookies'])
    assert next(c for c in payload['cookies'] if c['name'] == 'SESSDATA')['httpOnly'] is True


def test_account_access_denial_prevents_loading_or_encrypting_cookie(monkeypatch, pair):
    def deny(_request, _id):
        raise HTTPException(404, '资源不存在')
    monkeypatch.setattr(api_mod, 'require_account_access', deny)
    monkeypatch.setattr('src.config.load_account', lambda _id: pytest.fail('越权请求不应加载账号'))
    with pytest.raises(HTTPException) as error:
        api_mod.issue_account_extension_launch('bili_42', {'public_key': pair[1], 'challenge': CHALLENGE}, SimpleNamespace())
    assert error.value.status_code == 404


def test_agent_can_launch_own_account_but_not_visible_team_account(monkeypatch, pair):
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        'id': 7, 'role': 'admin', 'agent_level': 1, 'visible_owner_ids': [7, 8],
    }))
    monkeypatch.setattr(api_mod, '_account_owner_id', lambda _id: 8)
    monkeypatch.setattr('src.config.load_account', lambda _id: pytest.fail('只读团队账号不应导出登录态'))
    with pytest.raises(HTTPException) as error:
        api_mod.issue_account_extension_launch('bili_42', {'public_key': pair[1], 'challenge': CHALLENGE}, request)
    assert error.value.status_code == 404
    monkeypatch.setattr(api_mod, '_account_owner_id', lambda _id: 7)
    monkeypatch.setattr('src.config.load_account', lambda _id: account())
    response = api_mod.issue_account_extension_launch('bili_42', {'public_key': pair[1], 'challenge': CHALLENGE}, request)
    assert decrypt(json.loads(response.body), pair[0])['account']['id'] == 'bili_42'


def test_extension_launch_requires_management_authentication():
    response = TestClient(api_mod.app).post('/accounts/fictional/browser-extension-launch', json={})
    assert response.status_code == 401


def test_invalid_account_cookie_is_rejected(monkeypatch, pair):
    invalid = account()
    invalid.cookie_status = 'invalid'
    monkeypatch.setattr(api_mod, 'require_account_access', lambda _req, _id: {'id': 7})
    monkeypatch.setattr('src.config.load_account', lambda _id: invalid)
    with pytest.raises(HTTPException) as error:
        api_mod.issue_account_extension_launch('bili_42', {'public_key': pair[1], 'challenge': CHALLENGE}, SimpleNamespace())
    assert error.value.status_code == 400


def test_archive_whitelist_and_public_download(monkeypatch, tmp_path):
    archive = extension_archive(ROOT)
    with zipfile.ZipFile(io.BytesIO(archive)) as content:
        assert set(content.namelist()) == {'ticket-bilibili-edge/' + name for name in ARCHIVE_FILES}
        assert b'fictional-session' not in b''.join(content.read(name) for name in content.namelist())
        assert content.testzip() is None
    target = tmp_path / 'browser-extension/dist/ticket-bilibili-edge.zip'
    target.parent.mkdir(parents=True)
    target.write_bytes(archive)
    monkeypatch.setattr(api_mod, 'ROOT', str(tmp_path))
    response = TestClient(api_mod.app).get('/browser-extension/download')
    assert response.status_code == 200
    assert response.content == archive
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['cache-control'] == 'no-store'


def test_missing_archive_reports_service_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(api_mod, 'ROOT', str(tmp_path))
    with pytest.raises(HTTPException) as error:
        api_mod.download_edge_extension()
    assert error.value.status_code == 503


@pytest.mark.parametrize(('method', 'path'), [
    ('POST', '/accounts/fictional/browser-launch'),
    ('POST', '/browser-helper/exchange'),
    ('GET', '/browser-helper/download/windows'),
    ('GET', '/browser-helper/download/launcher/windows'),
    ('GET', '/browser-helper/download/edge-extension'),
])
def test_retired_endpoints_are_unavailable_even_when_authenticated(monkeypatch, method, path):
    """旧下载和登录态兑换入口必须彻底下线，不能继续返回凭证或安装包。"""
    user = {'id': 7, 'role': 'admin', 'visible_owner_ids': [7]}
    monkeypatch.setattr(api_mod._admin_auth, 'verify_access', lambda _token: user)
    monkeypatch.setattr(api_mod._admin_auth, 'apply_perspective', lambda _user, _perspective: user)
    monkeypatch.setattr('src.config.load_account', lambda _id: pytest.fail('旧入口不应读取账号'))
    response = TestClient(api_mod.app).request(method, path, headers={'Authorization': 'Bearer retired-route-test'})
    assert response.status_code in {404, 405}
