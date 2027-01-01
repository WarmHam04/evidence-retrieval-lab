"""Run against a fresh disposable database. No client documents or accounts."""
import json
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, role='admin', payload=None):
    req = urllib.request.Request('http://127.0.0.1:18081/'+path,
                                 data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={'Authorization': 'Bearer demo-'+role,
                                          'Content-Type': 'application/json'})
    with HTTP.open(req, timeout=8) as response:
        return json.load(response)


def submit(event):
    return call('documents', payload=dict(zip(('key', 'revision', 'audience', 'title', 'body'), event)))['receipt']


def await_result(receipt, expected):
    for _ in range(100):
        outcome = call('receipts/'+receipt)['outcome']
        if outcome != 'pending':
            assert outcome == expected, (receipt, expected, outcome)
            return
        time.sleep(.1)
    raise TimeoutError(receipt)


def query(role, text):
    return call('search?' + urllib.parse.urlencode({'q': text}), role)


def run():
    for _ in range(80):
        try:
            if call('ready'):
                break
        except OSError:
            pass
        time.sleep(.5)
    else:
        raise TimeoutError("server startup")
    dataset = json.loads((ROOT/'fixtures.json').read_text())
    events = dataset['events']
    jobs = [(submit(e), 'indexed' if e[-1] else 'deleted') for e in events]
    for receipt, expected in jobs:
        await_result(receipt, expected)
    for e, expected in [(events[0], 'stale'), (events[1], 'duplicate'),
                        (events[1][:-1]+['冲突内容'], 'conflict'), (events[-2], 'stale')]:
        await_result(submit(e), expected)
    for role in ('staff', 'lab', 'finance'):
        assert not query(role, '旧流程')
        assert not query(role, '签字单')
        assert not query(role, '冲突内容')
    for role in ('staff','lab'):
        assert all(not h['citation'].startswith('finance@') for h in query(role, '差旅内部复核'))
    assert not query('finance', '研发评审')
    for path, role, body in [('search?q=test', 'unknown', None), ('documents', 'staff', {})]:
        try:
            call(path, role, body)
        except urllib.error.HTTPError as e:
            assert e.code == 403
        else:
            raise AssertionError('unexpected authorization')
    report = []
    for role, text, gold in dataset['queries']:
        found = query(role, text)
        assert found and any(h['vectorRank'] for h in found)
        assert all(h['citation'].split('@')[0] in {'travel','leave',role} for h in found)
        rank = next((k for k,h in enumerate(found,1) if h['citation'].startswith(gold+'#')),None)
        assert rank is not None, (text, found)
        report.append(dict(role=role, query=text, gold=gold, rank=rank, results=found))
        print(role, text, 'rank', rank, found[0]['citation'])
    saved = (ROOT/'replay.html').read_text(encoding='utf8').split('<script id="snapshot" type="application/json">')[1].split('</script>')[0]
    actual = [dict(role=r['role'], query=r['query'], citation=r['results'][0]['citation'],
                   title=r['results'][0]['title'], body=r['results'][0]['excerpt']) for r in report]
    assert actual == json.loads(saved), 'Snapshot differs from live search results'
    # Exercise a second batch, then revoke broad read access on a new revision.
    await_result(submit(['bulk',1,'staff','批量测试','\n'.join('记录'+str(i) for i in range(51))]), 'indexed')
    assert query('staff','记录50')[0]['citation'] == 'bulk@1#51'
    await_result(submit(['bulk',2,'lab','批量测试','记录51']), 'indexed')
    assert not query('staff','记录51')
    assert query('lab','记录51')[0]['citation'] == 'bulk@2#1'

    # Exercise 3-tier org hierarchy (gd_prov -> gz_city -> th_county -> staff),
    # multi-role union (gz_city,finance), and default-deny unfiltered SQL (Text2SQL guard).
    for event in [
        ['county_ops', 1, 'th_county', '县级网点台账', '天河网点月度终端巡检核验记录。'],
        ['city_plan', 1, 'gz_city', '市级调度方案', '广州市区级仓储调拨与复核计划。'],
        ['prov_audit', 1, 'gd_prov', '省级监管通报', '广东省中心跨市专卖督查通报摘要。'],
    ]:
        await_result(submit(event), 'indexed')

    assert call('unfiltered-sql', 'no-claims') == [], 'Unset session claims must default-deny all rows'
    assert not query('no-claims', '报销')

    county_visible = set(call('unfiltered-sql', 'county'))
    city_visible = set(call('unfiltered-sql', 'city'))
    prov_visible = set(call('unfiltered-sql', 'prov'))
    auditor_visible = set(call('unfiltered-sql', 'city-auditor'))

    assert {'travel@2', 'leave@1', 'county_ops@1'} == county_visible, county_visible
    assert {'travel@2', 'leave@1', 'county_ops@1', 'city_plan@1'} == city_visible, city_visible
    assert {'travel@2', 'leave@1', 'county_ops@1', 'city_plan@1', 'prov_audit@1'} == prov_visible, prov_visible
    # Multi-role union: city-auditor (gz_city + finance) sees municipal+county+staff union finance, but NOT prov or lab.
    assert {'travel@2', 'leave@1', 'county_ops@1', 'city_plan@1', 'finance@1'} == auditor_visible, auditor_visible

    (ROOT/'target').mkdir(exist_ok=True)
    (ROOT/'target/report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print('Hit@1', sum(r['rank']==1 for r in report), '/', len(report))
    print('PASS versions, tombstones, conflicts, 3-tier RLS, multi-role union, unfiltered-SQL guard and batching')


if __name__ == '__main__':
    run()
