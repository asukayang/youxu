import httpx
import pytest

@pytest.mark.parametrize('first,reason', [('', 'stop'), ('{"x":', 'length'), ('not json', 'stop')])
def test_recovers_before_executing_any_action(api, monkeypatch, first, reason, caplog):
    from app import ai
    replies = iter([(first, reason), ('{"answer":"ok"}', 'stop')])
    def post(self, url, **kwargs):
        content, finish = next(replies)
        return httpx.Response(200, request=httpx.Request('POST', url), json={'choices':[{'finish_reason':finish,'message':{'content':content}}]})
    monkeypatch.setattr(httpx.Client, 'post', post)
    assert ai.completion({'base_url':'https://example.test','model':'test'}, 'dummy', []) == {'answer':'ok'}
    assert 'model_reply' in caplog.text
    assert 'not json' not in caplog.text
