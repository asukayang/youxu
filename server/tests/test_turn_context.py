from datetime import datetime
from uuid import uuid4
import pytest


@pytest.fixture
def setup_turn(api, monkeypatch):
    from app import ai
    from app.db import engine, lock, query, record
    monkeypatch.setattr(ai, 'now', lambda: datetime.fromisoformat('2035-01-08T08:00:00+08:00'))
    with engine.connect() as c:
        tx = c.begin()
        lock(c, 'admin')
        def execute(action, txt=''):
            ctx = ai.facts(c, 'admin', txt)
            result = ai.execute(c, 'admin', ai.Action.validate_python(action), txt, ctx)
            record(c,'admin',uuid4().hex,['chat',txt],result)
            query(c, "INSERT INTO messages(id,owner,role,text,created_at) VALUES(:id,'admin','assistant',:t,clock_timestamp())",id=uuid4().hex,t=result['text'])
            return result
        yield c,execute,lambda txt:ai.facts(c,'admin',txt)
        tx.rollback()


def booked(execute):
    return execute({'action':'record_task','task':{'title':'测试粗剪','due_date':'2035-01-10'},'kickoff_mode':'schedule','kickoff':[{'task_index':0,'reason':'先核对素材','start':'2035-01-08T09:03:00+08:00','end':'2035-01-08T09:37:00+08:00'}]})


def test_actual_slot_and_deadline_separate_from_advice(setup_turn):
    c,execute,facts=setup_turn
    r=booked(execute)
    nodes=r.get('turn_context',{}).get('nodes',[])
    assert {n['node_type'] for n in nodes}=={'slot','deadline'}
    slot=next(n for n in nodes if n['node_type']=='slot')
    live=next(s for s in facts('刚才的粗剪')['occupied'] if s.get('slot_id')==slot['slot_id'])
    assert live['task_id']==slot['task_id'] and live['task_version']==slot['task_version']
    assert 'turn_context' not in execute({'action':'answer','text':'建议周六试剪'})
    for i in range(10): execute({'action':'answer','text':str(i)})
    f=facts('测试粗剪怎么安排的？')
    assert r['text'] not in [m['text'] for m in f['recent']]
    assert any(n['slot_id']==slot['slot_id'] and n['state']=='current' for ref in f['turn_context']['references'] for n in ref['nodes'] if n['node_type']=='slot')


def test_question_resolved_against_owner_calendar_and_only_last_is_pending(setup_turn):
    from app import ai
    from app.db import query
    c,execute,facts=setup_turn
    n=next((n for n in booked(execute).get('turn_context',{}).get('nodes',[]) if n['node_type']=='slot'),None)
    assert n is not None
    q={'action':'clarify','question':'希望移到哪个窗口？','pending':{'need':'windows','targets':[{k:n[k] for k in ('task_id','node_type','slot_id')}]}}
    r=execute(q, '周五这段别动期限，只改时段')
    assert r['turn_context']['nodes'][0]['start_at']==n['start_at']
    pending=facts('周末都行')['turn_context']['pending']
    assert pending['need']=='windows' and pending['user_evidence']=='周五这段别动期限，只改时段'
    assert [x['slot_id'] for x in pending['nodes']]==[n['slot_id']]
    query(c,"INSERT INTO accounts(username,password_hash) VALUES('ctx-isolated','unused')")
    assert 'turn_context' not in ai.facts(c,'ctx-isolated','周末都行')
    execute({'action':'answer','text':'谈谈别的事情。'})
    assert 'pending' not in facts('周末都行')['turn_context']
    query(c,"UPDATE slots SET start_at=start_at+interval '2 minutes' WHERE id=:s",s=n['slot_id'])
    changed=next(x for ref in facts('测试粗剪')['turn_context']['references'] for x in ref['nodes'] if x['node_type']=='slot')
    assert changed['state']=='changed' and changed['previous']['start_at']!=changed['start_at']
    query(c,'DELETE FROM slots WHERE id=:s',s=n['slot_id'])
    assert any(x['state']=='unavailable' for ref in facts('测试粗剪')['turn_context']['references'] for x in ref['nodes'])
