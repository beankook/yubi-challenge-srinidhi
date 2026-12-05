# AI-assistance bug log (raw notes for SUBMISSION.md section 8)

1. HUMAN_REQUEST pattern contained a bare `real person` alternative. The generated
   benchmark showed 36 false positives: "Is this a recording or a real person?" is a
   question about the bot, not a request for a human. Fix: only match `real person`
   after a request verb (want/need/give me/get me) or inside "talk/speak/connect to ...".

2. First run of the held-out adversarial suite (written separately from the generator):
   53/61 passed, recall 0.742. The synthetic set showed 1.000 because the generator and
   the patterns shared phrasing -- the in-distribution number was hiding real gaps.
   Four were general lexical gaps and were fixed:
     - Hinglish word order: "police aapke ghar aayegi" (words between subject and verb)
     - Hinglish third party: "main unka beta bol raha hoon"
     - pressure verbs other than "pay": "clear the dues by today"
     - "zero effect on your CIBIL"
   Four paraphrases remain as documented known gaps (cops / passive voice / "act stupid" /
   "pay half and we will forget the rest") -- these are Tier-2 territory.

3. normalize() was wrapped in an lru_cache. Synthetic transcripts reuse template
   sentences, so the cache hit rate was unrealistically high and inflated throughput.
   Real transcripts are almost never identical. Removed the global cache (Context still
   caches per call) so benchmark numbers reflect cold normalisation.
