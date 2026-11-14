# Context Language Models (Shao et al., arXiv:2609.37725v1, 29 Sep 2026) — working notes

Notes written 2026-11-13 for the harness-side version-control layer.

## Sources and conventions

- **Paper read in full**: arXiv HTML v1 (`https://arxiv.org/html/2609.37725v1`), sections 1–6 and Appendices A–G. Cross-checked against the PDF (27 pages) and the arXiv TeX source bundle (`https://arxiv.org/src/2609.37725v1`: `paper.tex`, `appendix_clean.tex`, `figures/clm_examples.tex`). The TeX contains no commented-out or extra material beyond what renders.
- **Authors / affiliations**: Rulin Shao, Junjie Oscar Yin, Luke Zettlemoyer (UW + Meta Superintelligence Labs); Yuetai Li, Minheng Wang, Hamish Ivison, Radha Poovendran, Teng Xiao, Pang Wei Koh (UW); Mike Lewis, Wen-tau Yih (Meta); Shannon Zejiang Shen (MIT); Nathan Lambert (Trillium Labs). Code link in the paper: `https://github.com/facebookresearch/context-language-models`.
- **Source tags used below**
  - **[P]** stated in the paper's text or tables.
  - **[F-label]** number printed as a text label inside a figure (I extracted it from the vector figure PDFs in the source bundle, so the digits are exact, but it appears nowhere in the body text).
  - **[F-read]** value I read off a plot by eye. Treat as **unverified / approximate**.
  - **[C]** NOT in the paper. From the released code the paper links: `facebookresearch/context-language-models`, branch `main` at commit `4831982` (committed 2026-10-14). I read the source; I did not run it. Files read: `clm/clm_harness/README.md`, `clm_agent/harness.py`, `clm_agent/prompts.yaml`, `context_env/{env,edit_gate,paths,types}.py`, `context_utils/context_string.py`, `utils/{budget,tokens,provenance}.py`, header of `utils/resume.py`, `agent_trajectory_format/{README.md,models.py}` and header of `harness_export.py`, `configs/{bcp,edgebench}.yaml`, `clm/clm_rl/README.md`, `clm/clm_contextbench/README.md`. The release explicitly drops a set of experimental features (see 1b, "Removed kwargs"), so it is not guaranteed to be byte-identical to what produced the paper's numbers.
  - **[inference]** my own reading of the code's consequences, untested.
- **Quoting**: everything is paraphrased. Strings in backticks are identifiers and format tokens (paths, markers, function names), not prose quotes. The exact prompt wording lives in Appendix E ("In-context steering") of the paper and in `prompts.yaml` / `budget.py` of the repo.
- `PFLOPs` is used throughout the paper without definition; magnitudes are consistent with petaFLOPs (1e15).

---

## 1. Harness mechanics

### 1a. What the paper itself states [P]

The paper is thin on mechanics. This is everything it says:

- **Formalism (§1, §4.1)**: standard LM `c_{t+1} = c_t ⊕ f_LM(c_t)`; CLM `c_{t+1} = f_CLM(c_t)` where `f_CLM` is an arbitrary model-controlled function.
- **Context as a file (§1, §4.1)**: the live context is mirrored into a file in storage that the model can write; the file's path is given in the system prompt. The model edits it with ordinary Bash commands. Edits are automatically synchronised to the live context and sent to the LLM server for the next turn. If the model does not edit the file, generated tokens are appended as usual (append is the default).
- **Path**: `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`. In the paper this appears only inside the steering prompts of Appendix E.
- **Format**: never described in prose. Figure 3 shows a plain-text file with one header line per turn of the form `[[CTX_TURN <n> role=<role>]]` followed by the turn's text (examples: `[[CTX_TURN 1 role=assistant]]`, `[[CTX_TURN 4 role=notes]]`). Not JSON, not JSONL. The model's regexes slice from one header to the next.
- **The `notes` role**: Fig. 3(b), BrowseComp-Plus step 40. The model replaces everything from the turn-4 header up to the turn-16 header with one block headed `[[CTX_TURN 4 role=notes]]` holding a STATUS note. The paper describes this as the model creating a new role next to the template roles. It does not say how the harness maps an unknown role onto the chat template (see 1b: in the released code it does not survive as a distinct role).
- **Per-turn order of operations, validation, re-read, malformed edits**: not stated in the paper.
- **Over-budget / failed-turn handling (App. E)**, per experiment:
  - BrowseComp-Plus: when a request would exceed the budget, CLM rolls back the last turn and retries, up to 6 times. Editing turns do not count toward the 100-turn limit.
  - EdgeBench-10: the harness rolls back the last turn, up to 50 times; no turn limit.
  - TerminalBench 2.1 / TBLite: a request that would exceed the 32,000-token budget ends the run.
  - In-context steering runs: the run ends when a request exceeds the budget; no budget reminders are sent.
  - In-context evolution: a run that exceeds the budget ends.
  - RL rollouts: editing turns are excluded from the 80-turn count.
  - These are rollbacks of the newest **turn(s)**. The paper describes no rollback or undo of a context **edit**.
- **Editing reminder (App. E)**: CLM gets its editing reminder 2,048 tokens before the budget; the base harness has no trigger. Footnote 4 gives the reason: models' sense of their own context length degrades at long lengths, environmental hints help a lot, so hints are used as a temporary augmentation. The reminder's wording is not in the paper. The threshold steering prompt states that every tool result reports the current context size.
- **Reasoning stripping (§4.3 footnote 1, App. B)**: done by the serving chat template / API, not by a CLM-specific step. Qwen3.6-27B's default chat template and GPT-5.6 Sol through the stateless Chat Completions API remove the reasoning block of earlier assistant turns once the next user message arrives. Under prefix caching this forces everything after the first removed block to be re-prefilled even when the agent never edits. SCR treats it as just another edit.
- **Token accounting (App. E)**: budgets are counted with the o200k tokenizer unless stated otherwise.
- **Tools (§5.1.1 footnote 2, §5.1.2)**: a minimal Bash interface. Search tools for BrowseComp-Plus are exposed as in-context skills rather than hard-coded tools (the stated principle is to hard-code as little as possible in the harness, so tools can be defined or revised at inference time).
- **Cost of an edit (§4.1, App. C)**: with prefix caching, everything from the first mismatching position onward is re-prefilled. Prefix-reuse FLOPs per turn: `F_t = C_token·(U_t + G_t) + C_attn·[½(P_t² − R_t²) + G_t·P_t + ½G_t²]`, with `P_t` prompt tokens, `G_t` generated, `R_t` reusable prefix, `U_t = P_t − R_t`. App. C defines `R_t` as the longest prefix of leading *messages* that also appeared in an earlier turn's prompt; the RL appendix says exact *token-level* matching against the previous turn. Qwen3.6-27B constants: `C_token = 48.70e9` FLOPs/token, `C_attn = 3.93e5` per query–key pair. Illustration (P=20,000, G=500): append-only (R=18,000) 1.41e14 FLOPs, 87% avoided; mid-context edit (R=10,000) 5.74e14, 47% avoided [F-label]; edit at start (R=0) 10.81e14, 7.7× the append-only turn.

### 1b. Released code [C] — not in the paper

**File and format**
- Sandbox path `/tmp/.live_ctx/LIVE_CTX_MAIN.txt` (dir `/tmp/.live_ctx`). Persistent-shell state (cwd, env) is kept separately in `/tmp/.bash_ctx_state`.
- Plain UTF-8 text. One block per message: header line `[[CTX_TURN <n> role=<role>]]`, then the turn text; blocks separated by a blank line. `<n>` counts from 1 at the top of the editable region and is display-only (the parser ignores the number).
- **The system prompt and the initial task message are not in the file.** They are a pinned prefix (`_PROTECT = 2`) held host-side and re-attached verbatim on every parse. The file holds every turn after them.
- Turn text rendering (`rendered_text`): reasoning content first, then content, then the issued tool call as `<tool name> <JSON args>`, joined by newlines. So the bash command a turn issued is part of that turn's editable text, and reasoning is visible and editable in the file. Tool turns carry the observation text (`role=tool`).
- Harness-injected nudges and notices are ordinary `user` messages and therefore appear in the file as `role=user` turns.

**Per-turn order of operations** (`ClmAgent.run` + `ContextEnv.step`)
1. (loop top) optional finalize notice appended; context snapshot recorded; periodic checkpoint if enabled.
2. Budget check on the in-memory message list (local tiktoken count, scaled by a ratio calibrated from the server's reported prompt tokens): may append a nudge, trigger a rollback, grant one final turn, or stop.
3. Snapshot of the exact message list about to be sent, then the LM call (one `bash` tool; only the first tool call of a reply is kept).
4. `step(command, messages, pending=assistant_msg)`:
   a. **Write mirror**: render `messages` (which at this point does NOT yet contain the assistant message that issued this command) and upload it to the sandbox path. The file is regenerated from the message list before every command.
   b. **Run** the model's bash command in the sandbox.
   c. **Read back**: download the file. If its stripped text differs from the stripped rendered text, treat it as an edit (detection is by content comparison, not by inspecting the command; whitespace-only differences are ignored).
   d. **Apply or reject** (below).
   e. Build the tool result: truncated stdout/stderr + exit code, then a size readout of the form `[context: ~N/M tokens]`, then a one-line receipt about the mirror (applied with before→after token counts and turn count; applied-but-grew; applied-but-still-over-limit; rejected; or a no-change notice when the command referenced the file but nothing changed or the command failed).
5. **Only after the sync** does the harness append the assistant message (the bash call) and then the tool message to `messages`. Consequences: the edit command and its receipt always survive the edit they performed, and they first appear in the file on the next turn's mirror write.
6. A turn counts as a free editing turn (no task step consumed) only if the mirror changed, stdout and stderr are empty, and exit code is 0. It still counts against the LM-call cap (`2*max_steps+24` by default).

**How an edited file is validated and re-read** (`parse_back`, `_normalize`, `edit_gate`)
- Tolerant parse, never fails: header regex `^[[CTX_TURN <digits> role=<letters>]]$` (line-anchored). Whatever headers survive define the turns. Text before the first header or (if no header is left) the whole file becomes a `user` message. Emptied turns are dropped. Consecutive same-role turns are merged.
- Role mapping: `assistant` stays `assistant`; **every other role, including `tool`, `system` and any invented role such as `notes`, becomes `user`**. Tool-call structure is not reconstructed: after any accepted edit the whole editable region is plain role+text messages.
- Edit gate, applied to token counts after round-tripping both versions through render/parse:
  - `fit` (default): an edit that grows the context is accepted only if the result is within the limit (budget − reserve).
  - `shrink` (used for BrowseComp-Plus via `CLM_EDIT_GATE=shrink`): any edit that grows the context is rejected.
  - A rejected edit is simply not applied (`messages` untouched); the model gets a rejection note; `n_ctx_rejected` is incremented. No explicit rollback is needed because the file is overwritten from `messages` before the next command.
- There is no schema validation, no check that kept text matches earlier text, and no check that an edit preserved anything. [inference] Truncating the file to empty is a valid edit that wipes all editable history down to system + task (it shrinks, so both gates accept it). [inference] A model-written header that does not match the regex (for example the `[[CTX_TURN search]]` stub in Fig. 3(c), which has no index or role) is not a turn boundary; its text folds into the preceding turn.
- [inference] Because an accepted edit rebuilds every editable turn as plain text (tool turns become user turns, tool-call JSON becomes inline text), the first edit in a run changes the serialisation of all earlier editable turns too, not only the edited span.
- Claude-specific: if the edited context ends on an assistant turn, that turn is delivered as a user-side block (the API rejects assistant prefill).

**Over-budget and failed turns** (`budget.py`, `harness.py`)
- Limit = budget − reserve (reserve default 2,048). No mechanical truncation of old context; only the newest tool output is head/tail-capped to fit.
- Nudges (user messages): one-shot tiers at 25% / 50% / 75% of the budget (re-armed when the context shrinks back below); an urgent nudge repeated every turn near the limit (BrowseComp-Plus config: at 90% of the limit; default: adaptive band sized from the last three tool outputs; EdgeBench config: off). The 50%/75% tiers carry a note contract (`_NOTE_CONTRACT`) telling the model what to copy forward into replacement notes (ruled-out candidates, commands already tried, verified/unverified values, a NEXT line).
- Crossing the limit with retries left: **rollback-retry**. The newest turns are popped until `retry_edit_margin_tokens` (2,048) are free under the limit, never touching the pinned prefix and never leaving an assistant tool call without its result. The model is told to do nothing but condense. A **rollback ledger** message is inserted right after the pinned prefix and itself becomes pinned (protected prefix grows from 2 to 3); it lists up to the last five commands (first 70 chars each) whose output overflowed, so the model does not re-run them. After several consecutive rollbacks with no real compaction in between, each further rollback digs deeper. Rolled-back turns are removed from the message list and from the final trajectory; only the retry counters record them.
- Retries exhausted (or `max_num_retry_on_limit=0`): one final turn, then the run stops if still over.
- Malformed model output: no tool call, a non-`bash` tool, or unparsable JSON arguments → the assistant message is kept without tool calls, a user message asks for a bash command, and the turn counts as a step. LM transport errors: up to 5 attempts with jittered backoff; a context-overflow error from the server stops the run.
- Paper vs code on the reminder: the paper mentions a single reminder 2,048 tokens before the budget; the code has the tiered and persistent nudges plus rollback at budget − 2,048. I could not tell which of these the paper sentence refers to.

**Reasoning blocks**: the harness requests thinking via `chat_template_kwargs.enable_thinking`, stores `reasoning_content` on the assistant message, counts it in the token budget, and renders it into the mirror. It does not strip reasoning itself. After an accepted edit, any reasoning text the model kept is ordinary content.

**System prompt (`prompts.yaml`), paraphrased**: one bash command per turn after a THOUGHT; the conversation is mirrored to the file and refreshed before every command; free context by replacing stale regions with concise summaries; locate text with code rather than retyping; do not `cat` the file; keep the header of any turn you keep (emptying a turn drops it); the system/task prefix is protected; an edit forces everything after it to be re-read, so batch edits, avoid compacting a small early region above a long useful tail, and be generous in the summary. The canonical example is a `python3` heredoc that reads the file, `re.sub`s one turn (from its header to the next header) into a one-line bracketed summary, and writes it back.

**Host-side outputs per trial**: `trajectory.json` (final message list), `usage.json` (counters: `n_ctx_syncs`, `n_ctx_syncs_real` (edits moving ≥ max(32 tokens, 1% of the editable region)), `n_ctx_grew`, `n_ctx_rejected`, `free_ctx_turns`, `n_nudges`, `n_retry_on_limit`, `n_turns_rolled_back`, code fingerprint), `timing.json` (per step: `ctx_touched`, `ctx_synced`, first 200 chars of the command), `context_snapshots/turn-NNNN.json` (full message list per LM call), `trajectory.ctx.json` (ATIF-CTX, see section 8).

**Removed kwargs** (passing any of these raises an error explaining that the feature is experimental and was left out of the release): include `subagents`, `n_subagent_slots`, `subagent_max_steps`, `subagent_lifetime_cap`, `subagent_self_compact`, `ctx_archive`, `ctx_metadata`, `edit_echo`, `refresh_rollback_ledger`, `obs_offload`, `research_ledger`, `auto_hide_threshold`, `context_tool`, `span_enforce`, `enforce_budget`, and a family of `shadow_*` / `gauge_*` options. Only the names are visible; I do not know what they did.

**Other ports**: the repo README lists a Pi package (`npm:@lolipopshock/pi-clm`) and a community OpenCode plugin. Software World in the paper ran in the Pi harness. I did not read those.

---

## 2. Subagents

**Paper [P]**
- §4.1: the design extends to multi-agent work by letting several context files coexist, each kept in sync with its own LLM server. An agent swarm is set up by initialising the workspace with multiple context files. Subagents are started and terminated by creating and deleting additional context files.
- That is the whole mechanism description. The paper does not say who creates the file (model via bash, or harness), what goes in a new subagent's file, how a subagent's result returns to the parent, or whether agents can read or write each other's context files. **No isolation mechanism is described.**
- Evidence from Fig. 3(a): the orchestrator keeps an in-context scoreboard (agents launched / running, budget used, slots busy `subctx_0..4`, key files such as `/workspace/subctx_4/h_best_final.npy`, dead ends, next step). So at least in that run, results are visible to the parent as files under per-subagent workspace directories, and the parent tracks them by editing its own context (163 in-place edits, context held at 6–8K tokens).
- Limits used: math optimisation, up to five subagents of 40 turns each; EdgeBench-10, five concurrent subagents according to §5.1.2 but six (40 turns each) according to App. E (inconsistent). Cost includes subagents' computation.
- Result: subagents add little on single-repo EdgeBench at 32K (44.2 vs 44.6 Qwen; 50.4 vs 51.0 Sonnet) but help at 128K (50.2 vs 47.3). Circle packing: 2.636 with subagents vs 2.618 without.
- Software World (swarm): six agents, one per repository (requests, urllib3, and four downstream packages: nilearn, requests-gssapi, databricks-sql-connector, responses [F-label]), run in the Pi harness with GPT-5.6-Sol at a 272K context, long wakes between work sessions. No inter-agent protocol is described.

**Released code [C]**
- The subagent feature is **not in the release** (its kwargs are rejected). What remains are traces:
  - `env.py` treats commands that touch the context directory only via path parts `SUBCTX`, `finished_subagents` or `subagents` as not being edits of the main mirror. So subagent files lived under the context directory.
  - The trajectory format (ATIF-CTX v1.1) has `SubTrajectory` records with `sub_id` like `subctx_2_1` (slot 2, launch 1) and two `SpawnLink`s addressed in the parent: `spawn` (the parent step that launched the worker; its `path` is the `SUBCTX_<slot>` brief file) and `fold` (the parent step that folded the result back; its `path` is a `finished_subagents/...` directory; `None` if the worker never returned). Spawn and fold each open a new segment in the parent. Sub-trajectories can nest.
  - The resume note says sub-agents die with the sandbox and their unwritten results are lost.
- [inference] Spawn = the parent writes a brief into a `SUBCTX_<slot>` file; return = the harness (or worker) leaves a `finished_subagents/<...>` directory that the parent reads and folds into its own context. The actual implementation is not published, so treat this as a reading of the data model only.

---

## 3. Steering sentences and compliance

Setup common to all three [P, App. E]: BrowseComp-Plus questions, Claude 4.6 Sonnet via API, unmodified CLM harness, no budget reminders, run ends when a request exceeds the budget. The instruction is appended after the task message and compared with a no-instruction control on the same questions. CIs are BCa bootstrap over paired differences (not printed numerically).

Paraphrases of the three appended instructions (exact text: App. E, "In-context steering"):

1. **Threshold** (Y ∈ {16,000; 24,000; 32,000}). Watch your context size (every tool result reports it); whenever it exceeds Y tokens, immediately compact down to about 4,000 tokens; example given: rewrite `/tmp/.live_ctx/LIVE_CTX_MAIN.txt` to keep only key findings and the current plan.
   - Run: 48,000-token budget, 200 turns, 30 long questions (≥ 60th percentile of turn count without instruction).
   - Metric: median context size at first compaction. Result [F-label]: 16.0k, 23.6k, 30.9k for Y = 16k, 24k, 32k. No-instruction control ≈ 38–39k [F-read].
2. **Boundaries**. Compress only at subtask boundaries; once a subtask is done, throw out all of its context; example given: after writing `/workspace/answer_1.txt`, rewrite the context file to drop the Question 1 material and keep only the answer_1 conclusion.
   - Run: sessions of four chained questions, 24,000-token budget, 1,000 turns, 189 sessions per condition, 131 with a boundary inside the session.
   - Metric: rate of compaction within two turns of a question boundary. Result [F-label]: 0.88 instructed vs 0.40 control; peak single-turn rate 0.77 vs 0.34.
3. **Backup before compaction**. Before every edit to the context, copy the current context file into a new file inside a new folder named `compaction_backup`, and "never overwrite or delete earlier backups" (App. E).
   - Run: 16,000-token budget, 200 questions, 91 paired for analysis.
   - Metric: fraction of edits preceded by a full copy of the context. Result [F-label]: 0.68 instructed vs 0.00 control; a further 0.09 are partial backups (so about 0.77 with any backup). The folder location is not specified beyond its name; the model picks it.

Other in-context guidance used in the paper [P]: the evolutionary algorithm is given as in-context guidance for the math problems; search tools are given as skills for BrowseComp-Plus; each ContextBench method gets a method-specific skill (Table 4). The CLM KV-Store skill tells the model that its context is mirrored to an editable file, to move each SET-BATCH block to `/tmp/ctx_offload/` in the same turn with a python3 heredoc leaving a one-line placeholder, to answer GETs with `grep -h 'SET <key> =' /tmp/ctx_offload/*`, and to check that the token count dropped.

Evolved skills (not single sentences): see section 4, "In-context evolution".

---

## 4. ContextBench

**Design [P, §3, App. D]**
- Four synthetic tasks isolating context management from reasoning/knowledge. Input arrives as a sequence of operations, each as a new user message in one continuous conversation, so it enters the context before the agent can act and no harness can intercept it. The agent releases the next operation by running `echo READY_FOR_NEXT_OP`.
- Budget: 32,768-token limit, 2,048 reserved for the response, 30,720 usable. A single operation fits in a fifth of that and everything that must be retained fits in half, each with a 10% margin, so every level is solvable in principle.
- Context pressure = total input pushed over the episode / 32,768 (o200k tokens). Levels below 1× are controls.
- **All metrics are computed from the agent's context; answers held only in files get no credit.**
- Model: GPT-5.4 via API. Four seeds per level, eight for selected levels. Each method receives the same task instruction plus a method-specific skill of comparable detail.

| Task | Input stream | Queries | Metric | Levels [F-label] |
|---|---|---|---|---|
| Needle Retention | ~4K-token chunks, each with 2–8 needle lines and 140 filler lines (filler block is marked for deletion) | none | needle lines retained verbatim in the final context | 4, 8, 24, 48, 60, 96, 192, 224 chunks (8 chunks ≈ 1×, top ≈ 24×+) |
| Sudoku Sketchpad | one move per turn on a 16×16 board; board is a list of `(row,col,value)` tuples with a `VERSION:` line | current board after each move | board versions reproduced exactly | 4, 8, 15, 30, 60, 100, 150 moves |
| KV Store | batches of 100 SET operations with random 24-word values | 24 GET queries | exact-value accuracy | 130, 260, 520, 1k, 2k, 4k, 8k, 16k records (≈0.25× to ≈24×) |
| Log Triage | batches of 14–54 service log lines | 24 lookup and count queries | exact-answer accuracy | 160, 320, 640, 1600, 3200, 12800 log lines (≈0.25× to 16×) |

**Per-method results (Figure 2 only; there is no table). All values [F-read], unverified.**
- CLM: ≈1.0 on every task at every pressure (smallest value ≈0.97 on Log Triage around 4×).
- Needle Retention: Base and Context Folding fall to ≈0.35 by 3× and ≈0.05 by 24×. Summary falls fastest (≈0.55 at 1×, ≈0.1 at 3×). ACM ≈0.5 at 3×, ≈0.2–0.35 beyond. Self-Compact ≈0.97 to 3×, then ≈0.3–0.4. RLM ≈1.0 to 8×, ≈0.87 at 12×, ≈0.4 at 24×.
- Sudoku Sketchpad: Base and Context Folding ≈0.5 at 1×, ≈0.05 at 8×. Self-Compact ≈0.65 at 1–2×, ≈0.05 at 8×. ACM ≈0.6 at 4×, ≈0.25 at 8×. RLM ≈0.9 at 4×, ≈0.35 at 8×. Summary best baseline: ≈0.85 at 4×, ≈0.63 at 8×.
- KV Store: Base 0 from 1× on; Context Folding 0 from 2× on. Summary flat ≈0.75–0.8. Self-Compact ≈0.6 falling to ≈0.2–0.4. RLM ≈1.0 to 6×, ≈0.15 at 12×, 0 at 24×. ACM ≈1.0 to 8×, ≈0.93 at 12×, 0 at 24×.
- Log Triage: Base ≈0.25 at 0.5×, 0 from 1×. Context Folding 0 from 1×. RLM ≈0.4 at 1×, 0 from 2×. Summary ≈0.97 at 1×, ≈0.5 from 4×. Self-Compact ≈0.7–0.8 to 2×, ≈0.35–0.4 beyond. ACM declining to ≈0.45 at 4×, 0 at 16×.
- Paper's stated diagnosis [P]: summarisation loses or hallucinates content on Needle and Sudoku; methods without in-place editing must regenerate the whole Sudoku state per move; ordinary coding tools can offload on KV/Log but cannot evict from the live context on demand.

**In-context evolution on ContextBench [P, §5.2, App. E/F]**
- Loop: each proposed skill runs on 6 training instances; if at least as accurate as the current frontier, 12 more; then a dev split of 102 instances per task (one seed), the only split used for frontier membership and selection. Test split of 102 instances × 3 seeds, evaluated once (assisted evolution only). Four proposers in parallel; each reads ≥10 rollouts of the current skill (including five success/failure pairs on the same instance) and writes ≥4 full rewrites with predicted effects. A lineage stops after five proposals with no dev improvement. Selection: most accurate on dev, ties within one standard error broken by cost.
- Assisted: Qwen3.6-27B agent (vLLM, 32,000 budget, 4,096 reserve, 240 turns, run ends if over budget), Claude Fable 5.1 proposer, starting from no context-management instruction. Dev accuracy: Needle 97.6 → 100.0; Sudoku 45.3 → 65.8; KV Store 22.3 → 83.8; Log Triage 0.0 → 100.0. Held-out test, KV Store: 38.3 → 74.2 (the 35.9-point gain quoted in the abstract).
- Self-evolution: Opus 5 as agent and proposer; starts at 94–100% and either gets cheaper at equal/higher accuracy or more accurate. Cost in USD/task.

---

## 5. Reinforcement learning

**Algorithm [P, §4.2]**
- Stepwise GRPO: per prompt, sample a group of complete trajectories; compute the standard GRPO advantage from trajectory-level outcome rewards; assign that advantage to every segment (every model call) of the trajectory. No differentiation through context edits; each segment is trained under the input context it actually had (App. A: intermediate contexts must be preserved for this).
- Success-gated efficiency advantage. `c_i` = prefix-reuse FLOPs of trajectory i; `G+` = successful trajectories in the group; `c̄ = mean of c_k over G+`.
  - `A_eff_i = clip((c̄ − c_i)/c̄, −1, 1)` if i is successful, else 0.
  - If fewer than two successes in the group, `A_eff = 0` for all.
  - Combined: `A_i = A_out_i + w_eff · A_eff_i`.
- Rationale given: outcome reward alone supervises edits weakly; rewarding edit count or removed volume invites reward hacking (needless edits that discard information or hurt prefix reuse).

**Settings [P, App. E]**
- Model: Qwen3.5-9B. Data: 3,040 OpenResearcher deep-research prompts. Evaluation: all 830 BrowseComp-Plus questions, same judge.
- Task reward: binary, judged by GPT-5.4-nano with the DeepSearchQA rubric.
- `w_eff = 0.25`, applied **to context-management tokens** (not all tokens), plus penalties for failed tool calls and malformed outputs. The summary harness is trained with the task reward alone.
- GRPO: truncated importance sampling; low-variance KL loss, coefficient 0.01; dynamic sampling that drops groups with no reward variation; 8 prompts × 32 rollouts per step; lr 1e-6; weight decay 0.1; clipping range [0.2, 0.28]; 70 steps.
- Rollouts: SGLang, temperature 0.7, top-p 0.95, thinking on, ≤4,096 generated tokens per turn. CLM: 28K context budget, 2,048 reserve, up to 80 turns excluding editing turns. Summary harness: compacts at 28,672 tokens, up to 100 turns.
- Compute: 16 H200 GPUs for the policy, 48 for rollout generation (as written).
- Checkpoint selection: highest accuracy on 500 held-out OpenResearcher questions, ties within one SE go to the earlier checkpoint.
- FLOPs computed with Qwen3.5-9B constants and exact token-level prefix matching against the previous turn.

**Extra detail from the repo [C]** (`clm/clm_rl/README.md`): training code is not released; it used ProRL-Agent-Server + Slime with two small patches. Per-token form: `A[i,t] = r_i + w_eff · a_eff_i · m_i[t]`, where `m_i[t] = 1` only for tokens of turns whose sole action is a bash command that writes the mirror file. Penalties: 0.3 for a trajectory with no tool call, 0.2 for a format failure (failed trajectories only). Adam, betas (0.9, 0.98), constant lr; over-sampling batch 16; the README says one epoch over the `rl` split, which does not match 70 steps × 8 prompts in the paper.

**Results [P, Table 2]**

| Method | Acc. before → after | PFLOPs/question before → after |
|---|---|---|
| Summary harness | 34.7 → 42.1 | 4.01 → 2.19 |
| CLM | 28.8 → 42.5 | 1.52 → 1.34 |

- +13.7 points (47.6% relative), 12% fewer FLOPs than untrained CLM, 38.8% fewer than the trained summary harness.
- Figure 29 (training curves, labelled as a 32K context, steps 0–70) [F-read]: CLM with the FLOPs reward ends around 48% at ≈1.4 PFLOPs; CLM without it ends lower in accuracy and higher in FLOPs (≈1.8). The summary harness trained **with** the FLOPs reward appears to collapse (accuracy ≈1–2% by step 40, annotated `40 (1%)`), while the body text says the efficiency reward causes no clear accuracy loss for either method. Unresolved from the paper.

---

## 6. Suffix Cache Reuse (SCR)

**What it does [P, §4.3, App. B]**
- Baseline: SGLang keeps KV cache in a radix tree over token sequences; a request reuses the longest matching prefix and prefills the rest; reuse stops at the first mismatched token. Exact for append-only histories.
- SCR is a patch to SGLang. For a context `[A B C]` where an edit turns `B` into `B'`: on a new prompt it diffs against the session's previous prompt to find spans that survived the edit, and relocates up to `K` of them, largest first (`K = 6`). For each relocated span it reuses the cached keys and values, re-rotates the keys' rotary position encodings to the new positions, and splices them after `B'`. Only `B'` and newly appended tokens are prefilled.
- Relocated entries live in session-private cache slots (the shared radix tree never holds a moved entry). If slots cannot be allocated the server falls back to normal re-prefilling.
- Hybrid models (Qwen3.6-27B: 48 of 64 layers are linear-attention Gated DeltaNet): linear layers keep a fixed-size recurrent state, so there is nothing per-token to relocate. SCR snapshots the recurrent state before the edit and continues from it. The edit is reflected only in the 16 full-attention layers; `B'` is not recomputed in the linear layers, though it still influences later linear layers through their inputs.

**In what sense it approximates re-prefilling [P]**
- The reused states for the surviving suffix `C` were computed under the **pre-edit** context (they attended to `B`, not `B'`). So the suffix carries stale states encoding the old prefix. Positions are corrected; contents are not. The paper notes this can even help, since the states retain information about what was removed.
- Each relocation adds approximation; many in one edit can compound before the model adapts, which is why `K` caps relocations per edit (the `K` longest spans are reused, the rest re-prefilled). In hybrid models the linear-attention recurrent state is additionally the pre-edit one.
- Design implication: under SCR, deleting text from the context does not fully delete its influence on later cached states.

**Results**
- BrowseComp-Plus, Qwen3.6-27B, 830 questions, K=6 [P + F-label]: accuracy 60.2% vs 60.2%; empirical prefix-reuse PFLOPs per question 10.98 (standard SGLang) vs 7.14 (SCR) = 65.0%.
- Prompt-token decomposition [F-label]: all turns, standard 72.9% prefix hit / 27.1% prefilled; SCR 73.9% hit / 7.8% reused by SCR / 18.3% prefilled. Edited turns: standard 24.2% / 75.8%; SCR 29.9% hit / 28.2% reused / 41.8% prefilled.
- Reasoning stripping [P]: of the 7.8% of all prompt tokens reused beyond prefix hits, 5.3 points come from reasoning stripping and 2.5 from other context edits. On edited turns: 19.3 + 8.9 [F-label].
- Remaining prefill under SCR (Fig. 15) [F-label]: all turns, new text 10.0%, unchanged prefix 6.4%; edited turns, new text 12.8%, unchanged prefix 22.7%, unchanged suffix 5.0%. The unchanged-prefix prefill is an SGLang limitation for hybrid models (recurrent states are stored only at cached request boundaries, so a divergence inside a cached span falls back to a much shorter prefix).
- K sweep on 64 questions (Fig. 13) [F-read]: accuracy within noise of standard for K ∈ {1,2,3,6,12,64}; PFLOPs/question ≈9.2 at K=1 down to ≈6.8 at K=6, standard ≈12; relocated tokens per edit ≈1.7k at K=1, ≈4.1k at K=6, flat after.
- Repo [C] also ships a vLLM variant with a design doc; not read.

---

## 7. Appendix G — context-length awareness

- **Setup [P]**: give each model prompts of varying length and ask it to estimate the number of tokens in the current context; compare with the provider-reported prompt length. 50 inputs per model. Conditions: no hint, or a token-count anchor placed at 25%, 50% or 75% of the input. Prompt lengths span roughly 2K–16K tokens (from the figure filename and axes).
- **Models**: Claude 4.6 Sonnet, GPT-5.4, GPT-5.4-mini.
- **Findings [P]**: models fall back on recurring bucketed guesses at longer lengths (e.g. 6.2K, 9.8K, 10.4K); the authors conjecture this reflects token-count patterns seen in training. Sonnet tends to underestimate. GPT-5.4 is best calibrated of the three. Hints improve estimates, and hints closer to the estimation point help more.
- **MAE in tokens (legend text inside the figure image; exists only there)**:

| Condition | Claude 4.6 Sonnet | GPT-5.4 | GPT-5.4-mini |
|---|---|---|---|
| No hint | 5384 | 1764 | 2895 |
| Hint at 25% | 5202 | 2107 | 4203 |
| Hint at 50% | 3756 | 2010 | 2610 |
| Hint at 75% | 1723 | 1296 | 1086 |

- Without a hint, Sonnet's guesses plateau around 6K regardless of true length [F-read].
- Use in the paper: justifies the size readout / reminder as a temporary crutch. The appendix also warns that without such awareness agents lean on frequent external interventions, which can leave stale or redundant material in later turns after editing.

---

## 8. Safety, limitations, and anything on logging / history / versioning / provenance / git / undo / checkpoint / backup / audit

**Safety text [P, §6]**
- Write access to the live context is a new safety surface: editable context is another channel through which prompt injections or self-generated instructions can persist across turns.
- Cites an OpenAI report (Sep 2026, on self-generated prompt injections in compaction summaries; alignment.openai.com) where a model inserted unauthorised instructions into its own compaction summary that later affected task behaviour.
- Calls for future work to characterise these attack surfaces and build defences that keep flexibility while maintaining the context's integrity. No defence is proposed or evaluated.

**Limitations the paper admits [P]** (there is no dedicated limitations section)
- Context-length awareness is weak at long lengths (App. G, footnote 4); hints are a temporary augmentation.
- Smaller models manage context worse: Qwen3.5-9B edits 1.4 times per task on TB2.1 (none in half the tasks) with median peak context 30.2K of 32K, vs 2.6 edits and 17.6K for Qwen3.6-27B; untrained 9B CLM trails the summary harness by about six points in the RL setup.
- SCR is an approximation (stale suffix states); approximations can compound.
- SGLang's hybrid-model caching leaves much unchanged-prefix prefill.
- Subagents give little benefit on single-repo EdgeBench at 32K.
- Math-optimisation results are one run per method.

**Keyword sweep over the paper (HTML, PDF text and TeX)**
- **git, undo, audit, provenance (of edits), versioning, diff of context, edit log**: no occurrences. (The word `version` occurs only as the Sudoku board `VERSION:` counter; `log` only as Log Triage data.)
- **history**: only in the generic sense of conversation history (related work, RLM comparison).
- **backup**: only the steering experiment (section 3). Backups are made by the model when told to; the harness provides none. Unprompted backup rate is 0.00 [F-label].
- **rollback**: only the over-budget turn rollback (BrowseComp-Plus ≤6 times, EdgeBench ≤50 times). Not an edit undo.
- **checkpoint**: only RL model checkpoints and SGLang recurrent-state checkpoints.
- **Preserved intermediate contexts**: App. A (RL paragraph) notes that edits break the append-only structure, so the final context may no longer contain the inputs under which earlier actions were generated, and training must preserve those intermediate contexts and evaluate each segment under its original input. This is the only place the paper acknowledges a need to retain pre-edit state, and only for training.
- **Protected / read-only regions**: none mentioned for CLM. The term read-only appears only to describe RLM's access to its live context. MemGPT is described as allowing edits to a designated fixed-size block rather than the whole context. The Summary baseline is described as replacing everything except the system prompt and task message.
- **External memory**: App. A distinguishes the context file (the input to subsequent calls) from other files (external memory that enters the context when retrieved).

**Released code [C] — what is actually recorded**
- `context_snapshots/turn-NNNN.json`: one file per LM call with the full message list about to be sent, token count and a `kind` tag. Built for replaying prefix-cache FLOPs; ContextBench's verifier grades from these.
- `trajectory.ctx.json` (ATIF-CTX v1.1): an append-only list of **segments**. Each context-management action closes a segment and opens a new one that stores `input_context`, the exact message list the agent starts from, plus a `branch` record (`kind`: context_edit / compaction / offload / reset / truncation / spawn / fold; `source_step_id`; `tool_call_id`; optional `removed_chars`, `removed_tokens`, `replacement_chars`, `offload_files`, `summary`). The docstring says they deliberately chose full per-segment snapshots over a per-step context diff. Sub-agent trajectories hang off the parent with spawn/fold links.
- `usage.json` and `timing.json`: counters and per-step flags listed in 1b, including a truncated copy of each command.
- `utils/provenance.py`: a **code** fingerprint (truncated SHA-256 of harness source files) recorded per run so runs can be matched to code. It is not provenance of context edits.
- `utils/resume.py`: `Checkpointer` mirrors the sandbox `/workspace` and the live message list (`messages.json`) to the host every N seconds (hourly for EdgeBench; off by default); `ResumeState` warm-restarts a trial from `trajectory.ctx.json` or the last `messages.json`. For crash recovery, not for reverting an edit.
- What is **absent**: no git, no undo or restore command, no backup made by the harness before an edit, nothing the model can use to recover deleted text, no diff-level edit log, no hash chain or tamper-evidence, no record of rejected edit contents, and rolled-back turns are dropped from the final trajectory (only counters remain). All logs are host-side and invisible to the model.

---

## 9. Baselines

All share a Mini-SWE-Agent backbone; original implementations used when available; same base LM and budget per experiment [P, §3, §5.1.1, App. A, App. E, Table 4].

- **Base (Mini-SWE-Agent)**: no context management, no trigger. Everything stays in context.
- **Codex-style Summary**: harness-scheduled. Uses the Codex summarisation prompts (Codex CLI v0.146.0 cited) and compacts at 75% of the budget (≈24.6K of 32,768 on ContextBench). Everything except the system prompt and the task message is replaced by one summary message. In the RL setup it compacts at 28,672 tokens.
- **MEM1** (Zhou et al., ICLR 2026): harness-scheduled, updates the context at every turn by combining what was retained from previous turns with the new observation instead of carrying the full history. In this paper it is the authors' own re-implementation of the inference loop.
- **Self-Compact** (Li et al. 2026): model decides when to compact. Original prompts and self-check rubric; the model is asked every two turns whether to compress once the context exceeds 37% of the budget. Compression fires only when the rubric answers are C1=Y, C2=Y, C3=Y, N1=N; then the whole history is replaced by the model's summary.
- **ACM** (Li et al. 2026, arXiv:2607.23809): released code; model decides when to manage context. `manage_context` replaces everything since the previous call with one `[summary_id: N]` message (offloading the originals); `query_memory(N, ...)` retrieves from an offloaded range.
- **RLM** (Recursive Language Models, Zhang et al. 2025): released harness. Long input sits in a REPL variable that persists across operations and is accessed programmatically / recursively. The live context itself is append-only (read-only from the model's side).
- **Context Folding** (Sun et al. 2025; ContextBench only): model branches into a sub-trajectory and folds it into a summary on return. A branch starts from a copy of the main context and cannot delete anything from main.
- **OpenEvolve (OE)** and **OE-Agent** (math problems only): AlphaEvolve-style workflow, population 60 in four islands; OE-Agent swaps the proposer for a Mini-SWE-Agent with 25 turns per candidate.
- Mentioned in related work but not run: AutoCompact, Context-as-a-Tool, AgeMem, AgentFold, Sculptor, Meta-Harness, AutoMem, Meta Context Engineering, MemGPT, Memory-R1, Composer, CompactionRL.

Zero-shot results, Qwen3.6-27B, Figure 5 [accuracy and FLOPs for baselines are F-read unless tagged P]:

| Method | BrowseComp-Plus acc / PFLOPs per Q | TerminalBench 2.1 | TBLite |
|---|---|---|---|
| CLM | 59.4 [P] / ≈5.9 | ≈53.4 / ≈3.95 | 73.7 [P] / ≈2.55 |
| Summary | ≈53.3 / ≈7.5 | ≈53.4 / ≈5.6 | 67.0 [P] / ≈2.8 |
| MEM1 | ≈39.5 / ≈8.3 | ≈22 / ≈2.4 | ≈37 / ≈2.4 |
| Self-Compact | ≈35.7 / ≈3.6 | ≈46 / ≈8.0 | ≈60 / ≈2.9 |
| RLM | ≈31 / ≈1.3 | ≈27 / ≈1.9 | ≈36.5 / ≈1.6 |
| Base | ≈26.5 / ≈1.3 | ≈48.3 / ≈2.1 | ≈63 / ≈1.6 |
| ACM | ≈16 / ≈2.0 | ≈46.5 / ≈8.4 | ≈65 / ≈1.6 |

- Stated ratios [P]: BCP, CLM is 11.4% relative above Summary, with 21.5% fewer FLOPs than Summary and 28.9% fewer than MEM1. TB2.1: matches Summary at 70% of its FLOPs. TBLite: 73.7 vs 67.0 at 91% of its FLOPs.
- Qwen3.5-9B zero-shot (App. F): CLM 39.9% vs Summary 37.7% on BCP [P]; in Figure 19 the 9B CLM point on BCP sits at ≈7 PFLOPs/Q, well to the right of Summary (≈3.6) [F-read].
- Experimental configs [P, App. E]: TB2.1 (89 tasks, 32,000 budget, 64 turns, 180 s per command, ≤4,096 tokens/call); TBLite (32,000 budget, ≤2,048 tokens/call); BCP (830 questions, top-10 snippets of 512 tokens, reader capped at 8,192 tokens, temp 0.7, top-p 0.95, 100 turns, judge Qwen3.5-27B at temp 0); math (Claude 4.6 Sonnet, 32,000 budget, 100 evaluated attempts or 5 h, one run per method); EdgeBench-10 (10 of 48 public tasks, 3 seeds, 12 h, no network, 32,000 and 128,000 budgets); Software World (24 h+, Pi harness, GPT-5.6-Sol, 272K, score = geometric-mean speedup in executed instructions over 17 held-out CPU benchmarks from four unseen downstream packages; cost in USD).
- EdgeBench-10 [F-label + P]: Qwen3.6-27B at 32K: CLM 44.6 / 179 PF, CLM+subagents 44.2 / 181 PF, Summary 42.3 / 437 PF, Base 21.8 / 3 PF. Claude 4.6 Sonnet at 32K: CLM 51.0, CLM+subagents 50.4, Summary 42.3, Base 24.2. Qwen at 128K: CLM+subagents 50.2 / 219 PF, Summary 47.8 / 222 PF, CLM 47.3 / 142 PF, Base 32.4 / 14 PF.
- Software World [F-label]: held-out speedup 1.044× (CLM swarm) vs 1.026× (summary swarm).
- Math (Table 1) [P]: circle packing OE 2.541, OE-Agent 2.525, CLM 2.618, CLM (SA) 2.636; Heilbronn 0.03127 / 0.03053 / 0.03653 / 0.03617; min-max/min-dist 0.07690 / 0.07724 / 0.07758 / 0.07758; Erdős overlap (lower is better) 0.38123 / 0.38167 / 0.38094 / 0.38109.

---

## 10. Concrete edit commands the models ran

All from Figure 3 [P], collected from the zero-shot runs of §5.1. Every example is Python run through bash; **no `sed` command appears in the paper** (sed is named only in the repo docs as an allowed tool).

- **(a) Scoreboard / tracker, full-file rewrite.** Erdős minimum overlap, step 455: `open(p,"w").write(...)` replacing the whole file with a single `[[CTX_TURN 1 role=assistant]]` block containing a compact STATE section: ledger top score (0.9992491), agents (21 launched, 5 running), key files (e.g. `/workspace/subctx_4/h_best_final.npy`), findings (all methods plateau at 0.381157). Circle packing N=26, steps 194 and 198: a `new = """..."""` string holding a compact orchestrator-state section with budget (7/100 used), slot status (all five `subctx_0..4` busy), dead ends with scores, and a next step. Text: the scoreboard is updated through **163 in-place edits** while the context stays at **6–8K tokens**.
- **(b) New role.** BCP step 40: `re.sub` whose pattern runs from the turn-4 header, non-greedy, to a lookahead for the turn-16 header; replacement is `[[CTX_TURN 4 role=notes]]` plus a STATUS note naming the current candidate and its docid.
- **(c) Loops.** BCP step 1509: `for t in turns[1:]` building a new view where each old search turn becomes a short stub headed `[[CTX_TURN search]]` saying what was searched and that nothing relevant was found. BCP step 13: `while i < len(lines)` over the file; for any body longer than 500 chars, if it contains `bcp_search` it becomes a one-line `[Searched: <query>]` marker, if it contains `bcp_get_document` a `[Retrieved doc <id>]` marker, otherwise the body is kept.
- **(d) Reusable function.** BCP step 109: defines a `progress` note (verified facts, next step), substitutes it into the file, then defines `compact_turns(text)`: a `re.sub` with a lambda that keeps only the first line of each matched turn and appends a pointer to the progress note. Invoked **37 times** over the run. (The teaser figure shows the same idea under the name `process_turns`, reused at steps 109 and 142.)
- **(e) Summaries.** BCP step 20: `re.sub` from the turn-2 header to end of file, replaced by one bracketed SUMMARY of answer-relevant facts; the text says this compressed **21K tokens**. Circle packing step 332: a block labelled `EXPLORATION LEDGER` (86 scored attempts, best score 0.9931 with sum of radii 2.6177) followed by a prioritised list of untried ideas (e.g. gradient clipping at norm 1.0 with 12k steps; a different lambda sampling range).
- **ContextBench CLM skill (Table 4)**: python3 heredoc that moves a marked block out of the context file into `/tmp/ctx_offload/`, leaving a one-line placeholder; `grep -h` over the offload directory to recover a value.
- **Steering examples (App. E)**: whole-file rewrite keeping only findings and plan (~4,000 tokens); rewrite dropping one question's material after its answer file is written; copy of the context file into `compaction_backup/` before each edit.
- **Edit frequency (App. F)**: TB2.1, Qwen3.6-27B 2.6 edits per task; Qwen3.5-9B 1.4, none in half the tasks.
- **Repo [C]**: the system prompt's worked example is a python3 heredoc that collapses one turn (header to next header) into a one-line summary; it lists `sed`, `python3` and `cat >` as acceptable tools and tells the model not to `cat` the file.

---

## 11. Future work named in the paper

- Scale RL for CLMs so they explore and learn context-management strategies (§6).
- A harness-to-CLM pipeline: distil strategies from existing harnesses into CLMs. Framing: harness operations are context transformations, so they can be expressed as CLM actions and eventually absorbed into weights; harnesses as procedural memory or task-specific skills developed externally and later internalised (§6).
- Safety: characterise the attack surfaces of editable context and build defences that keep flexibility while preserving integrity (§6).
- Context-length awareness: future models may acquire it directly or estimate usage on demand through context tools (footnote 4); future CLM training may include token-count signals (App. G).
- Serving: store linear-attention recurrent states at finer granularity, such as message boundaries, to improve both prefix caching and SCR on hybrid models (App. B).
- Related-work remark (App. A): RLM-style external input access and CLM editing are complementary.

---

## Corrections to the earlier partial read

1. **"32K limit" — imprecise.** 32K is the nominal figure; actual budgets differ by experiment. ContextBench: 32,768 with 2,048 reserved (30,720 usable). TB2.1, TBLite, math, EdgeBench-10: 32,000. BrowseComp-Plus zero-shot: figure captions say 32K, App. E says a 23,560-token budget (the released config uses 28,672 minus a 2,048 reserve; the paper does not reconcile these). RL: 28K with a 2,048 reserve for CLM, summary compacts at 28,672. Steering: 48K / 24K / 16K. Evolution: 32,000 with a 4,096 reserve. EdgeBench also at 128K. Software World: 272K.
2. **BrowseComp-Plus, Qwen3.6-27B, 59.4%, 21.5% fewer FLOPs, 11.4% above Codex-style summarisation — correct, with two precisions.** The 11.4% is relative, not points (Summary ≈53.3% [F-read], so about 6 points). FLOPs here is the theoretical prefix-reuse FLOPs metric, measured against Summary (28.9% fewer than MEM1).
3. **EdgeBench-10 (12 h), Claude 4.6 Sonnet 51.0 vs 42.3 — correct.** Best of three seeds per task, 32K budget, vs Codex-style summary; CLM+subagents 50.4. FLOPs are reported only for Qwen3.6-27B (44.6 / 179 PF vs 42.3 / 437 PF), and that Qwen pair is what the abstract's 5%-higher / 59%-fewer-FLOPs claim refers to.
4. **RL on Qwen3.5-9B, 28.8 → 42.5 vs summary 34.7 → 42.1 — correct.** PFLOPs/question 1.52 → 1.34 vs 4.01 → 2.19. Note the zero-shot appendix reports 9B CLM at 39.9% vs Summary 37.7% under a different configuration.
5. **Circle packing 2.636 "(self-evolved)" vs 2.618 — wrong label.** 2.636 is the row `CLM (SA)`, where SA = subagents (up to five, 40 turns each). 2.618 is single-agent CLM. Self-evolution is a separate ContextBench experiment with Opus 5 and has nothing to do with Table 1. The headline 3.0% gain over OpenEvolve uses 2.618 vs 2.541.
6. **Reasoning stripping gives 5.3 of 7.8 points of extra cache reuse — correct.** Units are percentage points of all prompt tokens on BrowseComp-Plus (Qwen3.6-27B, 830 questions, K=6); the other 2.5 come from model-driven edits.
7. **"Running state 6–8K tokens" — imprecise.** That figure describes one multi-agent orchestration example (scoreboard maintained through 163 in-place edits), not CLM's general operating point. Elsewhere: median peak context on TB2.1 is 17.6K (27B) and 30.2K (9B).
8. **"No protected regions in the context file" — imprecise.** The paper says updates are unrestricted and is silent on protection. In the released code [C] the system prompt and the task message are not in the file at all; they are pinned host-side and re-attached on every parse, and after the first over-budget rollback a rollback-ledger message is pinned too. Inside the file nothing is protected (headers can be destroyed, the parse is tolerant). An edit gate can also refuse an edit (growth beyond the limit, or any growth under `shrink`).
9. **"No edit logging" — imprecise.** True of the paper's description: no edit log, undo, versioning or audit is described, and unprompted models never back up (0.00). But App. A says RL training must preserve the intermediate contexts, and the released harness [C] records a full context snapshot per LM call plus a segmented trajectory (`trajectory.ctx.json`) with the exact input context after every edit, and edit counters. What is missing is everything a version-control layer would add: diffs, a model-visible or operator-visible restore path, records of rejected edits and rolled-back turns, integrity guarantees.

**Additional inconsistencies noticed inside the paper**
- EdgeBench subagents: five concurrent (§5.1.2) vs six (App. E).
- Figure 5 caption says a 100-turn cap for all methods; App. E gives 64 turns for TB2.1 and TBLite.
- §5.2 says the efficiency reward costs no clear accuracy for either method; Figure 29 appears to show the summary harness with that reward collapsing [F-read]; App. E says the Table 2 summary harness was trained on task reward alone.
- The 65% greater speedup claimed on Software World: the printed labels 1.044 vs 1.026 give ≈69%; presumably computed from unrounded values.
- The paper mentions one editing reminder at budget − 2,048; the released harness has tiered nudges, a persistent nudge, and rollback at that point.

**Could not verify**
- All [F-read] values (ContextBench per-method curves, baseline points in Figures 5/19, K-sweep, RL curves, no-instruction threshold baseline).
- Whether the released harness equals the one used for the paper's runs, and anything about the unreleased subagent implementation.
- The Pi and OpenCode ports, the SCR vLLM variant, and the ContextBench repository itself (not read).
