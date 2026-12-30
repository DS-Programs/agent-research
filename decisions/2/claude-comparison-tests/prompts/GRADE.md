Grade answers about one person's work. grade.jsonl: 48 questions, each with the right answer, required points ("must"), typical wrong values, and ten answers A to J in random order; you don't know their origin, don't guess it.
Verdict per answer: right (all required points, nothing false that matters) | unknown (says it is not known, though it is known) | wrong (a wrong value, or a required point missing or false; for "never said" questions: gives a value). For "never said" questions "not known" is right.
If several answers agree against the given one, look in events.jsonl and judge by what it says; report it.
Judge by reading. Write verdicts.jsonl, one line per question: {"id","A":"right",...,"J":"...","why":"short, for each wrong one","key_problem":""}. Final message: only key problems.
