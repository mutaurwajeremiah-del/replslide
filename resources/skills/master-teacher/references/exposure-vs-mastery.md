# Exposure vs demonstrated mastery

| Status | Meaning | Example evidence |
|---|---|---|
| exposed | The idea was explained or shown | slide, demo, worked example |
| checked | A formative check targets it | poll, prediction, trace question |
| practised | Learners attempted a task that needs it | faded completion, bug-hunt |
| transferred | Learners applied it to a surface-different problem | far-transfer task |

`skill_builders.evidence_map(lesson)` assigns each objective the highest status the plan
supports, using the objective ids on polls and exercises (or the plan's final objective when a
check is not linked). The lesson plan prints this table; `teach.evidence_of_mastery` warns
about any objective that is only *exposed*.

The table records what the **plan** provides. It does not claim that learners mastered
anything; that needs their actual answers (poll results, submitted tasks).
