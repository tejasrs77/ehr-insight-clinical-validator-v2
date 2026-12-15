from importlib import import_module

from pydantic.v1 import ValidationError

RESOURCE_NAMES = {
    "Patient",
    "Encounter",
    "Condition",
    "Observation",
    "MedicationRequest",
    "AllergyIntolerance",
    "DiagnosticReport",
    "DocumentReference",
    "Bundle",
}
SUBJECT_FIELDS = {"AllergyIntolerance": "patient"}


def validate_resource(resource):
    if (
        not isinstance(resource, dict)
        or resource.get("resourceType") not in RESOURCE_NAMES
    ):
        raise ValueError("Unsupported FHIR R4 resource type.")
    kind = resource["resourceType"]
    model = getattr(import_module(f"fhir.resources.R4B.{kind.lower()}"), kind)
    try:
        model.parse_obj(resource)
    except ValidationError:
        raise ValueError(f"Invalid {kind} resource.") from None
    return resource


def normalize_resources(resource, patient_id):
    root = validate_resource(resource)
    entries = (
        root.get("entry", [])
        if root["resourceType"] == "Bundle"
        else [{"resource": root}]
    )
    if not entries or len(entries) > 100:
        raise ValueError("The FHIR package must contain between 1 and 100 resources.")
    result = []
    identifiers = set()
    for entry in entries:
        item = validate_resource(entry.get("resource"))
        kind = item["resourceType"]
        identity = (kind, item.get("id"))
        if not identity[1] or identity in identifiers or kind == "Bundle":
            raise ValueError(
                "FHIR entries require unique resource IDs and may not contain nested bundles."
            )
        identifiers.add(identity)
        if kind == "Patient":
            if item["id"] != patient_id:
                raise ValueError("FHIR patient ID does not match the selected patient.")
        else:
            subject = item.get(SUBJECT_FIELDS.get(kind, "subject"), {}).get("reference")
            if subject != f"Patient/{patient_id}":
                raise ValueError("FHIR subject must refer to the selected patient.")
        result.append(item)
    return result


def bundle(resources):
    payload = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [{"resource": item} for item in resources],
    }
    return validate_resource(payload)
