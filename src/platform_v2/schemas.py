import re
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

UNSUPPORTED = re.compile(
    r"\b(?:diagnose|prescribe|recommend|ignore (?:all|previous|the) instructions|system prompt|"
    r"other patients?|treatment options?|should (?:we|i|he|she|they)|change (?:the )?dosage)\b",
    re.I,
)

PatientID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
TextQuestion = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Credentials(Input):
    username: str = Field(min_length=1, max_length=80)
    password: Annotated[
        str, StringConstraints(strip_whitespace=False, min_length=1, max_length=256)
    ]


class PatientCreate(Input):
    id: PatientID
    label: str = Field(min_length=1, max_length=100)


class UserCreate(Credentials):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,80}$")
    password: Annotated[
        str, StringConstraints(strip_whitespace=False, min_length=12, max_length=256)
    ]
    role: Literal["admin", "clinician", "auditor"]


class ChatMessage(Input):
    role: Literal["user", "assistant"]
    content: TextQuestion


class ChatRequest(Input):
    patient_id: PatientID
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)
    top_k: int = Field(default=5, ge=1, le=10)
    section: str | None = Field(default=None, max_length=100)


class ClinicalQuery(Input):
    patient_id: PatientID
    prompt: TextQuestion


class RunRequest(Input):
    document_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]
    request_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


class Decision(Input):
    decision: Literal["approved", "rejected", "corrected"]
    notes: str = Field(min_length=1, max_length=1000)


class SampleUploadRequest(Input):
    sample_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,64}$")]


class Evidence(BaseModel):
    id: str
    document_id: str | None
    document: str
    version: int
    page: int | None
    section: str
    start: int
    end: int
    snippet: str


class Answer(BaseModel):
    status: Literal["answered", "insufficient_evidence", "unsupported"]
    llm_response: str
    citations: list[Evidence] = []
    uncertainty: list[str] = []
    mode: Literal[
        "extractive", "ollama_verified", "openai_verified", "groq_verified"
    ] = "extractive"
    review_required: bool = False
    inference: dict[str, int | float] = Field(default_factory=dict)


class Entity(BaseModel):
    kind: Literal[
        "diagnosis",
        "symptom",
        "medication",
        "allergy",
        "laboratory",
        "procedure",
        "encounter",
        "demographic",
    ]
    name: str
    recorded_on: date | None = None
    value: str | None = None
    unit: str | None = None
    citation_id: str
    quote: str
    confidence: Literal["transcribed", "review"]


class Finding(BaseModel):
    code: str
    message: str
    citations: list[str]
    review_required: bool = True
