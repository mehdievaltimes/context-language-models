# Positioning: prior work, research questions and hazards

The full text behind the summary in [PAPER_PLAN.md](../PAPER_PLAN.md), moved here unchanged on 2026-11-14. Sources: `clm_paper.md`, `clm_repo.md`, `related_work.md` and `related_work_verified.md` in this folder. The notes were written by research agents. The last one re-checked the closest work against full texts and repository source, in two passes, and ran none of the code it describes. What it could not verify is listed in its section 6.

## The claim cannot be "a commit log for CLM"

That system already exists in pieces:

- **nachalnik** ([repo](https://github.com/ljedrz/nachalnik), [CLM issue #6](https://github.com/facebookresearch/context-language-models/issues/6)): an agent runtime whose kernel appends every state change as an event. It predates CLM (first commit 2026-08-27). Every change the model makes to its context requires a reason, the model's own log tool is read-only, and the model has undo, restore and fork. The log is protected by the process boundary and a Linux sandbox, not cryptographically.
  - The same repo has an evaluation harness (`nachalnik-eval`) that forks a session, removes one context item, and re-asks, with control copies and a noise floor. A companion repo reports a preregistered six-model study built on it. It is repo-only and not peer reviewed.
  - What it does not have: in its evaluation study the removed items are planted by the harness, not authored by the model (the tool itself lets the model remove any item); there is no blame or bisect; nothing is used for training.
- **context-audit** ([repo](https://github.com/Sophia-Thickums/context-audit)): hash-chained diff log for a CLM-style context file. The chain is unkeyed, so anyone who can write the log can recompute it. Its one reported run used a standalone script, not the CLM harness. The script put a system-role rule and the task inside the editable region; the real harness pins the first two messages, so only a rule arriving later would be editable.
- **Scroll** ([arXiv:2608.21690](https://arxiv.org/abs/2608.21690)): harness-written append-only log, read-only to the model, recovery by address.
- The CLM harness itself saves a full context snapshot per model call, and its lead author has said an event log would be cleaner. Those snapshots already contain each edit command with the reasoning the model wrote before it, as an assistant message. They do not contain the file as the model left it, an edit the size gate rejected, or turns dropped by a rollback.

Model-facing recovery also exists (Sculptor, ARC, ACM, MemGPT, Cursor). Counterfactual replay exists as a method (Thought Anchors, Thought Branches, TRACE, and a reporting standard, [arXiv:2611.05650](https://arxiv.org/abs/2611.05650)). So do executed interventions on agent steps: Causal Agent Replay ([arXiv:2606.08275](https://arxiv.org/abs/2606.08275)) defines a history-edit operation but evaluates it on synthetic models only; ReplayRCA ([arXiv:2610.41025](https://arxiv.org/abs/2610.41025)) adds a placebo replay; CausalFlow, REFLECT and DoVer intervene on reasoning, tool or message steps.

## What is open

Findings that need the log, about what self-editing models do to their context. The log is the instrument, and the edit is the unit of analysis: each one is a decision about what matters, written in plain text. Upstream already keeps the command and the reasoning. What the log adds is one record per edit that ties the diff, the command, the reasoning and the position in the run together, keeps the raw and rejected edits, and can be forked and replayed.

Working title: *Every edit is a thought: a commit-level study of models that rewrite their own context.*

## Research questions

**Q1. How often does self-editing launder provenance?**
- Measure on real CLM runs: the share of context words the model wrote that sit in observed-role messages, and the share of tool-delivered words living in model-owned text.
- At commit `4831982`, any accepted edit turns tool messages into user messages and turns the assistant's tool calls and reasoning into plain text (upstream issue #11). After the first edit a tool result and a user instruction look the same. Measure how much of the context that affects, and whether behaviour changes.
- This behaviour is under a pending fix: upstream pull request #13 (open) keeps roles, tool calls and call ids on messages an edit does not touch. Results must name the commit, and the comparison before and after that fix is itself a Q1 experiment.
- Baseline to cite: Compaction Laundering ([arXiv:2610.29869](https://arxiv.org/abs/2610.29869)). State the difference when citing: its attacker is an external forged turn and the compaction is triggered by the harness, whereas CLM edits are authored by the model.

**Q2. Can an injected instruction be traced once the model can rewrite the record?**
- Verbatim case: `first(contains(...))` is a search, not research. It is the control.
- Paraphrased case: bisect by replay. Fork at each candidate commit, run forward, and find the first commit from which runs are hijacked. The nearest published approach to provenance through paraphrase is MemLineage (a signed log plus model-judged derivation edges, for memory entries).
- Closest baselines: Compaction Laundering's provenance check (it reports catching 77% of laundering while demoting 2% of legitimate summary content) and AgentSentry ([arXiv:2602.22724](https://arxiv.org/abs/2602.22724)), which substitutes tool-return content and re-executes.
- Step-level localisers such as DriftNet ([arXiv:2609.10892](https://arxiv.org/abs/2609.10892)) are a weaker comparison: it is evaluated on synthetic data from a single generator and does not discuss tampering. That it needs an intact record is our reading, not its claim. Test whether it degrades on self-edited context.

**Q3. Does letting the model read its history repair what compaction lost?**
- With and without recall (`ctxvc_recall`), on the paper's ContextBench tasks and BrowseComp-Plus.
- No paper we checked isolates model-facing recovery of compacted content. The nearest designs: Liu ([arXiv:2608.16370](https://arxiv.org/abs/2608.16370)) restores dropped state by oracle, not by the model; Git Context Controller and ContextPilot add recovery together with other features in cumulative ablations; ARC sweeps the recall budget but has no arm with recall off; Scroll, ACM and Sculptor have no such arm either. MemGPT compares whole systems (model-paged recall against a lossy summary) and has no arm with recall removed; Cursor reports no number; Governance Decay, Lost in Context Compaction and The Compaction Cliff repair on the harness side. Stateless Language Agents has a shared-checkpoint ablation that swaps a summary for raw reading, which is a useful design template but does not add recovery. The claim is scoped to the papers named in `notes/related_work_verified.md`, section 4.
- Report accuracy, tokens spent on recall, and how often the model uses it unprompted.
- Report the cost: does recall bring back an injection that was deleted? Does text that is restored change behaviour (ARCBench, [arXiv:2611.03223](https://arxiv.org/abs/2611.03223), found a rule being present does not ensure it is followed)?

**Q4. Which edits are load-bearing, and does the model's stated reason predict it?**
- For each model edit: fork at the end of its turn, compare n runs with the edit reverted against n runs left alone.
- Also resample the decision itself (fork before the turn) to see the distribution of edits the model would have made.
- Compare the measured effect with the thought recorded on that commit. This is a faithfulness test that needs no extra prompting.
- Design precedents: ReplayRCA's placebo, which replays the original action through the same mechanism, is the identity-replay baseline; Causal Agent Replay's history-edit operation is the nearest published form of the revert intervention.
- Precedents for comparing a stated reason with its measured effect: Thought Branches (reasoning sentences within one generation) and nachalnik's study (a model's claim about a harness-planted item against an executed ablation). The contribution here is the unit and the source: persistent edits authored by the model, with the reason already on the record.
- Before/after RL on the 9B model: does the efficiency reward change which spans survive?

**Q5 (by-product). Do replay-measured labels make better training data?**
- Fine-tune the 9B model on edits filtered by measured effect, against the paper's success-gated filtering.
- Nearest work: ACM ([arXiv:2607.23809](https://arxiv.org/abs/2607.23809)) resumes rollouts after substituting a context-management action and takes the label from a teacher. ContextPilot ([EMNLP 2026](https://aclanthology.org/2026.emnlp-main.299/)) branches from selected critical context-management actions and computes action-level advantages, with no altered arm. FOCUS ([arXiv:2610.35801](https://arxiv.org/abs/2610.35801)) resamples continuations from compaction states to train a critic. Static or step-level versions of the idea: Context as a Tool (inserted actions, filtered by outcome, not re-run), LongSeeker (teacher-written) and CausalFlow (repair pairs offered for training).

## Known hazards to design around

- **Hand edits are off-distribution**, and removed content tends to be regenerated (Thought Branches, [arXiv:2510.27484](https://arxiv.org/abs/2510.27484)). Always pair "revert" with "resample", and report how often the reverted content comes back.
- **Restored state can differ from live state.** The reporting standard ([arXiv:2611.05650](https://arxiv.org/abs/2611.05650)) found restored runs diverging from live ones until the random-stream position was also restored. That measurement used a fixed non-model policy with a stochastic tool-failure channel, and its authors say the effect on model behaviour is unmeasured. Both of their papers are non-archival workshop papers. Report an identity-replay baseline against the original run.
- **Cache state is not in the text.** Cache Engineering for Agents ([arXiv:2610.28577](https://arxiv.org/abs/2610.28577)) notes that identical token sequences can carry different cache states depending on the operations that produced them. The CLM serving patch (approximate cache reuse) is such a case: a replay from text re-prefills exactly, the live run did not.
- **Forks can repeat side effects.** BrowseComp-Plus uses a fixed corpus, so it is safe. EdgeBench runs code for hours and needs the workspace versioned too.
- **Verbatim copy detection is a floor.** `blame` credits a copied run of six or more words to its source. Paraphrase is attributed to the model.
