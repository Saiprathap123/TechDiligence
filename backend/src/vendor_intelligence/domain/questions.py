"""Questions a run asks the person mid-job, and the answers that come back.

A question pauses the run (LangGraph `interrupt`); the answer continues the same run. Answers are
the buyer's own words about their situation: scope, edition, volumes, approvals. They are context
for the research, never evidence about a vendor.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

MAX_OPTIONS = 5
MAX_TEXT = 500

QuestionKind = Literal["plan", "scope", "identity", "cost", "follow_up"]


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=200)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=60)
    kind: QuestionKind
    header: str = Field(min_length=1, max_length=14, description="A one or two word label.")
    question: str = Field(min_length=1, max_length=400)
    why: str = Field(default="", max_length=400)
    options: list[Option] = Field(default_factory=list, max_length=MAX_OPTIONS)
    multiple: bool = False
    default: list[str] = Field(default_factory=list, description="Labels preselected for the user.")
    skip_effect: str = Field(
        default="The research continues without this answer; what depends on it stays unknown.",
        max_length=300,
    )
    candidate_id: str | None = Field(default=None, max_length=40)
    requirement_ids: list[str] = Field(default_factory=list)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: list[str] = Field(default_factory=list)
    text: str = Field(default="", max_length=MAX_TEXT)
    skipped: bool = False

    @property
    def empty(self) -> bool:
        return self.skipped or (not self.selected and not self.text.strip())


Answers = dict[str, Answer]


def normalise(text: str) -> str:
    """A question's identity for de-duplication: the same ask in different case or spacing."""
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def check_answers(questions: list[Question], answers: Answers) -> None:
    """Refuse an answer that does not fit the questions it claims to answer."""
    by_id = {item.id: item for item in questions}
    for key, answer in answers.items():
        question = by_id.get(key)
        if question is None:
            raise ValueError("Answer is for a question that was not asked")
        labels = {item.label for item in question.options}
        if any(item not in labels for item in answer.selected):
            raise ValueError("Answer picks an option that was not offered")
        if len(set(answer.selected)) != len(answer.selected):
            raise ValueError("Answer repeats an option")
        if not question.multiple and len(answer.selected) > 1:
            raise ValueError("Only one option may be chosen")


def describe(answer: Answer) -> str:
    if answer.empty:
        return "skipped"
    parts = [*answer.selected, answer.text.strip()]
    return "; ".join(item for item in parts if item)


def answer_message(questions: list[Question], answers: Answers) -> str:
    """The person's answers as the message they would have written, for the transcript."""
    lines = []
    for question in questions:
        answer = answers.get(question.id, Answer(skipped=True))
        lines.append(f"{question.header}: {describe(answer)}")
    return "\n".join(lines)


def question_message(questions: list[Question]) -> str:
    """The questions as the assistant message that stands in the transcript."""
    if len(questions) == 1:
        return f"Before I continue: {questions[0].question}"
    lines = [f"{i + 1}. {item.question}" for i, item in enumerate(questions)]
    return "Before I continue, I need your input:\n\n" + "\n".join(lines)


_answers = TypeAdapter(Answers)


def parse_answers(value: object) -> Answers:
    """The value a paused run is resumed with: `{"answers": {question id: answer}}`."""
    raw = value.get("answers", {}) if isinstance(value, dict) else {}
    return _answers.validate_python(raw)
