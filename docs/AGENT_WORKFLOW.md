# Clinical validation workflow

```mermaid
flowchart LR
    I[Intake] --> E[Extract structured entries]
    E --> R[Retrieve related chart excerpts]
    R --> C[Evaluate deterministic rules]
    C --> V[Verify evidence]
    V --> |First verification failure| F[Remove unsupported findings or entities]
    F --> V
    V --> |Uncertainty or findings| H[Human review required]
    V --> |No review triggers| P[Persist report]
    H --> P
```

The graph reads the selected document and examines supporting records from the same chart. It flags missing structured entries, low-confidence OCR, duplicated sections, and same-day medication or lab value and unit discrepancies. It checks citation identity and exact evidence against the source. The correction branch runs at most once. Graph step limits and timeouts bound execution. Submissions use a client-supplied patient-scoped idempotency key.

Reviewers can approve, reject, or submit a correction note. A conditional database update prevents two decisions on the same pending report. These decisions affect the report and review history. Parser recall, terminology validation and coverage of free-form clinical writing are limited. Findings describe chart inconsistencies and require review.
