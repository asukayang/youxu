from datetime import datetime

import pytest
from test_backend import task


@pytest.fixture
def turn(api, monkeypatch):
    from app import ai
    from app.db import engine, lock
    clock = datetime.fromisoformat('2035-01-08T08:00:00+08:00')  # Monday
    monkeypatch.setattr(ai, 'now', lambda: clock)
    with engine.connect() as conn:
        transaction = conn.begin()
        lock(conn, 'admin')
        def execute(raw):
            with conn.begin_nested():
                return ai.execute(conn, 'admin', ai.Action.validate_python(raw), '', {})
        yield conn, execute
        transaction.rollback()


def slot(start='09:00', end='09:17', index=0):
    return dict(task_index=index, start=f'2035-01-08T{start}:00+08:00', end=f'2035-01-08T{end}:00+08:00', reason='先审核素材')


def snapshot(c):
    from app.db import one
    return one(c, 'SELECT (SELECT count(*) FROM tasks) AS tasks,(SELECT count(*) FROM slots) AS slots')


@pytest.mark.parametrize('batch', [True, False])
def test_concrete_kickoffs_and_true_receipt(turn, batch):
    from app.db import rows
    c, execute = turn
    names = ['KO-素材', 'KO-剪辑'] if batch else ['KO-素材']
    tasks = [dict(title=n, due_date='2035-01-08') for n in names]
    raw = dict(action='record_tasks', tasks=tasks) if batch else dict(action='record_task', task=tasks[0])
    result = execute(dict(**raw, kickoff_mode='schedule', kickoff=[slot(), slot('09:17','10:08',len(names)-1)]))
    saved = rows(c, 'SELECT title,start_at,end_at,remaining_minutes,estimated_minutes FROM tasks JOIN slots ON task_id=tasks.id WHERE title=ANY(:names) ORDER BY start_at', names=names)
    assert [r['title'] for r in saved] == [names[0],names[-1]]
    assert [int((r['end_at']-r['start_at']).total_seconds()/60) for r in saved] == [17,51]
    assert all(r['remaining_minutes'] is None and r['estimated_minutes'] is None for r in saved)
    assert all(s in result['text'] for s in names + ['09:00','09:17','10:08','先审核素材'])
    assert '尚未安排' not in result['text']


@pytest.mark.parametrize('invalid', [slot('09:10','09:30',1), slot('14:00','14:23',2)])
def test_clash_or_unknown_task_rolls_back_batch(turn, invalid):
    from app.db import Problem
    c, execute = turn
    before = snapshot(c)
    with pytest.raises(Problem) as error:
        execute(dict(action='record_tasks', tasks=[{'title':'KO-1'},{'title':'KO-2'}],kickoff_mode='schedule',kickoff=[slot(),invalid]))
    assert error.value.code == 'schedule_conflict'
    assert snapshot(c) == before


@pytest.mark.parametrize('chosen,deadline', [(slot('12:00','12:30',1),None),(slot('15:00','15:20',1),'2035-01-08T15:12:00+08:00'),(slot('18:00','18:30',1),None)])
def test_off_hours_and_after_the_deadline_are_the_models_call(turn, chosen, deadline):
    from app.db import rows
    c, execute = turn
    execute(dict(action='record_tasks', tasks=[{'title':'KO-1'},{'title':'KO-2','due_at':deadline}],kickoff_mode='schedule',kickoff=[slot(),chosen]))
    starts = [r['start_at'] for r in rows(c, "SELECT s.start_at FROM slots s JOIN tasks t ON t.id=s.task_id WHERE t.title LIKE 'KO-%'")]
    assert sorted(starts) == sorted([datetime.fromisoformat(chosen['start']), datetime.fromisoformat(slot()['start'])])


@pytest.mark.parametrize('mode', ['record_only','no_capacity'])
def test_intentional_no_slots(turn, mode):
    c, execute = turn
    before = snapshot(c)
    result = execute(dict(action='record_task',task={'title':'KO-只记'},kickoff_mode=mode,unscheduled_reason='截止前无合适空档' if mode=='no_capacity' else None))
    assert snapshot(c) == dict(tasks=before['tasks']+1, slots=before['slots'])
    assert '未安排' in result['text']


def test_sync_conflict_reselect_once_then_replay(user, monkeypatch):
    import uuid
    from app import ai
    from app.db import engine, rows
    title = 'KO-' + uuid.uuid4().hex
    request = {'request_id': uuid.uuid4().hex, 'text': '记录并安排' + title}
    monkeypatch.setattr(ai,'check',lambda *args: None)
    assert user.put('/api/settings/model',json={'model':'test','api_key':'test-only-key-value'}).status_code == 200
    monkeypatch.setattr(ai,'now',lambda:datetime.fromisoformat('2035-01-08T08:00:00+08:00'))
    busy = task(user, '午间已被占用')
    assert user.post('/api/tasks/'+busy['id']+'/slots', json={'version':1,'start':'2035-01-08T12:00:00+08:00','end':'2035-01-08T12:30:00+08:00'}).status_code == 200
    calls = []
    def respond(*args):
        calls.append(args[-1])
        chosen = slot('12:12','12:35') if len(calls)==1 else slot('15:32','15:57')
        return {'action':'record_task','task':{'title':title},'kickoff_mode':'schedule','kickoff':[chosen]}
    monkeypatch.setattr(ai,'completion',respond)
    first = user.post('/api/chat/messages',json=request)
    assert first.status_code == 200, first.text
    assert '15:32' in first.json()['text'] and len(calls)==2
    assert user.post('/api/chat/messages',json=request).json() == first.json() and len(calls)==2
    with engine.connect() as c:
        assert len(rows(c,'SELECT id FROM tasks WHERE title=:t',t=title)) == 1


def test_answer_never_writes(turn):
    c, execute = turn
    before = snapshot(c)
    assert execute({'action':'answer','text':'先检查已生成素材。'}) == {'action':'answer','text':'先检查已生成素材。'}
    assert snapshot(c) == before
