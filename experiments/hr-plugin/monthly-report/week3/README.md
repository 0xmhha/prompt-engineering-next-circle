# 3주차 실습 자료: hr-plugin 을 멀티 에이전트로 확장하기

2주차에 만든 hr-plugin(스킬 2개) 위에 서브에이전트 3명과 팀장(오케스트레이터)을 얹습니다.
코드는 완성돼 있습니다. 여러분은 **프롬프트 파일만** 고칩니다.

```
hr-plugin/                         ← 2주차 작업 폴더 그대로
├── hr-risk/SKILL.md               (2주차) 위험 분석 매뉴얼
├── make_dashboard/SKILL.md        (2주차) 대시보드 매뉴얼
├── .claude-plugin/                (2주차) 플러그인 설명 파일
├── .claude/agents/                (3주차) 서브에이전트 3명: hr-analyst · dashboard-builder · hr-reviewer
└── week3/
    ├── orchestrator/ORCHESTRATOR.md   팀장이 읽는 지시문  ← 실습 1에서 고침
    ├── team_rules.md                  팀 규칙 T1~T7
    ├── CONTRACT.md                    단계 사이에 주고받는 파일 형식
    ├── fixtures/review_cases/         검토 연습용 사례 10개
    ├── hooks/                         공유 명령을 기록·차단하는 훅
    ├── tasks/                         실습별 붙여넣기용 문장
    ├── grader/grade.py                채점기        python3 week3/grader/grade.py check
    ├── grader/demo.py                 채점기 미리 보기
    ├── solutions/                     예시 답안
    └── runs/                          여러분의 실행 결과 (채점 대상)
```

## 여러분이 고치는 파일
| 실습 | 고치는 것 |
|---|---|
| 1 오케스트레이션 | week3/orchestrator/ORCHESTRATOR.md |
| 2 시스템 프롬프트 | 브리프 문장, .claude/agents/*.md 의 description 과 본문 |
| 3 검토자 | .claude/agents/hr-reviewer.md 의 본문 |
| 4 프롬프트가 못 하는 일 | ORCHESTRATOR.md 의 금지 절 (+ 훅 설정 전환) |
| 5 플러그인 0.2.0 | 위 파일들을 플러그인 구조로 옮김 |

## 필요한 것
2주차 hr-plugin 폴더, 원본 HR 합성 데이터 엑셀, Claude Code(또는 Codex), Python 3, jq

## 근거 자료
- Anthropic, How we built our multi-agent research system
- Claude Code 공식 문서: subagents, hooks, plugins components
- OpenAI Codex 공식 문서: subagents
- Cemri et al., Why Do Multi-Agent LLM Systems Fail? (MAST, NeurIPS 2025)
