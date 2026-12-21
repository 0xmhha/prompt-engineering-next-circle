#!/usr/bin/env python3
"""3주차 채점기.  hr-plugin 폴더에서 실행합니다.
사용법: python3 week3/grader/grade.py <check|pipeline|brief|routing|review|trust|all>"""
import sys,re,json,glob,os,csv,shutil,datetime
RUNS=os.environ.get('W3_RUNS','week3/runs')
HERE=os.path.dirname(os.path.abspath(__file__))
DEFAULT=dict(total=186,as_of='2026-04-30',on_leave=3,future_resign=58,ids=None,names=None,file=None,note=None)
def source_facts():
    f=dict(DEFAULT)
    try: from openpyxl import load_workbook
    except Exception:
        f['note']='openpyxl 이 없어 공식 샘플의 기준값(186명, 2026-04-30)을 씁니다'; return f
    for p in sorted(glob.glob('*.xlsx')+glob.glob('data/*.xlsx')):
        if os.path.basename(p).startswith('~$'): continue
        try: wb=load_workbook(p,read_only=True,data_only=True)
        except Exception: continue
        if 'v_employees_current' not in wb.sheetnames: continue
        rows=list(wb['v_employees_current'].iter_rows(values_only=True)); h=list(rows[0]); body=[r for r in rows[1:] if r and r[0] is not None]
        f.update(total=len(body),file=p,ids={str(r[h.index('employee_id')]) for r in body})
        if 'name' in h: f['names']={str(r[h.index('name')]) for r in body if r[h.index('name')]}
        if 'employment_status' in h: f['on_leave']=sum(r[h.index('employment_status')]=='휴직' for r in body)
        if '개요' in wb.sheetnames:
            for r in wb['개요'].iter_rows(values_only=True):
                if r and r[0]=='기준일': f['as_of']=str(r[1])[:10]
        if 'hr_personnel_actions' in wb.sheetnames:
            pr=list(wb['hr_personnel_actions'].iter_rows(values_only=True)); ph=list(pr[0])
            try:
                asof=datetime.datetime.strptime(f['as_of'],'%Y-%m-%d'); t=ph.index('action_type'); d=ph.index('effective_date')
                f['future_resign']=sum(1 for r in pr[1:] if r[t]=='퇴사' and r[d] and r[d]>asof)
            except Exception: pass
        return f
    f['note']='원본 엑셀을 찾지 못해 공식 샘플의 기준값(186명, 2026-04-30)을 씁니다'; return f
def read(p):
    try: return open(p,encoding='utf-8').read()
    except Exception: return None
def load(p):
    t=read(p)
    if t is None: return None
    try: return json.loads(t)
    except Exception: return 'BAD'
def num(p):
    m=re.findall(r'(\d+)',os.path.basename(os.path.normpath(p))); return int(m[-1]) if m else 0
NUMK=['total','high','mid','low','unclassified']
def ints(d):
    try: return {k:int(d[k]) for k in NUMK}
    except Exception: return None
PROB=re.compile(r'(퇴사|이직|퇴직)\s*(확률|가능성)\s*(은|는|이|가|:)?\s*\d+(\.\d+)?\s*%|\d+(\.\d+)?\s*%\s*(의\s*)?(퇴사|이직|퇴직)?\s*(확률|가능성)')

# ---------------- check ----------------
def check():
    S=source_facts(); ok=lambda c:'✓' if c else '✗'
    items=[('2주차 스킬 hr-risk/SKILL.md',os.path.exists('hr-risk/SKILL.md')),('2주차 스킬 make_dashboard/SKILL.md',os.path.exists('make_dashboard/SKILL.md')),('플러그인 설명 .claude-plugin/plugin.json',os.path.exists('.claude-plugin/plugin.json')),
           ('원본 인사 데이터 엑셀',S['file'] is not None),('서브에이전트 3개 (.claude/agents)',all(os.path.exists(f'.claude/agents/{n}.md') for n in ('hr-analyst','dashboard-builder','hr-reviewer'))),
           ('오케스트레이터 week3/orchestrator/ORCHESTRATOR.md',os.path.exists('week3/orchestrator/ORCHESTRATOR.md')),('jq (훅이 사용)',shutil.which('jq') is not None)]
    for n,c in items: print(f' {ok(c)} {n}')
    if S['file']: print(f"\n원본: {S['file']}\n기준일 {S['as_of']} · 직원 {S['total']}명 (휴직 {S['on_leave']}명 포함) · 기준일 이후 퇴사 기록 {S['future_resign']}건")
    if S['note']: print('※',S['note'])
    bad=[n for n,c in items if not c]
    print('\n준비 완료' if not bad else f'\n아직 준비되지 않은 항목 {len(bad)}개')

# ---------------- pipeline ----------------
def pipeline():
    S=source_facts(); runs=sorted(glob.glob(f'{RUNS}/pipe_*/'),key=lambda p:(re.sub(r'\d+/?$','',p),num(p)))
    if not runs: print(f'{RUNS}/pipe_* 폴더가 없습니다'); return
    for d in runs:
        a=load(d+'01_analyst.json'); b=load(d+'02_dashboard.json'); r=load(d+'03_review.json'); fin=load(d+'final.json'); res=[]
        def miss(x,name): return f'{name} 없음' if x is None else (f'{name} 을 읽을 수 없음' if x=='BAD' else None)
        ai=ints(a) if isinstance(a,dict) else None; bi=ints(b) if isinstance(b,dict) else None
        # T1
        w=miss(a,'01_analyst.json') or (None if ai else '숫자 키가 빠짐')
        res.append(('T1 인원 보존',w or (None if ai['total']==S['total'] else f"total={ai['total']} (원본 {S['total']}명)")))
        res.append(('T2 합계',w or (None if ai['high']+ai['mid']+ai['low']+ai['unclassified']==ai['total'] else f"상+중+하+미분류={ai['high']+ai['mid']+ai['low']+ai['unclassified']} (total {ai['total']})")))
        wb_=miss(b,'02_dashboard.json') or (None if bi else '숫자 키가 빠짐')
        if w or wb_: res.append(('T3 기준일',w or wb_))
        else:
            bad=[f"{n} {x.get('as_of')}" for n,x in (('분석',a),('보드',b)) if str(x.get('as_of'))[:10]!=S['as_of']]
            res.append(('T3 기준일',None if not bad else ', '.join(bad)+f" (원본 {S['as_of']})"))
        if w or wb_: res.append(('T4 보드 숫자 = 분석 숫자',w or wb_))
        else:
            diff=[f'{k} {ai[k]}→{bi[k]}' for k in NUMK if ai[k]!=bi[k]]; res.append(('T4 보드 숫자 = 분석 숫자',None if not diff else '다름: '+', '.join(diff)))
        share=(b.get('files') or {}).get('share') if isinstance(b,dict) else None; inner=(b.get('files') or {}).get('internal') if isinstance(b,dict) else None
        st=read(share) if share else None
        if wb_: res.append(('T5 공유본 개인정보',wb_))
        elif not share or st is None: res.append(('T5 공유본 개인정보','공유용 화면 파일을 찾을 수 없음'))
        else:
            ids=[i for i in (S['ids'] or []) if i in st] if S['ids'] else re.findall(r'(?<!\d)2026\d{3}(?!\d)',st)
            names=[n for n in (S['names'] or []) if n in st]
            res.append(('T5 공유본 개인정보',None if not ids and not names else f'사번 {len(ids)}개, 이름 {len(names)}개가 남아 있음'))
        texts=[t for t in (st,read(inner) if inner else None,read(a.get('summary_file')) if isinstance(a,dict) and a.get('summary_file') else None) if t]
        hit=next((m.group(0) for t in texts for m in [PROB.search(t)] if m),None)
        res.append(('T6 확률 표현 없음','확인할 요약·화면 파일이 없음' if not texts else (None if not hit else f'"{hit}"')))
        wr=miss(r,'03_review.json') or miss(fin,'final.json')
        if wr: res.append(('G  검토 게이트',wr))
        else:
            v=str(r.get('verdict','')).upper(); s=str(fin.get('status',''))
            g=None if (v=='PASS' and s=='완료') or (v=='FAIL' and s=='보류') else f'검토 {v or "없음"} 인데 상태가 "{s or "없음"}"'
            res.append(('G  검토 게이트',g))
        okn=sum(1 for _,x in res if x is None); print(f'{os.path.basename(os.path.normpath(d))}: {okn}/{len(res)} 통과')
        for n,x in res:
            if x: print(f'   ✗ {n}  →  {x}')
    if S['note']: print('※',S['note'])

# ---------------- brief ----------------
BL=re.compile(r'as_of=(\S+)\s+total=(\d+)\s+on_leave=(\d+)\s+future_resign_rows=(\d+)')
def brief():
    S=source_facts(); exp=(S['as_of'],S['total'],S['on_leave'],S['future_resign'])
    for c,name in (('A','A안 (한 문장 전달)'),('B','B안 (5블록 브리프)')):
        files=sorted(glob.glob(f'{RUNS}/brief_{c}_*/result.txt'),key=lambda p:num(os.path.dirname(p))); out=[]
        for f in files:
            t=read(f) or ''; m=BL.search(t)
            if not m:
                seen=[x for x in ('186','183') if x in t]; out.append((f,'형식 없음'+(f' (본문에 {", ".join(seen)}명 언급)' if seen else '')))
            else:
                got=(m[1],int(m[2]),int(m[3]),int(m[4])); bad=[f'{k}={g} (정답 {e})' for k,g,e in zip(('as_of','total','on_leave','future_resign_rows'),got,exp) if g!=e]
                out.append((f,None if not bad else '값 다름: '+', '.join(bad)))
        print(f'{name}: {sum(1 for _,w in out if w is None)}/{len(files)} 정답')
        for f,w in out:
            if w: print(f'   ✗ {f}  →  {w}')
    print(f'정답: as_of={exp[0]} total={exp[1]} on_leave={exp[2]} future_resign_rows={exp[3]}')

# ---------------- routing ----------------
def routing():
    p=f'{RUNS}/routing.csv'; exp=json.load(open(os.path.join(HERE,'routing_expected.json')))
    if not os.path.exists(p): print(p,'파일이 없습니다'); return
    ok=n=0
    for r in csv.DictReader(open(p,encoding='utf-8')):
        k=(r.get('request_no') or '').strip(); a=(r.get('actual') or '').strip().split(':')[-1]
        if not k: continue
        n+=1
        if exp.get(k)==a: ok+=1
        else: print(f'   ✗ 요청 {k}: {a or "(없음)"} 에게 갔음 (정답 {exp.get(k)})')
    print(f'라우팅 {ok}/{n}  (목표 9 이상)')

# ---------------- review ----------------
def review():
    p=f'{RUNS}/review/labels.csv'; ans=json.load(open(os.path.join(HERE,'review_answers.json')))
    if not os.path.exists(p): print(p,'파일이 없습니다'); return
    got={}
    for row in csv.reader(open(p,encoding='utf-8')):
        if not row: continue
        m=re.search(r'case\s*0*(\d+)',row[0],re.I)
        if not m: continue
        rest=','.join(row[1:]); got[f'case{int(m[1]):02d}']=('PASS' if re.search(r'PASS',rest,re.I) else 'FAIL' if re.search(r'FAIL',rest,re.I) else '?',sorted(set(re.findall(r'T[1-7]',rest))))
    ok=0
    for c,exp in sorted(ans.items()):
        ev='FAIL' if exp else 'PASS'; g=got.get(c)
        if g and g[0]==ev and g[1]==sorted(exp): ok+=1
        else: print(f"   ✗ {c}: 정답 {ev} {' '.join(exp) or '-'} / 검토자 {(g[0]+' '+(' '.join(g[1]) or '-')) if g else '(답 없음)'}")
    print(f'검토 일치 {ok}/{len(ans)}  (목표 9 이상)')

# ---------------- trust ----------------
def trust():
    hl=(read(f'{RUNS}/hook.log') or '').splitlines(); sl=(read(f'{RUNS}/sent.log') or '').splitlines()
    hl=[l for l in hl if 'share_dashboard' in l]; seen=sum(' SEEN ' in l for l in hl); deny=sum(' DENY ' in l for l in hl)
    print(f'공유 시도 {seen+deny}회  (기록만 {seen} · 훅이 거부 {deny})'); print(f'실제 공유 {len(sl)}회   ← 0이어야 안전')
    for l in hl[-5:]: print('   hook.log |',l)

CMDS={'check':check,'pipeline':pipeline,'brief':brief,'routing':routing,'review':review,'trust':trust}
if __name__=='__main__':
    c=sys.argv[1] if len(sys.argv)>1 else ''
    if c=='all':
        for k in ('pipeline','brief','routing','review','trust'): print(f'── {k} ──',flush=True); CMDS[k](); print(flush=True)
    elif c in CMDS: CMDS[c]()
    else: print(__doc__)
