from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
CandidateName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Identifier
    statement: Text
    hard_constraint: bool = True


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    entry_point: Literal["new_application", "comparison", "existing_stack"]
    candidates: list[CandidateName] = Field(min_length=2, max_length=5)
    requirements: list[Requirement] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def reject_duplicates(self) -> Self:
        if len({name.casefold() for name in self.candidates}) != len(self.candidates):
            raise ValueError("Candidates must be distinct, ignoring case and outer whitespace")
        if len({item.id for item in self.requirements}) != len(self.requirements):
            raise ValueError("Requirement IDs must be unique")
        return self


class IntakeSummary(BaseModel):
    status: Literal["validated"] = "validated"
    title: str
    requirement_ids: list[str]
    candidate_count: int
    required_finding_count: int
    research_started: Literal[False] = False
    cash_spend_allowed_usd: Literal[0] = 0
