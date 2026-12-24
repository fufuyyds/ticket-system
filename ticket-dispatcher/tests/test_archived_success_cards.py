from types import SimpleNamespace

from src import api
from src.public_state_repository import JsonPublicTaskRepository
from src.read_cache import ReadSnapshotCache
from src.store import Store


def test_archived_success_cards_only_show_missing_successful_records_and_owner_scope(tmp_path, monkeypatch):
    store = Store(str(tmp_path / 'audit.db'))
    repo = JsonPublicTaskRepository(str(tmp_path / 'tasks.json'))
    repo.upsert({'task_id': 'live-success', 'status': 'success', 'owner_admin_id': 7})
    repo.upsert({'task_id': 'hidden-runtime', 'status': 'terminated', 'owner_admin_id': 7})
    rows = [
        ('old-success', 7, 'success'), ('live-success', 7, 'success'),
        ('hidden-runtime', 7, 'success'), ('old-failure', 7, 'failed'), ('other-owner', 8, 'success'),
    ]
    store.conn.executemany(
        "INSERT INTO audit_applications(task_id,owner_admin_id,status,project_id,project_name,created_at,deadline,buyer_names) VALUES(?,?,?,9,'测试活动',100,200,?)",
        [(task_id, owner, state, '["购票人"]') for task_id, owner, state in rows],
    )
    store.conn.commit()
    monkeypatch.setattr(api, '_store', store)
    monkeypatch.setattr(api, 'PublicTaskRepository', lambda _: repo)
    monkeypatch.setattr(api, '_read_cache', ReadSnapshotCache())
    request = SimpleNamespace(state=SimpleNamespace(admin_user={'id': 7, 'role': 'admin', 'username': '测试代理'}))
    result = api.admin_archived_public_successes(request)['tasks']
    row, = result
    assert row['task_id'] == 'old-success' and row['archive_only'] is True and row['status'] == 'success'
    assert row['owner_admin_name'] == '测试代理' and row['buyer_snapshot'] == [{'name': '购票人'}]
    assert 'cloud' not in row and 'worker_id' not in row and 'job_id' not in row
    assert len(repo.snapshot()) == 2
    store.close()


def test_archived_success_cards_restore_project_name_from_other_application(tmp_path):
    store = Store(str(tmp_path / 'title.db'))
    full_title = 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日'
    rows = [
        ('utask-1786081095402-0398e0', 7, 'success', 1004536, '', '无畏契约季后赛'),
        ('another-application', 7, 'failed', 1004536, full_title, full_title),
        ('utask-1786081095403-0398e0', 7, 'success', 1004537, '', '另一个活动'),
        ('private-other-owner', 8, 'failed', 1004537, '不可读取的代理标题', '不可读取的代理标题'),
        ('utask-1786081095404-0398e0', 7, 'success', 1004538, '', ''),
    ]
    store.conn.executemany(
        'INSERT INTO audit_applications(task_id,owner_admin_id,status,project_id,project_name,label,created_at,deadline) VALUES(?,?,?,?,?,?,100,200)', rows,
    )
    store.conn.commit()
    cards = {row['project_id']: row for row in store.get_archived_success_cards({7}, set())}
    assert cards[1004536]['project_name'] == full_title
    assert cards[1004537]['project_name'] == '另一个活动'
    assert cards[1004538]['project_name'] == '项目 1004538'
    store.close()
