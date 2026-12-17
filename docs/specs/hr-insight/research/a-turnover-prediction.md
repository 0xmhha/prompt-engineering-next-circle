# Research slice A: predicting voluntary turnover on a small HR workbook

> Reviewed 2026-12-07. Corrections are in [verification.md](verification.md) and take precedence over this report.

Scope: what the research says about predictors of voluntary turnover, and which methods hold up at n = 186 with 22 positive cases (voluntary exit within 90 days of `as_of` = 2026-04-30). Only material that changes a design decision is kept.

Notation: rho = meta-analytic correlation with actual turnover, corrected for measurement error (point-biserial). k = number of samples, N = people. "Verified" means I read the number in the primary source in this session. "Unverified" means I saw it only in a secondary source or I cite it from memory.

---

## 1. Summary

- **The strongest predictors are mostly not in the workbook.** Withdrawal cognitions (rho = .56) and job search (rho = .40) lead every meta-analysis (Rubenstein et al. 2018, Table 2; verified). Neither is measured here. The surveys are engagement-type items, so the plugin works with weaker proxies.
- **What the workbook does observe has modest but real support.** Tenure (rho = -.27), rewards offered (-.28), pay (-.17), absenteeism (.23), performance (-.21), job embeddedness (-.26), leadership (-.24), engagement (-.20), stress/exhaustion (.21), promotional chances (-.12 to -.16). Each single predictor at r of about .2 implies an AUC of roughly 0.65 to 0.70 at this base rate (my conversion, see 4.1). Expect a combined score with an AUC around 0.70, not 0.90.
- **The data can support about two estimated parameters, not twenty.** Riley et al.'s sample-size criterion gives about 1.7 parameters for 22 events in 186 people (2.2 for the 46 voluntary exits within 180 days). Fitting a multivariable model on all columns would overfit badly.
- **Recommended method: fix the weights from the literature, then estimate only a calibration.** Build a transparent points score whose predictors and weights are chosen before looking at the outcome. Then fit only an intercept and a slope (logistic recalibration) on the 22 outcomes. Penalized regression is a sensitivity check. Tree ensembles are not defensible at this size (van der Ploeg et al. 2014; Christodoulou et al. 2019).
- **Validation will be noisy no matter what, so report intervals.** With 22 positives, an observed AUC of 0.75 has a 95% CI of about 0.63 to 0.87. A precision@20 of 8/20 has a CI of 0.22 to 0.61. The dashboard must show these intervals and the 11.8% base rate.
- **Leakage is the largest practical risk.** Every feature must be computed from records dated on or before `as_of`. Records after `as_of` (later reviews, attendance to 2026-07, exit events) must be cut out before scoring.
- **Team risk should be the sum of individual probabilities, shown with a binomial interval.** Teams of 7 to 21 people are too small for raw-rate rankings. A team of 7 with no extra risk has a 41% chance of zero exits in 90 days. Turnover contagion (Felps et al. 2009) and manager succession (Li et al. 2020) are the two team-level effects with good evidence.
- **Explanations should be the points themselves.** Split them into actionable drivers (pay, promotion, workload, manager) and context (tenure, contract). Do not score protected attributes (age, sex, marital status, nationality) even though age has meta-analytic support.

---

## 2. Findings per question

### Q1. Predictors with the strongest meta-analytic support

Three sources anchor this section.

- Griffeth, Hom & Gaertner (2000): predictive designs only, individual-level actual turnover. I read Tables 1 to 5 and 8 to 9.
- Rubenstein, Eberly, Lee & Mitchell (2018): the largest update. I read Table 2 and the Step 1 narrative.
- Hom, Lee, Shaw & Hausknecht (2017): a narrative 100-year review. It gives context, not new effect sizes.

**Attitudinal and withdrawal predictors (largest, mostly unobservable here)**

| Predictor | Rubenstein 2018 rho (k, N) | Griffeth 2000 rho1 | In this workbook? |
|---|---|---|---|
| Withdrawal cognitions (intent to leave) | .56 (211; 73,405) | .38 for intention to quit (71; 63,232) | No. The eNPS-like "recommend" item is at most a weak proxy |
| Job search | .40 (27; 18,685) | .23 to .47 by measure | No |
| Other satisfaction (life, career) | -.43 (16) | n/a | No |
| Organizational commitment | -.29 (129; 71,862) | -.23 | Partly (survey vision and engagement items) |
| Job satisfaction | -.28 (174; 107,625) | -.19 | Partly (survey items) |
| Fit (person-organization) | -.29 (17) | n/a | No |
| Rewards offered | -.28 (25; 30,743) | n/a | Partly (pay level, raises, pay perception item) |
| Job embeddedness | -.26 (29; 31,158) | n/a | Partly (tenure, residence, team; see below) |
| Leadership | -.24 (42; 28,637) | LMX -.23 (k = 3) | Survey manager items |
| Climate | -.24 (8) | n/a | Survey |
| Alternatives (external market) | .23 (79; 58,512) | .12 | No |
| Job security | -.23 (5) | n/a | Fixed-term status and contract end date |
| Stress / exhaustion | .21 (32; 18,740) | overall stress .14 | Proxy only (overtime, on-call) |
| Engagement | -.20 (4; 1,408) | n/a | Survey |
| Work-life conflict | .19 (7) | n/a | Survey WLB item, possibly leave use |
| Organizational support | -.19 (16) | n/a | Survey |
| Job characteristics | -.18 (16) | job scope -.12 | Survey autonomy item |
| Justice | -.17 (30) | distributive -.09 | Survey pay perception; promotion outcome |

**Demographic, administrative and behavioral predictors (observable here)**

| Predictor | Rubenstein 2018 rho (k, N) | Griffeth 2000 rho1 (k, N) | Notes |
|---|---|---|---|
| Tenure | -.27 excl. outlier (117; 194,295); -.20 all | -.20 (53; 29,313) | Stronger in samples with mean age under 40 (-.25 vs -.02; Griffeth Table 8) |
| Age | -.21 (121; 209,588) | -.09 | Protected attribute. See section 4 |
| Children | -.20 (25) | -.14 | Not in the data |
| Absenteeism | .23 (36; 44,405) | .20 (28; 5,364) | Berry, Lelchook & Clark (2012) give .25 |
| Employee performance | -.21 excl. outlier (85) | -.15 (72; 25,234) | Curvilinear and depends on rewards, see Q2 |
| Pay level | -.17 (55; 177,634) | -.09 | Pay satisfaction is only -.07 (Griffeth) |
| Promotional chances | n/a | -.12 (10; 5,752) | Wide credibility interval (-.48 to +.25) |
| Lateness | .14 (5; 1,431) | .06 | Berry et al. (2012) give .01. Treat as noise |
| Workload | **-.10** (21; 82,204) | role overload .10 | The sign is opposite to the stress effect. Overtime is an ambiguous signal |
| Marital status | -.10 (27) | -.05 | Protected. Do not score |
| Peer/group relations | -.14 (24) | cohesion -.11 | Survey peers item |
| Training | n/a | -.07 (6) | Weak |
| Education | .04 | .05 | Not predictive |
| Sex | .00 | -.03 | Not predictive. Protected |
| Race/ethnicity | .02 | -.01 | Not predictive. Protected |

Sources: Rubenstein et al. 2018, Table 2 (doi:10.1111/peps.12226); Griffeth et al. 2000, Tables 1 to 5 and 8 (doi:10.1177/014920630002600305); Berry et al. 2012 (doi:10.1002/job.778), corrected r taken from the abstract via search, unverified against full text.

**Job embeddedness.** Mitchell et al. (2001) define embeddedness as links, fit and sacrifice, each on the job and in the community. It predicted voluntary turnover beyond satisfaction and commitment (doi:10.5465/3069391). Jiang et al. (2012) meta-analysed 65 samples (N = 42,907). On-the-job and off-the-job embeddedness both predicted actual turnover after controlling for satisfaction, commitment and alternatives (doi:10.1037/a0028610). Rubenstein reports Jiang's average as -.16 and its own estimate as -.26. In this workbook only crude proxies exist. These are tenure, marital status, residence district relative to the workplace, team size, and survey peers items. Most of them are either protected or weak. So embeddedness mostly informs which actions to suggest, not the score.

**Unfolding model and shocks.** Lee & Mitchell (1994) model quitting as four decision paths. Three of the paths start with a "shock", a jarring event that sets off thoughts of leaving (AMR 19(1):51-89). Holtom et al. (2005) studied more than 1,200 leavers. A later paper reports that over 60% of voluntary quits in that study were triggered by a shock rather than by slowly building dissatisfaction (doi:10.1002/hrm.20074). That 60% figure is **unverified**: I saw it only in a secondary citation. Kammeyer-Mueller et al. (2005) measured predictors five times over two years. Critical events predicted turnover separately from attitudes (doi:10.1037/0021-9010.90.4.644).

Design consequence: some shocks are visible in the workbook. These include a promotion held back, a low raise or pay freeze, a rating drop, a manager change, a contract end date approaching, and an approaching anniversary. They should be features in their own right, dated, with a recency window. Shocks outside work (family, a competing offer) are not observable. That is one reason the ceiling on accuracy is low.

### Q2. Behavioral leading indicators from people-analytics practice

| Indicator | Best evidence found | Strength |
|---|---|---|
| **Absenteeism / sick days** | rho = .23 (Rubenstein), .20 (Griffeth), .25 (Berry et al. 2012). Consistent with the "progression of withdrawal" idea: lateness, then absence, then quitting | **Moderate, meta-analytic** |
| **Lateness** | .14 (Rubenstein, k = 5) vs .01 (Berry et al. 2012) | Weak or inconsistent |
| **Tenure danger zones** | Farber (1994): with monthly data, the hazard of a job ending rises to a peak around 3 months of tenure, then falls (NLSY young workers; J Labor Econ 12(4):554-593). Work Institute: up to about 40% of turnover happens in the first year (2025 report, seen only via SHRM and ASIS summaries, **unverified**). Griffeth Table 8: tenure effect is concentrated in younger samples | **Strong for "early tenure is risky"**. Specific peaks such as "2 to 3 years" are **not supported** by anything I found |
| **Pay level and raises** | Pay rho = -.17; rewards offered -.28 (Rubenstein). Trevor, Gerhart & Boudreau (1997), 5,143 exempt employees in one firm: performance and turnover follow a U-shape. Low salary growth sharpens it, and high performers with weak raises leave most (doi:10.1037/0021-9010.82.1.44). Griffeth Table 9: performance relates to turnover at rho = -.20 when rewards depend on performance and +.07 when they do not | **Moderate**. Raise relative to performance beats raw salary |
| **Compa-ratio / position in pay band** | I found no peer-reviewed study that isolates compa-ratio or range position as a turnover predictor. Vendor guides (Mercer, ADP, Salary.com) assert it without data | **Practitioner heuristic, unverified**. Usable as a fairness signal derived from the pay-level evidence, not as an independently validated predictor |
| **Stalled promotion / held back** | Promotional chances rho = -.12 to -.16, with a very wide credibility interval (Griffeth). Trevor et al. (1997): once salary growth is controlled, promotions were linked to *higher* turnover among poor performers (better outside visibility). A promotion denial is a plausible shock under the unfolding model | **Weak to moderate**. Direction depends on context |
| **Performance rating** | rho = -.21 (Rubenstein, outlier excluded). Curvilinear: both low and high performers leave more (Trevor et al. 1997). A shorter lag strengthens the link: -.30 for lags under 12 months vs -.16 (Griffeth Table 9) | **Moderate**. Model as a U-shape or as "high rating with low raise" |
| **Overtime / on-call load** | Workload rho = -.10 (*negative*); stress/exhaustion rho = +.21 (Rubenstein). Hours alone do not equal strain | **Ambiguous**. Use only as a change from the person's own baseline, and say so |
| **Change in attitudes over time** | Chen et al. (2011): a *decline* in job satisfaction predicts rising intent to leave beyond the current level (doi:10.5465/AMJ.2011.59215089). Kammeyer-Mueller et al. (2005): satisfaction and job search predict better when measured repeatedly | **Moderate**. The two survey waves allow a change score |
| **Survey non-response** | Rogelberg et al. (2000, JAP): people who refuse to answer surveys hold more negative views of how the organization uses survey data. A hospital study press release says those most likely to quit are least likely to respond (**unverified**, paper not read). No study found linking individual non-response to later quitting | **Weak, indirect** |
| **Annual leave use changes** | No individual-level study found. Visier vendor survey: people who work during vacation are more likely to quit (vendor data). Studies of how much paid time off is *offered* are organization-level | **Unsupported as a predictor**. A burst of leave just before exit is also a leakage risk |
| **Manager change** | Ballinger, Lehman & Schoorman (2010): after a leader changes, employees who had a high-quality relationship with the old leader react more and intend to leave more (OBHDP 113(1):25-36). Li, Hausknecht & Dragoni (2020), 287 hospitality units, 6,357 unit-months: voluntary turnover spikes after a high-performing leader leaves and keeps trending upward. It rose further when the replacement lacked experience or was promoted from inside (doi:10.1287/orsc.2019.1295) | **Moderate**, mostly unit-level |
| **Coworker exits / team climate** | Felps et al. (2009), contagion, see Q4 | **Moderate** |

Gallup reports that 52% of voluntary leavers said their manager or organization could have done something to keep them. 51% said no leader spoke with them about satisfaction or their future in the three months before they left (Gallup, McFeely and Wigert). This is practitioner survey data. It supports building the output as a list of people to have a conversation with, not as a verdict.

### Q3. Method choice and honest validation at n = 186, 22 events

**Sample size.** Riley et al. (2019, Stat Med Part II, doi:10.1002/sim.7992) give a closed-form minimum n. It targets expected shrinkage of 0.9, which means about 10% overfitting. The formula is n = P / [(S - 1) ln(1 - R2_CS / S)]. When R2 is unknown they suggest assuming Nagelkerke R2 = 0.15. I applied their formulas to this workbook:

| Outcome | Events | Base rate | Max R2_CS | People needed per parameter | Parameters supportable |
|---|---|---|---|---|---|
| Voluntary exit within 90 days | 22 | 11.8% | 0.517 | 111 | **about 1.7** |
| Any exit within 90 days | 29 | 15.6% | 0.579 | 99 | about 1.9 |
| Voluntary exit within 180 days | 46 | 24.7% | 0.673 | 84 | about 2.2 |
| 90 days, optimistic Nagelkerke R2 = 0.30 | 22 | 11.8% | | 53 | about 3.5 |

The old rule of 10 events per variable gives about 2 parameters for 22 events (Peduzzi et al. 1996, cited from memory, not re-checked). Riley et al. (BMJ 2020, doi:10.1136/bmj.m441) explicitly advise against relying on that rule. Both approaches give the same answer here: there is room for about two estimated coefficients. The overall risk can be estimated to within ±0.046, which just meets Riley's ±0.05 target.

**Penalization does not rescue this.** Riley et al. (2021, J Clin Epidemiol 132:88-96, doi:10.1016/j.jclinepi.2020.12.005) show that lasso, ridge and other shrinkage methods are least reliable exactly when they are most needed. The tuning parameter is itself estimated from the same small data. The result can be badly miscalibrated for new people.

**Tree ensembles and other machine learning.** van der Ploeg, Austin & Steyerberg (2014) found that random forests, SVMs and neural nets needed more than 10 times the events per variable of logistic regression to become stable (BMC Med Res Methodol 14:137). Christodoulou et al. (2019) reviewed 282 comparisons. In comparisons at low risk of bias, machine learning showed no AUC gain over logistic regression (difference in logit(AUC) 0.00, 95% CI -0.18 to 0.18) (doi:10.1016/j.jclinepi.2019.02.004). At 22 events a forest would mostly memorize noise.

**Survival analysis.** Discrete-time or Cox models use timing information. Here they would let the 180-day window (46 voluntary exits) contribute, which raises the parameter budget only slightly (about 2.2). Contract ends (6) and involuntary exits (6) are competing events. Treat them as censoring in a cause-specific model. Do not count them as voluntary exits. Somers & Birnbaum (1999, J Organ Behav 20(2):273-284) found survival methods mostly reproduced conventional results in turnover data. Somers (1996) found withdrawal happened in waves over tenure. Verdict: useful as a description (Kaplan-Meier curves by tenure band). It is not worth a separate primary model at this n.

**Transparent points scores.** Points systems turn a regression into an integer score sheet (Sullivan, Massaro & D'Agostino 2004, Stat Med, doi:10.1002/sim.1742). Ustun & Rudin (2019) learn optimal integer risk scores directly (JMLR 20(150):1-75). Learning the weights from data still needs data, though. At 22 events, the honest version takes its weights from the meta-analytic directions and rough sizes above, sets them before looking at the outcome, and estimates only the calibration.

**Validation, done honestly.**

- **Freeze the weights before looking at outcomes.** Then the 22 outcomes act as a near-external test of the score. Only the 2 calibration parameters are estimated in-sample. Correct those with bootstrap optimism correction. Steyerberg & Harrell (2016) argue for rigorous internal validation and internal-external validation over a single split-sample (doi:10.1016/j.jclinepi.2015.04.005).
- **Temporal backtest if the history allows it.** Rebuild features at an earlier `as_of`, for example 2025-10-31, from the history tables. Score them and check against exits in the following 90 days. This is the closest thing to a temporal split. It requires records of people who have since left. Whether `hr_personnel_actions` and the other history tables keep leavers is **not checked in this slice**.
- **Never use a random 70/30 split.** It would leave about 7 positives in the test set. Repeated stratified cross-validation (for example 5-fold, repeated 50 times) or the bootstrap uses all the data.
- **Metrics to report**, each with a 95% interval:
  - **Calibration-in-the-large**: expected exits (sum of p) vs observed (22).
  - **Calibration slope**: about 1 is good; below 1 means overfitting.
  - **Brier score.**
  - **AUC.**
  - **Precision@k and lift.** k matches HR's capacity, for example the top 20.
  - Van Calster et al. (2019) call calibration the "Achilles heel" of prediction models (BMC Med 17:230, doi:10.1186/s12916-019-1466-7). Christodoulou et al. found 79% of studies ignored calibration.
- **How wide the intervals will be (my calculations):**

| Result | Point | 95% CI |
|---|---|---|
| AUC 0.70 (22 positives, 164 negatives; Hanley-McNeil) | 0.70 | 0.57 to 0.83 |
| AUC 0.75 | 0.75 | 0.63 to 0.87 |
| Precision@20 = 6/20 (lift 2.5x) | 0.30 | 0.15 to 0.52 (Wilson) |
| Precision@20 = 8/20 (lift 3.4x) | 0.40 | 0.22 to 0.61 |
| Precision@20 = 10/20 (lift 4.2x) | 0.50 | 0.30 to 0.70 |

- **Leakage control, as a hard rule.** Each feature reads only rows dated on or before `as_of`. The outcome reads only exit events dated after `as_of` and on or before `as_of` + 90 days. Status, tenure and age are computed at `as_of`. Survey responses must be dated before `as_of`. The pipeline should assert that no input row is dated after `as_of` and should fail loudly when one is.
- **Reporting checklist.** TRIPOD+AI (Collins et al., BMJ 2024) is the current reporting guideline. Cited from memory, not re-checked.

### Q4. Team and organization-level risk

- **Expected exits.** Sum each member's calibrated probability. The count follows a Poisson-binomial distribution, so give an interval as well as the mean. Under a flat 11.8% risk:
  - a team of 7 expects 0.83 exits (SD 0.85), with a 41% chance of zero exits;
  - a team of 13 expects 1.54 exits (SD 1.16);
  - a team of 21 expects 2.48 exits (SD 1.48), with a 46% chance of 3 or more.

  So one or two exits in a small team is often just chance.
- **Comparing teams.** Use funnel plots: rate against team size, with binomial control limits. Do not use league tables. Spiegelhalter (2005, Stat Med 24(8):1185-1202, doi:10.1002/sim.1970) shows funnel plots "avoid spurious ranking of institutions into league tables". Pulling small-team rates toward the company mean (empirical Bayes) works for the same reason.
- **Benchmarks.** External quit rates are only context, and they must be local and use the same definition. The US BLS JOLTS release reports a 2025 annual average quits rate of 2.0%. JOLTS rates are monthly (bls.gov JOLTS release, March 2026). A Korean or other local benchmark would need its own source; none was searched here.
- **Contagion.** Felps et al. (2009) studied 45 bank branches and 1,038 hotel departments. Coworkers' job embeddedness and job search explained individual voluntary turnover beyond the person's own predictors. A one-SD rise in coworkers' embeddedness cut annual quit probability from 15.4% to 8.5% in one firm and from 12.9% to 4.2% in the other. A one-SD drop in coworkers' job search cut it by 35%. Coworker and individual variables were "roughly equal predictors" (doi:10.5465/AMJ.2009.41331075).
  - **Observable proxies here:** recent voluntary exits in the same team before `as_of`, and the team's average survey scores.
- **Collective turnover.** Heavey, Holwerda & Hausknecht (2013) meta-analysed 82 studies and 694 effect sizes. The most consistent unit-level antecedents were HR inducements and investments, and job embeddedness signals (J Appl Psychol 98(3):412-453, doi:10.1037/a0032380).
- **Leader succession.** Li et al. (2020) found a monthly unit turnover rate of 2.61% rising by about 1.1 percentage points during the transition after a high-performing leader left. It kept climbing about 0.16 percentage points per month afterwards. A team whose lead changed in the last 6 to 12 months deserves a flag.

### Q5. Explainability that HR can act on

- **Use an interpretable model rather than explaining a black box.** Rudin (2019) argues that in high-stakes settings the model itself should be interpretable (Nat Mach Intell 1:206-215, doi:10.1038/s42256-019-0048-x). A points score is its own explanation. Each person's risk is the sum of named points, so the top contributors can be listed exactly, with no SHAP approximation needed.
- **Split drivers by whether HR can change them.** Ustun, Spangher & Liu (2019) define recourse as changing a decision by changing *actionable* inputs. Age and marital status are their examples of inputs that should not count as actionable (arXiv:1809.06514).
  - **Actionable**: pay position or raise vs performance, a pending promotion decision, overtime or on-call load, manager relationship (survey), training.
  - **Context, not actionable**: tenure band, contract end date.
  - **Excluded**: protected attributes.
- **Show for each person:**
  - a risk band and the base rate;
  - the top 2 or 3 drivers with their raw values and dates ("raise 1.5% in 2026-03 vs team median 4%", "promotion held back 2026-02");
  - the data window used;
  - a suggested conversation topic tied to the driver.

  Gallup's 51% "no one talked to me" finding supports framing the output as a prompt for a conversation.
- **Show uncertainty plainly.** Use bands (for example top 10% / next 20% / rest) rather than a two-decimal probability. Put the CI for precision@k on the dashboard.
- **Governance.**
  - Exclude protected attributes from the score, even where they correlate. Age has rho = -.21, but scoring it would rank people by age.
  - The EU AI Act treats AI used to monitor or evaluate workers, or to support decisions on promotion or termination, as high-risk (AI Act Service Desk; Recital 57). If a deployment falls under it, logging, transparency and human oversight obligations apply. Whether a retention-risk dashboard is in scope is a legal judgment, **not resolved here**.

---

## 3. Predictor to evidence to workbook column

"Deterministic" means the feature can be computed by a fixed rule from the columns. "Needs judgment" means someone must choose a threshold, a proxy or an interpretation, or the evidence is ambiguous.

| Predictor | Evidence strength (rho, source) | Column(s) in this workbook | Deterministic or needs judgment |
|---|---|---|---|
| Intent to leave / withdrawal cognitions | Strongest: .56 (R2018) | Not observable. The survey recommend item is only a weak proxy | Needs judgment (proxy) |
| Job search | Strong: .40 (R2018) | Not observable | n/a |
| Job satisfaction / commitment / engagement | Moderate: -.28 / -.29 / -.20 (R2018) | Survey likert items (engagement, vision, growth) linked by `employee_id` | Deterministic score; judgment on item grouping and missing responses |
| Change in satisfaction between waves | Moderate (Chen et al. 2011) | Survey wave 1 vs wave 2 | Deterministic, if both waves are before `as_of` |
| Leadership / manager relationship | Moderate: -.24 (R2018) | Survey manager items | Deterministic |
| Rewards / pay level | Moderate: -.28 / -.17 (R2018) | `base salary`, `hr_compensation_history` (`change_pct`, band min/max) | Deterministic. Comparison group (job family x grade) is a judgment |
| Raise relative to performance | Moderate (Trevor et al. 1997; Griffeth Table 9) | `change_pct` x `last_rating` / `hr_performance_reviews` | Deterministic once the rule is fixed |
| Compa-ratio / range position | Practitioner only, unverified | Salary vs band midpoint in `hr_compensation_history` | Deterministic to compute; weight is a judgment |
| Tenure (early-tenure risk) | Moderate to strong: -.20 to -.27; hazard peaks early (Farber 1994) | `hire_date`, `tenure_years` at `as_of` | Deterministic; band cut-points are a judgment |
| Absenteeism / sick days | Moderate: .20 to .25 (G2000, R2018, Berry 2012) | `v_attendance_monthly` absent, sick days (months up to `as_of` only) | Deterministic; baseline window is a judgment |
| Lateness | Weak: .01 to .14 | `late count` | Deterministic; low weight or omit |
| Performance (U-shape) | Moderate: -.15 to -.21, curvilinear | `last_rating`, `hr_performance_reviews` (cycles finished before `as_of`) | Deterministic; U-shape coding is a judgment |
| Promotion held back | Weak to moderate: -.12 to -.16, wide interval; plausible shock | `hr_promotion_reviews` (eligible, result, reason) | Deterministic flag with recency window |
| Job security / contract end | Moderate: -.23 (R2018, k = 5) | `employment_type`, `contract_end_date` | Deterministic. Separate contract expiry (not voluntary) from voluntary risk |
| Stress / workload | Ambiguous: stress .21 but workload -.10 | `overtime hours`, `hr_oncall_shifts` | Needs judgment. Use change vs own baseline, low weight |
| Work-life conflict | Moderate: .19 (k = 7) | Survey WLB item; possibly leave use | Survey part deterministic; leave-use proxy needs judgment |
| Annual leave use change | Unsupported | `annual leave granted/used`, `hr_leave_requests` | Needs judgment; high leakage risk near exit |
| Survey non-response | Weak, indirect (Rogelberg et al. 2000) | Survey response presence per `employee_id` | Deterministic flag; weight is a judgment |
| Manager change (leader succession) | Moderate, unit level (Li et al. 2020; Ballinger et al. 2010) | `hr_personnel_actions` / `role` changes of the team lead | Deterministic if lead history is recorded; not checked |
| Coworker exits (contagion) | Moderate (Felps et al. 2009) | Exits in same `team` before `as_of` from `hr_personnel_actions` | Deterministic |
| Job embeddedness | Moderate: -.26 (R2018) | Proxies only: tenure, `residence district`, team size, peers items | Needs judgment; mostly not observable |
| Training | Weak: -.07 (G2000) | `hr_training_enrollments` hours | Deterministic; low weight |
| Hire type / recruit channel | Weighted application blanks .31 (G2000, k = 6), but those are firm-specific keyed items | `hire_type`, `recruit_channel` | Needs judgment. No transferable weight found |
| Age, children, marital status | Moderate (-.21, -.20, -.10) but protected | `age`, `birth_date`, `marital_status` | **Exclude from score** (governance) |
| Sex, nationality, education | Not predictive (.00, .02, .04) | `sex`, `nationality`, `education` | Exclude |

---

## 4. Method recommendation with trade-offs

**Recommendation: a literature-weighted points score, calibrated with two parameters, validated with intervals.**

1. **Choose 6 to 8 observable features before looking at the outcome.** Fix their direction and rough weight from Section 3. Suggested set:
   - early tenure band;
   - raise below peer median, especially with a high rating;
   - promotion held back in the last 12 months;
   - rise in absence or sick days vs the person's own baseline;
   - low or declining survey engagement or manager scores;
   - team lead changed in the last 12 months;
   - one or more voluntary exits in the team in the last 6 months.

   Integer points roughly proportional to rho: about 1 point per .10. Record the weights in a versioned config file so the score is deterministic and reviewable.
2. **Calibrate.** Fit logit(p) = a + b * score on the 90-day voluntary label. That is 2 parameters, inside the Riley budget of about 1.7 to 2.2. Report a and b with bootstrap CIs. Check that the sum of p equals observed exits.
3. **Validate.**
   - Bootstrap optimism correction for the calibration step.
   - A temporal backtest at an earlier `as_of`, if leavers' history exists.
   - Report AUC, Brier, calibration slope, precision@k and lift, all with 95% CIs.
   - Compare against two naive baselines: "tenure band only" and "random". This shows whether the score adds anything.
4. **Sensitivity analysis, not the product.** A ridge-penalized logistic model on the same 6 to 8 features, run under repeated cross-validation. If its ranking agrees with the points score, that is reassuring. If it disagrees, the 22 events cannot say which one is right.
5. **Describe, don't model, timing.** Kaplan-Meier exit curves by tenure band over 180 days. Contract ends and involuntary exits are shown as competing outcomes.
6. **Team view.** Show expected exits as the sum of p with a Poisson-binomial interval, placed on a funnel plot. Add flags for contagion and manager change.

**Trade-offs**

| Option | Strengths | Weaknesses |
|---|---|---|
| **Literature-weighted points + 2-parameter calibration (recommended)** | Fits the sample-size budget. Fully transparent and deterministic. Weights do not chase noise in 22 cases. Explanations come for free | Weights come from other populations, mostly US studies with 12-month windows, and may not fit this firm. Cannot find new, firm-specific signals. Ranking power is capped near AUC 0.7 |
| Penalized logistic regression, data-driven weights | Adapts to this firm. Standard tooling | About 2 parameters supportable. Shrinkage is unstable at this size (Riley et al. 2021). Weights can flip sign between bootstrap samples, which would confuse HR |
| Cox / discrete-time survival | Uses timing and the 180-day window. Handles competing exits properly | Barely more parameters (about 2.2). Harder to explain. Little evidence it beats conventional models on turnover data (Somers & Birnbaum 1999) |
| Tree ensembles (random forest, gradient boosting) | Captures interactions such as the performance x raise U-shape | Needs more than 10 times the events per variable of logistic regression (van der Ploeg et al. 2014). No gain over logistic regression in unbiased comparisons (Christodoulou et al. 2019). Opaque. **Not recommended** at n = 186 |
| Pure rules with no calibration (flags only) | Simplest. No outcome data needed at all | No probabilities, so no expected exits per team. Cannot check calibration |

**Downsides of the recommendation, stated plainly**

- Weights borrowed from meta-analyses carry effect sizes from different settings and time lags. Griffeth found the pay effect varies with base rate and the performance effect varies with lag.
- If the synthetic data was generated with different rules, the a-priori score may rank poorly. The honest response is to report that rather than refit until it looks good.
- **Converting r to AUC.** A single predictor with point-biserial r = .20 at an 11.8% base rate corresponds to AUC of about 0.67. With r = .30 it is about 0.75. This is my conversion, assuming a normally distributed predictor. Combined, correlated proxies will not add up linearly.

---

## 5. Sources

Meta-analyses and reviews
- Griffeth, R. W., Hom, P. W., & Gaertner, S. (2000). A meta-analysis of antecedents and correlates of employee turnover. *Journal of Management*, 26(3), 463-488. https://doi.org/10.1177/014920630002600305 (tables read from https://www.gwern.net/doc/economics/2000-griffeth.pdf)
- Rubenstein, A. L., Eberly, M. B., Lee, T. W., & Mitchell, T. R. (2018). Surveying the forest: A meta-analysis, moderator investigation, and future-oriented discussion of the antecedents of voluntary employee turnover. *Personnel Psychology*, 71(1), 23-65. https://doi.org/10.1111/peps.12226 (Table 2 read from https://www.gwern.net/doc/economics/2017-rubenstein.pdf; the volume and page numbers are from memory, the DOI is verified)
- Hom, P. W., Lee, T. W., Shaw, J. D., & Hausknecht, J. P. (2017). One hundred years of employee turnover theory and research. *Journal of Applied Psychology*, 102(3), 530-545. https://doi.org/10.1037/apl0000103
- Jiang, K., Liu, D., McKay, P. F., Lee, T. W., & Mitchell, T. R. (2012). When and how is job embeddedness predictive of turnover? *Journal of Applied Psychology*, 97(5), 1077-1096. https://doi.org/10.1037/a0028610
- Berry, C. M., Lelchook, A. M., & Clark, M. A. (2012). A meta-analysis of the interrelationships between employee lateness, absenteeism, and turnover. *Journal of Organizational Behavior*, 33(5), 678-699. https://doi.org/10.1002/job.778 (corrected r from abstract via search; full text not read)
- Heavey, A. L., Holwerda, J. A., & Hausknecht, J. P. (2013). Causes and consequences of collective turnover: A meta-analytic review. *Journal of Applied Psychology*, 98(3), 412-453. https://doi.org/10.1037/a0032380

Theory and primary studies
- Lee, T. W., & Mitchell, T. R. (1994). An alternative approach: The unfolding model of voluntary employee turnover. *Academy of Management Review*, 19(1), 51-89. https://doi.org/10.5465/amr.1994.9410122008 (DOI from memory)
- Mitchell, T. R., Holtom, B. C., Lee, T. W., Sablynski, C. J., & Erez, M. (2001). Why people stay: Using job embeddedness to predict voluntary turnover. *Academy of Management Journal*, 44(6), 1102-1121. https://doi.org/10.5465/3069391
- Holtom, B. C., Mitchell, T. R., Lee, T. W., & Inderrieden, E. J. (2005). Shocks as causes of turnover. *Human Resource Management*, 44(3), 337-352. https://doi.org/10.1002/hrm.20074 (the ">60% shock-triggered" figure is from a secondary citation: unverified)
- Kammeyer-Mueller, J. D., Wanberg, C. R., Glomb, T. M., & Ahlburg, D. (2005). The role of temporal shifts in turnover processes: It's about time. *Journal of Applied Psychology*, 90(4), 644-658. https://doi.org/10.1037/0021-9010.90.4.644
- Chen, G., Ployhart, R. E., Thomas, H. C., Anderson, N., & Bliese, P. D. (2011). The power of momentum. *Academy of Management Journal*, 54(1), 159-181. https://doi.org/10.5465/AMJ.2011.59215089
- Trevor, C. O., Gerhart, B., & Boudreau, J. W. (1997). Voluntary turnover and job performance: Curvilinearity and the moderating influences of salary growth and promotions. *Journal of Applied Psychology*, 82(1), 44-61. https://ecommons.cornell.edu/entities/publication/7dd1115c-022a-4dc6-9af7-7a4a31a0c19a
- Farber, H. S. (1994). The analysis of interfirm worker mobility. *Journal of Labor Economics*, 12(4), 554-593. https://ideas.repec.org/a/ucp/jlabec/v12y1994i4p554-93.html (NBER WP 4262: https://nber.org/papers/w4262)
- Felps, W., Mitchell, T. R., Hekman, D. R., Lee, T. W., Holtom, B. C., & Harman, W. S. (2009). Turnover contagion. *Academy of Management Journal*, 52(3), 545-561. https://doi.org/10.5465/AMJ.2009.41331075 (effect sizes read from the author version https://leeds-faculty.colorado.edu/dahe7472/OB%202022/felps%202009.pdf)
- Ballinger, G. A., Lehman, D. W., & Schoorman, F. D. (2010). Leader-member exchange and turnover before and after succession events. *Organizational Behavior and Human Decision Processes*, 113(1), 25-36. https://ideas.repec.org/a/eee/jobhdp/v113y2010i1p25-36.html
- Li, H. J., Hausknecht, J. P., & Dragoni, L. (2020). Initial and longer-term change in unit-level turnover following leader succession. *Organization Science*. https://doi.org/10.1287/orsc.2019.1295 (read from https://foster.uw.edu/wp-content/uploads/2023/07/Li-Hausknecht-Dragoni_2020_OS_leader-succession-and-collective-turnover.pdf)
- Rogelberg, S. G., et al. (2000). Employee attitude surveys: Examining the attitudes of noncompliant employees. *Journal of Applied Psychology*. https://experts.umn.edu/en/publications/employee-attitude-surveys-examining-the-attitudes-of-noncompliant/
- Somers, M. J., & Birnbaum, D. (1999). Survival versus traditional methodologies for studying employee turnover. *Journal of Organizational Behavior*, 20(2), 273-284. https://researchwith.njit.edu/en/publications/survival-versus-traditional-methodologies-for-studying-employee-t/

Prediction-model methodology
- Riley, R. D., et al. (2019). Minimum sample size for developing a multivariable prediction model: Part II, binary and time-to-event outcomes. *Statistics in Medicine*, 38(7), 1276-1296. https://doi.org/10.1002/sim.7992 (formulas read at https://pmc.ncbi.nlm.nih.gov/articles/PMC6519266)
- Riley, R. D., Ensor, J., Snell, K. I. E., et al. (2020). Calculating the sample size required for developing a clinical prediction model. *BMJ*, 368, m441. https://doi.org/10.1136/bmj.m441 ; calculator: https://cran.r-project.org/web/packages/pmsampsize/refman/pmsampsize.html
- Riley, R. D., Snell, K. I. E., Martin, G. P., et al. (2021). Penalization and shrinkage methods produced unreliable clinical prediction models especially when sample size was small. *Journal of Clinical Epidemiology*, 132, 88-96. https://doi.org/10.1016/j.jclinepi.2020.12.005
- van der Ploeg, T., Austin, P. C., & Steyerberg, E. W. (2014). Modern modelling techniques are data hungry. *BMC Medical Research Methodology*, 14, 137. https://pmc.ncbi.nlm.nih.gov/articles/PMC4289553
- Christodoulou, E., et al. (2019). A systematic review shows no performance benefit of machine learning over logistic regression for clinical prediction models. *Journal of Clinical Epidemiology*, 110, 12-22. https://doi.org/10.1016/j.jclinepi.2019.02.004
- Van Calster, B., et al. (2019). Calibration: the Achilles heel of predictive analytics. *BMC Medicine*, 17, 230. https://doi.org/10.1186/s12916-019-1466-7
- Steyerberg, E. W., & Harrell, F. E. (2016). Prediction models need appropriate internal, internal-external, and external validation. *Journal of Clinical Epidemiology*, 69, 245-247. https://doi.org/10.1016/j.jclinepi.2015.04.005 (PMC5578404)
- Peduzzi, P., et al. (1996). A simulation study of the number of events per variable in logistic regression analysis. *Journal of Clinical Epidemiology*, 49(12), 1373-1379. (cited from memory, not re-checked)
- Collins, G. S., et al. (2024). TRIPOD+AI statement. *BMJ*. (cited from memory, not re-checked)
- Spiegelhalter, D. J. (2005). Funnel plots for comparing institutional performance. *Statistics in Medicine*, 24(8), 1185-1202. https://doi.org/10.1002/sim.1970

Interpretability and governance
- Rudin, C. (2019). Stop explaining black box machine learning models for high stakes decisions and use interpretable models instead. *Nature Machine Intelligence*, 1, 206-215. https://doi.org/10.1038/s42256-019-0048-x
- Ustun, B., & Rudin, C. (2019). Learning optimized risk scores. *JMLR*, 20(150), 1-75. https://jmlr.org/papers/v20/18-615.html
- Sullivan, L. M., Massaro, J. M., & D'Agostino, R. B. (2004). Presentation of multivariate data for clinical use: The Framingham Study risk score functions. *Statistics in Medicine*, 23, 1631-1660. https://doi.org/10.1002/sim.1742
- Ustun, B., Spangher, A., & Liu, Y. (2019). Actionable recourse in linear classification. FAT* 2019. https://arxiv.org/abs/1809.06514
- EU AI Act, employment high-risk use cases and Recital 57: https://ai-act-service-desk.ec.europa.eu/en/ai-act/recital-57 ; summary: https://cms.law/en/deu/legal-updates/ai-act-what-employers-need-to-know

Practitioner and official statistics
- Gallup (McFeely & Wigert). This fixable problem costs U.S. businesses $1 trillion. https://www.gallup.com/workplace/247391/fixable-reasons-employees-quit.aspx (article id 247391; mirrored under several Gallup slugs)
- Work Institute, 2025 Retention Report (first-year share about 40%, seen via summaries: unverified). https://info.workinstitute.com/hubfs/2025%20Retention%20Report/2025%20Retention%20Report%20-%20Employee%20Retention%20Truths%20in%20Todays%20Workplace.pdf ; SHRM summary: https://www.shrm.org/mena/topics-tools/news/talent-acquisition/career-development-gaps-frequently-drive-employee-turnover
- US BLS, JOLTS annual release (March 13, 2026). https://www.bls.gov/news.release/archives/jolts_03132026.htm
- Visier (vendor survey on working during vacation). https://www.visier.com/blog/quit-after-vacation/
- Compa-ratio guidance (vendor, no outcome data): https://www.imercer.com/ca/articledetail/compa-ratio-guide-canada ; https://www.adp.com/resources/articles-and-insights/articles/c/compa-ratio
