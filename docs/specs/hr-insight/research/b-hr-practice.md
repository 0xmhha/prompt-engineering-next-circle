# HR practice for flight-risk insight: what HR actually does, what it costs, what to show

> Reviewed 2026-12-07. Corrections are in [verification.md](verification.md) and take precedence over this report.

Scope: desk research for an open-source "HR Insight" Claude Code plugin that reads a Korean HR workbook (~186 employees, 13 teams of 7-21, grades L1-L6, S/A/B/C/D ratings, pay bands, half-year reviews, monthly attendance/overtime, annual leave, training, on-call, two engagement surveys) and flags voluntary-turnover risk for HR.

Conventions: every claim carries a URL or DOI. "Unverified" marks anything I could not confirm in a primary or near-primary source. "Inference" marks my own reasoning from cited facts. Retrieved 2026-12-07.

---

## Summary

- **Cost figures disagree by 10x, so show a range, not one number.** Boushey & Glynn (CAP 2012) found a median of 21% of salary across 27 case studies (range 5.8%-213%); Work Institute uses a "conservative" 33% of base pay; Gallup quotes 0.5x-2x salary without a published method. A small-company tool should let HR enter its own cost multiplier and default to the most transparent figure (CAP 21%, or 33%).
- **Practice converges on a short list of actions:** a proactive manager conversation (stay conversation / 1:1), a pay check against band or market, a career or promotion conversation, a workload fix, and recognition. Gallup's 2023 leaver survey: 42% said their manager or organization could have prevented the exit, and 45% had no proactive conversation about satisfaction or future in the 3 months before leaving.
- **Hard evidence for specific interventions is thin.** The strongest peer-reviewed findings are: high performers with low salary growth quit at very high rates (Trevor, Gerhart & Boudreau 1997), and realistic job previews reduce early turnover (Earnest, Allen & Landis 2011 meta-analysis). Stay interviews rest mainly on practitioner testimony, with no controlled trials found.
- **Vendors show risk by group, not by named person, to line managers.** Workday Peakon assigns risk "to your company segments"; Culture Amp says "Risk is shown at the group level only, never as certainty about a named person" and requires groups of 25+. Visier can list individuals by score, but access is customer-configured. Gartner's analyst warns that "A manager can never un-know that information."
- **Small groups break both privacy and statistics.** Glint hides survey scores below 5 respondents (comments below 10); Culture Amp hides groups below its reporting minimum and can also hide the next-smallest group so no one can subtract their way to an individual. With 13 teams of 7-21 people, team-level turnover rates move by 5-14 points per leaver (inference), so show counts next to percentages.
- **Korean context changes how to read the data.** Statutory leave is tied to tenure (Labor Standards Act Art. 60), so leave usage must be read as a share of each person's entitlement. Employer-driven leave-use promotion (Art. 61) creates year-end spikes. The 52-hour week caps overtime at 12 hours/week (Art. 53). Early attrition is the dominant pattern: KEF 2016 found 27.7% of new graduate hires left within a year, 32.5% in firms under 300 employees.
- **Korean ratings are often forced-distribution.** The MOEL fair-evaluation model guide shows S10/A20/B50/C15/D5 for a B-rated unit. A C/D rating is partly a quota artefact, so the tool should weigh changes in rating and the gap between rating and pay outcome, not the grade alone.
- **Automated decisions about people carry legal duties in Korea.** PIPA Art. 37-2 (in force 2024-03-15) gives people the right to refuse, or ask for an explanation of, fully automated decisions that significantly affect their rights. The tool should position output as decision support for a human, with readable reasons per flag.

---

## 1. How HR acts on retention risk

### What practitioners recommend

- **Proactive manager conversation.** Gallup's 2023 study of 717 U.S. voluntary leavers (fielded Nov 2023, ±5 pts): 42% said their manager or organization "could have done something to prevent them from leaving." 36% did not talk to anyone before resigning. 45% said no manager or leader proactively discussed their job satisfaction, performance or future in the 3 months before leaving. Only 17% discussed "what it would take for them to stay." Source: https://www.gallup.com/workplace/646538/employee-turnover-preventable-often-ignored.aspx
  - The earlier 2019 Gallup article gives 52% "preventable" and 51% "no conversation in prior 3 months". The sample is not stated. https://www.gallup.com/workplace/247391/fixable-problem-costs-businesses-trillion.aspx
- **What leavers say would have kept them (Gallup 2023).** Of the actions leavers named: pay/benefits 30%, more positive manager interactions 21%, fixing organizational issues 13%, career advancement 11%, staffing/workload 9%. Gallup recommends reviewing pay against market, individual development plans, a weekly meaningful conversation, and removing workload barriers. Same URL as above.
- **What exit interviews say (Work Institute 2025 report, 2024 data).** It covers 123,297 exit interviews from 2019-2024, 14,215 of them in 2024, across 175+ companies, mostly collected by a third party after the person left.
  - Preventable reasons: Career Development 18.9%, Health & Family 12.4%, Work-Life Balance 11.9%, Management Behavior 9.7%, Total Rewards 8.2%, Job Characteristics 8.0%, Environment 7.0%.
  - Less preventable: Relocation 8.4%, Retirement 7.4%, Involuntary 6.6%.
  - "Preventable turnover ... accounted for 63% of all exits in 2024."
  - The report argues "Pay Is a Signal, Not a Solution." It also recommends stay interviews and workforce analytics.
  - Source (PDF): https://info.workinstitute.com/hubfs/2025%20Retention%20Report/2025%20Retention%20Report%20-%20Employee%20Retention%20Truths%20in%20Todays%20Workplace.pdf
  - Note the conflict: Gallup's leavers put pay first (30% of named actions), while Work Institute's exit interviews put pay at 8.2%. The two measure different things ("what would have kept you" versus "why did you leave"). Inference: the tool should not assume pay is the default lever.
- **Recognition.** Gallup and Workhuman tracked ~3,500 employees from 2022 to 2024. Well-recognized employees were "45% less likely to have turned over after two years." The data is observational, not causal. https://www.gallup.com/workplace/650174/employee-recognition-low-gallup-workhuman.aspx
- **Burnout and workload.** Gallup's 2018 study of ~7,500 U.S. employees: those who very often or always feel burned out are 2.6x as likely to be actively seeking a different job. https://www.gallup.com/workplace/288539/employee-burnout-causes-cures.aspx ; PDF: https://www.gallup.com/file/workplace/282668/Gallups%20Perspective%20on%20Employee%20Burnout%20Causes%20and%20Cures.pdf

### Peer-reviewed evidence (stronger, but narrower)

- **Pay growth for high performers.** Trevor, Gerhart & Boudreau (1997), J. Applied Psychology 82(1). Sample: 5,143 exempt employees in one firm. Performance and turnover follow a curve: high and low performers quit more than average performers. For high performers, "low salary growth predicted extremely high turnover." Promotions did not change high performers' turnover. Record: https://ecommons.cornell.edu/entities/publication/7dd1115c-022a-4dc6-9af7-7a4a31a0c19a ; working paper: https://core.ac.uk/download/5132188.pdf
  - Design implication (inference): flag "S/A rating + raise at or below the team median + compa-ratio below 1.0" as a specific, actionable pattern.
- **Realistic job previews for early attrition.** Earnest, Allen & Landis (2011), Personnel Psychology 64(4):865-897, doi:10.1111/j.1744-6570.2011.01230.x. Meta-analysis of 52 studies and ~17,000 participants. RJPs reduce voluntary turnover mainly by raising perceived organizational honesty. https://pure.psu.edu/en/publications/effects-of-realistic-job-previews-on-multiple-organizational-outc/
- **Broader reviews (full text not read; cited for orientation only).**
  - Allen, Bryant & Vardaman (2010), "Retaining talent: Replacing misconceptions with evidence-based strategies," Academy of Management Perspectives 24(2):48-64, doi:10.5465/AMP.2010.51827775. It summarizes the relative strength of turnover predictors and evidence-based strategies. https://digitalcommons.memphis.edu/facpubs/12050
  - Rubenstein, Eberly, Lee & Mitchell (2018), "Surveying the forest," Personnel Psychology 71(1):23-65, doi:10.1111/peps.12226. Meta-analysis of turnover antecedents. Effect sizes: unverified (I could not extract the text).
  - Hom, Lee, Shaw & Hausknecht (2017), J. Applied Psychology 102(3):530-545, doi:10.1037/apl0000103. 100-year review covering embeddedness, attitudes and shocks.
- **Stay interviews.** No controlled or peer-reviewed evaluations found. HR Dive says the evidence is "mostly anecdotal." A Challenger, Gray & Christmas figure says only 27% of companies run them (unverified at primary source). https://www.hrdive.com/news/how-hr-can-master-the-art-and-science-of-stay-interviews/522862/ ; APQC discussion: https://www.apqc.org/blog/are-stay-interviews-effective
- **Compa-ratio** = salary ÷ midpoint of the pay range, usually shown as a percentage; below 100% means below the midpoint. Some organizations use the market median instead of the midpoint. https://www.payscale.com/compensation-trends/the-compensation-terms-every-hr-leader-should-know ; https://www.adp.com/resources/articles-and-insights/articles/c/compa-ratio . I found no WorldatWork primary definition (unverified).

---

## 2. Cost of turnover and how practitioners prioritize

### Replacement cost estimates

| Source | Estimate | Method | How contested |
|---|---|---|---|
| Boushey & Glynn, Center for American Progress (2012) | Median 21% of annual salary for all roles except executives and physicians (27 case studies). 20% for workers earning under $50k. Full range 5.8%-213%. | Review of 30 case studies from 11 research papers | The most transparent method. Old (pre-2012 studies), U.S.-only. Executive figures skew the mean upward. https://www.americanprogress.org/article/there-are-significant-business-costs-to-replacing-employees/ ; PDF: https://www.americanprogress.org/wp-content/uploads/2012/11/CostofTurnover.pdf |
| Work Institute Retention Report 2025 | "Conservatively estimated at 33% of an employee's base pay" ($16,500 on $50k) | Not detailed in the report text I extracted | Vendor estimate. Method not shown. Same PDF as above. |
| Gallup (2019, repeated since) | "One-half to two times the employee's annual salary", called "conservative" | No method or underlying study cited in the article | Widely quoted and least transparent. https://www.gallup.com/workplace/247391/fixable-problem-costs-businesses-trillion.aspx |
| SHRM benchmarking (2022) | Average cost-per-hire about $4,683 (median $1,244). Executive average $28,329. | Member benchmarking survey | Covers hiring cost only, not lost productivity or ramp-up. SHRM's own 2025 figures conflict between documents. https://www.shrm.org/topics-tools/news/talent-acquisition/real-costs-recruitment ; https://www.shrm.org/topics-tools/research/2025-recruiting-benchmarking |
| Korea, Incruit (2025) | Direct hiring cost per new hire about KRW 0.5M-3M+ (quoted by Incruit CBO) | Executive quote in press | Anecdotal. Hiring cost only. https://zdnet.co.kr/view/?no=20250508111137 |

Design implications (inference):
- Default the cost view to a user-editable "% of annual salary" parameter. Show low/mid/high scenarios, for example 20% / 33% / 100%, each with its source.
- Compute the cost from the employee's own salary in the workbook. Do not present a cost-of-risk number as a forecast.
- Work Institute says first-year turnover is "roughly 40% of all turnover" and calls it "the costliest" because the company recovers little of its hiring investment. Same PDF.

### Prioritization in practice

- **Regrettable vs. non-regrettable.** Regrettable turnover is the subset of voluntary exits the organization would have preferred to prevent; involuntary exits are excluded. The usual formula is regrettable leavers ÷ average headcount × 100. https://www.surveymonkey.com/learn/employee-feedback/regrettable-turnover/ ; https://www.paylocity.com/resources/glossary/regretted-attrition/
  - Typical criteria for "regretted": top performers, high-potentials, critical roles, hard-to-replace or scarce skills. https://umbrex.com/resources/company-analysis/human-resources/regretted-attrition-rate/
  - ISO/TS 30421:2021 has explicit sections on regrettable vs. non-regrettable turnover (4.7.2-4.7.4) and on criticality segmentation (4.6.3). https://www.iso.org/standard/75372.html (table of contents via https://standards.iteh.ai/catalog/standards/iso/0aab4c51-aad1-45e9-8642-9700376a58c3/iso-ts-30421-2021)
- **High performers.** Trevor et al. (1997) above give the evidence that high performers with poor pay growth are the costliest flight group.
- **Critical roles and team concentration.** ISO/TS 30421 covers retention and average tenure of people in critical positions (sections 5.5-5.6, from the table of contents). I found no published standard for "team concentration risk" (unverified as a named metric). Inference: with teams of 7-21, two or three exits in one team, or several high-risk people in one team, is an operational risk that HR prioritizes. On-call rotations make this sharper, because fewer people share the shifts.
- **Who to act on first (practice pattern, inference from the sources above).** Act first where risk is high and the person is a regretted loss. Then look at teams with clustered risk. Low performers at risk are not a retention priority; they are a performance-management topic.

---

## 3. Standard metrics and definitions

| Metric | Common definition | Source |
|---|---|---|
| Turnover (separation) rate | Separations in period ÷ average headcount in period × 100. Average headcount is often (start + end) ÷ 2. | SHRM: https://www.shrm.org/topics-tools/tools/how-to-guides/how-to-determine-turnover-rate ; worked example: https://builtin.com/recruiting/turnover-rate |
| Quits (voluntary) rate, BLS JOLTS | Quits ÷ employment × 100. Quits are voluntary leavers and exclude retirements and transfers, which count as "other separations." | https://www.bls.gov/news.release/jolts.tn.htm ; https://www.bls.gov/opub/hom/jlt/calculation.htm |
| Korean official equivalent | MOEL Establishment Labor Survey (사업체노동력조사) reports 입직률/이직률 monthly. It splits 이직 into 자발적, 비자발적 and 기타. Example for Dec 2023: voluntary 295k, involuntary 641k, other 58k; 이직률 5.3%. The page gives no formula. | https://www.moel.go.kr/news/enews/report/enewsView.do?news_seq=16147 |
| Voluntary turnover rate | Voluntary separations ÷ average headcount × 100 | ISO/TS 30421 §4.7.3 (TOC only); JOLTS quits above |
| Regrettable turnover rate | Regretted voluntary leavers ÷ average headcount × 100. Some sources divide by total headcount instead. | SurveyMonkey and Paylocity links above |
| Annualized rate | No authoritative source found. The common practice is YTD rate × 12 ÷ months elapsed, or summing the monthly rates. | Unverified. Summing monthly rates is described at https://shrm.org/resourcesandtools/tools-and-samples/hr-qa/pages/turnovercalculations.aspx |
| First-year (new-hire) attrition | Hires in a cohort who left within 12 months ÷ hires in that cohort × 100. An alternative is new-hire leavers ÷ all leavers. | https://www.salary.com/blog/how-to-calculate-your-employee-turnover-rate ; https://www.aihr.com/blog/new-hire-turnover/ (vendor sources, not a standards body) |
| Retention rate | ISO/TS 30421 §5.2 defines a retention rate metric, plus position-based retention and average tenure. Exact formula: unverified (paywalled). The common vendor form is employees present at both period start and end ÷ headcount at start × 100. | https://www.iso.org/standard/75372.html |
| ISO 30414 | Framework for human capital reporting. Detailed turnover and retention metrics sit in the companion ISO/TS 30421:2021. | https://www.iso.org/standard/75372.html ; https://committee.iso.org/news/ref2689.html |

Design implications (inference):
- Always state the numerator, the denominator and the period on the dashboard.
- Separate voluntary from involuntary exits. The workbook needs a separation-reason field; if it is missing, say so instead of guessing.
- For 186 people, one leaver moves the company rate by about 0.5 points and a 7-person team's rate by about 14 points. Show "n leavers / headcount" beside every rate and avoid ranking teams by rate alone.

---

## 4. What people-analytics products show, and what they avoid

### What they show

- **Workday Peakon.** "Attrition Prediction uses your survey and employee data to assign attrition risk level to your company segments." Risk is computed per employee internally and averaged per segment.
  - Inputs: engagement (eNPS), Loyalty, Growth, participation rate, tenure band.
  - Levels are relative to the company average: Severe (top 10%), High (top 25%), Above average, Below average, Low, Minimal. Past resignations are shown for context only.
  - "Customers are responsible for understanding and complying with any legal obligations."
  - https://doc.workday.com/peakon/en-us/workday-peakon-employee-voice/insights/reporting/attrition-prediction-methodology.html
- **Culture Amp Retention Insights.** Views: an overview of engagement, retention and turnover over time; "retention motivators" (the experiences most linked to desire to stay or leave); turnover by group; "significant turnover" groups (statistically above the parent group); filters by any demographic combination.
  - Minimum group size is 25 for significance tests and drill-down. Turnover uses a 12-month window. It uses an intent-to-stay item ("I see myself working at [company] in two years time").
  - https://support.cultureamp.com/en/articles/7916907-retention-insights
- **Culture Amp turnover-risk insight (early access).** "Risk is shown at the group level only, never as certainty about a named person." Hotspots need ≥25 employees, and restricted roles covering fewer than 100 employees may not see the insight. Visible to account admins and Insights roles. Inputs: intent-to-stay, tenure, manager changes.
  - https://intercom.help/culture-amp/en/articles/15515532-msi-insight-turnover-risk-early-access
- **Visier.** Its resignation model ranks individuals ("Detailed View is a list of employees sorted by their prediction scores"). Scores refresh weekly. The vendor claims up to 17x and on average 5x better than guessing, measured as how many of the top-ranked people left in the next year.
  - Visier advises excluding sensitive attributes such as age and gender, excluding backdated data, and limiting training data to the relevant population, for example permanent staff.
  - https://docs.visier.com/developer/Visier%20People%20Metrics/predictions/predictions%20strengths%20and%20limitations.htm ; https://www.visier.com/solutions/retention/
  - Who sees individual scores depends on customer permissions. I found no published default (unverified).
- **SAP SuccessFactors.** Native Flight Risk Prediction was documented as beta (undated note). An SAP Analytics Cloud use case gives managers "visibility into factors that influence individual employee's flight risk" plus what-if analysis on merit, bonus and role changes. https://userapps.support.sap.com/sap/support/knowledge/en/2550482 ; https://blogs.sap.com/2021/05/10/taking-control-of-analytics-hr-use-cases-for-sap-analytics-cloud/
- **Oracle.** Not researched in depth (unverified).

### Standard views and filters (consolidated)

1. **Org headline tiles:** headcount, voluntary turnover rate (trailing 12 months and annualized), regrettable turnover, first-year attrition, each with n.
2. **Trend over time:** monthly or quarterly turnover and engagement, with survey dates marked.
3. **Turnover / risk by group:** team, grade, tenure band, rating, location. Sorted, with a flag for "significantly above parent" where the group is large enough.
4. **Drivers / motivators:** which factors are most associated with leaving or intent to stay, for the org or a large group.
5. **Risk distribution by segment:** relative risk levels versus the company average (Peakon style).
6. **Individual list (HR-only, permissioned):** people ranked by risk with contributing factors (Visier, SAP).
7. **Filters:** org unit, grade, tenure band, performance band, demographic attributes that HR has uploaded, time window.
8. **Drill-down:** org → team → (HR only) person. The drill-down is disabled below a minimum group size.

### What they deliberately avoid

- **Individual risk shown to line managers.** Peakon works at segment level. Culture Amp says "never as certainty about a named person." SHRM's 2020 article quotes Gartner's Helen Poitevin: "A manager can never un-know that information or un-see it." She recommends aggregated reporting. https://www.shrm.org/resourcesandtools/hr-topics/technology/pages/dangers-using-predictive-analytics-employee-flight-risk.aspx
- **Small groups.**
  - Viva Glint hides rated scores for groups below 5 by default (admins can lower it to 3 or 4). Comments are hidden below 10. A suppression setting hides the next-smallest group. https://learn.microsoft.com/en-us/viva/glint/reports/confidentiality-suppression-reports ; https://learn.microsoft.com/en-us/viva/glint/setup/manage-confidentiality-thresholds
  - Viva Insights cannot be set below 5. https://learn.microsoft.com/en-us/viva/insights/Privacy/Privacy-considerations
  - Culture Amp hides groups below the reporting minimum. Its Basic and Strong protection also hides the next-smallest group to block subtraction attacks. https://support.cultureamp.com/en/articles/7048386-confidentiality-protections-in-reporting
- **Sensitive attributes as model inputs** (age, gender): Visier's limitations page above.
- **Non-exportable overviews:** Culture Amp's retention overview "can't be exported" (support page above).

---

## 5. Korean HR context

- **Statutory annual leave (근로기준법 제60조).**
  - 15 days after a year with ≥80% attendance.
  - Under 1 year, or under 80% attendance: 1 day per month of full attendance, up to 11 days.
  - From the 3rd year on, 1 extra day per 2 years, capped at 25 days.
  - Leave lapses 1 year after accrual unless the employer caused the non-use.
  - The 2017 amendment (in force 2018-05) removed the rule that deducted first-year days from the 15. MOLEG's 2024 interpretation confirms 11 + 15 days in the first two years.
  - Sources: https://www.korea.kr/news/policyNewsView.do?newsId=148868082 ; https://moleg.go.kr/lawinfo/nwLwAnInfo.mo?cs_seq=439730 ; article text: https://ko.wikisource.org/wiki/%EA%B7%BC%EB%A1%9C%EA%B8%B0%EC%A4%80%EB%B2%95 (authoritative text: https://www.law.go.kr)
  - Design implication (inference): compute leave usage as used ÷ that person's entitlement. Exclude employees under 1 year from 15-day comparisons, and handle hire-date-based versus fiscal-year-based accrual.
- **Leave-use promotion (근로기준법 제61조).** If the employer follows the written promotion procedure (first notice about 6 months before expiry, then designating dates), it does not owe pay for unused leave. A Supreme Court ruling (2019다279283, 2020-02-27) shows that informal encouragement is not enough. https://www.law.go.kr/LSW/precInfoP.do?precSeq=226147 ; explainer: https://www.bizforms.co.kr/365guide/view.asp?number=151
  - Design implication (inference): leave usage clusters late in the leave year under promotion. Low usage can mean overload, or a preference for payout where no promotion is done. Neither reading justifies a risk flag by itself. Compare within a team and against the person's own history.
- **Overtime cap (근로기준법 제53조).** Extension work is up to 12 hours per week by agreement, giving a 40+12 = 52-hour week. Since the Dec 2023 Supreme Court ruling, MOEL (Jan 2024) counts the limit weekly, not daily. https://www.newsis.com/view/NISX20240122_0002600634 ; https://korea.legal/wiki/%EA%B7%BC%EB%A1%9C%EA%B8%B0%EC%A4%80%EB%B2%95-%EC%A0%9C53%EC%A1%B0
  - Design implication: express overtime as weekly hours against the 12-hour cap. Sustained months near the cap are both a burnout signal and a compliance flag, and the two should be shown separately.
- **Evaluation practice.**
  - MOEL's fair HR evaluation model guidebook (2016) shows a distribution of S10/A20/B50/C15/D5 for a unit rated B, with scores of 100/90/80/70/60. Copy (third-party host): https://5240.cloud/wp-content/uploads/2025/12/%EB%85%B8%EB%8F%99%EB%B6%80-%EA%B3%B5%EC%A0%95%EC%9D%B8%EC%82%AC%ED%8F%89%EA%B0%80%EB%AA%A8%EB%8D%B8%EA%B0%80%EC%9D%B4%EB%93%9C%EB%B6%81161130.pdf . An official MOEL URL was not found (unverified as an official copy).
  - Samsung announced a move from strict relative to absolute rating in 2021. SBS Biz (2025) reported that bottom-grade quotas persist internally. https://biz.sbs.co.kr/amp/article/20000217777
  - Hankyung (2026) reports forced-ratio grading tied to raises and pay cuts for the lowest grade in manufacturing and electronics firms, with labour-commission disputes over unfair appraisal. https://www.hankyung.com/article/202607278610i
  - I found no national survey of the actual S/A/B/C/D distribution (unverified).
  - Design implication (inference): under forced distribution, a drop (A→B) or a "C despite strong KPIs" may predict exits better than the grade itself. The half-year cycle gives two data points per year to see that change.
- **Salary negotiation timing.**
  - JobPlanet review analysis: fixed negotiation periods cluster "연초에서 봄 사이" (early year to spring). https://www.jobplanet.co.kr/contents/news-5969
  - Segye (2024, Job Korea data): people considering a move rise in Feb-Mar after dissatisfying results. 59.2% of 632 workers got a raise and 38.4% a freeze. https://www.segye.com/newsView/20240228507676
  - Incruit 2026: 61.4% got raises, averaging 7.5% (unverified at the Incruit primary source; via https://v.daum.net/v/VAlNjw0HCh).
  - Design implication: the period just after pay notification (roughly Q1) is a high-risk window. Running a pay-versus-rating check before notification is the actionable lever.
- **Promotion cycles.** KEF's 2005 survey (396 firms): of those eligible for promotion each year, 44.5% were promoted, falling with seniority (new grad → 대리 57.4%, 차장 → 부장 33.6%). Average time to executive was 22.4 years against a stated 20. https://www.newswire.co.kr/newsRead.php?no=54099 . Old data; I found no recent KEF survey. Annual promotion timing is common practice but unverified by survey.
  - Design implication: time-in-grade beyond the firm's stated minimum (체류연한), especially for S/A performers, is a career-stagnation signal. That maps to Work Institute's top reason (Career Development 18.9%).
- **Early attrition.**
  - KEF 2016 New Hire Survey (306 firms): 27.7% of new graduate hires left within 1 year (2012: 23.6%, 2014: 25.2%). Firms under 300 employees: 32.5%; 300 and over: 9.4%. Cumulative: 4.6% by 1 month, 11.4% by 3 months, 17.5% by 6 months, 22.2% by 9 months. Top reason was failure to adapt to the organization or job (49.1%), then pay and benefits (20.0%). https://m.seoul.co.kr/news/society/2016/06/06/20160606500128
  - Statistics Korea youth supplement (May 2022): 65.6% of wage workers had left their first job, with an average first-job tenure of 1 year 6.8 months. https://www.korea.kr/briefing/policyBriefingView.do?newsId=156517110 . Later years' figures appear in press (working-condition dissatisfaction about 44-46% as the top reason) but are unverified at the primary source.
  - Incruit 2025 (446 HR staff): mismatch with the job was the top reason for early exits (58.9%), then pay (42.5%). Press reports differ on what the 60.9% figure means (unverified). https://www.koreabizreview.com/articles/kbr-legacy-7240
  - Design implication: a mid-size (~186-person) Korean firm sits in the high early-attrition segment. Tenure under 12 months deserves its own view, with onboarding-focused actions.
- **Automated decisions (개인정보 보호법 제37조의2).** In force 2024-03-15. People may refuse, or request an explanation of, fully automated decisions that significantly affect their rights or obligations. https://www.lawtimes.co.kr/news/articleView.html?idxno=194236 ; Shin & Kim newsletter: https://shinkim.com/kor/media/newsletter/pdf/2039
  - Design implication (inference, not legal advice): keep a human in the loop, never auto-trigger HR actions from a score, and give each flag a plain-language reason.

---

## 6. Risk driver → HR action → evidence → who sees it

| Risk driver (from workbook) | Recommended HR action | Evidence | Who should see it |
|---|---|---|---|
| High rating (S/A) with raise at or below peers and/or compa-ratio < ~0.95 | Pay review against band before the annual pay notice; explain the pay decision | Strong: Trevor et al. 1997 (low salary growth → "extremely high turnover" for high performers). Gallup 2023: pay is 30% of the actions leavers say would have kept them. | HR (individual); compensation committee. Manager sees a "pay review recommended for N people in your team" prompt, not a score. |
| Long time-in-grade versus the stated promotion minimum, or a missed promotion despite good ratings | Career or promotion conversation; individual development plan; visible path | Moderate: Work Institute 2025, Career Development the #1 preventable reason at 18.9%. Gallup: career advancement 11% of preventable actions. | HR; the manager gets a talking-point prompt. |
| Sustained overtime near the 12h/week cap; heavy on-call load | Workload rebalancing, staffing, on-call rotation review | Moderate: Gallup burnout 2.6x job-seeking (correlational). Work Institute Work-Life Balance 11.9%. Gallup staffing/workload 9%. Plus Art. 53 compliance. | Manager (team-level aggregates and rotation fairness); HR (individual and compliance) |
| Low engagement or intent-to-stay; decline between the two surveys | Stay conversation / proactive 1:1; act on survey themes | Moderate: Culture Amp calls intent-to-stay its "strongest signal." Gallup: 45% had no proactive conversation. Stay interviews themselves have weak evidence. | Survey results only as aggregates at n ≥ 5 (n ≥ 10 for comments); never individual responses. HR may link to individuals only if the survey was explicitly attributed and consented. |
| Tenure < 12 months | Onboarding check-ins at 1, 3 and 6 months; buddy; job-fit review; realistic job previews in hiring | Strong for RJPs (Earnest et al. 2011). Korean data: KEF 2016 27.7% leave in year 1; Incruit 2025 job mismatch 58.9%. | HR; hiring manager |
| Rating drop (e.g. A → B/C) under relative grading | Feedback and calibration conversation; check whether the drop was a quota effect | Weak/inference: forced-distribution practice (MOEL guide); labour-commission disputes (Hankyung 2026) | HR only (sensitive) |
| Low training participation | Development offer tied to the career conversation | Weak: no direct study found; part of the career-development theme | HR; manager (team aggregates) |
| Low leave usage (as % of entitlement) | Check workload; encourage leave; make sure Art. 61 promotion is done properly | Weak as a turnover signal (inference); legal relevance via Art. 60/61 | HR; manager (team aggregate only) |
| Manager change or high team turnover (cluster) | Manager support or coaching; skip-level conversations; succession and coverage plan | Moderate: Work Institute management-related turnover at a 6-year high (9.6% in 2024). Culture Amp uses manager changes as an input. | HR; department head |
| Low recognition (if the survey measures it) | Recognition practice for managers | Moderate (observational): Gallup/Workhuman, 45% less likely to leave within 2 years | Manager (team aggregate) |

---

## 7. Failure modes of attrition-risk programs

- **Self-fulfilling prophecy.** Managers may stop investing in flagged people, "actually forcing attrition when it could have been avoided" (George LaRocque). https://www.shrm.org/resourcesandtools/hr-topics/technology/pages/dangers-using-predictive-analytics-employee-flight-risk.aspx
- **Manager misuse and untrained conversations.** "Managers typically haven't been trained in how to have difficult conversations" (same SHRM article). The tool becomes the decision-maker instead of an aid (Ben Eubanks, same article).
- **Irreversible disclosure.** "A manager can never un-know that information" (Poitevin, Gartner, same article). Hence group-level views for managers.
- **False positives and alert fatigue.** Poitevin calls 70-80% accuracy realistic, not the 90% vendors claim: "There's a danger in having too many false positives" (same article). Life events can distort scores. Inference: in a 186-person firm, a list of 30 "high risk" names will mostly be people who stay. Limit flags to a short, ranked list with reasons, and show base rates.
- **Missing external factors.** Internal-only models miss market pay, competitor moves and the job market (Matthew Stevenson, Mercer, same article).
- **Survey anonymity breach.** Small groups and filter combinations can reveal individuals. Vendors use minimum group sizes (Glint 5 by default, comments 10; Culture Amp reporting minimum plus next-smallest-group suppression). Joining survey answers to HR records for individual scoring breaks the promise of a confidential survey (inference). Work Institute also warns that "favorable" (top-2-box) scores predict intent to stay poorly. Use "excellent" or top-box answers or explicit intent items (Work Institute 2025 PDF).
- **Bias via sensitive attributes.** Using age or gender as inputs "may inadvertently reinforce subconscious biases" (Visier limitations page).
- **Leakage / backdated data.** Training on data recorded after the event inflates accuracy (Visier limitations page). Inference: in a single workbook snapshot, fields such as "exit date" or post-exit ratings must be excluded from risk features.
- **Low trust and ethics.** A review of people-analytics ethics (Tursunbayeva et al., Personnel Review, doi:10.1108/PR-12-2019-0680) recommends transparency, stakeholder inclusion, respect for privacy, and fair, proportionate data use. https://emerald.com/insight/content/doi/10.1108/PR-12-2019-0680
- **Legal exposure (Korea).** Fully automated decisions with significant effect trigger PIPA Art. 37-2 rights (see section 5).
- **Over-indexing on pay.** Work Institute: "Pay is a signal, not a solution." Pay is 8.2% of exit reasons in its data, though Gallup's leavers name it more often. A pay-only response misses career and management causes.

---

## 8. Design decisions this research supports (inference, for the plugin team)

1. Default audience is HR. The manager view shows team aggregates and suggested conversations, never named scores.
2. Apply minimum-n suppression: survey aggregates need n ≥ 5 and comments n ≥ 10. Suppress the next-smallest group when a filter would allow subtraction. Show turnover as counts plus rate for teams under ~25.
3. Each flag carries 1-3 readable reasons mapped to an action from the table in section 6.
4. Cost estimates use a user-set percentage with cited low/mid/high defaults.
5. Use Korea-specific normalizations: leave as a share of statutory entitlement by tenure, overtime against the 12h/week cap, rating change rather than rating level, and a Q1 pay-notice window.
6. Keep a separate first-year cohort view.
7. Exclude sensitive attributes and post-event fields from scoring.
8. Show the tool's own limits: no external market data, small sample, correlational signals only.

---

## Sources

Cost and practice
- Boushey & Glynn (2012), CAP: https://www.americanprogress.org/article/there-are-significant-business-costs-to-replacing-employees/ ; https://www.americanprogress.org/wp-content/uploads/2012/11/CostofTurnover.pdf
- Gallup (2019), McFeely & Wigert: https://www.gallup.com/workplace/247391/fixable-problem-costs-businesses-trillion.aspx
- Gallup (2024, updated 2026), Tatel & Wigert: https://www.gallup.com/workplace/646538/employee-turnover-preventable-often-ignored.aspx
- Gallup burnout: https://www.gallup.com/workplace/288539/employee-burnout-causes-cures.aspx
- Gallup/Workhuman recognition: https://www.gallup.com/workplace/650174/employee-recognition-low-gallup-workhuman.aspx
- Work Institute 2025 Retention Report: https://info.workinstitute.com/hubfs/2025%20Retention%20Report/2025%20Retention%20Report%20-%20Employee%20Retention%20Truths%20in%20Todays%20Workplace.pdf
- SHRM cost per hire: https://www.shrm.org/topics-tools/news/talent-acquisition/real-costs-recruitment ; https://www.shrm.org/topics-tools/research/2025-recruiting-benchmarking
- SHRM turnover formula: https://www.shrm.org/topics-tools/tools/how-to-guides/how-to-determine-turnover-rate ; https://shrm.org/resourcesandtools/tools-and-samples/hr-qa/pages/turnovercalculations.aspx
- SHRM (2020) dangers of flight-risk analytics: https://www.shrm.org/resourcesandtools/hr-topics/technology/pages/dangers-using-predictive-analytics-employee-flight-risk.aspx
- HR Dive on stay interviews: https://www.hrdive.com/news/how-hr-can-master-the-art-and-science-of-stay-interviews/522862/ ; APQC: https://www.apqc.org/blog/are-stay-interviews-effective

Academic
- Trevor, Gerhart & Boudreau (1997): https://ecommons.cornell.edu/entities/publication/7dd1115c-022a-4dc6-9af7-7a4a31a0c19a ; https://core.ac.uk/download/5132188.pdf
- Earnest, Allen & Landis (2011), doi:10.1111/j.1744-6570.2011.01230.x: https://pure.psu.edu/en/publications/effects-of-realistic-job-previews-on-multiple-organizational-outc/
- Allen, Bryant & Vardaman (2010), doi:10.5465/AMP.2010.51827775: https://digitalcommons.memphis.edu/facpubs/12050
- Rubenstein et al. (2018), doi:10.1111/peps.12226
- Hom et al. (2017), doi:10.1037/apl0000103
- Tursunbayeva et al. (2022), doi:10.1108/PR-12-2019-0680

Standards and metrics
- BLS JOLTS: https://www.bls.gov/news.release/jolts.tn.htm ; https://www.bls.gov/opub/hom/jlt/calculation.htm
- ISO/TS 30421:2021: https://www.iso.org/standard/75372.html ; https://standards.iteh.ai/catalog/standards/iso/0aab4c51-aad1-45e9-8642-9700376a58c3/iso-ts-30421-2021
- Regrettable turnover: https://www.surveymonkey.com/learn/employee-feedback/regrettable-turnover/ ; https://www.paylocity.com/resources/glossary/regretted-attrition/ ; https://umbrex.com/resources/company-analysis/human-resources/regretted-attrition-rate/
- New-hire turnover: https://www.salary.com/blog/how-to-calculate-your-employee-turnover-rate ; https://www.aihr.com/blog/new-hire-turnover/
- Compa-ratio: https://www.payscale.com/compensation-trends/the-compensation-terms-every-hr-leader-should-know ; https://www.adp.com/resources/articles-and-insights/articles/c/compa-ratio

Vendors
- Workday Peakon: https://doc.workday.com/peakon/en-us/workday-peakon-employee-voice/insights/reporting/attrition-prediction-methodology.html
- Culture Amp: https://support.cultureamp.com/en/articles/7916907-retention-insights ; https://intercom.help/culture-amp/en/articles/15515532-msi-insight-turnover-risk-early-access ; https://support.cultureamp.com/en/articles/7048386-confidentiality-protections-in-reporting
- Viva Glint / Insights: https://learn.microsoft.com/en-us/viva/glint/reports/confidentiality-suppression-reports ; https://learn.microsoft.com/en-us/viva/glint/setup/manage-confidentiality-thresholds ; https://learn.microsoft.com/en-us/viva/insights/Privacy/Privacy-considerations
- Visier: https://docs.visier.com/developer/Visier%20People%20Metrics/predictions/predictions%20strengths%20and%20limitations.htm ; https://www.visier.com/solutions/retention/
- SAP: https://userapps.support.sap.com/sap/support/knowledge/en/2550482 ; https://blogs.sap.com/2021/05/10/taking-control-of-analytics-hr-use-cases-for-sap-analytics-cloud/

Korea
- Annual leave (Art. 60): https://www.korea.kr/news/policyNewsView.do?newsId=148868082 ; https://moleg.go.kr/lawinfo/nwLwAnInfo.mo?cs_seq=439730 ; https://www.law.go.kr
- Leave-use promotion (Art. 61), Supreme Court 2019다279283: https://www.law.go.kr/LSW/precInfoP.do?precSeq=226147 ; https://www.bizforms.co.kr/365guide/view.asp?number=151
- Overtime (Art. 53): https://www.newsis.com/view/NISX20240122_0002600634 ; https://korea.legal/wiki/%EA%B7%BC%EB%A1%9C%EA%B8%B0%EC%A4%80%EB%B2%95-%EC%A0%9C53%EC%A1%B0
- MOEL Establishment Labor Survey Dec 2023: https://www.moel.go.kr/news/enews/report/enewsView.do?news_seq=16147
- KEF 2016 new-hire survey (via Seoul Shinmun): https://m.seoul.co.kr/news/society/2016/06/06/20160606500128
- Statistics Korea youth supplement 2022: https://www.korea.kr/briefing/policyBriefingView.do?newsId=156517110
- Incruit 2025 early exits: https://www.koreabizreview.com/articles/kbr-legacy-7240 ; https://zdnet.co.kr/view/?no=20250508111137
- Salary negotiation timing: https://www.jobplanet.co.kr/contents/news-5969 ; https://www.segye.com/newsView/20240228507676
- KEF 2005 promotion survey: https://www.newswire.co.kr/newsRead.php?no=54099
- Evaluation practice: MOEL guide copy https://5240.cloud/wp-content/uploads/2025/12/%EB%85%B8%EB%8F%99%EB%B6%80-%EA%B3%B5%EC%A0%95%EC%9D%B8%EC%82%AC%ED%8F%89%EA%B0%80%EB%AA%A8%EB%8D%B8%EA%B0%80%EC%9D%B4%EB%93%9C%EB%B6%81161130.pdf ; https://biz.sbs.co.kr/amp/article/20000217777 ; https://www.hankyung.com/article/202607278610i
- PIPA Art. 37-2: https://www.lawtimes.co.kr/news/articleView.html?idxno=194236 ; https://shinkim.com/kor/media/newsletter/pdf/2039
