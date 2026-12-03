"""Reminders ask only when there is a basis; pausing holds scheduled time instead of deleting it."""
from datetime import datetime
import uuid
import pytest
from test_backend import task
from test_stream_integration import events


def at(day, hm):
    return f'2035-06-{day}T{hm}:00+08:00'


def moment(day, hm):
    return datetime.fromisoformat(at(day, hm))


@pytest.fixture(autouse=True)
def clean(empty_account):
    pass


@pytest.fixture
def clock(api, monkeypatch):
    from app import ai, tasks
    stamp = moment('07', '09:00')  # Thursday morning
    monkeypatch.setattr(ai, 'now', lambda: stamp)
    monkeypatch.setattr(tasks, 'now', lambda: stamp)
    return stamp


def scheduled(user, tid, version, day, start, end, kind='reference'):
    r = user.post(f'/api/tasks/{tid}/slots', json={'version': version, 'start': at(day, start), 'end': at(day, end), 'kind': kind})
    assert r.status_code == 200, r.text
    return r.json()['version']


def calendar(user, tid):
    window = {'from': '2035-06-01T00:00:00+08:00', 'to': '2035-06-30T00:00:00+08:00'}
    return [i for i in user.get('/api/schedule', params=window).json()['items'] if i['task_id'] == tid]


def rows(sql, **params):
    from app.db import engine, rows as query_rows
    with engine.connect() as c:
        return query_rows(c, sql, **params)


def model_says(user, monkeypatch, replies):
    """Replace the model with fixed replies and record what it is shown."""
    from app import ai, chat_stream
    seen = []

    def reply(messages):
        seen.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(ai, 'check', lambda *args: None)
    assert user.put('/api/settings/model', json={'api_key': 'offline-test-only', 'model': 'test'}).status_code == 200
    monkeypatch.setattr(ai, 'completion', lambda *args: reply(args[-1]))
    monkeypatch.setattr(chat_stream, 'completion_stream', lambda *args: iter([('action', reply(args[2]))]))
    return seen


def test_pausing_holds_scheduled_time_and_resuming_restores_it(user, clock):
    a = task(user, '剪辑', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '14:00', '15:30')
    assert user.patch(f"/api/tasks/{a['id']}", json={'version': v, 'status': 'paused'}).status_code == 200
    held = calendar(user, a['id'])[0]
    assert held['id'] != a['id'] + 'due' and held['held'] is True and held['task_status'] == 'paused'
    other = task(user, '别的工作')  # the held time can be used by something else
    scheduled(user, other['id'], 1, '08', '14:00', '15:30')
    assert user.patch(f"/api/tasks/{a['id']}", json={'version': v + 1, 'status': 'todo'}).status_code == 200
    restored = calendar(user, a['id'])[0]
    assert restored['id'] == held['id'] and restored['held'] is False


def test_model_sees_held_time_as_free_but_known(user, clock):
    from app.ai import facts
    a = task(user, '剪辑', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '14:00', '15:30')
    user.patch(f"/api/tasks/{a['id']}", json={'version': v, 'status': 'waiting'})
    b = task(user, '别的工作')
    scheduled(user, b['id'], 1, '08', '14:00', '15:30')
    from app.db import engine
    with engine.connect() as c:
        occupied = {s['task_id']: s for s in facts(c, 'admin', '')['occupied']}
    assert occupied[a['id']]['held'] is True and occupied[a['id']]['overlaps'] == ['别的工作']
    assert occupied[b['id']]['held'] is False


@pytest.mark.parametrize('resumed_as', ['todo', 'doing'])
def test_resuming_by_chat_says_which_held_slots_now_overlap(user, clock, monkeypatch, resumed_as):
    a = task(user, '剪辑', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '14:00', '15:30')
    user.patch(f"/api/tasks/{a['id']}", json={'version': v, 'status': 'paused'})
    b = task(user, '别的工作')
    scheduled(user, b['id'], 1, '08', '14:00', '15:30')
    model_says(user, monkeypatch, [{'action': 'report_progress', 'task_id': a['id'], 'status': resumed_as}])
    r = user.post('/api/chat/messages', json={'text': '剪辑继续', 'request_id': uuid.uuid4().hex})
    assert r.status_code == 200 and r.json()['action'] == 'report_progress', r.text
    assert '时间重叠' in r.json()['text'] and '别的工作' in r.json()['text'] and '14:00' in r.json()['text']


def test_finishing_hides_future_work_but_keeps_the_record(user, clock):
    a = task(user, '旧事', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '14:00', '15:30')
    v = scheduled(user, a['id'], v, '08', '16:00', '17:00', 'fixed')
    assert user.patch(f"/api/tasks/{a['id']}", json={'version': v, 'status': 'done'}).status_code == 200
    assert sorted(i['kind'] for i in calendar(user, a['id'])) == ['fixed']  # the commitment stays visible
    assert rows('SELECT count(*) AS n FROM slots WHERE task_id=:t', t=a['id'])[0]['n'] == 2


@pytest.mark.parametrize('minutes,blocks,asked', [
    (None, [('14:00', '15:30')], False),  # a kickoff block is not an expected finish
    (120, [('14:00', '15:00')], False),   # the estimate is not fully scheduled yet
    (120, [('14:00', '15:00'), ('16:00', '17:00')], True),
])
def test_progress_is_asked_only_when_the_estimate_is_scheduled(user, clock, minutes, blocks, asked):
    a = task(user, '有估计的工作', due_date='2035-06-10', remaining_minutes=minutes)
    v = a['version']
    for start, end in blocks:
        v = scheduled(user, a['id'], v, '08', start, end)
    asked_at = [(r['kind'], r['at']) for r in rows('SELECT kind,at FROM reminders WHERE task_id=:t AND active ORDER BY at', t=a['id'])
                if r['kind'] == 'progress']
    assert bool(asked_at) is asked
    if asked:
        assert asked_at == [('progress', moment('08', '17:00'))]


def test_date_deadline_is_asked_about_when_it_arrives(user, clock):
    a = task(user, '周五下班前', due_date='2035-06-08')
    kinds = [(r['kind'], r['at']) for r in rows('SELECT kind,at FROM reminders WHERE task_id=:t AND active', t=a['id'])]
    assert ('due', moment('08', '17:00')) in kinds  # the end of the last working window that day


@pytest.mark.parametrize('stream', [False, True])
def test_reply_to_a_reminder_tells_the_model_what_is_answered_and_closes_it(user, monkeypatch, stream):
    from app.db import engine, query, uid
    a = task(user, '测试与修改', due_date='2035-06-10')
    rid, nid = uid(), uid()
    with engine.begin() as c:
        query(c, "INSERT INTO reminders(id,task_id,kind,at,revision) VALUES(:r,:t,'progress',now(),1)", r=rid, t=a['id'])
        query(c, "INSERT INTO notices(id,reminder_id,text) VALUES(:n,:r,:x)", n=nid, r=rid, x='测试与修改：预计完成时间到了，现在进展如何？')
    seen = model_says(user, monkeypatch, [{'action': 'report_progress', 'task_id': a['id'], 'status': 'done'}])
    body = {'text': '做完了', 'request_id': uuid.uuid4().hex,
            'about': {'notice_id': nid, 'task_id': a['id'], 'kind': 'progress'}}
    if stream:
        out = events(user.post('/api/chat/messages/stream', json=body))
        assert out[-1]['data']['status'] == 'succeeded' and out[-2]['data']['action'] == 'report_progress'
    else:
        r = user.post('/api/chat/messages', json=body)
        assert r.status_code == 200 and r.json()['action'] == 'report_progress', r.text
    assert user.get(f"/api/tasks/{a['id']}").json()['status'] == 'done'
    shown = seen[0][-1]['content']
    assert 'answering' in shown and '测试与修改' in shown and '现在进展如何' in shown
    assert rows('SELECT read_at FROM notices WHERE id=:n', n=nid)[0]['read_at'] is not None


def test_reporting_finished_work_closes_the_task_and_says_what_changes(user, clock, monkeypatch):
    a = task(user, '片段生成', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '09:00', '11:30')
    scheduled(user, a['id'], v, '09', '09:00', '11:30')
    model_says(user, monkeypatch, [{'action': 'report_progress', 'task_id': a['id'], 'status': 'done'}])
    text = user.post('/api/chat/messages', json={'text': '镜头素材都完成了', 'request_id': uuid.uuid4().hex}).json()['text']
    assert text.startswith('已完成「片段生成」') and '2 段' in text and '不再生效' in text, text
    assert user.get(f"/api/tasks/{a['id']}").json()['status'] == 'done'
    assert calendar(user, a['id']) == []
    assert not rows('SELECT id FROM reminders WHERE task_id=:t AND active', t=a['id'])


def test_reopening_a_finished_task_brings_its_schedule_back(user, clock):
    a = task(user, '片段生成', due_date='2035-06-10')
    v = scheduled(user, a['id'], 1, '08', '09:00', '11:30')
    assert user.patch(f"/api/tasks/{a['id']}", json={'version': v, 'status': 'done'}).status_code == 200
    assert calendar(user, a['id']) == []
    assert user.patch(f"/api/tasks/{a['id']}", json={'version': v + 1, 'status': 'todo'}).status_code == 200
    back = calendar(user, a['id'])
    assert [(i['kind'], i['held']) for i in back] == [('reference', False), ('due', False)]
    assert rows('SELECT count(*) AS n FROM reminders WHERE task_id=:t AND active AND kind=:k', t=a['id'], k='start')[0]['n'] == 1


def test_pausing_by_chat_says_the_time_is_held(user, clock, monkeypatch):
    a = task(user, '片段生成', due_date='2035-06-10')
    scheduled(user, a['id'], 1, '08', '09:00', '11:30')
    model_says(user, monkeypatch, [{'action': 'report_progress', 'task_id': a['id'], 'status': 'paused'}])
    text = user.post('/api/chat/messages', json={'text': '片段生成先停一下', 'request_id': uuid.uuid4().hex}).json()['text']
    assert '已暂停' in text and '挂起' in text, text
