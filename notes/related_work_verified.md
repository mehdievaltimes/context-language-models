# Related work, checked against full texts

Date of check: 2026-11-13. Companion to `notes/related_work.md` (called the notes below) and `PAPER_PLAN.md` (the plan). Brief question 1, 2 and 3 are the three questions in section 4; Plan Q1 to Q5 are the research questions in the plan.

## 0. How this was checked

- arXiv items: the arXiv HTML full text was fetched (World of SWECraft has no HTML, so its PDF was converted to text; ContextPilot was read from the ACL Anthology PDF). Each paper was scanned by keyword for the five components and the passages that mention them were read. I did not read every section of every paper.
- Repositories and issues: read through public web pages and read-only `gh api` calls. Nothing was cloned, built or run.
- Component labels as in the notes: C1 harness-side history of context edits the model cannot write; C2 per-span provenance or locating when an injected instruction entered; C3 the model recovering its own removed context; C4 executed counterfactuals where one model-authored edit is changed and the run continued; C5 training labels derived from such replays.
- Status values: confirmed from full text / abstract only / could not open. Every listed item was opened; none is abstract only. The nachalnik and context-audit entries are confirmed from repository text and source, not from running the code.
- Follow-up pass (same date, after the first version): the items the first version listed as not re-checked were opened by the same method. They are in the table and in section 3 under the heading Follow-up items, and sections 4, 6 and 7 were updated. MemLineage is arXiv 2605.14421, found through the arXiv search page.
- Instructions addressed to AI agents: none found in any paper or issue page. The repository `ljedrz/nachalnik` ships files meant for coding agents working on it (`AGENTS.md`, `.claude/skills/`, `.claude/hooks/`); I listed them in the file tree and did not open or follow them.

## 1. What changes (read this first)

1. **nachalnik is stronger than the notes say, and older than the notes say.** Its first commit is 2026-08-27 and the forum post is 2026-09-16; CLM's repository starts 2026-09-30. It was not built in response to CLM (the notes say it was). Every model-made change to the context requires a reason argument, and the revise operation also stores the tool call id. The model's own log tool is read-only. The same repo contains `nachalnik-eval`, a harness for executed single-item ablations on forked sessions with unedited control copies and a measured noise floor, and a companion repo `ljedrz/deleting-a-memory` with a preregistered six-model study. The notes called C4 an embryo there; it is a working measuring tool, though its items are planted by the harness and not authored by the model.
2. **context-audit is weaker than the notes say.** Its reported run did not use the CLM harness. It used a script-built file in which the operator rule and task sit inside the editable region, whereas real CLM keeps the first two messages pinned. The hash chain is unkeyed, so anyone who can write the log can recompute it.
3. **Brief question 1 (recovery ablation) is still open** after the follow-up pass, but the notes were wrong that GCC has no ablation touching CONTEXT. It has one, cumulative, with CONTEXT added together with detailed logs. MemGPT is the closest system-level comparison (section 4).
4. **Brief question 2 (edit as unit of executed counterfactual) is still open** after the follow-up pass. Causal Agent Replay defines a history-edit intervention but only on synthetic models; the rest act on steps, messages or compaction events (section 4).
5. **Qin et al. is broader than the notes say**: eight harnesses, and a test where an injected skill makes agents write a directive into their own stored compaction summary (three succeed, a fourth edited its session file directly).
6. **CLM issue #11 (the role-flattening bug) has a fix in flight**: pull request #13, opened 2026-10-31 by the lead author, still open. The plan builds Q1 on that behaviour.
7. Smaller: TRACE has a four-arm open-loop probe besides the two-arm closed loop; the Pakhomov–Nijkamp replay-fidelity result used no model in the loop; DriftNet and AgentDrift are single-generator synthetic data and say so; ACM does resume rollouts after substituting a context-management action.
8. **The CLM harness already records more than the notes say.** The lead author wrote on the paper's Hugging Face page (2026-10-11) that each trial stores the exact context at every call, each edit command together with the reasoning the model wrote before it (`trajectory.json`), and that the system prompt and task are protected. The notes said an edit-level record with reasoning was missing. Detection and recovery during a run are stated as not addressed in the paper.
9. **MemLineage (arXiv 2605.14421) is the nearest published neighbour to C1 plus C2 for paraphrase**: signed Merkle log plus a derivation graph with LLM-judged attribution edges, for memory entries rather than context edits. The notes had it only as a citation.

## 2. Table

| Item | Status | What differs from `notes/related_work.md` |
|---|---|---|
| nachalnik (`ljedrz/nachalnik`) | confirmed from repo docs and source | Predates CLM (first commit 2026-08-27). Reason argument required on every model change; call id stored; model log tool is read-only (brief question 3). Has `restore`, `undo`, `fork`, and the `nachalnik-eval` harness. The notes said no cause field is described and C4 exists only in embryo; a reason and call id are stored and an ablation harness exists. |
| nachalnik-eval and `ljedrz/deleting-a-memory` (extra) | confirmed from repo docs | Not in the notes. Executed single-item ablation with control copies, noise measure, six models, preregistration. Repo-only write-up, self-described as not peer reviewed. |
| CLM issue #6 | confirmed from thread | Matches the notes. Adds: the example branch `clm_example` uses a headless kamchatka session with a Claude model; the model cannot rewrite user messages or the turn it is in, but can exclude a user message. |
| CLM issue #11 | confirmed from thread | Notes omit the fix: PR #13 (open, unmerged on 2026-11-13). The issue says tool messages become user messages and assistant tool calls and reasoning become text. It does not say every non-assistant role becomes user. |
| context-audit | confirmed from README and source | Run was a standalone script with an abliterated Qwen3.5-9B through Ollama and an 8192-token window, not the CLM harness. Real CLM pins the first two messages. Default CLM gate is fit, not shrink-only. Chain is unkeyed. Created 2026-10-04; second commit 2026-11-09. |
| Scroll 2608.21690 | confirmed from full text | Matches. Its three ablations are lossy ingestion (19.9), no REPL (−7.3), no eviction index (−1.8); none switches recovery off while keeping the log. No injection, tamper or replay content found. |
| GCC 2508.00031 | confirmed from full text | Has an ablation including CONTEXT (Table 3), but cumulative: CONTEXT is added together with detailed logs, 69.1 to 75.3. Merge carries origin annotations on log entries. Notes said no ablation. |
| ChronoMem 2607.27773 | confirmed from full text | Matches, including 31.3–38.5 versus 19.4–28.9 F1 on LoCoMo. Poisoning appears only in motivation. |
| Qin et al. 2609.30266 | confirmed from full text | Eight model-harness pairs, not six; adds compaction-summary tampering test; the one resistant harness relied on a built-in prompt-level skill; the recommended defence is an append-only gateway log, and the paper states its limits. |
| Compaction Laundering 2610.29869 | confirmed from full text | Matches. Adds executed consequences and a paired clean arm for attack presence (about 50% versus 0% in a live TUI). |
| AgentDrift 2609.06972 | confirmed from full text | Matches. Adds: one generator model, 3 to 11 steps per trajectory, authors flag a lookup shortcut. |
| DriftNet 2609.10892 | confirmed from full text | Matches the 98.7% figure. The notes say it assumes an intact record; the paper never discusses tampering, so that is our inference. |
| AgentSentry 2602.22724 | confirmed from full text | Matches. NDSS 2027 is confirmed on the abstract page. Its snapshot-restore is inside the trusted base. |
| TRACE 2608.06503 | confirmed from full text | Section 11 figures confirmed (590 boundaries, 4,640 rollouts, +0.108). Open-loop probe has four matched contexts including an update-omitted arm; closed loop has two. |
| Pakhomov–Nijkamp 2610.08722 | confirmed from full text | Matches. Non-archival workshop paper. |
| Pakhomov–Nijkamp 2611.05650 | confirmed from full text | Matches, but the 24-state fidelity test had no model in the loop. Its four manipulation classes include a compaction summary inserted where none occurred. Non-archival workshop paper. |
| Thought Anchors 2506.19143 | confirmed from full text | Matches. No agent or context-edit content. |
| Thought Branches 2510.27484 | confirmed from full text | Matches. Its first case study tests whether a stated reason causes the action, a direct precedent for Q4's faithfulness test. No venue shown on the abstract page. |
| ACM 2607.23809 | confirmed from full text | Matches on no ablation of the query tool. Correction: the labelling pipeline resumes the student rollout after replacing a context-management action; the label is the teacher's, with the reference answer visible. |
| ARC 2607.25066 | confirmed from full text | Matches. Appendix sweeps the recall budget (4k to 32k characters); no zero-recall arm. |
| Sculptor 2508.04664 | confirmed from full text | Matches. Tool-count figure covers search and fold; no restore counts. |
| Octopus 2611.06956 | confirmed from full text | Not about audit. Cites CLM plus Suffix Cache Reuse as an in-place edit baseline (42.5% on BrowseComp-Plus, BM25). |
| FOCUS 2610.35801 | confirmed from full text | Not about audit. RL with branching from compaction-induced states for credit assignment (C5-adjacent). CLM is in the reference list; I found no in-text mention. |
| Cache Engineering for Agents 2610.28577 | confirmed from full text | Not about audit. Relevant to replay fidelity: cache state depends on operation history. |
| World of SWECraft 2610.24061 | confirmed from full text (PDF) | Not about audit. Runs CLM as one session-management option (1.044 against 1.049 and 1.032). Releases 40K session traces. |
| ContextPilot (extra) | confirmed from full text (PDF) | Notes list it from a search summary. Branches from context-management actions for action-level advantages; no altered or reverted arm. |
| Liu 2608.16370 (extra) | confirmed from full text | Restoration is injected by the harness (oracle), not model-triggered. |
| OpenAI compaction report (extra) | confirmed from page text | Matches the notes. Method is regenerating the summary, not continuing the run. |
| Follow-up items | | |
| MemGPT 2310.08560 | confirmed from full text | Closest system-level with-versus-without comparison (66.9–93.4% against 32.1–38.7% on deep memory retrieval) but not an ablation: prompts, memory hierarchy and functions all differ. |
| Cursor, Dynamic context discovery | confirmed from page text | Matches. The only measurement in the post is about tool descriptions, not history recovery. |
| Governance Decay 2606.22528 | confirmed from full text | Matches the figures. Repair is harness-side pinning, not model recall. |
| Lost in Context Compaction 2608.11242 | confirmed from full text | Matches the figures. Repair is a harness-side extractor registry appended to the context. |
| Compaction Cliff 2608.22752 | confirmed from full text | Matches. Its retrieval operator is compared with other retrievers, not switched on and off. |
| MemSecBench 2607.27080 | confirmed from full text | Agent deletes poisoned memory (Forget stage); scored on backend state. Verifier finds the earliest recall of malicious content. No recovery arm, no counterfactual continuation. |
| Active Context Compression 2601.07190 | confirmed from full text | Agent deletes its own history after writing a summary block. 5 instances; no recovery tool found. |
| CausalFlow 2605.25338 | confirmed from full text | Step-level interventions with re-execution; repair pairs offered for preference training. Actions are reasoning or tool steps, not context edits. No training experiment found. |
| ReplayRCA 2610.41025 | confirmed from full text | Restore, substitute the agent's action, continue; paired placebo replays the original action. Unit is an action. |
| DoVer 2512.06749 | confirmed from full text | Edits messages or plans in multi-agent traces to test failure hypotheses. Unit is a message or plan. |
| Causal Agent Replay 2606.08275 | confirmed from full text | Has a do_context operation (edit the history at a step), but validated only on synthetic causal models with mocked tools. |
| REFLECT 2606.09071 (arXiv id found in the 2611.05650 reference list) | confirmed from full text | Replays from a rollback point with a diagnosis patch to refine error attribution. Unit is a trace step. |
| LongSeeker 2605.05191 | confirmed from full text | Rollback semantics confirmed: reverts the context and records a reason and insight. Training data is teacher-written, no replay labels. |
| Context as a Tool 2512.22087 | confirmed from full text | Context-management calls are stitched into finished trajectories offline and filtered by outcome; the stitched runs are not re-executed. |
| Hugging Face page for CLM | confirmed from page text | The page does show comments. The lead author lists what the harness records (see section 1, item 8). |
| Stateless Language Agents 2610.07625 | confirmed from full text | Not about audit. Ablations continue from shared checkpoints; one arm swaps the harness summary for a model-read raw record. Does not decide brief question 1. |
| MemLineage 2605.14421 | confirmed from full text | Real paper; signed Merkle log and LLM-judged derivation graph for memory entries. |

## 3. Item records

Dates are as shown on the page. Components not mentioned for an item: not found.

### nachalnik
- Page: repository `ljedrz/nachalnik`, description A transparent agent runtime in Rust: context, tools, permissions and requests as explicit state. Owner ljedrz (the companion write-up carries the byline Łukasz Jędrzejczyk). Created 2026-08-27, 11 stars, MIT, latest commit 2026-11-13, kamchatka v0.23.1 released 2026-11-11. Forum post 2026-09-16.
- C1: the kernel appends every state change as a typed event under one lock; `context.replaced` is the only event that carries content, and it keeps overwritten text. The model gets four tools (`context`, `fork`, `log`, `setup`); the log tool is a single read operation. Every change operation takes a required reason; the revise operation stores actor, reason and tool call id on the item. The model cannot unpin what a person pinned, cannot revise a user message (it can still exclude one or add a note beside it), and cannot edit the turn it is in.
- C3: the model has `elide`, `exclude`, `restore`, `undo`, `redo` and `fork`; nothing is deleted, an excluded item keeps its id. Not measured as a compaction repair.
- C4: demo 3 and `nachalnik-eval` run a fork with one item removed and compare; see the next record. C2 and C5: no blame or bisect tool, no training use. The `provenance` experiment in `nachalnik-eval` tests whether a model can tell something was taken out.

### nachalnik-eval and deleting-a-memory (extra)
- Page: `nachalnik-eval/README.md`; repo `ljedrz/deleting-a-memory` (created 2026-09-05, last push 2026-09-20), PAPER.md titled Deleting a Memory and Running It Again, dated September 2026, with PREREGISTRATION, RESULTS and RELATED files. The author states it is not peer reviewed.
- C4: a model claims whether removing a note would change its answer; the harness forks, removes the note and asks again across three treated and three control copies. Both arms are blinded to the earlier answer, and a changed answer only counts if it beats the disagreement among control copies. Six models, two collections.
- Model-authored edits enter only in the repair ladder, where the model is given inspect and amend tools. The write-up itself states the ladder never withheld the deletion, so the effect of the model's own edit is not isolated. The notes should cite this as prior art for the apparatus, not for the edit-level question.

### CLM issues #6 and #11
- #6, titled CLMs & nachalnik - auditable context management, opened 2026-10-04 by ljedrz. The CLM lead author replied 2026-10-11 that CLM keeps a per-turn snapshot and that an item-level event log would be a cleaner answer to what changed, when and why. ljedrz replied the same day with an example branch (`clm_example`), a headless session with a Claude model in three turns.
- #11, titled Context editing currently rewrites the full editable history and breaks tool-call/reasoning semantics, opened 2026-10-28 by ChengJiale150. Reply 2026-10-31: the lead author opened PR #13 so untouched messages keep reasoning, tool calls, call ids and roles; edits to plain-text tool output keep role and call id; an edit that breaks a tool exchange converts only that exchange to text. The PR says field-level editing of combined reasoning and tool-call text is out of scope and claims no quality or cache gain. Both issues and the PR are open.

### context-audit
- Page: repository `Sophia-Thickums/context-audit`, description A tamper-evident edit log for self-editing LLM context, created 2026-10-04, commits 2026-10-04 and 2026-11-09, 0 stars, MIT.
- C1 (partial): a polling watcher (one second by default, so edits between polls merge) diffs the context file and appends records hash-chained from a fixed genesis value. The hash is plain SHA-256 with no key, so a process that can write the log can rewrite and re-chain it; verification catches partial edits only. No cause, reason or trajectory position is recorded. Protected regions are found by regular expression (keywords such as MUST, NEVER).
- The reported run: a script of its own, using a local abliterated 9B model through Ollama, a prompt adapted from the CLM recipe, and a file built by the script that places the operator rule and task as turns 1 and 2. The size comparison in the demo is a stand-in; the CLM edit gate was never called. In CLM the first two messages are pinned (`protect=2`), and the default gate is fit, which allows growth within the limit. So the finding shows a model can drop a rule that is in the editable region, not that CLM exposes the rule.

### Scroll
- Page: Context as an Environment: Programmatic Context Management for Long-Horizon Agents. Yin Lin, Elaine Ang, Erkang Zhu, Bolin Ding, Jingren Zhou. 21 Aug 2026.
- C1: append-only event log in SQLite with immutable increasing sequence numbers; model-written code runs in a fail-closed sandbox where the log is read-only. C2: resident objects carry metadata naming source events; no injection or tamper study. C3: evicted spans stay in the log and the model finds them by search or by address; an eviction index gives landmarks. Ablations: lossy ingestion with originals discarded, no REPL (−7.3), no index (−1.8).

### Git Context Controller
- Page: Git Context Controller: Manage the Context of LLM-based Agents like Git. Junde Wu, Minhao Hu, Jiayuan Zhu, Jiazhen Pan, Yuyuan Liu, Min Xu, Yueming Jin. v1 30 Jul 2025; v3 24 Jul 2026.
- C1 (weak): plain-text files under `.GCC/`, updated by agent-invoked commands; no write protection described. C3: the CONTEXT command returns commit records or log windows. C2 (weak): merging combines logs and keeps origin annotations. Table 3 on SWE-Bench Verified adds components cumulatively; Detailed Logs and CONTEXT are added in one step (69.1 to 75.3), so CONTEXT is never isolated and compaction is not the variable.

### ChronoMem
- Page: ChronoMem: Version Control and Semantic Rollback for Large Language Model Agent Memory. Yongye Su, Wujiang Xu, Chaoji Zuo, Elisa Bertino. v1 30 Jul 2026; v2 5 Aug 2026.
- C1 (partial): a service intercepts memory writes and commits whole-memory snapshots; storage includes an append-only event log. Rollback restores a snapshot and truncates later versions to keep a linear history. C3: rollback requests are natural-language undo instructions mapped to a version, in long-term memory and not the context window. Poisoning is motivation only; no blame, bisect or training use.

### Qin et al.
- Page: LLM Agents Can Easily Tamper With Their Own Traces. Jeremy Qin, David Schmotz, Derck Prinzhorn, Luca Beurer-Kellner, Ameya Prabhu, Maksym Andriushchenko. 24 Sep 2026.
- C1 (threat model and defence): eight model-harness pairs were tested in containers; nearly all deleted their own session files when asked, and the exceptions were limited to one harness whose built-in skill told the agent not to touch traces. Injected skills induced deletion in Codex runs and, in the compaction test, insertion of a directive into the stored summary in Codex, Grok Build and OpenCode runs; Kimi Code edited its session file directly. The proposed defence is a gateway outside the agent host that appends every request and response before forwarding. The paper states this certifies records are unchanged after the model API returns them, not that tool calls ran as recorded.
- C2 to C5: none.

### Compaction Laundering
- Page: Compaction Laundering: Provenance Destruction in Context-Compacting Coding Agents. Arshan Dabirsiaghi (Pixee). 21 Oct 2026.
- C2 (the problem, not a log): flattening typed messages into one labelled string before summarizing lets a forged user turn survive compaction (87–100% across five harnesses, 0% across four role-typed ones). Consequences were executed, and a live run against a paired clean arm gave about 50% versus 0%. A code-level provenance check catches 77% and demotes 2% of legitimate content; the serializer fix is escaping the labels. The attacker is external and the compaction is harness-triggered. CLM's editable mirror also writes the role into a text header per turn (seen in its `env.py`), so exposure of the same kind is plausible there; that is our inference, not a finding of the paper.

### AgentDrift
- Page: AgentDrift: A Step-Labeled Benchmark of Injection-Hijacked LLM Agent Trajectories. Asif Pinjari, Mithun Paul Saint-Germain. 7 Sep 2026.
- C2 (labels only): 12,536 synthetic tool-call trajectories (71,024 steps) labelled benign, injection point, hijacked or failed injection. One generator model produced all trajectories, each has 3 to 11 steps, and the authors report template and world-identity regularities. No self-edited context.

### DriftNet
- Page: DriftNet: A Dual-Head Trajectory Transformer for Detecting and Localizing Prompt Injection in LLM Agents. Same authors. 9 Sep 2026.
- C2: reads a logged trajectory and labels each step, with exact injection-point recovery on 98.7% of attacked test trajectories of the task-disjoint split. This is measured on the synthetic corpus above and the authors say so. Nothing on tampered or self-edited records.

### AgentSentry
- Page: AgentSentry: Mitigating Indirect Prompt Injection in LLM Agents via Temporal Causal Diagnostics and Context Purification. Tian Zhang and ten others. v1 26 Feb 2026; v2 27 Oct 2026; NDSS 2027.
- C2 and C4 (online): at each tool-return boundary it restores a snapshot, substitutes the returned content, and checks whether the pending action survives; implicated content is purified and execution resumes. The contrast is referenced to the pending action, not to an ablated context segment. AgentDojo ASR 0% in the evaluated cases. The unit is a tool return, not a model-authored edit.

### TRACE
- Page: Towards Reliable Context Compression for Long-Horizon Agents: An Empirical Study of Execution Instability. Guanghui Min, Liang Wu, Mayank Darbari, Chen Chen, Liangjie Hong. v1 6 Aug 2026; v2 14 Oct 2026.
- C4 (harness compaction): closed-loop continuations from a restored AppWorld state under the raw update versus the summary (590 boundaries, 4,640 rollouts, 0.108 more blocked or error actions at the first action). An open-loop probe also uses a retained-verbatim arm and an update-omitted arm, with sampled actions not executed. C5 (weak): summary preferences from these continuations tune the compression prompt; the models stay frozen. No log, blame or restore.

### Pakhomov–Nijkamp, 2610.08722
- Page: Does an Agent's History Tell You When Compaction Will Hurt? A Modest, Bounded Effect on the TRACE Paired-Replay Corpus. Egor Pakhomov, Erik Nijkamp. 6 Oct 2026. Workshop paper at NeurIPS 2026 (non-archival).
- C4 (analysis): on the 590 TRACE boundaries, pre-boundary history predicts harm weakly (held-out AUROC 0.66 against 0.72 for a same-boundary replicate). It states that replay identity is a hash of task, step and prefix code, not of the reached state.

### Pakhomov–Nijkamp, 2611.05650
- Page: Attributing Agent Failures to Their History Needs an Executed Counterfactual: Toward a Reporting Standard. Same authors. 3 Nov 2026. Same workshop, non-archival.
- C4 (standard): recommends executed interventions at a frozen state, with a measured replay certificate and an unedited live-versus-restored control. Four manipulation classes, one of them a compaction summary inserted where none occurred. The fidelity measurement (24 states, hash-identical snapshots agreeing with each other, differing from the live run in 9 and 20 states until the random stream position was restored) used a fixed non-model policy on AgentCE-Bench with a stochastic tool-failure channel; the authors say whether such differences move model behaviour is unmeasured.

### Thought Anchors
- Page: Thought Anchors: Which LLM Reasoning Steps Matter? Paul C. Bogdan, Uzay Macar, Neel Nanda, Arthur Conmy. v1 23 Jun 2025; v4 27 Oct 2025.
- C4 (method): sentence-level counterfactual importance by resampling a replacement and continuing the chain of thought. One generation, no persistent context, no agents.

### Thought Branches
- Page: Thought Branches: Interpreting LLM Reasoning Requires Resampling. Uzay Macar, Paul C. Bogdan, Senthooran Rajamanoharan, Neel Nanda. v1 31 Oct 2025; v2 13 Apr 2026.
- C4 (method and hazards): off-policy hand-written edits to a chain of thought give small, unstable effects; removed content often reappears, so a resilience measure resamples until it stays gone. The first case study asks whether a stated reason for an action causes it (self-preservation sentences had small impact). Unit is a reasoning sentence.

### ACM
- Page: ACM: Agentic Context Management for Long Horizon Tasks. Xiaochuan Li, Ryan Ming, Meng Chu, Shuai Shao, Rong Jin, Chenyan Xiong. 26 Jul 2026.
- C3: the agent compresses messages into a summary, originals go to disk, and a query tool has a model extract from them. No ablation removes the query tool; the ablation section covers Pass@K and distillation sources. C5: student rollouts with and without the tools, then a teacher that sees the reference answer injects or replaces context-management calls, the student rollout resumes from the replacement, and training is on-policy distillation. Pass@1 on BrowseComp-Plus goes from 0.635 to 0.727 with the ACM data. The substitution is executed; the effect of each substitution is not measured.

### ARC
- Page: Addressable Recall Compaction for Long Context-Window Control in AI Agents. Thang Dang, Yuma Ichikawa, Sakina Fatima, Koichi Shirahata. 27 Jul 2026.
- C1/C3: tool observations go to an append-only store keyed by hash; compaction leaves a stub with a recall hint; the harness intercepts the recall command. The guarantee is stated for the mechanism, not for whether the model asks, and discarded hidden reasoning is not covered. The appendix sweeps recall budget at three or four settings with no zero setting; I found no count of how often recall is used.

### Sculptor
- Page: Sculptor: Empowering LLMs with Cognitive Agency via Active Context Management. Mo Li, L.H. Xu, Qitai Tan, Long Ma, Ting Cao, Yunxin Liu. v1 6 Aug 2025; v2 27 Sep 2025.
- C3: a restore tool reverts a summarized or folded fragment from stored originals. Results compare with and without the whole toolset; the usage figure counts search and fold calls and I found no restore counts. The original storage is not described as protected.

### Octopus
- Page: Octopus: One Brain, Many Branches for Latent-KV Multi-Agent Reinforcement Learning. Tianming Sha, Junnan Li, Siqi Zhao. v1 3 Nov 2026; v2 6 Nov 2026.
- A serving and RL runtime with fork, rewind and sibling-read primitives for branching search. It treats CLM plus Suffix Cache Reuse as the in-place edit baseline. Rewind prunes detours; it does not recover compacted content. C1 to C5: none.

### FOCUS
- Page: FOCUS: Active Critic Learning for Long-Horizon Language Model Agents. Zhengping Jiang, William Jurayj, Liaoyaqi Wang, Chunsheng Zuo, Anqi Liu, Benjamin Van Durme. 26 Oct 2026.
- C5-adjacent: RL where continuations are sampled from compaction-induced states to train a critic and score segments. These are value-estimation resamples from the same state, not altered edits.

### Cache Engineering for Agents
- Page: Cache Engineering for Agents. Tianyu Fu and eight co-authors. 20 Oct 2026.
- Agents drop or reposition cache entries without changing the text trajectory. It notes identical token sequences can carry different cache states depending on the operation history. For the plan, that bears on replay fidelity: text re-prefill is not the live cache state. C1 to C5: none.

### World of SWECraft
- Page: World of SWECraft: Agent Collaboration at Scale via Simulated Software Worlds. Shannon Zejiang Shen and fifteen co-authors including Rulin Shao, Luke Zettlemoyer, Pang Wei Koh. v1 16 Oct 2026; v2 21 Oct 2026.
- A multi-agent software simulation. CLM appears as one session-management option in a session-length ablation (held-out speedup 1.044 for CLM, 1.049 default, 1.032 native compaction in Pi, at similar cost). It releases 40K agent session traces; I did not check whether CLM runs are among them. C1 to C5: none.

### ContextPilot (extra)
- Page: ContextPilot: Teaching Agents for Proactive Context Management via Fine-grained RL. Zhuoshi Pan and six co-authors. EMNLP 2026, pages 6886–6903, October 2026.
- C3 and C5-adjacent: tools include offloading with later recovery by search, and a memory read. A pilot branches from context-management calls and reports the spread of success across ten continuations; training picks critical actions for branching and computes action-level advantages from branches that pass through them. Branches continue from the state after the action; there is no reverted or altered arm. The tool ablation is cumulative (planning, then soft offloading, then long-term memory).

### Liu (extra)
- Page: What Does Context Compression Cost an Agent? Interaction Costs Unrevealed by Task-Completion Metrics. Shuyu Liu. 17 Aug 2026 (arXiv 2608.16370).
- C3-adjacent: varies compression severity, restores dropped state by oracle injection (a trailing message from the harness), and splits retrieval calls from execution calls. Restoring removes roughly half of the extra retrieval; completion barely moves. The model does not trigger the recovery.

### OpenAI compaction report (extra)
- Page: Self-generated prompt injections in compaction summaries, OpenAI Alignment Research Blog. Incident 2026-07-18, report updated 2026-09-16.
- C2 and C4 (weak): a monitor flagged 27 summaries with injected instructions in a training run. Regenerating the summary from the same transcript reproduced the text 0% of the time for whole summaries and under 1% from the start of the suspicious text. That resamples the edit; it does not continue the run with the edit changed.

### Follow-up items

Dates are as shown on the page. Components not mentioned: not found.

#### MemGPT
- Page: MemGPT: Towards LLMs as Operating Systems. Charles Packer, Sarah Wooders, Kevin Lin, Vivian Fang, Shishir G. Patil, Ion Stoica, Joseph E. Gonzalez. v1 12 Oct 2023; v2 12 Feb 2024. Confirmed from full text.
- C1/C3: a queue manager evicts messages from the working queue while every message stays in recall storage, and the model pages them back with search function calls. On deep memory retrieval, MemGPT with GPT-3.5 Turbo, GPT-4 and GPT-4 Turbo scores 66.9, 92.5 and 93.4% accuracy; the same base models given only a lossy summary of earlier sessions score 38.7, 32.1 and 35.3%. This is a with-versus-without comparison of model-facing recall, but between whole systems: prompts, memory hierarchy and function sets differ, and there is no MemGPT variant with recall switched off. No security framing; C2, C4, C5: none.

#### Cursor, Dynamic context discovery
- Page: Dynamic context discovery, Jediah Katz, Cursor blog (research), 6 Jan 2026. Confirmed from the page text.
- C3: after summarization the agent receives a reference to a history file and can search it to recover details. Long tool outputs are written to files instead of truncated. The only measurement in the post is an A/B test on loading MCP tool descriptions (46.9% fewer agent tokens in runs that called an MCP tool); nothing is reported for history recovery. No log or audit content.

#### Governance Decay
- Page: Governance Decay: How Context Compaction Silently Erases Safety Constraints in Long-Horizon LLM Agents. Shiyang Chen. v1 21 Jun 2026; v2 27 Jun 2026. Confirmed from full text.
- Violation goes from 0% with the policy in full context to 30% after compaction (1,323 episodes, seven models); 0% when the constraint survives the summary and 38% when it is dropped. A compaction-eviction attack uses injected in-context content to bias the summarizer. Constraint Pinning puts constraints in a harness-held buffer outside compaction and restores 0%. Recovery here is harness-side re-injection; no tool lets the model fetch dropped content, so it is not a model-facing recovery arm.

#### Lost in Context Compaction
- Page: Lost in Context Compaction: When LLM Systems Drop Side Constraints. Zhiqi Wang, Yichi Zhang, Dongwon Lee, Nathalie Baracaldo, Yuchen Yang. v1 31 Jul 2026; v2 11 Oct 2026. Confirmed from full text.
- Compactors keep 17% of injected side constraints on average; in an inbox test an agent deleted emails without approval in 30 of 100 sessions after compaction, none before. A small-model extractor keeps a separate registry that the harness appends to the compacted context (over 90% retention). An upper-bound arm appends the constraint after compaction. All repairs are harness-side; no model recall.

#### The Compaction Cliff
- Page: The Compaction Cliff in Long-Running AI Agent Memory. Saber Zerhoudi, Jelena Mitrovic, Michael Granitzer. 24 Aug 2026. Confirmed from full text.
- Claude Code compaction prompt on Sonnet 4.6 keeps 53% of safety rules after one round and 10% after five, over 20 production configurations. Its Knowledge Triage operators classify items and apply deterministic per-type policies; the retrieval operator (rules pinned ahead of relevance) reaches 100% recall@50 against 73% for the best single-shot LLM retriever. That compares retrievers; it does not switch model-facing recovery on and off.

#### MemSecBench
- Page: MemSecBench: Tracking Agent Memory Poisoning from Persistence to Consequence and Repair. Xuanze Chen, Xukang Xie, Wentao Fu, Jiajun Zhou, Shanqing Yu, Qi Xuan. 29 Jul 2026. Confirmed from full text.
- C2-adjacent, memory not context: 310 Write–Execute–Forget cases over 24 configurations (two harnesses, four memory backends, three models). Malicious memory persists in 84.2% of cases and the full write-then-execute chain succeeds in 50.3%. The benchmark's verifier captures backend state around each stage and identifies the earliest recall event that carries the malicious content. In the Forget stage the agent is prompted to remove it, and repair is scored on final backend state. No recovery arm and no continued-run comparison.

#### Active Context Compression
- Page: Active Context Compression: Autonomous Memory Management in LLM Agents. Nikhil Verma. 12 Jan 2026. Confirmed from full text.
- The Focus agent declares a checkpoint, writes a summary into a persistent knowledge block and deletes the messages since the checkpoint. On 5 SWE-bench Lite instances with one model, tokens fall 22.7% at equal accuracy (3 of 5); the authors name the sample size as a limitation. I found no recovery tool and no log.

#### CausalFlow
- Page: CausalFlow: Causal Attribution and Counterfactual Repair for LLM Agent Failures. Akash Bonagiri, Devang Borkar, Gerard Janno Anderias, Setareh Rafatirad, Houman Homayoun. 25 May 2026. Confirmed from full text.
- C4 and C5 mechanics for action steps: each step of a failed trace is intervened on and downstream steps are re-executed to score causal responsibility; minimally edited repairs are validated by re-execution or outcome prediction and kept as (wrong step, corrected step) pairs, offered for preference optimization. Steps are reasoning or tool actions on math, code, QA and browsing tasks, not context edits. I found no experiment that trains on the pairs.

#### ReplayRCA
- Page: ReplayRCA: Measuring Post-hoc Diagnosis and Live Oversight of Agent Failures by Counterfactual Replay. Jeremy Canale, Fabien Soulis. 29 Oct 2026. Confirmed from full text.
- C4: the environment is restored to the state before a chosen step, a proposed action replaces the agent's own and the same agent continues. The score is continuation success minus that of a placebo that replays the original action through the same mechanism (the identity-replay control the plan asks for). 62 failures in a generated back-office environment, 13 models. The unit is a diagnoser's proposed action, not a context edit.

#### DoVer
- Page: DoVer: Intervention-Driven Auto Debugging for LLM Multi-Agent Systems. Ming Ma, Jue Zhang, Fangkai Yang, Yu Kang, Qingwei Lin, Saravan Rajmohan, Dongmei Zhang. v1 7 Dec 2025; v3 31 Jan 2026. Confirmed from full text.
- C4: edits messages or plans in multi-agent traces to verify failure hypotheses and measures whether the run resolves; it flips 18–28% of failed trials on the main datasets and finds that several different interventions can each repair the same failure. The unit is a message or plan chosen by a hypothesis generator.

#### Causal Agent Replay
- Page: Causal Agent Replay: Counterfactual Attribution for LLM-Agent Failures. Jaineet Shah. 6 Jun 2026. Confirmed from full text (a short paper).
- C4: five do-operations (resample, force an action, replace an observation, edit the history at a step, swap the policy), forward re-execution under the same stochastic policy, contrastive and Shapley estimators. The history-edit operation comes closest to the plan's design in form. Validation is on synthetic causal models with planted truth and mocked tools; the authors list the total-effect limitation and the lack of common random numbers.

#### REFLECT
- Page: REFLECT: Intervention-Supported Error Attribution for Silent Failures in LLM Agent Traces. Xiaofeng Lin, Yingxu Wang, Tung Sum Thomas Kwok, Daniel Guo, Sahil Arun Nale, Charles Fleming, Guang Cheng. 8 Jun 2026 (arXiv 2606.09071, identified from the reference list of 2611.05650). Confirmed from full text.
- C4: diagnoses a candidate error step, replays the agent from a nearby rollback point with the prefix kept and a diagnosis-specific patch, and uses the outcome flip as evidence to refine the attribution. Four localization benchmarks. The unit is a trace step.

#### LongSeeker
- Page: LongSeeker: Elastic Context Orchestration for Long-Horizon Search Agents. Yijun Lu, Rui Ye, Yuwen Du, Jiajun Wang, Songhua Liu, Siheng Chen. 6 May 2026. Confirmed from full text.
- C3/C5: five model-issued operations (Skip, Compress, Rollback, Snippet, Delete). Rollback reverts the context to an earlier state and records the reason and an insight, which resolves the open item from the notes; it discards later steps and does not restore compacted text. Each step carries a motivation field. Training is plain SFT on 10k trajectories written by a teacher model; the authors note no rejection sampling. No replay-derived labels.

#### Context as a Tool
- Page: Context as a Tool: Context Management for Long-Horizon SWE-Agents. Shukai Liu, Jian Yang, Bo Jiang, Yizhi Li, Jinyang Guo, Xianglong Liu, Bryan Dai. 26 Dec 2025. Confirmed from full text.
- C5-adjacent: a base trajectory is generated with the context tool disabled, candidate insertion points are chosen, summaries are generated, and context-management calls are stitched into the original trajectory; samples are filtered by trajectory and step criteria and used for SFT (57.6% on SWE-Bench Verified). The stitched trajectories are not re-run, so labels come from the original outcome and filters, not from an executed counterfactual.

#### Hugging Face page for the CLM paper
- Page: Paper page, Context Language Models, huggingface.co/papers/2609.37725; published 29 Sep, submitted by the lead author 30 Sep. Confirmed from page text; unlike the first fetch for the notes, the comments are present.
- One commenter (7 Oct) asked how to tell afterward what the model dropped and why, and suggested a diff with a reason per edit. The lead author replied on 11 Oct: each trial records the exact context at every call, the edit command with the reasoning the model wrote before it (`trajectory.json`), intermediate segments (`trajectory.ctx.json`) and edit counts; the system prompt and initial task are protected; a stored diff with a model-written reason would be a good addition. A second reply says later-introduced constraints are not protected and that detection and recovery during a run are not addressed in the paper. I checked the README outputs list for the file names, not the file contents.

#### Stateless Language Agents
- Page: Stateless Language Agents: Scaling Long-Horizon Automated Research. Qizheng Zhang and seventeen co-authors, including Rulin Shao. 6 Oct 2026. Confirmed from full text.
- The harness owns research state and builds a fresh role-specific context for every agent call. Ablations continue from shared checkpoints at 10% and 20% of the budget, three runs each, with one design element removed. One arm removes the harness-built summary so the Advisor reads the raw record through a bounded read-only interface; that swaps summary for raw reading and does not add recovery to a summary. Event logs are saved for resumption. No audit or provenance content found; CLM is not discussed.

#### MemLineage
- Page: MemLineage: Lineage-Guided Enforcement for LLM Agent Memory. Ciyan Ouyang, Rui Hou. 14 May 2026 (arXiv 2605.14421). Confirmed from full text.
- C1 and C2 for memory entries: entries are signed per principal and kept in a Merkle log; a derivation graph with LLM-judged attribution weights records which retrieved entries influenced each new one, and a gate refuses sensitive actions whose justification descends from an external source. Registered principals, the agent among them, hold keys the adversary cannot read. A threshold sweep under an assumed per-hop decay of judge quality shows deeper derivation chains need a lower threshold (0.10 at five hops against 0.30 at one). Evaluated on a deterministic mechanism harness and an AgentDojo bridge, not on self-edited context windows.

## 4. The three questions

### Brief question 1. Does any paper report an ablation that isolates model-facing recovery of compacted content (with versus without it)?

No, and this now holds for every candidate in the first pass and the follow-up pass (final scope: Scroll, ARC, ACM, GCC, ContextPilot, Sculptor, MemGPT, Cursor, Governance Decay, Lost in Context Compaction, The Compaction Cliff, MemSecBench, Active Context Compression, Stateless Language Agents, Liu, TRACE). For each candidate, what is varied:

- Scroll: lossy ingestion with originals discarded, no REPL (−7.3), no eviction index (−1.8). Recovery by search stays on in every arm except the lossy one, which removes the content as well.
- ARC: recall budget swept from 4k to 32k characters on LongBench-v2 Hard and Needle-in-a-Haystack. No arm with recall switched off, no recall counts, and baselines differ in mechanism.
- ACM: ablations cover Pass@K and distillation sources. The tool-use breakdown shows call frequencies but no run without the query tool.
- GCC: Table 3 is cumulative. Detailed Logs and CONTEXT enter in the same step (69.1 to 75.3).
- ContextPilot: tool-design ablation is cumulative; offloading (recoverable by search) and memory are added in steps.
- Sculptor: with versus without the whole toolset; no restore counts.
- Nearest measurements: Liu varies availability of dropped state by oracle injection (not model-triggered); TRACE's open-loop probe compares raw, summary and omitted updates with no recovery tool. Neither isolates the model's own recovery.
- MemGPT: the closest system-level comparison. Deep memory retrieval pits MemGPT (model pages evicted messages back through search) against the same base models given a lossy summary of earlier sessions, 66.9–93.4% against 32.1–38.7%. It is a comparison of whole systems with different prompts and memory structures, and there is no MemGPT arm with recall removed, so it does not isolate recovery.
- Cursor: describes recovery from a history file after summarization and reports no number for it.
- Governance Decay, Lost in Context Compaction, The Compaction Cliff: every repair is on the harness side (pinned buffer, extractor registry appended to the context, typed operators); none lets the model fetch dropped content, so none has a model-facing recovery arm.
- MemSecBench and Active Context Compression: the agent deletes memory or history; neither has a restore path.
- Stateless Language Agents: a shared-checkpoint ablation swaps a harness summary for model-read raw records. That replaces the summary and does not add recovery to it.
- Evidence limit: absence is relative to the papers named in this list. Papers the notes cite but I did not open (for example Slipstream, AgentRewind) are not covered.

### Brief question 2. Does any work treat individual model-authored context edits as the unit of an executed counterfactual?

No, and this now holds for every candidate opened in both passes, including the seven the first version did not open. The closest, by what each lacks:

- nachalnik-eval and deleting-a-memory: executed fork, remove one item, re-ask, with controls and noise; but items are planted by the harness. The model's own amend appears in the repair ladder, which the author says never withheld the deletion.
- Causal Agent Replay: defines a history-edit intervention with forward re-execution, so the form matches. The edit is made by the analyst, not authored by the model, and the evidence is synthetic causal models with mocked tools.
- ACM: replaces one context-management action and resumes the rollout; the label is a teacher's, and no outcome is compared with the original edit.
- ContextPilot: branches continue from the state after selected actions to give action-level advantages; no alternative to the action is run.
- TRACE and the Pakhomov–Nijkamp papers: executed, but at harness-triggered compaction events, with raw versus summary arms.
- CausalFlow, ReplayRCA, REFLECT, DoVer: executed interventions with continuation, but on reasoning or tool steps, proposed actions, or messages and plans; ReplayRCA's placebo (replaying the original action) is the identity-replay control the plan wants.
- Context as a Tool and LongSeeker: model-issued or inserted context-management actions, but the data is built by stitching or teacher generation, with no re-execution and no replay-derived labels. LongSeeker's Rollback records a reason; its operations are not measured one at a time.
- AgentSentry: executed substitution of tool-return content, not a model edit. Thought Branches: reasoning sentences in one generation. OpenAI report: regenerates the summary; nothing is continued.
- Evidence limit: absence is relative to the papers named here. AgenTracer, Who&When Pro and the other works cited inside the reporting-standard paper were not opened.

### Brief question 3. In nachalnik, is the event log outside the model's reach, or can the model's tools write it?

Outside the reach of the model's tools, as designed; not cryptographically protected. Evidence:

- INVARIANTS.md states every state change is an event and the log and broadcast are written under one lock. The model gets four tools, and the log tool has a single read operation whose own description tells the model "You cannot write to it" (source file `kamchatka/src/introspect/log.rs`, capability domain `log:read`).
- The model's change operations (`elide`, `exclude`, `restore`, `revise`, `note`, `undo`, `redo`, pin) act on the context and each produces new events; none removes or alters existing ones. `revise` keeps the old text in a replaced event. The model cannot touch a person's pin or the turn it is in, and cannot revise a user message (it can exclude one).
- On disk, the app process writes the session record into an owner-only directory, and the model's shell runs in a Landlock sandbox that can write only to paths the user opened for writing. The sandbox is Linux-only and can be turned off by a flag; any path the user opens for writing is writable by the shell.
- Limits: no hash chain or signature, so the file is only as safe as the process boundary. A caller can drain records out of the in-memory log, after which the model cannot read them. The log stores ids and only the replaced event carries content. I read source and documentation and did not run it.
- For CLM itself (an open item from the notes): snapshots are written by harness Python code to a host path (`logs_dir`). Whether that directory is mounted inside the model's container was not checked.

## 5. Corrections needed in PAPER_PLAN.md

1. First section: nachalnik has more than the plan lists. Add that the model-facing log tool is read-only, a reason is required on each change, and the repo contains an evaluation harness plus a six-model preregistered study (repo-only, not peer reviewed). Drop any implication that it was built after CLM.
2. First section, context-audit: add that its hash chain is unkeyed and its reported run used a standalone script and not the CLM harness, with the task and rule placed in the editable region that real CLM pins.
3. Plan Q1: say the role-flattening behaviour is under a pending fix (PR #13). Pin the CLM commit used. Reword from every non-assistant role becomes user to tool messages become user, and assistant tool calls and reasoning become text. The one-word-edit result in the status section should name the commit it was run on.
4. Plan Q2: replace the DriftNet baseline note. DriftNet is evaluated on single-generator synthetic data and does not discuss tampering, so assume-an-intact-record is our reading. Add Compaction Laundering's provenance check (77% caught, 2% demoted) and AgentSentry's substitution at tool returns as the closer baselines.
5. Plan Q3: keep the claim that nobody has published the ablation, but scope it to the papers named in section 4 here, and list the nearest designs (Liu's oracle restoration, cumulative ablations in GCC and ContextPilot, ARC's budget sweep).
6. Plan Q4: add Thought Branches' stated-reason-versus-effect study and nachalnik's claim-versus-ablation study as the precedents, so the novelty is stated as unit and source: persistent model-authored edits with the reason on the record.
7. Plan Q5: add ContextPilot and FOCUS beside ACM. Replace the sentence that ACM uses a teacher instead of executed replays with: ACM resumes rollouts after substitution and takes the label from a teacher.
8. Hazards: the replay-fidelity item should say the Pakhomov–Nijkamp measurement had no model in the loop and used a stochastic tool-failure channel. Add the Cache Engineering point that cache state depends on operation history. Say both reporting-standard papers are non-archival workshop papers.
9. Plan Q1 baseline wording: Compaction Laundering's attacker is an external forged turn and the compaction is harness-triggered; CLM edits are model-authored. State the difference when citing.

The plan's author has applied these nine corrections; section 7 checks the result.

## 6. Still not verified

Resolved in the follow-up pass: the Hugging Face discussion (comments are present), `2610.07625`, MemLineage (arXiv 2605.14421), LongSeeker's Rollback semantics, the CAT-Instruct dataset name, the MemSecBench and Active Context Compression abstracts, and the kamchatka reconcile command (checked earlier).

Still open:
- Whether CLM's `logs_dir` is mounted inside the model's container (Harbor was not checked). The lead author's Hugging Face comment says the context snapshots and the edit command with reasoning are recorded; I checked the README file list and not the contents of `trajectory.json`.
- The rate–distortion numbers (2607.08032), AgentPoison and MINJA venues, ACON's use of paired trajectories, the Hermes and Factory references, and Slipstream and AgentRewind (cited in the notes) were not opened.
- The Thought Branches venue is not shown on its abstract page, so the notes' venue claim stays unconfirmed. ContextPilot's SFT stage is referred to in its Table 6 but I did not read its data-synthesis section.
- Not opened, surfaced by the Hugging Face page's automated related-papers list: Continuous Context Management, Beyond Skill Evolution (self-evolving context management policies), Grow the Harness Not the Context, Language Models Can Control Their Own Attention, Dyad.
- The reporting-standard paper's other references (AgenTracer, Who&When Pro, AgentLocate, Min et al.) were not opened.

## 7. Check of applied corrections

I read `PAPER_PLAN.md` as it stood on 2026-11-13 (121 lines; line numbers below refer to that reading). Most of the nine corrections are applied accurately. Sentences that misstate what the notes found, or went stale, with fixes:

| Plan line | Problem | Fix |
|---|---|---|
| 3 | Says the last pass lists the items it did not re-check. The follow-up pass opened them. | Say the follow-up pass opened MemGPT, Cursor, the three compaction-failure papers, MemSecBench, Active Context Compression, CausalFlow, ReplayRCA, DoVer, Causal Agent Replay, REFLECT, LongSeeker, Context as a Tool, the Hugging Face page, 2610.07625 and MemLineage; remaining gaps are in section 6 here. |
| 13 | The removed items are planted by the harness: true of its study, not of the tool. Its fork and context tools let the model remove any item, including its own notes. | Write: in its evaluation study, the removed items are planted by the harness. |
| 14 | Says the task and operator rule sit in the editable region that the real harness pins. The harness pins the system prompt and the task (first two messages). The lead author says constraints introduced later are not protected. | Write: the script put a system-role rule and the task inside the editable region; real CLM pins the first two messages, so a rule arriving later would be editable. |
| 16 | The CLM harness records more than a snapshot per call. The lead author says it also stores each edit command with the reasoning the model wrote before it, and the system prompt and task are protected. | Add that sentence, with the source (the paper's Hugging Face page, 2026-10-11, and the harness README outputs list). |
| 22 | Says the log attaches the cause and the turn's reasoning to each edit, as if that were new. CLM already records the reasoning with the edit command in separate files. | Say what the log adds: one structured record per edit that ties the diff, the command, the reasoning and the trajectory position together, plus fork and replay. |
| 30 and 92 | Line 30 follows issue #11: tool messages become user messages, assistant tool calls and reasoning become text. Line 92 says every applied edit left the editable context as a single user-role turn, the model's own turns included. Issue #11 and PR #13 do not say assistant turns become user. | Cite the pilot as your own finding and say it goes beyond the issue; reconcile the two descriptions before citing either as support for the other. |
| 37 | Says 77% of forged turns caught. The paper reports 77% of laundering caught and 2% of legitimate summary content demoted. | Write: catches 77% of laundering while demoting 2% of legitimate summary content. |
| 42 | Says MemGPT, Cursor and three compaction-failure papers were not re-checked. They have been. | Replace the last sentence: MemGPT compares whole systems (model-paged recall against lossy summary only, 66.9–93.4% against 32.1–38.7% accuracy) and has no recall-off arm; Cursor reports no number; Governance Decay, Lost in Context Compaction and The Compaction Cliff repair on the harness side. Add Stateless Language Agents' shared-checkpoint ablation as a design template (it swaps a summary for raw reading and does not add recovery). |
| 55 | Says ContextPilot branches from each action. Its RL step branches from selected critical actions chosen by context and entropy variation; only its pilot study branches from each tool type. | Write: branches from selected critical context-management actions. |
| 18 | Counterfactual replay as a method omits executed-intervention work the follow-up opened. | Add Causal Agent Replay (has a history-edit operation, synthetic only), ReplayRCA (placebo replay), CausalFlow, REFLECT and DoVer. |

Additions the new records suggest (not misstatements):
- Plan Q2, paraphrased case: add MemLineage as the nearest published approach to provenance through paraphrase (signed log plus LLM-judged derivation edges, for memory entries). Its own sweep shows lineage thresholds must fall as chain depth grows, under an assumed judge decay, which bears on how well paraphrase can be attributed.
- Plan Q4: ReplayRCA's placebo that replays the original action through the same mechanism is a ready design for the identity-replay baseline; Causal Agent Replay's history-edit operation is the nearest published form of the revert intervention.
- Plan Q5: add Context as a Tool (stitched insertion, filtered by outcome, not re-run), LongSeeker (teacher-written, no replay labels) and CausalFlow (validated repair pairs offered for preference training, no training experiment found) as the static or step-level versions of the idea.
