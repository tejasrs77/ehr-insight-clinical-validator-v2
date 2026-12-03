# FHIR interoperability

Upload supported JSON resources with the chart selected. The subset covers Patient, Encounter, Condition, Observation, MedicationRequest, AllergyIntolerance, DiagnosticReport, DocumentReference and Bundle. Every entry needs an ID. Non-Patient resources must directly reference the selected Patient, and Bundles must declare a type. Nested Bundles, identifier-only references and remote subjects are rejected.

The validator uses the R4B model subset from `fhir.resources`. Full R4 profiles, terminology validation, reference graph resolution, attachment downloads and server transaction semantics are outside the implementation. Export returns a validated collection Bundle containing the original accepted JSON resources. Mapping to timeline entities is limited to supported code labels, compatible dates, and observation quantities. The export does not update a clinical system.
