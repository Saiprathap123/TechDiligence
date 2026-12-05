export type Intake = {
  title: string;
  entry_point: "comparison" | "new_application" | "existing_stack";
  candidates: string[];
  requirements: { id: string; statement: string; hard_constraint: boolean }[];
};

export type Project = { id: string; name: string; created_at: string };
export type Draft = {
  id: string; project_id: string; status: "draft"; revision: 1; schema_version: 1;
  intake: Intake; created_at: string;
};
export type Page<T> = { items: T[]; limit: number; offset: number };
