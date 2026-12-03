"""The model decides; the program only keeps data safe and sends problems back to the model."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

import pytest
from pydantic import ValidationError
from test_backend import task
from test_stream_integration import events

RANGE = {'from': '2035-01-01T00:00:00+08:00', 'to': '2035-02-01T00:00:00+08:00'}


@pytest.fixture(autouse=True)
def clean(empty_account):
    pass


def at(day, hm):
    return f'2035-01-{day}T{hm}:00+08:00'


def span(day, start, end):
    return {'start': at(day, start), 'end': at(day, end)}


def talk(user, monkeypatch):
    from app import ai, chat_stream
    monkeypatch.setattr(ai, 'now', lambda: datetime.fromisoformat('2035-01-08T08:00:00+08:00'))
    state = SimpleNamespace(seen=[], replies=[])

    def reply(messages):
        state.seen.append(messages)
        answer = state.replies.pop(0)
        return answer(messages) if callable(answer) else answer

    monkeypatch.setattr(ai, 'completion', lambda *args: reply(args[-1]))
    monkeypatch.setattr(chat_stream, 'completion_stream', lambda *args: iter([('action', reply(args[2]))]))
    state.replies.append({'action': 'clarify', 'question': '连接测试'})
    assert user.put('/api/settings/model', json={'api_key': 'offline-test-only', 'model': 'test'}).status_code == 200
    state.seen.clear()  # the connection test is not part of any conversation

    def send(text, stream=False):
        body = {'text': text, 'request_id': uuid.uuid4().hex}
        if not stream:
            r = user.post('/api/chat/messages', json=body)
            assert r.status_code == 200, r.text
            return r.json()
        out = events(user.post('/api/chat/messages/stream', json=body))
        assert out[-1]['data']['status'] == 'succeeded', out[-2:]
        return next(e['data'] for e in out if e['type'] == 'result')

    def slots(tid):
        local = timezone(timedelta(hours=8))
        return sorted((datetime.fromisoformat(e['start']).astimezone(local).isoformat(),
                       datetime.fromisoformat(e['end']).astimezone(local).isoformat(), e['id'])
                      for e in user.get('/api/schedule', params=RANGE).json()['items']
                      if e['task_id'] == tid and e['end'])
    state.send, state.slots = send, slots
    return state


def test_new_tasks_can_start_in_the_weekend_the_user_offered(user, monkeypatch):
    t = talk(user, monkeypatch)
    t.replies.append({'action': 'record_tasks', 'kickoff_mode': 'schedule', 'tasks': [
        {'title': '长安夜巡：完成所有片段生成', 'due_date': '2035-01-14'},
        {'title': '长安夜巡：完成整部视频剪辑', 'due_date': '2035-01-12'}], 'kickoff': [
        {'task_index': 0, **span('13', '14:00', '15:00'), 'reason': '用户说周六可以'},
        {'task_index': 1, **span('14', '09:00', '10:30'), 'reason': '周日上午有空'}]})
    result = t.send('下周一之前完成长安夜巡所有的片段生成，这周末前完成整部视频剪辑，周六和周日上午可以安排')
    assert result['action'] == 'record_tasks', result
    items = {i['title']: i for i in user.get('/api/tasks').json()['items']}
    assert '01-13 14:00' in result['text'], result
    assert [(s, e) for s, e, _ in t.slots(items['长安夜巡：完成所有片段生成']['id'])] == [(at('13', '14:00'), at('13', '15:00'))]
    assert [(s, e) for s, e, _ in t.slots(items['长安夜巡：完成整部视频剪辑']['id'])] == [(at('14', '09:00'), at('14', '10:30'))]


def test_existing_slot_moves_to_the_offered_window_and_nothing_else(user, monkeypatch):
    t = talk(user, monkeypatch)
    clip = task(user, '长安夜巡：完成整部视频剪辑', due_date='2035-01-14')
    clip2 = task(user, '剪辑-粗剪')
    other = task(user, '长安夜巡：完成所有片段生成')
    user.post(f"/api/tasks/{clip['id']}/slots", json={'version': 1, **span('12', '15:30', '17:00')})
    user.post(f"/api/tasks/{clip2['id']}/slots", json={'version': 1, **span('12', '10:00', '11:00')})
    user.post(f"/api/tasks/{other['id']}/slots", json={'version': 1, **span('12', '14:00', '15:00')})
    target = t.slots(clip['id'])[0][2]
    t.replies.append({'action': 'schedule', 'task_id': clip['id'], 'slot_id': target,
                      'segments': [span('13', '14:00', '15:00')], 'reason': '周六下午可以'})
    result = t.send('周六下午和周日上午都可以')
    assert result['action'] == 'schedule' and '01-13 14:00' in result['text'], result
    assert t.slots(clip['id']) == [(at('13', '14:00'), at('13', '15:00'), target)]
    assert len(t.slots(clip2['id'])) == len(t.slots(other['id'])) == 1
    assert user.get(f"/api/tasks/{clip['id']}").json()['due_date'] == '2035-01-14'
    assert user.get('/api/settings/preferences').json()['weekdays'] == [0, 1, 2, 3, 4]


def test_schedule_adds_time_to_an_existing_task_and_accepts_evenings(user, monkeypatch):
    t = talk(user, monkeypatch)
    a = task(user, '急报价')
    t.replies.append({'action': 'schedule', 'task_id': a['id'], 'segments': [span('08', '20:00', '21:00')]})
    assert t.send('急报价今晚做一小时')['action'] == 'schedule'
    assert [(s, e) for s, e, _ in t.slots(a['id'])] == [(at('08', '20:00'), at('08', '21:00'))]


def test_manual_slot_form_accepts_evening_and_weekend(user):
    a = task(user, '晚上工作')
    b = task(user, '已有安排')
    evening = {'version': 1, **span('13', '20:00', '21:00')}
    assert user.post(f"/api/tasks/{a['id']}/slots", json=evening).status_code == 200
    r = user.post(f"/api/tasks/{b['id']}/slots", json=evening)
    assert r.status_code == 409 and '晚上工作' in r.json()['message']


@pytest.mark.parametrize('stream', [False, True])
def test_occupied_time_goes_back_to_the_model_with_the_latest_calendar(user, monkeypatch, stream):
    t = talk(user, monkeypatch)
    clip = task(user, '剪辑')
    fixed = task(user, '录音')
    user.post(f"/api/tasks/{clip['id']}/slots", json={'version': 1, **span('12', '15:30', '17:00')})
    user.post(f"/api/tasks/{fixed['id']}/slots", json={'version': 1, 'kind': 'fixed', **span('13', '14:00', '15:00')})
    target = t.slots(clip['id'])[0][2]
    t.replies += [
        {'action': 'schedule', 'task_id': clip['id'], 'slot_id': target, 'segments': [span('13', '14:00', '15:00')]},
        {'action': 'schedule', 'task_id': clip['id'], 'slot_id': target, 'segments': [span('14', '09:00', '10:30')]}]
    result = t.send('周六下午和周日上午都可以', stream)
    assert result['action'] == 'schedule', result
    assert t.slots(clip['id']) == [(at('14', '09:00'), at('14', '10:30'), target)]
    assert len(t.slots(fixed['id'])) == 1 and len(t.seen) == 2
    assert '录音' in t.seen[1][-1]['content'] and 'latest_facts' in t.seen[1][-1]['content']


@pytest.mark.parametrize('stream', [False, True])
def test_unresolved_problem_ends_with_a_plain_question(user, monkeypatch, stream):
    t = talk(user, monkeypatch)
    clip = task(user, '剪辑')
    fixed = task(user, '录音')
    user.post(f"/api/tasks/{clip['id']}/slots", json={'version': 1, **span('12', '15:30', '17:00')})
    user.post(f"/api/tasks/{fixed['id']}/slots", json={'version': 1, 'kind': 'fixed', **span('13', '14:00', '15:00')})
    target = t.slots(clip['id'])[0][2]
    t.replies += [{'action': 'schedule', 'task_id': clip['id'], 'slot_id': target, 'segments': [span('13', '14:00', '15:00')]}] * 3
    result = t.send('挪到周六下午', stream)
    assert result['action'] == 'clarify' and '录音' in result['text'], result
    assert 'schedule_conflict' not in result['text'] and len(t.seen) == 3
    assert t.slots(clip['id'])[0][:2] == (at('12', '15:30'), at('12', '17:00'))


def test_manual_change_is_reread_before_anything_moves(user, monkeypatch):
    t = talk(user, monkeypatch)
    clip = task(user, '剪辑')
    user.post(f"/api/tasks/{clip['id']}/slots", json={'version': 1, **span('12', '15:30', '17:00')})
    target = t.slots(clip['id'])[0][2]

    def moved_meanwhile(messages):
        from app.db import engine, query
        with engine.begin() as c:  # the person moved it in the calendar while the model was thinking
            query(c, 'UPDATE slots SET start_at=:a,end_at=:b WHERE id=:s',
                  a=datetime.fromisoformat(at('12', '10:00')), b=datetime.fromisoformat(at('12', '11:00')), s=target)
            query(c, 'UPDATE tasks SET version=version+1 WHERE id=:t', t=clip['id'])
        return {'action': 'schedule', 'task_id': clip['id'], 'slot_id': target, 'segments': [span('13', '14:00', '15:00')]}

    t.replies += [moved_meanwhile, {'action': 'schedule', 'task_id': clip['id'], 'slot_id': target,
                                   'segments': [span('14', '09:00', '10:30')]}]
    result = t.send('挪到周日上午')
    assert result['action'] == 'schedule' and len(t.seen) == 2, result
    assert t.slots(clip['id']) == [(at('14', '09:00'), at('14', '10:30'), target)]


def test_progress_is_applied_as_the_model_understood_it(user, monkeypatch):
    t = talk(user, monkeypatch)
    a = task(user, '剪辑')
    t.replies.append({'action': 'report_progress', 'task_id': a['id'], 'status': 'paused'})
    assert t.send('那个先停了？我想想')['action'] == 'report_progress'
    assert user.get(f"/api/tasks/{a['id']}").json()['status'] == 'paused'


def test_restriction_comes_from_the_model_not_from_keywords(user, monkeypatch):
    t = talk(user, monkeypatch)
    a = task(user, '不可动会议')
    t.replies.append({'action': 'update_task', 'task_id': a['id'],
                      'patch': {'constraint_note': '不可动会议不能动', 'immovable': True}})
    assert t.send('不可动会议不能动')['action'] == 'update_task'
    saved = user.get(f"/api/tasks/{a['id']}").json()
    assert saved['immovable'] is True and saved['constraint_note'] == '不可动会议不能动'


def test_new_task_leaves_other_tasks_alone(user, monkeypatch):
    t = talk(user, monkeypatch)
    old = task(user, '已有方案', remaining_minutes=30)
    t.replies.append({'action': 'record_task', 'kickoff_mode': 'schedule', 'task': {'title': '客户急件', 'remaining_minutes': 20},
                      'kickoff': [{'task_index': 0, **span('08', '08:30', '08:50'), 'reason': '先处理急件'}]})
    assert t.send('插一个客户急件，还需20分钟')['action'] == 'record_task'
    assert user.get(f"/api/tasks/{old['id']}").json()['version'] == 1 and not t.slots(old['id'])


@pytest.mark.parametrize('retired', [
    {'action': 'propose', 'order': [{'task_id': 'x'}], 'reason': 'x'},
    {'action': 'apply_decision', 'order': [{'task_id': 'x'}], 'reason': 'x'},
    {'action': 'allow_overtime', 'task_id': 'x', 'start': at('08', '20:00'), 'end': at('08', '21:00')},
    {'action': 'add_constraint', 'task_id': 'x'},
    {'action': 'reject'},
    {'action': 'move_slot', 'slot_id': 's', 'windows': [span('13', '14:00', '15:00')], 'segments': [span('13', '14:00', '15:00')]},
])
def test_retired_actions_are_not_part_of_the_contract(retired):
    from app import ai
    with pytest.raises(ValidationError):
        ai.Action.validate_python(retired)


def test_unknown_action_is_corrected_by_the_model(user, monkeypatch):
    t = talk(user, monkeypatch)
    t.replies += [{'action': 'propose', 'order': [{'task_id': 'x'}, {'task_id': 'x'}], 'reason': '两个窗口'},
                  {'action': 'clarify', 'question': '你想调整的是哪一段安排？'}]
    result = t.send('周六下午和周日上午都可以')
    assert result['action'] == 'clarify' and len(t.seen) == 2 and 'not_saved' in t.seen[1][-1]['content']
