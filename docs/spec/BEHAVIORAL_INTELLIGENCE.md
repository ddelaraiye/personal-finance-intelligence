# Behavioural Intelligence and Adaptive Prompt System

## 1. Purpose

The system should explain recurring financial behaviour and test whether its recommendations help. It should not merely generate descriptive weekly summaries.

The original concept is a self-adapting behavioural intelligence system that evolves its interpretation logic per user over time. The original architecture is:

User data → Behaviour profile builder → Dynamic prompt generator → AI engine → Feedback tracker → Prompt update engine → Stored prompt version.

This is adaptive instruction engineering, not model training.

## 2. Preserve low-friction input

Do not require exact time-of-day logging for every purchase. The higher-value signals are:
- date
- item and cost
- category
- situation
- state
- planned/unplanned
- expected duration
- actual duration
- utility score

Optional enrichment must not block transaction capture.

## 3. Three distinct classification dimensions

### Accounting category
Financial nature: food, transport, utilities, education, fees, etc.

### Nutritional class
Physical/nutritional nature: carbohydrates, protein, vegetables, fat/oil, fibre, sugar, mixed meal, snack.

### Behavioural function
Role in the user's system: stabilizer, convenience, leak risk, buffer, performance, social.

An item can have several labels in each relevant dimension. A classification should carry source, confidence and whether user-confirmed or system-suggested.

## 4. Behaviour profile

Candidate dimensions:
- dominant observed states
- recurring situations
- possible spending triggers
- frequently observed behavioural functions
- planning consistency
- spending stability
- nutrition imbalance where data supports it
- response style preferences
- behaviour stability

Each inference should include:
- evidence references
- confidence
- observation count
- time window
- last observed date

Do not convert a temporary pattern into a permanent identity label.

## 5. Insight lifecycle

Every generated insight should have:
- insight text
- target metric/category
- expected change direction
- baseline
- issue date
- evaluation window
- prompt version
- supporting evidence
- confidence
- status

Suggested statuses:
- `issued`
- `awaiting_evaluation`
- `evaluated_positive`
- `evaluated_neutral`
- `evaluated_negative`
- `inconclusive`
- `withdrawn`

## 6. Outcome measurement

Potential indicators:
- leak-category spending
- planned-purchase ratio
- daily spending variance
- stabilizer-to-leak function balance
- convenience dependence
- buffer capacity
- nutrition diversity and protein stability where food records are adequate

The earlier proposed Behaviour Change Score (-1 to +1) is an experimental heuristic, not a validated psychological or financial metric. Document its formula and version if implemented.

## 7. Evaluation and confounding

Use a suitable evaluation window, often two to three weeks for delayed behavioural effects. Compare the outcome with baseline, but do not claim causality from temporal association alone.

Record context that may explain changes:
- exam period
- low-cash period
- unusual social event
- travel
- illness or schedule disruption (only if user chooses to record it)
- missing transaction coverage

A recommendation may be useful even if the target metric does not move immediately. User feedback is an additional signal, not a substitute for observed outcomes.

## 8. Prompt adaptation

Adaptable parameters:
- directness
- explanation depth
- number of recommendations
- focus areas
- corrective vs predictive emphasis
- examples and framing

Rules from original design:
- no behaviour change: test a more specific/direct intervention
- slight improvement: reinforce what seems useful and focus on repeat patterns
- stable behaviour: consider optimization and forecasting
- highly unstable period: simplify and focus on one or two high-value actions

These are candidate strategies, not automatic truths. Track outcomes by strategy.

## 9. Guardrails

- Never let an AI prompt rewrite accounting rules.
- Never delete or overwrite historical prompt versions.
- Store model, prompt version and input period for each analysis.
- Keep user-confirmed facts separate from inferred profile values.
- Allow rollback.
- Avoid shaming, manipulation or identity-level certainty.
- Never invent missing transactions or behavioural context.
- Explain why a recommendation was generated.
