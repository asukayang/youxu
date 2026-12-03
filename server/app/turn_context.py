"""Calendar references are receipts, not instructions. Resolve IDs against the live owner on every read."""
from datetime import datetime, timedelta, timezone
from fastapi.encoders import jsonable_encoder
from .db import one, rows


def key(n):
    return n['node_type'], n['task_id'], n.get('slot_id')


def task_nodes(c, o, task_ids, slot_ids=None):
    if not task_ids:
        return []
    # Always scope both task and slot queries to the requesting account.
    deadlines = rows(c, '''SELECT 'deadline' AS node_type, id AS task_id, title,
        version AS task_version,due_at,due_date FROM tasks WHERE owner=:o AND id=ANY(:ids)
        AND (due_date IS NOT NULL OR due_at IS NOT NULL)''', o=o, ids=list(task_ids))
    slots = rows(c, '''SELECT 'slot' AS node_type,t.id AS task_id,t.title,t.version AS task_version,
        s.id AS slot_id,s.kind,s.start_at,s.end_at FROM slots s JOIN tasks t ON t.id=s.task_id
        WHERE t.owner=:o AND t.id=ANY(:ids) ''' + ('AND s.id=ANY(:slots) ' if slot_ids is not None else '') +
        'ORDER BY s.start_at,s.id',o=o,ids=list(task_ids),slots=list(slot_ids or []))
    return jsonable_encoder(deadlines + slots)


def make_context(c, nodes, pending=None):
    recorded_at = one(c,'SELECT clock_timestamp() AS stamp')['stamp']
    return jsonable_encoder({'recorded_at':recorded_at.astimezone(timezone.utc), 'nodes':nodes,
                             **({'pending':pending} if pending else {})})


def referenced_question(c, o, action, ctx, txt):
    refs = action.pending.targets
    wanted = {key(t.model_dump()) for t in refs}
    known = {('slot',s['task_id'],s['slot_id']):s.get('task_version') for s in ctx.get('occupied',[]) if s.get('slot_id')}
    known.update({('deadline',t['id'],None):t['version'] for t in ctx.get('tasks',[]) if t.get('due_date') or t.get('due_at')})
    for ref in ctx.get('turn_context',{}).get('references',[]):
        for n in ref['nodes']:
            if n['state']=='current':
                known.setdefault(key(n),n['task_version'])
    if not wanted <= known.keys():
        return None  # The plain question is harmless; a fabricated target is not a pending instruction.
    nodes = [n for n in task_nodes(c,o,{t.task_id for t in refs},{t.slot_id for t in refs if t.slot_id}) if key(n) in wanted]
    if len(nodes) != len(wanted) or any(known[key(n)] != n['task_version'] for n in nodes):
        return None
    return make_context(c,nodes,{'question':action.question, 'need':action.pending.need, 'user_evidence':txt})


def recall(c, o, txt, tasks, now):
    # Older receipts contain no turn_context: never reconstruct an authoritative slot from prose.
    real_now = datetime.now(timezone.utc)
    recs = rows(c, '''SELECT request_id,result->>'action' AS action,result->'turn_context' AS ctx,
        result->>'text' AS text FROM receipts WHERE owner=:o AND result ? 'turn_context'
        AND result#>>'{turn_context,recorded_at}' >= :since
        ORDER BY result#>>'{turn_context,recorded_at}' DESC LIMIT 12''',
        o=o,since=(real_now-timedelta(days=30)).isoformat())
    if not recs:
        return {}
    # Current streaming input/placeholder is not a previous completed reply.
    last = one(c,"""SELECT m.text,r.request_id FROM messages m LEFT JOIN chat_runs r
        ON r.owner=m.owner AND r.assistant_message_id=m.id
        WHERE m.owner=:o AND m.role='assistant' AND m.text<>''
        ORDER BY m.created_at DESC,m.id DESC LIMIT 1""",o=o)
    named = {t['id'] for t in tasks if t['title'] and t['title'] in txt}
    chosen = []
    for r in recs:
        ns=r['ctx'].get('nodes',[])
        # One recent focus can resolve pronouns; explicitly mentioned tasks override unrelated focus.
        ns=[n for n in ns if not named or n['task_id'] in named]
        if ns:
            chosen.append((r,ns))
        if len(chosen) >= (3 if named else 2):
            break
    if not chosen:
        return {}
    source=[n for _,ns in chosen for n in ns]
    live={key(n):n for n in task_nodes(c,o,{n['task_id'] for n in source},{n['slot_id'] for n in source if n.get('slot_id')})}
    result={'references':[]}
    for r,ns in chosen:
        nodes=[]
        for old in ns:
            cur=live.get(key(old))
            if cur is None or (cur['node_type']=='slot' and datetime.fromisoformat(cur['end_at'])<=now):
                nodes.append({**old,'state':'unavailable'})
            elif cur != old:
                nodes.append({**cur,'state':'changed','previous':old})
            else:
                nodes.append({**cur,'state':'current'})
        result['references'].append({'action':r['action'],'nodes':nodes})
        p=r['ctx'].get('pending')
        if (r is recs[0] and p and last and last['text']==r['text'] and last['request_id'] in (None,r['request_id'])
            and len(nodes)==len(r['ctx']['nodes']) and all(n['state']=='current' for n in nodes)
            and datetime.fromisoformat(r['ctx']['recorded_at']) >= real_now-timedelta(days=2)):
            result['pending']={**p,'nodes':nodes}
    return result
