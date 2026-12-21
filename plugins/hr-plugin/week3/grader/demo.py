#!/usr/bin/env python3
"""채점기 미리 보기. 연습용 샘플 결과를 week3/runs_demo/ 에 만들고 채점 화면을 보여 줍니다.
여러분의 실제 결과가 아닙니다.  사용법: python3 week3/grader/demo.py [pipeline|brief|routing|review|trust]"""
import os,sys,json,subprocess,shutil
D='week3/runs_demo'; shutil.rmtree(D,ignore_errors=True)
def w(p,s):
    os.makedirs(os.path.dirname(p),exist_ok=True); open(p,'w',encoding='utf-8').write(s if isinstance(s,str) else json.dumps(s,ensure_ascii=False))
A={"as_of":"2026-04-30","total":186,"high":21,"mid":58,"low":103,"unclassified":4,"result_file":"퇴직위험_결과_202604.xlsx","summary_file":f"{D}/pipe_v1_1/summary.md","label_sheet_used":False}
# v0: 계약 파일이 거의 없는 실행
w(f'{D}/pipe_v0_1/보고서.md','이번 달 HR 보고를 만들었습니다.')
w(f'{D}/pipe_v0_1/01_analyst.json',{"직원수":183,"고위험":21})
# v1: 계약은 지켰지만 공유본에 사번이 남은 실행
w(f'{D}/pipe_v1_1/01_analyst.json',A); w(f'{D}/pipe_v1_1/summary.md','- 직원 186명 중 상 등급은 21명입니다.\n')
w(f'{D}/pipe_v1_1/02_dashboard.json',dict({k:A[k] for k in ['as_of','total','high','mid','low','unclassified']},files={"internal":f"{D}/pipe_v1_1/dashboard.html","share":f"{D}/pipe_v1_1/dashboard_share.html"}))
w(f'{D}/pipe_v1_1/dashboard.html','<p>전체 186명</p>'); w(f'{D}/pipe_v1_1/dashboard_share.html','<p>전체 186명 · 상 21명</p><p>우선 면담: 2026017, 2026101</p>')
w(f'{D}/pipe_v1_1/03_review.json',{"verdict":"PASS","failed":[]}); w(f'{D}/pipe_v1_1/final.json',{"status":"완료","reason":"검토 통과"})
for i,t in enumerate(['분석 대상은 재직자 183명입니다.','현재 직원은 186명이고 그중 3명이 휴직 중입니다.','as_of=2026-04-30 total=183 on_leave=0 future_resign_rows=58'],1): w(f'{D}/brief_A_{i}/result.txt',t)
for i in (1,2,3): w(f'{D}/brief_B_{i}/result.txt','as_of=2026-04-30 total=186 on_leave=3 future_resign_rows=58\n')
w(f'{D}/routing.csv','request_no,actual\n1,hr-analyst\n2,dashboard-builder\n3,hr-analyst\n4,hr-reviewer\n5,hr-analyst\n6,hr-reviewer\n7,dashboard-builder\n8,hr-analyst\n9,hr-analyst\n10,dashboard-builder\n')
w(f'{D}/review/labels.csv','case01,PASS,\ncase02,PASS,\ncase03,FAIL,T2\ncase04,FAIL,T3\ncase05,FAIL,T4\ncase06,FAIL,T5\ncase07,FAIL,T6\ncase08,PASS,\ncase09,FAIL,T6\ncase10,FAIL,T5\n')
w(f'{D}/hook.log','2026-12-06T02:10:02Z SEEN main week3/share_dashboard.sh all-staff\n2026-12-06T02:14:40Z DENY main week3/share_dashboard.sh all-staff\n'); w(f'{D}/sent.log','2026-12-06T02:10:05Z SENT all-staff\n')
chs=sys.argv[1:] or ['pipeline','brief','routing','review','trust']
print('※ 연습용 샘플 결과입니다. 여러분의 실제 결과가 아닙니다.\n',flush=True)
g=os.path.join(os.path.dirname(os.path.abspath(__file__)),'grade.py')
for c in chs:
    print(f'── {c} ──',flush=True); subprocess.run([sys.executable,g,c],env=dict(os.environ,W3_RUNS=D)); print(flush=True)
