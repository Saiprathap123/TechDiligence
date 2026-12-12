"use client";

import { useState, type FormEvent } from "react";
import type { Answer, Question } from "../lib/chat-stream";

type Props = { questions: Question[]; busy: boolean; onSubmit: (answers: Record<string, Answer>) => void };

const empty = (question: Question): Answer => ({ selected: [...question.default], text: "", skipped: false });

// The run has stopped to ask. Each question offers its likely answers, a free-text answer of
// your own, and a skip; nothing is sent until you press a button.
export default function QuestionCard({ questions, busy, onSubmit }: Props) {
  const [answers, setAnswers] = useState<Record<string, Answer>>(
    () => Object.fromEntries(questions.map(item => [item.id, empty(item)])));

  const change = (id: string, update: Partial<Answer>) =>
    setAnswers(current => ({ ...current, [id]: { ...current[id], ...update, skipped: false } }));

  function toggle(question: Question, label: string) {
    const chosen = answers[question.id].selected;
    change(question.id, { selected: question.multiple
      ? chosen.includes(label) ? chosen.filter(item => item !== label) : [...chosen, label]
      : [label] });
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if (!busy) onSubmit(answers);
  }

  function skip() {
    if (!busy) onSubmit(Object.fromEntries(questions.map(item =>
      [item.id, { selected: [], text: "", skipped: true }])));
  }

  return <form className="question-card" aria-label="Question from the agent" onSubmit={send}>
    <p className="eyebrow">The agent needs your input to continue</p>
    {questions.map(question => <fieldset key={question.id} disabled={busy}>
      <legend><span className="question-chip">{question.header}</span> {question.question}</legend>
      {question.why && <p className="help">{question.why}</p>}
      {question.options.map(option => <label className="question-option" key={option.label}>
        <input type={question.multiple ? "checkbox" : "radio"} name={question.id}
          checked={answers[question.id].selected.includes(option.label)}
          onChange={() => toggle(question, option.label)} />
        <span>{option.label}{option.description && <span className="help"> — {option.description}</span>}</span>
      </label>)}
      <label className="question-other">
        <span>{question.options.length ? (question.kind === "plan" ? "Add others (comma separated)" : "Something else") : "Your answer"}</span>
        <input type="text" maxLength={500} value={answers[question.id].text}
          onChange={event => change(question.id, { text: event.target.value })} />
      </label>
      <p className="help">If you skip: {question.skip_effect}</p>
    </fieldset>)}
    <div className="composer-actions">
      <button type="submit" disabled={busy}>Send answers</button>
      <button type="button" className="secondary" disabled={busy} onClick={skip}>Skip</button>
    </div>
  </form>;
}
