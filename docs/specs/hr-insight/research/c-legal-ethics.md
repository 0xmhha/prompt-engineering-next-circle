# C. Legal and ethical constraints for the HR Insight plugin

> Reviewed 2026-12-07. Corrections are in [verification.md](verification.md) and take precedence over this report.

Research date: 2026-12-07. Scope: design constraints for an open-source Claude Code plugin that reads an employee Excel workbook locally, scores individual and team voluntary-turnover risk, and renders an HTML dashboard (organization view + HR-only individual view).

**This is not legal advice.** It is desk research to shape a design. Each claim is labelled:

- **[LAW]** the statute or regulation text says this (quoted or closely paraphrased from an official or official-translation source).
- **[GUIDANCE]** a regulator's guidance, a court judgment, or vendor documentation says this.
- **[INTERP]** my interpretation for design purposes. A lawyer must confirm before anyone relies on it.
- **[UNVERIFIED]** I could not confirm this against a primary source.

Korean statute quotes in English come from the KLRI unofficial translation hosted on law.go.kr, which "has no legal authority". The Korean original prevails.

---

## 1. Summary

- **Design it as decision support, not a decision maker.** Korea's PIPA Art. 37-2 and GDPR Art. 22 bite on decisions made by a *fully* automated system. PIPC guidance says a decision is not "automated" when a person with proper authority intervenes meaningfully before the final decision. The plugin should never trigger an HR action itself. It should require a documented human review step. [LAW + GUIDANCE + INTERP]
- **Even as decision support, explain and disclose.** PIPA Art. 37-2(2) gives an explanation right whenever an automated decision is made. Enforcement Decree Art. 44-4 lists what must be disclosed in advance. The EU AI Act Art. 26(7) requires employers to inform workers before putting a high-risk system into service. The plugin should ship driver explanations and a notice template by default. [LAW]
- **In the EU, an ML-based turnover score very likely counts as high-risk.** Annex III point 4(b) covers AI used to "monitor and evaluate the performance and behaviour" of workers and to make decisions on "terms of work-related relationships, the promotion or termination". Art. 6(3) says an Annex III system that profiles natural persons is *always* high-risk. Turnover scoring is profiling. The Digital Omnibus (Reg. (EU) 2026/1744) moved the Annex III application date to **2 December 2027**. The open-source exclusion in Art. 2(12) does not apply to high-risk systems. [LAW + INTERP]
- **Emotion inference at work has been prohibited in the EU since 2 February 2025.** The ban covers emotion recognition from *biometric* data. Sentiment scoring of survey text is not biometric, but it should still be kept out of individual scoring. [LAW + INTERP]
- **Keep protected attributes out of the model and use them only for audit.** Sex, age, nationality, marital status, disability, pregnancy and parental leave are protected grounds under Korean employment law. Race/ethnic origin and health are "sensitive information" under PIPA Art. 23. These fields should not be model inputs. They should be kept separately, under tighter access, to measure disparate impact on aggregated groups only. [LAW + INTERP]
- **Never surface an aggregate for fewer than 5 people, and use 10 for free-text comments.** Glint, Qualtrics and Microsoft Viva use 5 as the default rated threshold. Glint uses 10 for comments. Culture Amp and Glint also block "differencing" (subtracting a known group from a total). Teams of 7 to 9 can show a team-level band, but no breakdowns inside the team. [GUIDANCE]
- **Do not link "anonymous" or "confidential" survey answers to named employees.** That use goes beyond the purpose announced at collection (PIPA Art. 15(2) and 18; GDPR Art. 5(1)(a)-(b)). Survey data should feed only k-thresholded aggregates unless the survey explicitly said it was identified and gave this purpose. [LAW + INTERP]
- **Raw personal data must not reach the LLM.** In Claude Code, any file content or tool output the model reads is sent to the model API. Sending it there is entrusted processing (PIPA Art. 26) and probably cross-border transfer (Art. 28-8). Scoring, masking and suppression should run in local deterministic scripts. The LLM should see only schema, pseudonymized IDs and suppressed aggregates. [LAW + INTERP]

---

## 2. Findings per question

### 2.1 Korea: Personal Information Protection Act (개인정보 보호법, PIPA)

Current version: Act No. 21445, amended 2026-03-10, in force 2026-09-11 (law.go.kr English page header). Enforcement Decree: Presidential Decree No. 35343 (2025-02-25) per KLRI. A decree amendment No. 36671 in force 2026-09-11 is reported but I did not check its content. [LAW, version note UNVERIFIED for the latest decree]

#### 2.1.1 Article 37-2: rights regarding automated decisions (in force 2024-03-15)

**What the law says** [LAW, PIPA Art. 37-2, KLRI translation]

- (1) Where "a decision ... made by processing personal information with a completely automated system (including a system to which artificial intelligence technologies are applied) has a significant effect on his or her right or duty", the data subject may refuse it. The refusal right does **not** apply "where automated decisions are made pursuant to Article 15(1)1, 2, and 4" (consent, statute, contract).
- (2) "A data subject may, if the personal information controller has made an automated decision, request explanation, etc. thereof." This explanation right has no "significant effect" condition and no Art. 15 exception.
- (3) On refusal or an explanation request, the controller "shall not apply the automated decision unless there is a compelling reason not to do so, or shall take necessary measures, such as re-processing through human involvement and providing explanations."
- (4) The controller "shall disclose the criteria and procedures for making automated decisions and the methods, etc. of processing personal information so that data subjects can easily confirm them."

**Enforcement Decree Art. 44-2 to 44-4** [LAW, KLRI translation of Decree No. 35343]

- Art. 44-3: respond in writing within **30 days**. The deadline can be extended by up to 30 days, at most twice, with reasons.
- Art. 44-3(2): an explanation must be concise and meaningful. It covers (a) the result, (b) the types of major personal information used, (c) the major criteria, such as how those types affected the decision, and (d) the procedure. For decisions without significant effect, a shorter explanation of data types and considerations is enough.
- Art. 44-4: the controller must disclose on its website, or notify in writing in advance:
  1. that automated decisions are made, and their purpose and the affected data subjects;
  2. the major personal information types used and how they relate to the decision;
  3. the considerations and processing procedure;
  4. where sensitive information or data on children under 14 is processed, the purpose and details;
  5. how to request refusal or explanation.

**What the regulator says** [GUIDANCE]

- PIPC issued the notice "자동화된 결정에 대한 개인정보처리자의 조치 기준" and the guide "자동화된 결정에 대한 정보주체의 권리 안내서". Both took effect or were published around **2024-09-26** (Byline Network, Boannews). The guide includes a self-assessment checklist (자율진단표).
- Test for "automated": whether the decision was made "정당한 권한을 가진 사람의 실질적이고 의미 있는 개입 없이 완전히 자동화된 시스템에 의해", that is, without substantive and meaningful intervention by a person with proper authority. Whether the decision is final for the data subject also matters (Kim & Chang summary of the May 2024 draft guide). Human intervention means a person who can change the automated decision actually takes part in deciding (Boannews summary of draft notice Art. 2-3).
- HR examples in the draft guide (Kim & Chang):
  - **Automated:** an AI decision rejects an applicant at the document or aptitude stage, even if a later interview stage involves humans.
  - **Not automated:** AI scores are reviewed together with other materials, and a person decides the outcome.
- Draft factors for "significant effect" (draft notice Art. 3(2), per Boannews): effect on life or safety; deprivation of rights; obligations beyond what is normally acceptable; continuing restrictions; whether the effect can be reversed.
- The final text of the notice may differ from the May 2024 draft. **[UNVERIFIED for the final wording]**

**Interpretation for this plugin** [INTERP]

- A turnover-risk score that only informs an HR person, who then decides on any action (stay interview, raise, nothing), is likely *not* an "automated decision", if the review is substantive. The guidance stresses that the human must be able to change the outcome and actually take part.
- The risk rises if users treat the score as a filter. Examples: "everyone above 0.8 is excluded from the promotion pool" or "skip retention bonus for low-risk staff". That is the "stage rejection" pattern the guide treats as automated.
- Which legal basis applies matters. If the employer relies on legitimate interest (Art. 15(1)6) rather than contract (Art. 15(1)4), the refusal right in 37-2(1) is not excluded.
- Safer stance: build the explanation and disclosure capability anyway. It is cheap, and it covers the case where a customer's process slides into automation.

#### 2.1.2 Sensitive information (Art. 23) and unique identifiers (Art. 24)

[LAW]

- Art. 23(1) sensitive information: "ideology, belief, admission to or withdrawal from a trade union or political party, political opinions, health, sex life", plus what the Decree adds. Processing needs separate consent or a statutory basis. Art. 23(2) requires security measures.
- Decree Art. 18 adds: (1) DNA information from genetic testing; (2) criminal history records; (3) biometric data processed to uniquely identify a person; (4) "Personal information revealing racial or ethnic origin".
- Art. 24(1) unique identifiers, per Decree Art. 19: resident registration number, passport number, driver's licence number, alien registration number. Processing needs separate consent or a specific statutory basis. Art. 24(3) requires encryption and similar safeguards. Resident registration numbers have further restrictions in Art. 24-2.

Mapping to the workbook columns [INTERP]:

| Column | PIPA status |
|---|---|
| Nationality | Not listed as sensitive itself. It can reveal racial or ethnic origin, which is sensitive under Decree Art. 18(4), so treat it as high risk. |
| Leave records | Sick leave, medical leave and disability-related accommodation are health data, so sensitive (Art. 23). |
| Engagement survey | Items on burnout, stress or mental well-being may be health data. |
| Union membership | Sensitive. It must not be in the workbook for this use. |
| Employee ID / name | Ordinary personal information, not unique identifiers under Art. 24. Any RRN, passport or alien registration number column must be dropped on load. |

#### 2.1.3 Legal basis and purpose limitation (Art. 15, 18) and pseudonymization (Art. 28-2)

[LAW]

- Art. 15(1) bases include: 1 consent; 2 statute; 4 "Where it is necessary to take measures at the request of a data subject in the course of performing a contract" (2023 amendment wording; Korean: 정보주체와 체결한 계약을 이행하거나 계약을 체결하는 과정에서 정보주체의 요청에 따른 조치를 이행하기 위하여 필요한 경우); 6 legitimate interests of the controller where these are "manifestly superior" to the data subject's rights, within a reasonable scope.
- The 2023 amendment (in force 2023-09-15) removed the requirement that contract-based processing be "unavoidable" (불가피). **[UNVERIFIED wording of the pre-amendment text; from memory]**
- Art. 15(3): additional use without consent is allowed "within the scope reasonably related to the initial purpose of the collection", considering factors set by Decree (Art. 14-2), such as harm to the data subject and safeguards like encryption.
- Art. 18: no use beyond the collection purpose except listed exceptions, such as separate consent or statute.
- Art. 3(1), (6), (7): specify purposes, collect the minimum, and anonymize or pseudonymize where the purpose can still be met.
- Art. 28-2(1): a controller "may process pseudonymized information without the consent of data subjects for statistical purposes, scientific research purposes, and archiving purposes in the public interest".
- Art. 28-4: keep re-identification keys separately, with safeguards.
- Art. 28-5(1): nobody may process pseudonymized information "for the purpose of uniquely identifying an individual". Art. 28-5(2): if identifying information is generated, stop processing and destroy it.

[GUIDANCE]

- PIPC's pseudonymization guideline (가명정보 처리 가이드라인) says industrial R&D can count as "scientific research". It requires a four-step process: preparation, pseudonymization, adequacy review, and post-management. The people who pseudonymize and the people who review must be different.
- The guideline was fully revised on 2026-03-31 to use risk-based criteria. I did not read the 2026 text. **[UNVERIFIED for the 2026 details]**

[INTERP]

- **Org-level statistics** may use the pseudonymized route (Art. 28-2, statistical purposes). Examples: turnover drivers by department, or model calibration. Art. 28-4 safeguards apply.
- **The HR-only individual view** names or re-links people to scores and acts on them. That is the opposite of Art. 28-5, so the pseudonymization exemption *cannot* be its legal basis. It needs an Art. 15(1) basis: contract, legitimate interest, or consent.
  - Attrition analytics is arguably "reasonably related" to HR management (Art. 15(3)). It is not obviously "necessary to perform the employment contract".
  - Legitimate interest requires a balancing that is hard to win with very intrusive features.
  - Employee consent is weak because of the power imbalance, and it would have to be separate from other consents (Art. 22).
  - **A lawyer must decide the basis per deployment.**
- The plugin should therefore separate two modes:
  - (a) **aggregate analytics**, which works on pseudonymized data;
  - (b) **individual view**, which re-links through a local key file that only HR holds, is logged, and is off by default.

#### 2.1.4 PIPC / MOEL guidance on employee data, monitoring and AI in HR

[GUIDANCE]

- **"개인정보 보호 가이드라인 (인사·노무편)"**, PIPC and MOEL, revised 2023-01-31. It covers four stages: recruitment preparation, hiring decision, **employment maintenance (고용유지)**, and termination.
  - It asks employers to explain the purpose and processing to workers and hear their views before introducing digital devices such as CCTV or biometric devices.
  - It mentions the right to request explanation of AI hiring results (Byline Network 2023-01-31; boannews series).
  - After the 2024 PIPA amendments, PIPC moved sector guidelines into consolidated sector guides. **[UNVERIFIED whether the HR edition was carried over unchanged]**
- **Generative AI guideline**, PIPC, 2025-08-06 (Baker McKenzie summary). For sensitive data processed through commercial LLMs, it recommends enterprise APIs where data retention and training are disabled by default. It is not binding.
- **Act on the Promotion of Workers' Participation and Cooperation, Art. 20(1) item 14.** The labour-management council (mandatory at 30+ workers) must consult on "사업장 내 근로자 감시 설비의 설치" (installing worker-monitoring equipment). The Supreme Court reads it by effect, not by stated purpose (secondary sources). **[UNVERIFIED and INTERP: whether analytics software counts as "monitoring equipment" is open; consulting the council is low-cost prudence]**
- **AI Basic Act** (인공지능 발전과 신뢰 기반 조성 등에 관한 기본법), in force 2026-01-22.
  - Art. 2(4)(사) defines high-impact AI to include "채용, 대출 심사 등 개인의 권리ㆍ의무 관계에 중대한 영향을 미치는 판단 또는 평가" (judgments or evaluations, such as hiring or loan screening, that significantly affect a person's rights and obligations).
  - Turnover scoring may fall inside this when it feeds promotion or termination. **[INTERP]**
  - Obligations fall on "AI business operators" (developers and users who provide AI products or services). Whether an employer using a tool internally is covered is unclear. **[UNVERIFIED, legal review]**
  - MSIT runs a channel where businesses can ask whether a system is high-impact AI.

### 2.2 EU: AI Act and GDPR

#### 2.2.1 Is turnover prediction high-risk?

[LAW, Regulation (EU) 2024/1689]

- **Annex III point 4(b):** "AI systems intended to be used to make decisions affecting terms of work-related relationships, the promotion or termination of work-related contractual relationships, to allocate tasks based on individual behaviour or personal traits or characteristics or to monitor and evaluate the performance and behaviour of persons in such relationships."
- **Art. 6(3) derogation:** an Annex III system is not high-risk if it does not materially influence decisions. Examples: a narrow procedural task, improving a completed human activity, detecting deviations from prior decision patterns, or a preparatory task. **But** "an AI system referred to in Annex III shall always be considered to be high-risk where the AI system performs profiling of natural persons."
- **Art. 6(4):** a provider claiming the derogation must document the assessment and register the system (Art. 49(2)).
- **Art. 3(1) "AI system":** a machine-based system that "infers from the input it receives, how to generate outputs such as predictions ... recommendations, or decisions".
  - The Commission's guidelines on the AI-system definition, C(2025) 5053, adopted 29 July 2025, are not binding. They place outside the definition basic data processing, classical heuristics without learning, and simple prediction systems such as a baseline "mean" estimator. They warn against mechanical application. [GUIDANCE]
- **Art. 2(12):** the Act "does not apply to AI systems released under free and open-source licences unless they are placed on the market or put into service as high-risk AI systems" (or fall under Art. 5 or 50).

[INTERP]

- An ML model (logistic regression, gradient boosting and so on) that predicts each worker's probability of leaving is an AI system. It evaluates "behaviour" (intent to leave) and is meant to inform decisions on terms, promotion and retention.
- It is very likely in Annex III 4(b). Because it profiles individuals, Art. 6(3) cannot take it out of scope.
- An EU employer who deploys it would be a **deployer**. If the employer configures and runs it in-house under its own name, it may also become the **provider** of a high-risk system, because "putting into service" for own use counts.
- The open-source exclusion would not protect the employer once the system is used as high-risk. The project maintainer's own position is less clear. **[Legal review]**
- **Design lever:** a transparent, documented, rule-based or simple-statistical index might fall outside the "AI system" definition. Example: points for "no raise in 24 months", "overtime above the p90". The Commission guidelines warn against mechanical application, so this is not a safe harbour. Also, using an LLM to *produce* individual scores would put the system clearly inside the definition.
- Recommendation: individual scores come only from deterministic, inspectable code. The LLM may write narrative over aggregates. It should never produce or adjust an individual score.

#### 2.2.2 Obligations and dates

[LAW + GUIDANCE]

- **Regulation (EU) 2026/1744 (Digital Omnibus on AI).** Agreed 7 May 2026, adopted by Council 29 June 2026, published in the OJ 24 July 2026 (EP Legislative Train). Stand-alone (Annex III) high-risk rules apply from **2 December 2027**, replacing 2 August 2026. Product-embedded (Annex I) systems follow from 2 August 2028.
- The Omnibus kept the "strict necessity" standard for processing special-category data for bias correction (EP Legislative Train).
- **Prohibitions (Art. 5)** have applied since **2 February 2025**.
- **AI literacy (Art. 4)** has applied since 2 February 2025. **[UNVERIFIED whether the Omnibus changed Art. 4; the EP summary does not mention a change]**

Providers of high-risk systems, under Chapter III Section 2 and Art. 16 (summary): risk management (Art. 9); data and data governance including bias examination (Art. 10); technical documentation (Art. 11); automatic logging (Art. 12); transparency and instructions for use (Art. 13); human-oversight design (Art. 14); accuracy and robustness (Art. 15); quality management system; conformity assessment; registration.

Deployers (Art. 26, quoted from the AI Act Explorer):

- use the system per its instructions;
- "assign human oversight to natural persons who have the necessary competence, training and authority";
- make sure input data is relevant and representative;
- monitor the system, and suspend it and report if it presents a risk;
- keep logs "of at least six months";
- **Art. 26(7):** "deployers who are employers shall inform workers' representatives and the affected workers" *before* putting the system into service at the workplace;
- **Art. 26(11):** inform natural persons subject to Annex III decisions;
- use the provider's information for the GDPR DPIA (Art. 26(9)).

Art. 86 gives affected persons a right to a clear and meaningful explanation of the AI system's role in decisions made by deployers of Annex III systems. **[Text not re-fetched; from the Regulation]**

Art. 27 (fundamental rights impact assessment) applies to public bodies and certain private deployers (credit, insurance). It does **not** generally apply to private employers. [LAW, as I recall the scope; **not re-fetched**]

#### 2.2.3 Emotion recognition at work

[LAW]

- Art. 5(1)(f) prohibits "the use of AI systems to infer emotions of a natural person in the areas of workplace and education institutions", except for medical or safety reasons.
- Art. 3(39) defines an "emotion recognition system" as inferring emotions or intentions "on the basis of their biometric data".

[INTERP]

- Text sentiment analysis of survey comments is not biometric, so it is not caught by the ban as written.
- Voice, face, keystroke-dynamics or webcam signals must never be inputs.
- Even text-based "mood" inference about named individuals is ethically close to the prohibited practice. It should stay aggregate-only.

#### 2.2.4 GDPR Art. 22, Art. 35 (DPIA), Art. 88

[LAW, GDPR]

- **Art. 22(1):** a right not to be subject to "a decision based solely on automated processing, including profiling, which produces legal effects ... or similarly significantly affects" the person.
  - Exceptions in Art. 22(2): contract necessity, Union or Member State law, explicit consent.
  - Safeguards in Art. 22(3): human intervention, the right to express a view, the right to contest.
- **Art. 13(2)(f), 14(2)(g) and 15(1)(h):** meaningful information about the logic involved.
- **Art. 88:** Member States may set more specific rules for employment-context processing. German and other national employment data laws apply on top. **[Not individually checked]**

[GUIDANCE]

- **CJEU C-634/21 SCHUFA, 7 Dec 2023.** Automated establishment of a probability value is itself an Art. 22 "decision" where a third party "draws strongly" on it to decide. [EUR-Lex OJ C/2024/913 summary]
  - [INTERP] If HR in practice rubber-stamps the turnover score, the score itself could be the Art. 22 decision.
  - The WP29 ADM guidelines (WP251rev.01) say human involvement must be meaningful, not a token gesture. [From memory; **not re-fetched**]
- **CJEU C-203/22 Dun & Bradstreet Austria, 27 Feb 2025.** The controller must explain "the procedure and principles actually applied" so that the person understands which of their data were used and how. A generic explanation is not enough. Disclosing the algorithm is not required.
- **DPIA, WP248 rev.01 criteria** (as summarized in the EDPB 2026 DPIA template explainer and by DPAs):
  - "evaluation or scoring, including profiling and predicting, especially from aspects concerning the data subject's performance at work ... reliability or behaviour";
  - employees as **vulnerable data subjects** because of the power imbalance;
  - systematic monitoring.
  - Meeting two or more criteria generally requires a DPIA.
  - [INTERP] Attrition scoring of employees meets at least two, so **a DPIA is expected** for EU deployments.
- **Consent of employees** is rarely valid because of the imbalance (WP29 Opinion 2/2017 on data processing at work). [From memory; **not re-fetched**]

### 2.3 Fairness and protected attributes

**Korean protected grounds in employment** [LAW; article numbers from statute names I know; **text not re-fetched in this session**]

- **Labor Standards Act Art. 6:** no discrimination by gender, and no discriminatory working conditions by **nationality**, religion or social status.
- **Equal Employment Opportunity and Work-Family Balance Assistance Act:**
  - Art. 10: education, placement and promotion.
  - Art. 11: retirement and dismissal, including a ban on contracts that set marriage, pregnancy or childbirth as a reason to retire.
  - Art. 19: no dismissal or other disadvantage for parental leave.
- **Act on Prohibition of Age Discrimination in Employment** (고령자고용법) Art. 4-4: no age discrimination in recruitment, wages, training, placement and promotion, retirement and dismissal.
- **Act on the Prohibition of Discrimination against Persons with Disabilities:** disability.
- **National Human Rights Commission Act Art. 2(3):** a broader list that includes marital status (혼인 여부), region of origin (출신 지역), national origin and ethnicity. **[Exact list not re-fetched]**

**US** [LAW + GUIDANCE]

- **Title VII disparate impact.** The Uniform Guidelines (29 CFR 1607.4(D)) set the "four-fifths rule": a selection rate for any group below 80% of the highest group's rate is generally regarded as evidence of adverse impact.
  - The EEOC's May 2023 technical assistance on AI and Title VII ("Select Issues: Assessing Adverse Impact in Software, Algorithms, and AI...") was **removed from the EEOC website in January 2025**.
  - Commentators note that the underlying Title VII duties are unchanged (Cooley 2025-02-21; NatLawReview).
  - Since September 2025 the EEOC reportedly deprioritizes disparate-impact charges. Private litigation and state law remain. **[GUIDANCE, secondary]**
- **NYC Local Law 144.** "Employment decision" means "to screen candidates for employment or employees for promotion within the city".
  - [INTERP] Attrition scoring used for retention, or only to inform managers, is **not in scope**.
  - It **comes into scope** if the score substantially assists promotion screening, for example if flight-risk staff are kept off or put on promotion lists. In that case a bias audit (impact ratios) and a 10-business-day notice are required.
- **Illinois HB 3773** (amends the Illinois Human Rights Act, effective 2026-01-01; law-firm summaries). It is a civil-rights violation to use AI that "has the effect of subjecting employees to discrimination" across recruitment, hiring, promotion, discipline, discharge and terms of employment. It is also a violation to **use zip codes as a proxy for protected classes**. Notice to employees is required.
  - [INTERP] This covers attrition scoring that drives any of those decisions. It is directly relevant to the "residence" column.
- **Colorado.** SB 24-205 was delayed to 2026-06-30. A 2026 Chambers guide reports it was replaced by SB 26-189 (ADMT), and that enforcement is stayed pending xAI litigation. **[UNVERIFIED]**

**Recommended practice** [INTERP, consistent with AI Act Art. 10 and the audit approach above]

1. **Exclude protected attributes and obvious proxies from model inputs.** Examples: sex, age or birth date, nationality, marital status, disability, pregnancy and maternity or parental leave, sick leave, raw residence or zip code. Age-correlated tenure is a legitimate feature, but watch its effect.
2. **Exclusion is not enough.** Proxies (job grade, part-time status, leave patterns) can rebuild the protected signal. **Keep protected attributes in a separate, access-controlled audit table, joined only inside the audit step**, to measure:
   - score distribution and the "flagged high-risk" rate by group;
   - calibration by group: does a 0.7 mean the same leaving rate for each group?
   - the rate of favourable or unfavourable *interventions* by group, if the customer logs them.
3. **Apply the four-fifths ratio to the flag rate *and* to intervention rates.** In attrition, "selection" can mean either. Being flagged can attract a retention offer (favourable) or exclusion from investment (unfavourable). Report both directions. Treat 0.8 as a screening signal, not a legal threshold. With small groups, add a significance test or confidence interval, because a ratio on n<30 is noise.
4. **Run audits only at levels where every compared cell has n ≥ the suppression threshold.** Usually that is organization-wide, not per team.
5. **Under the EU AI Act Art. 10(5),** processing special-category data for bias detection in high-risk systems is allowed only under strict necessity and safeguards. The Omnibus kept "strict necessity". So the audit table should be optional, minimal and purpose-locked.

### 2.4 Small-group disclosure control

[GUIDANCE, vendor documentation]

| Platform | Rated / score threshold (default) | Comments threshold (default) | Differencing protection |
|---|---|---|---|
| Microsoft Viva Glint | 5 (can be set to 3 or 4) | 10 | Suppression threshold 2. Response-rate threshold 5 |
| Qualtrics EX | 5 | 5 (separate setting) | "Enhanced" mode groups small subgroups and blocks selecting units below the threshold |
| Culture Amp | Configurable. 5 used as the example | Usually equal to reporting minimum, sometimes higher. Counts people, not comments | "Basic": hide the next-smallest group when a filter includes a group of 1. "Strong": protect all groups below the minimum from indirect identification |
| Microsoft Viva Insights | Minimum group size 5, cannot go lower | n/a | n/a |
| CultureMonkey | Dashboard default 5, hard floor 3 | n/a | n/a |

[INTERP] Recommended defaults for the plugin:

- **k = 5 people** for any displayed aggregate: score, rate, mean, survey favourability. The threshold counts *people in the group*, not records.
- **k = 10** for anything derived from free-text survey comments, and the text itself is never shown.
- **Complementary suppression.** If any sibling cell is suppressed, also suppress the next-smallest sibling, so a total minus the visible cells cannot reveal the hidden cell. Never show a parent total next to all-but-one children.
- **No cross-tabs inside small units.** For example, no sex x team, and no age-band x team unless every cell is at least k.
- **Teams of 7 to 9:**
  - show only a team-level *band* (low/medium/high) and the count of people in the band ranges, rounded or banded;
  - no attribute breakdowns;
  - no drill-down;
  - no survey item-level scores if respondents number fewer than k;
  - prefer rolling up to the parent unit for driver analysis.
  - A 7-person team with 5 survey respondents is right at the threshold. Its comments (k=10) must not be shown.
- **Teams below 5:** roll up to the parent unit and display "insufficient group size".
- **Time differencing.** Comparing the same team across two snapshots after one person joins or leaves can reveal that person's answers. Suppress deltas when membership changed by 1 or 2 people, or require k on both snapshots and on the change set. [INTERP]
- **The HR-only individual view is outside k-anonymity by design.** That is why it must exclude survey answers, unless the survey was explicitly identified (see 2.5), and why it must be access-controlled and logged.

### 2.5 Engagement survey answers linked to employee IDs

[LAW]

- PIPA Art. 15(2) requires notice of the purpose, items and retention when collecting on consent.
- Art. 18 bars use beyond the collected purpose except listed exceptions.
- Art. 3(1)-(2) require explicit purposes and fair, lawful collection.
- GDPR Art. 5(1)(a) requires lawfulness, fairness and transparency. Art. 5(1)(b) requires purpose limitation.

[GUIDANCE]

- Vendors draw a sharp line between "anonymous" surveys, where no identity is collected, and "confidential" surveys.
- Culture Amp describes its surveys as "confidential (not anonymous)": "individual responses cannot be identified" in reporting. Its confidentiality settings cannot be changed after launch, and respondents see them on the welcome page.
- Glint and Qualtrics enforce thresholds so that customers cannot view individual results.

[INTERP]

- If employees were told the survey was anonymous or confidential, using individual answers to score named people breaks the purpose and notice given at collection. It is very likely unlawful repurposing under PIPA Art. 18 without new separate consent, and unfair processing under the GDPR.
- It also destroys trust and future response honesty. That is a validity problem as well as an ethical one.
- If the workbook has survey answers keyed by employee ID, the plugin should require the user to declare the survey's announced confidentiality level:
  - **anonymous or confidential (or unknown):** survey data can feed only k-thresholded aggregates, and never the individual score or the individual view;
  - **explicitly identified, with analytics purpose disclosed:** survey items may feed individual scoring, but free text is still excluded.
- "Unknown" must default to the stricter path.

### 2.6 Practical design safeguards

[INTERP, derived from the above]

- **Data minimization at load.**
  - Use an allow-list schema. Drop unknown columns.
  - Hard-drop RRN, passport and alien registration numbers, union membership, health diagnoses, and free-text HR notes.
  - Convert birth date to an age band and residence to a commute-time band, or drop them, before anything else runs.
- **Pseudonymize before anything leaves the loader.**
  - Use a keyed hash (HMAC with a locally generated secret) for employee IDs. Names are removed.
  - The re-link key stays in a local file, kept apart from the analysis outputs (PIPA Art. 28-4 spirit).
- **The LLM never sees row-level personal data.**
  - In Claude Code, file reads and tool outputs go to the model API, so scripts must print only schema, counts and suppressed aggregates.
  - Scoring, suppression and audit run as local deterministic scripts.
  - Explanations for individuals are templated from computed driver contributions, not free-generated from raw rows.
  - Document that Anthropic API processing is entrusted processing or cross-border transfer for the customer to disclose (PIPA Art. 26, 28-8). Recommend zero-retention or enterprise terms (PIPC generative AI guideline 2025).
- **No external network calls** from the dashboard. It is a self-contained HTML file with no CDN fonts or scripts, no analytics beacons, and no telemetry.
- **Audit trail.** Keep a local append-only log of: who ran it; input file hash; config (thresholds, features, weights); output hash; every individual-view open and re-link; every export. Default retention is at least 6 months (AI Act Art. 26(6) analogue).
- **Driver explanations.** For each score, show the top contributing features, with direction and magnitude in plain language. Show the data used and its date. Show the model or rule version. Add a caveat on uncertainty. This meets the content of PIPA Decree Art. 44-3(2) and the "procedure and principles actually applied" standard (C-203/22).
- **Human review.**
  - Scores are labelled "for conversation, not decision".
  - Show no recommended adverse actions.
  - Require a reviewer note or acknowledgement before an individual case is marked "reviewed".
  - Never offer bulk actions.
- **Notices.** Ship templates for:
  - an employee notice covering PIPA Art. 37-2(4) and Decree Art. 44-4 items 1 to 5, AI Act Art. 26(7) and (11), and Illinois notice;
  - a works council / labour-management council briefing;
  - a DPIA / PIA skeleton.
- **Fairness audit** as a separate opt-in step with its own access control (2.3).
- **Score hygiene.**
  - Show bands, not 3-decimal probabilities.
  - Show calibration.
  - Do not rank-order whole teams.
  - Do not show individual scores to line managers. The org view is aggregate-only.

---

## 3. Column / feature risk classification

Handling codes:

- **exclude:** never loaded into the model; drop or keep out of outputs.
- **audit only:** kept in a separate restricted table, used only for aggregate fairness audits.
- **pseudonymize:** replace with a keyed token before processing.
- **aggregate only:** may appear only as k-thresholded group statistics.
- **ok:** may be a model input, with normal safeguards.

| Column / derived feature | Risk class | Legal hook | Recommended handling |
|---|---|---|---|
| Name | Direct identifier | PIPA personal info | **Pseudonymize.** Remove from the analysis set. Re-link only in the HR-only view through a local key. Never sent to the LLM |
| Employee ID | Direct identifier (internal) | PIPA personal info | **Pseudonymize** (HMAC). Raw ID only in the local key file |
| Resident reg. no. / passport / alien reg. no. | Unique identifier | PIPA Art. 24, 24-2; Decree Art. 19 | **Exclude.** Hard-drop at load and warn the user |
| Sex | Protected ground | LSA Art. 6; EEO Act Art. 10-11; GDPR anti-discrimination context | **Audit only** |
| Birth date | Protected ground (age) and quasi-identifier | Age Discrimination Act Art. 4-4 | **Audit only** as an age band. Not a model input. Tenure is a separate feature that is "ok" but audited for age effects |
| Nationality | Protected ground; proxy for ethnic origin (sensitive) | LSA Art. 6; Decree Art. 18(4); GDPR Art. 9 (ethnic origin) | **Audit only** (coarse grouping such as domestic/foreign) |
| Marital status | Protected ground | EEO Act Art. 11(2) (marriage as dismissal reason); NHRCK Act | **Audit only** |
| Disability (if present) | Sensitive (health) + protected | PIPA Art. 23; Disability Discrimination Act | **Audit only**, and only if lawfully held. Otherwise **exclude** |
| Residence (address / zip) | Quasi-identifier; proxy for region of origin or ethnicity | Illinois HB 3773 zip-proxy ban; NHRCK region of origin | **Exclude** raw value. Optional derived commute-time band, audited for proxy effects |
| Salary history (level, raises, compa-ratio) | High sensitivity (confidential), legitimate driver | PIPA minimization | **ok** as derived features (raise recency, compa-ratio band). Org view **aggregate only** |
| Performance ratings | Evaluative; may carry rater bias | AI Act Annex III 4(b) | **ok** as input, **audited** for group disparities |
| Attendance / overtime hours | Monitoring data | Workers' Participation Act Art. 20(1)14 (UNVERIFIED applicability); AI Act Annex III 4(b) | **ok** as aggregated trends (e.g. 3-month overtime vs. team median). No minute-level data |
| Annual leave usage | Ordinary | none | **ok** |
| Sick / medical leave | Health = sensitive | PIPA Art. 23 | **Exclude** from the model. Do not display |
| Maternity / parental / family-care leave | Protected (pregnancy, parental leave) | EEO Act Art. 19 and related | **Exclude** from the model. Optional **audit only** |
| Training records | Ordinary | none | **ok** |
| Engagement survey: item scores (survey announced anonymous or confidential) | Purpose-limited | PIPA Art. 15(2), 18; GDPR Art. 5(1)(b) | **Aggregate only** (k ≥ 5). Never in individual scores or the individual view |
| Engagement survey: item scores (survey explicitly identified, analytics purpose disclosed) | Moderate | Same | **ok** as input. Individual view shows driver categories, not raw answers |
| Engagement survey: free-text comments | High re-identification risk; may contain health or third-party data | PIPA Art. 23; AI Act Art. 5(1)(f) adjacent | **Aggregate only** (k ≥ 10) as themes. Never show verbatim text. Never sent to the LLM unredacted |
| Well-being / burnout / stress items | Possibly health (sensitive) | PIPA Art. 23 | **Aggregate only**. Exclude from individual scoring |
| Union membership (if present) | Sensitive | PIPA Art. 23 | **Exclude** (hard-drop) |
| Manager / team / department | Grouping key | none | **ok** (used for aggregation and thresholds) |
| Job grade, tenure, role | Ordinary, but proxy risk | none | **ok**, audited for proxy effects |
| Past leaver label (training target) | Ordinary | none | **ok** for model fitting. Pseudonymized |

---

## 4. Required capabilities

1. **Schema allow-list and column classifier.** Map workbook headers (Korean and English) to known classes. Drop unknown and forbidden columns. Print a load report of kept, dropped and audit-only columns, with no values.
2. **Identifier hard-drop and detection.** Regex detectors for RRN (`\d{6}-?[1-8]\d{6}`), passport, alien registration number, phone and email. Block the run if they appear in unexpected columns.
3. **Pseudonymization tool.** HMAC-SHA256 with a locally generated key. The key file sits outside the output folder. Includes a re-link function used only by the HR-only view, and logged.
4. **Generalization helpers.** Birth date to age band, residence to commute band or drop, salary to band or compa-ratio.
5. **LLM boundary guard.** Scripts never print row-level data to stdout. A single "safe summary" emitter outputs only suppressed aggregates and schema. A test asserts that no name or ID patterns appear in any text passed back to the model.
6. **Small-cell suppression engine.** Configurable k (default 5; 10 for text-derived results), counted in people. Complementary suppression of siblings. Blocks cross-tabs below k. Handles time deltas. Shows a visible "suppressed: group too small" marker.
7. **Deterministic, inspectable scoring.** Versioned rules or a simple statistical model with a stored config. No LLM in the scoring path. Output bands with calibration information.
8. **Driver explanation generator.** Per-person and per-team top contributing factors, with direction and plain-language template text matching the PIPA Decree Art. 44-3(2) items: result, data types, main criteria, procedure. Includes "data as of" and model version.
9. **Fairness audit module.** Opt-in, with a separate audit table. Computes flag-rate and intervention-rate ratios (four-fifths screen), calibration by group, and confidence intervals. Runs only where every cell has n ≥ k. Exports an audit report.
10. **Survey confidentiality gate.** The user must declare the announced survey type (anonymous / confidential / identified / unknown). It routes survey data to aggregate-only unless the type is "identified".
11. **Human-review workflow.** "Reviewed by / note / date" fields per individual case in the HR view. No bulk actions. Disclaimer banner: "decision support only; not a basis for adverse action without human assessment".
12. **Audit log.** Local append-only JSONL with timestamp, OS user, input hash, config hash, output hash, view opens and exports. Configurable retention, default at least 6 months.
13. **Self-contained dashboard.** Single HTML with inline assets. No external requests. Two separate files: an org view (aggregate, k-suppressed) and an HR-only individual view, which is separately generated, opt-in, and watermarked "Confidential, HR only".
14. **Notice and document templates (Korean and English):**
    - employee notice (PIPA 37-2(4) and Decree 44-4 items, AI Act 26(7)/(11), Illinois notice);
    - labour-management council briefing;
    - privacy impact assessment / DPIA skeleton;
    - an explanation-request response template that meets the 30-day timeline;
    - a "legal basis worksheet" (PIPA Art. 15(1) basis, 15(3) compatibility, GDPR Art. 6/88).
15. **Jurisdiction profile.** KR / EU / US-IL / other. Adjusts the default notices, flags the AI Act high-risk status, and switches on the DPIA reminder.
16. **Prohibited-input guard.** Rejects biometric, audio, video, keystroke and webcam inputs. Rejects sentiment or emotion scoring of named individuals.

---

## 5. Open points for legal review

1. **Legal basis for the individual view under PIPA.** Is it Art. 15(1)4 (contract), 15(1)6 (legitimate interest) or consent? Does attrition analytics fit Art. 15(3) "reasonably related" additional use for data collected for HR administration? The basis also decides whether the Art. 37-2(1) refusal right is excluded.
2. **When decision support becomes an "automated decision".** Under PIPA 37-2 (final PIPC notice wording, which I did not verify against the May 2024 draft) and under GDPR Art. 22 after SCHUFA. How much reviewer documentation is enough?
3. **AI Act role allocation for an open-source plugin.** Is the maintainer a provider? Is an EU employer that runs it in-house a provider *and* deployer of a high-risk system? Does a rule-based score fall outside the Art. 3(1) "AI system" definition? Is Art. 6(3) unavailable because of profiling?
4. **Korea AI Basic Act.** Is turnover scoring "high-impact AI" under Art. 2(4)(사)? Is an internal-use employer an "AI business operator" with obligations?
5. **Sending data to the Anthropic API.** Does sending even pseudonymized aggregates count as entrustment (Art. 26) and/or cross-border transfer (Art. 28-8)? Which Art. 28-8(1) ground applies? The "contract with the data subject" ground looks ill-fitting for employer analytics.
6. **Workers' Participation Act Art. 20(1)14.** Does analytics software count as "worker-monitoring equipment" that requires labour-management council consultation?
7. **Pseudonymized-data route (Art. 28-2).** Can org-level attrition statistics run on pseudonymized data without consent, and what adequacy-review process is needed under the March 2026 revised PIPC guideline?
8. **Survey data.** Can identified survey responses ever be used for individual scoring if the survey notice did not mention it? Is a fresh separate consent workable in the employment context?
9. **Health-adjacent features** (sick leave, well-being items). Confirm exclusion is required, or define the conditions for lawful use.
10. **US state law.** Current status of Colorado (SB 24-205 / SB 26-189) and Illinois IDHR rules on notice timing and form. Applicability of NYC LL144 if any customer links scores to promotion.

---

## 6. Sources

Korea: statutes and official translations

- PIPA (English, KLRI via law.go.kr, Act No. 21445): https://www.law.go.kr/LSW/eng/engLsInfoR.do?lsiSeq=283839
- PIPA Enforcement Decree (English, KLRI, Decree No. 35343): https://elaw.klri.re.kr/eng_service/lawViewContent.do?hseq=69668
- PIPA Enforcement Decree table of contents (Decree No. 34309, 2024-03-12): https://elaw.klri.re.kr/kor_service/lawViewTitle.do?hseq=66066
- AI Basic Act (Korean text, MOFA copy): https://www.mofa.go.kr/upload/cntnts/www/인공지능 발전과 신뢰 기반 조성 등에 관한 기본법_국문.pdf ; law.go.kr entry: https://www.law.go.kr/LSW/lsRvsDocInfoR.do?lsiSeq=282791

Korea: regulator guidance and reports on it

- Kim & Chang on the PIPC draft automated-decision guide (2024-05): https://www.kimchang.com/ko/insights/detail.kc?idx=29751
- Boannews on the draft notice "자동화된 결정에 대한 개인정보처리자의 조치 기준" (2024-05-22): http://www.boannews.com/news/articleView.html?idxno=129986
- Byline Network on the final notice and guide (2024-09-26): https://byline.network/2024/09/240926_005/
- Byline Network on the 인사·노무편 guideline revision (2023-01-31): https://byline.network/2023/01/0131_02/
- Newsis on AI hiring explanation rights (2023-11-22): https://www.newsis.com/view/NISX20231122_0002531002
- Shin & Kim on the 2024 pseudonymization guideline revision: https://www.shinkim.com/kor/media/newsletter/2342
- Baker McKenzie on the PIPC generative AI guideline (2025): https://connectontech.bakermckenzie.com/south-korea-sets-ai-standard-pipcs-guidelines-for-generative-ai-present-obligations-opportunity/
- Workers' Participation Act Art. 20 commentary: https://www.shinkim.com/kor/media/newsletter/2270

EU

- AI Act Annex III: https://artificialintelligenceact.eu/annex/3/
- AI Act Art. 2: https://artificialintelligenceact.eu/article/2/
- AI Act Art. 3: https://artificialintelligenceact.eu/article/3/
- AI Act Art. 5: https://artificialintelligenceact.eu/article/5/
- AI Act Art. 6: https://artificialintelligenceact.eu/article/6/
- AI Act Art. 26: https://artificialintelligenceact.eu/article/26/
- Regulation (EU) 2026/1744 (Digital Omnibus on AI): https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=OJ%3AL_202601744
- EP Legislative Train, Digital Omnibus on AI: https://www.europarl.europa.eu/legislative-train/package-digital-package/file-digital-omnibus-on-ai
- Council press release 2026-06-29 (could not fetch, HTTP 403): https://www.consilium.europa.eu/en/press/press-releases/2026/06/29/artificial-intelligence-council-gives-final-green-light-to-simplify-and-streamline-rules/
- Commission guidelines on the AI system definition, C(2025) 5053: https://ai-act-service-desk.ec.europa.eu/sites/default/files/2025-08/commission_guidelines_on_the_definition_of_an_artificial_intelligence_system_established_by_regulation_eu_20241689_ai_actenglish_nf2skcqfrtjdfggjavcodopcwz4_112455.PDF
- GDPR (Regulation (EU) 2016/679): https://eur-lex.europa.eu/eli/reg/2016/679/oj
- CJEU C-634/21 SCHUFA: https://eur-lex.europa.eu/eli/C/2024/913/oj/eng
- CJEU C-203/22 Dun & Bradstreet Austria, press release: https://curia.europa.eu/jcms/upload/docs/application/pdf/2025-02/cp250022en.pdf
- EDPB DPIA template explainer 2026 (WP248 criteria): https://www.edpb.europa.eu/system/files/2026-04/edpb_dpia_template_explainer_2026_v1_en.pdf
- ICO, when to do a DPIA: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/accountability-and-governance/data-protection-impact-assessments-dpias/when-do-we-need-to-do-a-dpia

US

- NYC DCWP AEDT page: https://www.nyc.gov/site/dca/about/automated-employment-decision-tools.page
- NYC Admin Code definitions (§ 20-870): https://codelibrary.amlegal.com/codes/newyorkcity/latest/NYCadmin/0-0-0-135839
- Littler on the LL144 final rules: https://www.littler.com/publication-press/publication/new-york-city-adopts-final-regulations-use-ai-hiring-and-promotion
- Cooley on the EEOC AI guidance removal (2025-02-21): https://www.cooley.com/news/insight/2025/2025-02-21-gone-but-not-forgotten-federal-laws-still-apply-despite-guidance-disappearance-act
- Uniform Guidelines on Employee Selection Procedures, 29 CFR 1607.4(D): https://www.ecfr.gov/current/title-29/subtitle-B/chapter-XIV/part-1607
- Illinois HB 3773 bill status: https://ilga.gov/ftp/legislation/103/BillStatus/HTML/10300HB3773.html ; Seyfarth summary: https://seyfarth.com/news-insights/legal-update-new-illinois-ai-law-requires-employee-notice-affirms-existing-employer-nondiscrimination-duties.html
- Colorado status (secondary, 2026): https://chambers.com/practice-guides/guides/artificial-intelligence-2026/usa-colorado/trends-and-developments

Survey platforms (disclosure thresholds)

- Viva Glint confidentiality thresholds: https://learn.microsoft.com/en-us/viva/glint/setup/manage-confidentiality-thresholds
- Viva Glint suppression in reports: https://learn.microsoft.com/en-us/viva/glint/reports/confidentiality-suppression-reports
- Qualtrics EX confidentiality: https://www.qualtrics.com/support/employee-experience/creating-ee-project/dashboards-tab/dashboard-management/dashboard-settings/anonymity-ee/
- Culture Amp confidentiality protections: https://support.cultureamp.com/en/articles/7048386-confidentiality-protections-in-reporting
- Viva Insights privacy (minimum group size 5): https://learn.microsoft.com/en-us/viva/insights/privacy/privacy-considerations
- CultureMonkey anonymity thresholds: https://www.culturemonkey.io/kb/anonymity-thresholds/

Items marked "from memory" or "not re-fetched" (GDPR Art. 22/88 wording, WP251, Opinion 2/2017, AI Act Art. 27/86, Korean employment statutes' article numbers) should be checked against primary text before publication.
