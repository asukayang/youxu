import httpx
import pytest


BASE = 'https://api.deepseek.com'
PATH = '/api/settings/model'


def test_catalog_reads_draft_without_switching(user, monkeypatch):
    from app import ai
    monkeypatch.setattr(ai, 'completion', lambda *a: {'action': 'clarify', 'question': 'test'})
    assert user.put(PATH, json={'model': 'old', 'api_key': 'fixture-old'}).status_code == 200
    original = user.get(PATH).json()
    calls = []
    def upstream_proxy(self, request):
        calls.append((request.method, str(request.url), request.headers['authorization']))
        return httpx.Response(200, json={'data':[{'id':'new'}, {'id':'new'}, {}, {'id':12}]})
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', upstream_proxy)
    for address, key in [(BASE, None), (BASE+'/v1', 'fixture-new')]:
        r = user.post(PATH+'/models', json={'base_url':address, **({'api_key':key} if key else {})})
        assert r.status_code == 200 and r.json() == {'models':['new']}
    assert calls == [('GET', BASE+'/models','Bearer fixture-old'), ('GET', BASE+'/v1/models','Bearer fixture-new')]
    for method, path in [('post', PATH+'/models'), ('post', PATH+'/test'), ('put', PATH)]:
        assert getattr(user, method)(path,json={'base_url':BASE+'/v1'}).status_code == 422
    assert user.post(PATH+'/models', json={'base_url':'https://localhost'}).status_code == 422
    assert len(calls) == 2 and user.get(PATH).json() == original


@pytest.mark.parametrize('status,body', [(302, {}), (401, {}), (404, {}), (200, {'unexpected':'fixture-sensitive'})])
def test_catalog_failure_is_safe(user, monkeypatch, status, body):
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', lambda self, req: httpx.Response(status, json=body))
    r = user.post(PATH+'/models', json={'base_url':BASE,'api_key':'fixture-sensitive'})
    assert r.status_code == 502 and 'fixture-sensitive' not in r.text
