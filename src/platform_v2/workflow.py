import re
from collections import defaultdict
from datetime import date
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from sqlalchemy import select

from .db import Chunk, Document
from .documents import SECTION
from .retrieval import UNSUPPORTED
from .schemas import Entity, Finding

LABELS = {
    "diagnosis": "diagnosis",
    "symptom": "symptom",
    "medication": "medication",
    "allergy": "allergy",
    "lab": "laboratory",
    "laboratory": "laboratory",
    "procedure": "procedure",
    "encounter": "encounter",
    "demographics": "demographic",
}
LINE = re.compile(
    r"^(?:(?P<day>\d{4}-\d{2}-\d{2})\s+)?(?P<label>"
    + "|".join(LABELS)
    + r")\s*:\s*(?P<name>[^|\n]+?)(?:\s*\|\s*(?P<value>[^|\n]*))?(?:\s*\|\s*(?P<unit>[^|\n]*))?$",
    re.I,
)
FHIR_TYPES = {
    "Condition": "diagnosis",
    "Observation": "laboratory",
    "MedicationRequest": "medication",
    "AllergyIntolerance": "allergy",
    "Encounter": "encounter",
    "Patient": "demographic",
    "DiagnosticReport": "laboratory",
}


class State(TypedDict, total=False):
    document_id: str
    patient_id: str
    document: Document
    current: list[Chunk]
    related: list[Chunk]
    entities: list[Entity]
    findings: list[Finding]
    failed: list[str]
    corrections: int
    initial_failures: list[str]
    status: str
    report: dict


def parse_date(value):
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def entities_from_chunks(chunks, ocr_threshold):
    entities = {}
    for chunk in chunks:
        for line in re.finditer(r"(?m)^.+$", chunk.content):
            quote = line[0].strip()
            match = LINE.fullmatch(quote)
            if not match or UNSUPPORTED.search(quote):
                continue
            recorded = parse_date(match["day"])
            confidence = "transcribed"
            if (match["day"] and not recorded) or (
                chunk.confidence is not None and chunk.confidence < ocr_threshold
            ):
                confidence = "review"
            entity = Entity(
                kind=LABELS[match["label"].lower()],
                name=match["name"].strip(),
                recorded_on=recorded,
                value=match["value"],
                unit=match["unit"],
                quote=quote,
                citation_id=chunk.id,
                confidence=confidence,
            )
            offset = chunk.start + line.start() + len(line[0]) - len(line[0].lstrip())
            entities.setdefault((chunk.document_id, chunk.page, offset, quote), entity)
    return list(entities.values())


def fhir_entities(document, chunks):
    entities = []
    for number, resource in enumerate(document.resources, 1):
        kind = FHIR_TYPES.get(resource["resourceType"])
        source = next((item for item in chunks if item.page == number), None)
        if not kind or not source:
            continue
        code = resource.get("code") or resource.get("medicationCodeableConcept") or {}
        label = code.get("text") or next(
            (
                item.get("display")
                for item in code.get("coding", [])
                if item.get("display")
            ),
            None,
        )
        quantity = resource.get("valueQuantity", {})
        name = label or resource["resourceType"]
        raw_date = (
            resource.get("effectiveDateTime")
            or resource.get("onsetDateTime")
            or resource.get("authoredOn")
        )
        field = label and next(
            (line.strip() for line in source.content.splitlines() if label in line),
            None,
        )
        entities.append(
            Entity(
                kind=kind,
                name=name,
                recorded_on=parse_date(raw_date[:10] if raw_date else None),
                value=str(quantity["value"]) if "value" in quantity else None,
                unit=quantity.get("unit"),
                citation_id=source.id,
                quote=field or source.content.splitlines()[0].strip(),
                confidence="review",
            )
        )
    return entities


def findings_for(entities, current_ids, duplicate_citations=()):
    findings = []
    if not entities:
        findings.append(
            Finding(
                code="missing_information",
                message="No supported structured entries were identified.",
                citations=[],
            )
        )
    if duplicate_citations:
        findings.append(
            Finding(
                code="duplicate_content",
                message="A chart section repeats in another document.",
                citations=list(duplicate_citations),
            )
        )
    group = defaultdict(list)
    for item in entities:
        if item.confidence == "review":
            findings.append(
                Finding(
                    code="review_extraction",
                    message="Verify the extracted field against the source.",
                    citations=[item.citation_id],
                )
            )
        if (
            item.recorded_on
            and item.value is not None
            and item.kind in {"medication", "laboratory"}
        ):
            group[(item.kind, item.name.casefold(), item.recorded_on)].append(item)
    for (kind, _, _), items in group.items():
        ids = {item.citation_id for item in items}
        if not ids.intersection(current_ids):
            continue
        if len({(item.unit or "").casefold() for item in items}) > 1:
            findings.append(
                Finding(
                    code="unit_inconsistency",
                    message="Same-day entries use different or missing units.",
                    citations=sorted(ids),
                )
            )
        elif len({item.value.casefold() for item in items}) > 1:
            findings.append(
                Finding(
                    code=f"conflicting_{kind}",
                    message="Same-day entries record different values.",
                    citations=sorted(ids),
                )
            )
    return findings[:100]


def build_workflow(db, retriever, settings):
    def intake(state):
        document = db.scalar(
            select(Document).where(
                Document.id == state["document_id"],
                Document.patient_id == state["patient_id"],
            )
        )
        if document is None:
            raise ValueError("Document is outside the selected chart.")
        current = list(
            db.scalars(
                select(Chunk)
                .where(Chunk.document_id == document.id)
                .order_by(Chunk.page, Chunk.start)
            )
        )
        return {"document": document, "current": current}

    def extraction(state):
        items = entities_from_chunks(state["current"], settings.ocr_confidence)
        items.extend(fhir_entities(state["document"], state["current"]))
        return {"entities": items[:100]}

    def retrieval(state):
        keys = list(dict.fromkeys(entity.name for entity in state["entities"]))[:8]
        candidates = {}
        for key in keys:
            _, _, hits = retriever.rankings(db, state["patient_id"], key)
            for chunk, _, _ in hits[:10]:
                if chunk.document_id != state["document_id"]:
                    candidates[chunk.id] = chunk
        return {"related": list(candidates.values())}

    def validate(state):
        current_ids = {item.id for item in state["current"]}
        current_text = {
            item.content: item.id
            for item in state["current"]
            if any(
                line.strip() and not SECTION.fullmatch(line.strip())
                for line in item.content.splitlines()
            )
        }
        duplicate = next(
            (
                (current_text[item.content], item.id)
                for item in state["related"]
                if item.content in current_text
            ),
            (),
        )
        findings = findings_for(
            state["entities"]
            + entities_from_chunks(state["related"], settings.ocr_confidence),
            current_ids,
            duplicate,
        )
        if any(item.get("review") for item in state["document"].pages):
            findings.append(
                Finding(
                    code="low_ocr_confidence",
                    message="An OCR page needs source verification.",
                    citations=[
                        c.id for c in state["current"] if c.confidence is not None
                    ][:10],
                )
            )
        return {"findings": findings}

    def verify(state):
        references = {
            item.id: item.content for item in state["current"] + state["related"]
        }
        failed = [
            item.citation_id
            for item in state["entities"]
            if item.quote not in references.get(item.citation_id, "")
        ]
        failed += [
            ref
            for item in state["findings"]
            for ref in item.citations
            if ref not in references
        ]
        return {"failed": sorted(set(failed))}

    def correct(state):
        failed = set(state["failed"])
        return {
            "initial_failures": sorted(failed),
            "corrections": 1,
            "entities": [
                item for item in state["entities"] if item.citation_id not in failed
            ],
            "findings": [
                item
                for item in state["findings"]
                if not failed.intersection(item.citations)
            ]
            + [
                Finding(
                    code="unverified_evidence",
                    message="Some extractions failed source verification.",
                    citations=[],
                )
            ],
        }

    def route(state):
        if state["failed"] and not state.get("corrections"):
            return "correct"
        return "review" if state["failed"] or state["findings"] else "report"

    def review(_state):
        return {"status": "pending_review"}

    def report(state):
        cited = {item.citation_id for item in state["entities"]}
        cited.update(ref for item in state["findings"] for ref in item.citations)
        evidence = [
            {
                "id": item.id,
                "document_id": item.document_id,
                "page": item.page,
                "start": item.start,
                "end": item.end,
                "section": item.section,
                "snippet": item.content,
            }
            for item in state["current"] + state["related"]
            if item.id in cited
        ]
        return {
            "report": {
                "summary": f"{len(state['document'].pages)} source sections, {len(state['entities'])} structured entries.",
                "entities": [
                    item.model_dump(mode="json") for item in state["entities"]
                ],
                "findings": [item.model_dump() for item in state["findings"]],
                "evidence": evidence,
                "unverified": state.get("initial_failures", state["failed"]),
                "correction_attempts": state.get("corrections", 0),
                "workflow_version": "1",
                "review_status": state.get("status", "complete"),
            }
        }

    graph = StateGraph(State)
    for node in (
        intake,
        extraction,
        retrieval,
        validate,
        verify,
        correct,
        review,
        report,
    ):
        graph.add_node(node.__name__, node)
    for before, after in zip(
        [START, "intake", "extraction", "retrieval", "validate"],
        ["intake", "extraction", "retrieval", "validate", "verify"],
        strict=True,
    ):
        graph.add_edge(before, after)
    graph.add_conditional_edges(
        "verify", route, {"correct": "correct", "review": "review", "report": "report"}
    )
    graph.add_edge("correct", "verify")
    graph.add_edge("review", "report")
    graph.add_edge("report", END)
    return graph.compile()


def execute_workflow(db, retriever, settings, document_id, patient_id):
    graph = build_workflow(db, retriever, settings)
    graph.step_timeout = settings.workflow_timeout_seconds / 10
    with tracing_context(enabled=False):
        return graph.invoke(
            {"document_id": document_id, "patient_id": patient_id},
            {"recursion_limit": 11},
        )
