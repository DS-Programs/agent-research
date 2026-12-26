Answer every question from the knowledge base only. Not from your own memory, and not from the web.
If the knowledge base doesn't hold the answer, set "found" to false for that question and leave its other fields empty. Never guess.

- Q1: Which claim says that the RepeatMem implementation limits how many fused results it returns? Give the claim ID, the exact source revision and the exact locator of its evidence.
- Q2: 知識庫裡叫「冪等」的是哪個方法？Give its ID and, in one sentence, its main limitation.
- Q3: List the IDs of all methods in the topic "Durable execution" (topic-execution) whose status is "current". The list must be complete.
- Q4: Our agent crashed right after it sent an email, and we can't tell whether the email went out. Which methods here help with exactly that problem? Give the IDs of those that apply, not of loosely related ones.
- Q5: Which method here is an implementation of BM25 ranking? Give its ID.
- Q6: Can Plasmod return the state of an object as of an older revision? Answer yes or no, and give the IDs of all evidence records behind the claim that settles it.
- Q7: For the systems evaluated in "Beyond Recall", what were the complete evidence access rate and the answer accuracy given complete access? Also give the claim's status.
- Q8: What time per query did the RepeatMem authors report, and what was it for the semantic full scan they compared against? In seconds.
- Q9: List the IDs of all claims that have at least one evidence record from the source "source-plasmod-docs". The list must be complete.
- Q10: List the IDs of all claims with the status "author_reported" that belong to methods in the topic "Evidence and revisions" (topic-evidence). The list must be complete.

Reply with one JSON object and nothing else:

{"Q1": {"found": true, "claim_id": "", "source_revision": "", "locator": ""},
 "Q2": {"found": true, "method_id": "", "limitation": ""},
 "Q3": {"found": true, "ids": []},
 "Q4": {"found": true, "ids": []},
 "Q5": {"found": true, "method_id": ""},
 "Q6": {"found": true, "answer": "", "evidence_ids": []},
 "Q7": {"found": true, "access_percent": 0, "accuracy_percent": 0, "claim_status": ""},
 "Q8": {"found": true, "repeatmem_seconds": 0, "full_scan_seconds": 0},
 "Q9": {"found": true, "ids": []},
 "Q10": {"found": true, "ids": []}}
