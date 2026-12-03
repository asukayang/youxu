import uuid


def test_record_two_deadlines_without_booking_time(user, monkeypatch):
    from app import ai
    from datetime import datetime
    monkeypatch.setattr(ai, 'now', lambda: datetime.fromisoformat('2032-01-05T15:00:00+08:00'))
    output = {'action':'clarify', 'question':'测试？'}
    monkeypatch.setattr(ai,'completion',lambda *args: output)
    assert user.put('/api/settings/model',json={'api_key':'local-test-only','model':'test'}).status_code == 200
    output = {'action':'record_tasks','tasks':[{'title':'生成片段','due_at':'2032-01-06T17:00:00+08:00'},{'title':'剪辑成片','due_date':'2032-01-09'}]}
    output['advice'] = '如果已有可用素材，可以先剪一段样片给同事确认。'
    body = {'text':'明天下班前生成片段，周末前剪辑成片','request_id':uuid.uuid4().hex}
    r = user.post('/api/chat/messages',json=body)
    assert r.status_code == 200, r.text
    assert output['advice'] in r.json()['text'] and '15:00' not in r.json()['text'] and 'candidate' not in r.json()
    assert user.post('/api/chat/messages',json=body).json() == r.json()
    tasks = [t for t in user.get('/api/tasks').json()['items'] if t['title'] in ('生成片段','剪辑成片')]
    assert len(tasks)==2 and not any(t['immovable'] for t in tasks)
    assert next(t for t in tasks if t['title']=='剪辑成片')['due_date']=='2032-01-09'
