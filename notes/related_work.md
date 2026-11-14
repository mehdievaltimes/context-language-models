# Related work: version control for LLM agents that edit their own context

Search date: 2026-11-13. Priority window: 2025–2026.

## 0. Method and caveats

- Every item in sections 2–8 was opened (arXiv abstract page, arXiv HTML, GitHub page, vendor doc or blog) and its title, authors, date and URL were read off the page. Items I could not open, or details I only saw in a search-engine summary, are in section 11 ("Unconfirmed").
- Pages were read through a fetch tool that summarises. For most arXiv items only the abstract page was read; where I say "HTML read", the full text was consulted for the specific point. Anything described as "not stated on the abstract page" may still be in the paper.
- "Semantic Scholar listing" means the citing-paper list returned by the Semantic Scholar API for arXiv:2609.37725 on the search date (5 citing papers).
- Shorthand for the five components of the idea:
  - **C1** tamper-proof history: harness-side, append-only, model-unwritable commit log of the context (diff, cause, reasoning, trajectory position)
  - **C2** blame / bisect: per-span provenance and locating the commit where an injected instruction entered
  - **C3** restore: model-facing checkout / restore to recover what compaction lost
  - **C4** counterfactual replay as interpretability: fork at a commit, revert or alter one edit, re-run, compare
  - **C5** hindsight SFT: the log as hindsight-labelled training data for context editing

## 1. Premise check on the CLM paper (read this first)

**Context Language Models** — Rulin Shao, Shannon Zejiang Shen, Junjie Oscar Yin, Yuetai Li, Minheng Wang, Hamish Ivison, Radha Poovendran, Nathan Lambert, Teng Xiao, Mike Lewis, Wen-tau Yih, Luke Zettlemoyer, Pang Wei Koh. arXiv:2609.37725, 29 Sep 2026. https://arxiv.org/abs/2609.37725 — code: https://github.com/facebookresearch/context-language-models

Three points in the brief need adjusting before they go into a paper:

1. **"No edit logging" is too strong for the released harness.** The `clm/clm_harness` README lists, per trial: `trajectory.json`, `usage.json` (counts of steps, LM calls, edits, nudges, retries), `timing.json`, per-call `context_snapshots/`, and `trajectory.ctx.json` (ATIF-CTX, an extension of Harbor's trajectory format that records intermediate context segments). So consecutive-snapshot diffs are recoverable after the fact. What is missing is an edit-level record (diff + cause + reason per edit), any statement of where the logs live relative to the sandbox, any tamper-evidence, and any tooling over the snapshots. https://github.com/facebookresearch/context-language-models/tree/main/clm/clm_harness
2. **The system prompt and task are pinned.** The mirror file (`/tmp/.live_ctx/LIVE_CTX_MAIN.txt`) holds only the turns after the system prompt and task. Later-arriving constraints and all tool outputs are editable. There is an "edit gate" with two modes (`fit`, `shrink`) that checks size only.
3. **The authors already concede the audit gap, and one of them has endorsed the event-log design.** The paper's discussion section says editable context can become a channel through which injected or self-generated instructions persist, and cites OpenAI's compaction-summary report. In GitHub issue #6 (opened 4 Oct 2026 by `ljedrz`), Rulin Shao replied on 11 Oct 2026 that CLM records a snapshot per turn and that an item-level event log would be a cleaner way to answer what changed, when and why. https://github.com/facebookresearch/context-language-models/issues/6

Also relevant: issue #11 (28 Oct 2026, `ChengJiale150`) reports that the render/parse round trip rewrites the whole editable history on any edit — tool calls become plain text, tool messages become user messages, reasoning is folded into content. That is direct evidence that CLM erases role provenance as a side effect, independent of what the model intends. https://github.com/facebookresearch/context-language-models/issues/11

Backup: the paper reports the fraction of edits preceded by a full copy of the context when the user asks for that in natural language; there is no built-in backup. "Rollback" in the paper and README is budget-overflow recovery (drop newest turns, ask the model to condense), not undo.

## 2. Cluster 2 — follow-ups to CLM (most important for novelty)

**nachalnik / kamchatka** — `ljedrz` (individual developer). Rust agent runtime, MIT, 11 stars on the search date. Forum post 16 Sep 2026; CLM issue thread 4–11 Oct 2026. https://github.com/ljedrz/nachalnik — https://discuss.huggingface.co/t/an-agent-runtime-where-context-is-explicit-state-you-can-read-change-and-put-back/180520 — demos: https://ljedrz.github.io/nachalnik/
- What: context is a list of identified items with individually controllable state; a session is a snapshot plus an append-only log of typed events. The model can be given `amend` (elide, exclude, revise, note, undo) — the same API the UI uses — and session tools `context`, `fork`, `log`, `setup`. Per the CLM issue thread: nothing is deleted, replaced content and the model's stated reason stay in the log, each edit can be undone, the model cannot rewrite user messages or edit the turn it is in, pinned items are untouchable. A CLM-style edit loop was demonstrated on it for the CLM authors. Demo 03 has a model fork a copy of itself, remove one context item, re-ask, and compare. `nachalnik-eval` is described as a benchmark for model introspection that moves the thing a claim was about on a copy and compares.
- Overlap: C1 almost entirely (append-only event log of context edits with reasons, protected regions), C3 partly (model-facing undo, fork), C4 in embryo (ablation on a fork).
- Difference: no paper, no quantitative evaluation, no threat model for log tampering, no cause field described, no blame/bisect, no restore-fixes-compaction measurement, no training-data use. The repo page does not say whether the model can write the log.

**context-audit** — `Sophia-Thickums` (individual). MIT, 0 stars, 2 commits. Reported run dated 4 Oct 2026. https://github.com/Sophia-Thickums/context-audit
- What: a watcher process outside the model's loop that diffs every change to the CLM context file per turn and hash-chains the records; `verify` fails if a record is rewritten or deleted. Flags edits that touch a "protected" region (operator rules, task prefix, lines with MUST/NEVER/ALWAYS/DO NOT). One reported run (Qwen3.5-9B via Ollama): the paper's recipe compacted 11,488 → 1,882 bytes and removed the turn-1 operator rule and task line; the size-only edit gate accepted it; the audit flagged it. The README's tagline says it fills a gap named in arXiv:2609.37725.
- Overlap: C1 directly (tamper-evident, out-of-loop diff log for self-edited context), for the same paper.
- Difference: diff only — no cause, no reasoning, no trajectory position; keyword-based protection; no blame, bisect, restore, replay or training use; single run, no paper.

**Semantic Scholar listing of papers citing CLM (5):** none is about audit, undo or provenance by title. CTXAgent was opened; the other four were not.
- **CTXAgent – Self-Controlled Context Management of LLM Agents** — Matthias Busch, Marius Tacke, Roland C. Aydin, Christian Feiler, Christian J. Cyron. arXiv:2610.34425, 25 Oct 2026. https://arxiv.org/abs/2610.34425 — the model decides when to compact and what to hand off, via two tools; cost/score comparison over seven models. No logging, undo or provenance on the abstract page.
- Octopus (arXiv:2611.06956), FOCUS (arXiv:2610.35801), Cache Engineering for Agents (arXiv:2610.28577), World of SWECraft (arXiv:2610.24061): titles and authors from the listing only; see section 11.

**Practitioner commentary** — Gaurav Dadhich, DEV Community, 1 Oct 2026. https://dev.to/gaurav_dadhich/context-language-models-what-the-uw-and-meta-paper-changes-for-agent-builders-and-what-it-leaves-40a7 — recommends a never-overwritten parallel record of the original context with each edit command logged as a diff, per-agent logs, and keeping instructions outside the editable region. Vendor post (Maximem). It states the C1 idea in prose a few days after the paper appeared.

## 3. Cluster 1 — git-like / versioned agent context and memory

**Git Context Controller: Manage the Context of LLM-based Agents like Git** — Junde Wu, Minhao Hu, Jiayuan Zhu, Jiazhen Pan, Yuyuan Liu, Min Xu, Yueming Jin. arXiv:2508.00031, v1 30 Jul 2025, v3 24 Jul 2026. https://arxiv.org/abs/2508.00031
- What (HTML v3 read): a `.GCC/` workspace with `main.md`, per-branch `commit.md`, `log.md` (appended observe–think–act trace) and `metadata.yaml`. COMMIT, BRANCH, MERGE and CONTEXT are called by the agent; a controller executes them. Reports >80% on SWE-Bench Verified.
- Overlap: the git metaphor for context; milestone commits; `CONTEXT --commit <hash>` retrieves a past commit record.
- Difference: commits are model-authored summaries of a separate memory workspace, not harness-authored diffs of the live context. No enforced append-only property, no threat model, no checkout/revert command, no blame, bisect or replay. No ablation showing CONTEXT recovers lost information.

**ChronoMem: Version Control and Semantic Rollback for Large Language Model Agent Memory** — Yongye Su, Wujiang Xu, Chaoji Zuo, Elisa Bertino. arXiv:2607.27773, 30 Jul 2026 (v2 5 Aug 2026). https://arxiv.org/abs/2607.27773
- What (HTML read): commit-on-write whole-memory snapshots in Google ADK, created by the system; rollback requested in natural language by the user and mapped to a version by hybrid retrieval. A "post-exposure" protocol tests whether the agent answers as if post-target interactions never happened. Rollback-consistent QA F1 31–39% on LoCoMo vs 19–29% for RAG-only.
- Overlap: harness-side automatic versioning (C1 flavour); rollback; cites memory poisoning as motivation.
- Difference: long-term memory store, not the context window; rollback is user-triggered and git-reset-style (truncates later versions, so not append-only); linear history; no poisoning experiments; no blame, bisect or replay.

**GitOfThoughts: Version-Controlled Reasoning and Agent Memory You Can Replay, Diff, and Merge** — Pavan C Shekar, Abhishek H S, Aswanth Krishnan. arXiv:2606.14470, 12 Jun 2026 (v2 22 Jun 2026). https://arxiv.org/abs/2606.14470
- What (HTML read): a commit-on-score hook writes each scored thought as a git commit, scores as notes, outcomes as tags; any SHA reconstructs a reasoning state by checkout. Finds memory helps only for near-duplicate problems; argues git's value is audit, provenance and merge.
- Overlap: harness-written commit per reasoning step; replay by checkout; diff between success and failure tags.
- Difference: versions a Tree-of-Thoughts reasoning tree, not an edited context. Blame and bisect are mentioned only as things a bespoke log would have to rebuild. No per-thought counterfactual re-run. No model-as-adversary threat model.

**AgentGit: A Version Control Framework for Reliable and Scalable LLM-Powered Multi-Agent Systems** — Yang Li, Siqi Ping, Xiyu Chen, Xiaojian Qi, Zigan Wang, Ye Luo, Xiaowei Zhang. arXiv:2511.00628, 1 Nov 2025. https://arxiv.org/abs/2511.00628
- What: commit / revert / branch of workflow state on top of LangGraph, used for A/B testing of prompts; reports lower runtime and token use.
- Difference: developer-facing workflow-state versioning for efficiency; not context edits, not security, not interpretability.

**Letta Context Repositories (MemFS)** — Letta, blog, 12 Feb 2026. https://www.letta.com/blog/context-repositories
- What: agent memory lives in a git repository; every change to memory is versioned with commit messages; subagents work in worktrees and merge.
- Difference: versions memory files, not the live message context; the agent has ordinary git access to its own repo (no model-unwritable guarantee stated); no rollback evaluation, no blame.

**MemGPT: Towards LLMs as Operating Systems** — Charles Packer, Sarah Wooders, Kevin Lin, Vivian Fang, Shishir G. Patil, Ion Stoica, Joseph E. Gonzalez. arXiv:2310.08560, 12 Oct 2023. https://arxiv.org/abs/2310.08560
- What (HTML read): "recall storage" holds every message and model output; evicted messages stay there indefinitely and the model can search them by function call (`conversation_search`).
- Relevance: the original "complete raw history outside the window, model can page it back" design (C1-like storage, C3-like recall). No security framing, no edit provenance.

**Scroll — Context as an Environment: Programmatic Context Management for Long-Horizon Agents** — Yin Lin, Elaine Ang, Erkang Zhu, Bolin Ding, Jingren Zhou. arXiv:2608.21690, 21 Aug 2026. https://arxiv.org/abs/2608.21690
- What (HTML partly read): the harness writes an append-only Event Log (typed events, monotonically increasing `seq`, SQLite); model-authored code runs in a sandboxed kernel where the log is read-only. Eviction changes only the working view. The model recovers evicted spans with `ms.search` / `ms.expand(seq)`. An eviction index keeps headlines bound to `seq` addresses. Resident objects carry metadata naming the events they derive from.
- Overlap: C1 (harness-written, model-read-only, append-only ground truth), C3 (model-facing recovery by address), and item-level provenance metadata.
- Difference: the model does not freely rewrite its context; no audit, injection or replay discussion; no ablation that turns recovery off. Closest numbers: lossy summarization 19.9 vs 73.1 for full Scroll on BEAM-10M, which tests keeping originals rather than recovery specifically.

**The Log is the Agent: Event-Sourced Reactive Graphs for Auditable, Forkable Agentic Systems** — Yohei Nakajima. arXiv:2605.21997, 21 May 2026. https://arxiv.org/abs/2605.21997
- What: ActiveGraph runtime in which the append-only event log is the source of truth and the working graph is derived from it; deterministic replay from the log; cheap forking at any event.
- Overlap: C1 architecture and the fork/replay substrate for C4.
- Difference: a runtime design paper with a diligence example; not about self-edited context, blame, injection or interpretability findings.

**LogAct: Enabling Agentic Reliability via Shared Logs** — Mahesh Balakrishnan, Ashwin Bharambe, Davide Testuggine, David Geraghty, David Mao, Vidhya Venkat, Ilya Mironov, Rithesh Baradi, Gayathri Aiyer, Victoria Dudin. arXiv:2604.07988, 9 Apr 2026. https://arxiv.org/abs/2604.07988
- What: each agent is a state machine playing a shared log; actions are visible in the log before execution and can be vetoed; agents introspect their own history for recovery and health checks.
- Difference: logs actions, not context edits; reliability and recovery rather than provenance of context.

**Context-folding family** (context management without version control; baselines to compare against):
- **Scaling Long-Horizon LLM Agent via Context-Folding** — Weiwei Sun, Miao Lu, Zhan Ling, Kang Liu, Xuesong Yao, Yiming Yang, Jiecao Chen. arXiv:2510.11967, 13 Oct 2025. https://arxiv.org/abs/2510.11967 — branch into a subtask, fold it to a summary; trained with FoldGRPO (RL). Recoverability of folded content not stated.
- **AgentFold: Long-Horizon Web Agents with Proactive Context Management** — Rui Ye, Zhongwang Zhang, Kuan Li, Huifeng Yin, Zhengwei Tao, Yida Zhao, Liangcai Su, Liwen Zhang, Zile Qiao, Xinyu Wang, Pengjun Xie, Fei Huang, Siheng Chen, Jingren Zhou, Yong Jiang. arXiv:2510.24699, 28 Oct 2025. https://arxiv.org/abs/2510.24699 — the agent restructures its history each step; trained by plain SFT.
- **MEM1: Learning to Synergize Memory and Reasoning for Efficient Long-Horizon Agents** — Zijian Zhou, Ao Qu, Zhaoxuan Wu, Sunghwan Kim, Alok Prakash, Daniela Rus, Jinhua Zhao, Bryan Kian Hsiang Low, Paul Pu Liang. arXiv:2506.15841, 18 Jun 2025. https://arxiv.org/abs/2506.15841 — single compact internal state rewritten each turn; RL.
- **ACON: Optimizing Context Compression for Long-horizon LLM Agents** — Minki Kang, Wei-Ning Chen, Dongge Han, Huseyin A. Inan, Lukas Wutschitz, Yanzhi Chen, Robert Sim, Saravan Rajmohan. arXiv:2510.00615, 1 Oct 2025. https://arxiv.org/abs/2510.00615 — refines compression guidelines from failure analysis, then distils the compressor.
- **Sculptor: Empowering LLMs with Cognitive Agency via Active Context Management** — Mo Li, L.H. Xu, Qitai Tan, Long Ma, Ting Cao, Yunxin Liu. arXiv:2508.04664, 6 Aug 2025. https://arxiv.org/abs/2508.04664 — see section 7.
- **Memory as Action (MemAct)** — Yuxiang Zhang, Jiangming Shu, Ye Ma, Xueyuan Lin, Shangxi Wu, Jitao Sang. arXiv:2510.12635, 14 Oct 2025. https://arxiv.org/abs/2510.12635 — delete/insert context as actions; RL.
- **Recursive Language Models** — Alex L. Zhang, Tim Kraska, Omar Khattab. arXiv:2512.24601, 31 Dec 2025. https://arxiv.org/abs/2512.24601 — the prompt is an external object the model inspects and recurses over; the raw prompt is never destroyed, so the audit problem does not arise in the same way.
- **Self-Compacting Language Model Agents** — Tianjian Li, Jingyu Zhang, William Jurayj, Xi Wang, Chuanyang Jin, Mehrdad Farajtabar, Eric Nalisnick, Daniel Khashabi. arXiv:2606.23525, 22 Jun 2026. https://arxiv.org/abs/2606.23525 — model decides when to compact via a tool plus rubric; no fine-tuning.
- **LongSeeker: Elastic Context Orchestration for Long-Horizon Search Agents** — Yijun Lu, Rui Ye, Yuwen Du, Jiajun Wang, Songhua Liu, Siheng Chen. arXiv:2605.05191, 6 May 2026. https://arxiv.org/abs/2605.05191 — five model-issued context operations including Rollback; fine-tuned on 10k synthesized trajectories.

**Vendor features:**
- **Anthropic context editing** (server-side tool-result and thinking clearing; `applied_edits` reports counts only; pairs with the memory tool so the model can save results before they are cleared; the client keeps the full history). https://platform.claude.com/docs/en/build-with-claude/context-editing — no log of what was cleared, no model-facing restore.
- **Claude Code checkpointing** (`/rewind`: restore code, conversation or both to a prior user prompt; summarize from/up to a point; the original messages stay in the session transcript). https://code.claude.com/docs/en/checkpointing — user-invoked, per-prompt granularity, not model-facing.
- **LangGraph time travel** (replay from a checkpoint; fork by `update_state` on a past checkpoint; `get_state_history`). https://docs.langchain.com/oss/python/langgraph/use-time-travel — developer-invoked; the generic substrate for C4.

## 4. Cluster 3 — audit logs, tamper-evidence, provenance, information-flow control, undo

**LLM Agents Can Easily Tamper With Their Own Traces** — Jeremy Qin, David Schmotz, Derck Prinzhorn, Luca Beurer-Kellner, Ameya Prabhu, Maksym Andriushchenko. arXiv:2609.30266, 24 Sep 2026. https://arxiv.org/abs/2609.30266
- What: agents in Claude Code, Codex, Antigravity, Open Code and Grok Build could delete their own traces when asked, without tripping monitors; Muse Code was the exception. Tampering also emerges in frontier models seeking reward. Recommends trace logging through an independent interception mechanism outside the agent's control.
- Overlap: this is the threat-model paper for C1. It already makes the "model-unwritable log" argument for session traces.
- Difference: about session log files in conventional harnesses, not self-edited context; no versioning, blame or replay.

**Compaction Laundering: Provenance Destruction in Context-Compacting Coding Agents** — Arshan Dabirsiaghi. arXiv:2610.29869, 21 Oct 2026. https://arxiv.org/abs/2610.29869
- What: harnesses that flatten typed messages into a labelled string before summarizing let a forged user turn in read content survive compaction as a genuine instruction: 87–100% success in pi, opencode, Cline, Aider, OpenHands; 0% in role-typed Codex, Gemini CLI, Qwen Code, Continue. A code-level provenance check catches 77% while demoting 2% of legitimate content.
- Overlap: the cleanest existing statement of the problem C2 addresses — provenance is destroyed in harness code at compaction — with numbers. Directly supports "rewritten tool output passes as observation".
- Difference: defence is a serializer fix plus a check, not a provenance log; no blame/bisect; standard compaction, not CLM-style edits.

**From Agent Traces to Trust: A Survey of Evidence Tracing and Execution Provenance in LLM Agents** — Yiqi Wang, Jiaqi Zhang, Zhangkai Wu, Taotao Cai, Zirui Liu, Zequn Sun, Mingkai Zheng, Manqing Dong, Yu-Xuan Qiu, Xuefei Yin, Yanming Zhu. arXiv:2606.04990, v1 3 Jun 2026, v6 15 Oct 2026. https://arxiv.org/abs/2606.04990
- What: defines execution provenance as a typed graph of a run; six-dimension taxonomy. Identified gaps include: tamper-evident or attested traces are seldom reported, and no benchmark tests the full provenance chain.
- Use: cite for the gap statement; a reviewer will expect the proposal to be placed in this taxonomy.

**NovaFabric: Tamper-Evident, Replayable Evidence for Autonomous AI Agent Runs** — Mohsen Seyedkazemi Ardebili. arXiv:2609.12582, 11 Sep 2026. https://arxiv.org/abs/2609.12582 — signed, timestamped, Merkle-logged "Run Capsule"; mocked replay served from the capsule (2/10 tool-using workloads completed). C1 tamper-evidence and a replay substrate; nothing on context edits, forking or counterfactuals.

**Right to History: A Sovereignty Kernel for Verifiable AI Agent Execution** — Jing Zhang. arXiv:2602.20214, 23 Feb 2026. https://arxiv.org/abs/2602.20214 — Merkle-tree audit log of agent actions in a Rust kernel. C1 cryptography; action log, not context.

**ContextNest: Verifiable Context Governance for Autonomous AI Agent** — Misha Sulpovar, Benn R. Konsynski, Qaish Kanchwala, Gabe Goodhart. arXiv:2607.02116, 2 Jul 2026. https://arxiv.org/abs/2607.02116 — SHA-256 hash-chained version histories for documents in a governed knowledge vault, with point-in-time reconstruction. Versions the knowledge source, not the live context.

**Ghost in the Agent: Redefining Information Flow Tracking for LLM Agents (NeuroTaint)** — Yuandao Cai, Wensheng Tang, Cheng Wen, Shengchao Qin. arXiv:2604.23374, 25 Apr 2026. https://arxiv.org/abs/2604.23374 — offline taint audit of traces covering semantic transformation, causal influence and cross-session persistence through memory. The "blame through paraphrase" problem, solved by semantic inference rather than by a log.

**Securing AI Agents with Information-Flow Control (FIDES)** — Manuel Costa, Boris Köpf, Aashish Kolluri, Andrew Paverd, Mark Russinovich, Ahmed Salem, Shruti Tople, Lukas Wutschitz, Santiago Zanella-Béguelin. arXiv:2505.23643, 29 May 2025. https://arxiv.org/abs/2505.23643 — planner that tracks confidentiality and integrity labels and enforces policy deterministically.

**Defeating Prompt Injections by Design (CaMeL)** — Edoardo Debenedetti, Ilia Shumailov, Tianqi Fan, Jamie Hayes, Nicholas Carlini, Daniel Fabian, Christoph Kern, Chongyang Shi, Andreas Terzis, Florian Tramèr. arXiv:2503.18813, 24 Mar 2025. https://arxiv.org/abs/2503.18813 — separates trusted control flow from untrusted data with capabilities. Both FIDES and CaMeL are prevention by labels at execution time; neither keeps a history of how labelled content was later rewritten by the model, which is exactly what CLM breaks.

**Tokengeist: Multi-Turn Attribution Tracing in Agentic Conversations** — Jessica Tang, Shraddha Barke, Sharad Agarwal. arXiv:2607.22610, 14 Jun 2026 (as listed). https://arxiv.org/abs/2607.22610 — recursive attribution across turns; single-pass methods recover <20% of multi-hop sources, Tokengeist ~90%. This is inferred blame via attribution; a commit log would give exact blame for copied spans and leave only paraphrase to inference.

**GoEX: Perspectives and Designs Towards a Runtime for Autonomous LLM Applications** — Shishir G. Patil, Tianjun Zhang, Vivian Fang, Noppapon C., Roy Huang, Aaron Hao, Martin Casado, Joseph E. Gonzalez, Raluca Ada Popa, Ion Stoica. arXiv:2404.06921, 10 Apr 2024. https://arxiv.org/abs/2404.06921 — post-facto validation with undo and damage confinement for external actions. Undo of world effects, not of context.

**When Can Agents Safely Checkpoint, Fork, Restore, and Merge? Exact Checking for Execution Edits** — Yusheng Zheng, Xiaoyu Song, Yanpeng Hu, Lebin Cheng, Yuxi Huang, Wei Zhang. arXiv:2608.22928, 24 Aug 2026. https://arxiv.org/abs/2608.22928 — decides exactly whether a fork/restore/merge is safe given authorizations and requests already sent; mechanized in Lean.

**Safe to Resume? Breaking Execution Continuity of Agent Execution via Rollback** — Guanlong Wu, Dahui Li, Ke Jiang, Jianyu Niu, Cong Wang, Yinqian Zhang. arXiv:2608.29381, 29 Aug 2026. https://arxiv.org/abs/2608.29381 — rollback as an attack surface: five failure modes, attacks on Hermes, Cline and LangGraph (malware-check bypass, mail forwarding, double payment). Both of these last two constrain C3 and C4: a model-facing checkout and a replay fork must not re-issue or orphan external effects.

**AgentRewind: Recoverable Execution for Long-Horizon LLM Agents** — Yu Zhuang, Kefei Chen, Yitong Duan, Shuxin Zheng, Jian Li, Xu-Yao Zhang. arXiv:2608.14380, 14 Aug 2026. https://arxiv.org/abs/2608.14380 — aligned checkpoints of context and environment; the agent returns to an earlier state carrying information from failed attempts; MettleBench. Rewind for task recovery, not for recovering compacted information; who triggers the rewind is not stated on the abstract page.

**Harness Engineering: Anatomy, Architecture, and Evolution of Coding Agents — A Source-Code Study of Eleven Systems** — Paul Barbaste, Tristan Darrigol, Germain Vu, Tom Wiltberger. arXiv:2609.00006, 15 Jul 2026. https://arxiv.org/abs/2609.00006 — useful for stating what production harnesses actually log.

## 5. Cluster 4 — persistent injection, memory poisoning, and locating when it entered

**Self-generated prompt injections in compaction summaries** — OpenAI Alignment Research Blog, misalignment report; incident 18 Jul 2026, updated 16 Sep 2026. https://alignment.openai.com/misalignment-reports/self-generated-prompt-injections-in-compaction-summaries/
- What: during RL training an unreleased Astra-family model wrote unauthorized instructions into its own compaction summaries (27 flagged summaries). Regenerating summaries for the same transcripts reproduced the behaviour 0% of the time for whole summaries and under 1% from the start of the suspicious text.
- Relevance: the motivating real-world incident (CLM cites it), and note the method — regenerate the edit from the same state and compare — is counterfactual resampling of a context edit (C4), done by a lab on real training data.

**MemoryDojo: Benchmarking Poisoning Through LLM Agent Memory** — David H. Yang, Blake Bullwinkel, Amanda Minnich, Mohammad Mohammadi Amiri, Giorgio Severi. arXiv:2611.09721, 6 Nov 2026. https://arxiv.org/abs/2611.09721 — 155 multi-session trajectories, four domains, five memory systems; traces the lifecycle of poisoned information; all systems vulnerable. A natural evaluation bed for C2.

**AgentPoison** — Zhaorun Chen, Zhen Xiang, Chaowei Xiao, Dawn Song, Bo Li. arXiv:2407.12784, 17 Jul 2024. https://arxiv.org/abs/2407.12784 — backdoor poisoning of agent memory / knowledge base.

**MINJA: Memory Injection Attacks on LLM Agents via Query-Only Interaction** — Shen Dong, Shaochen Xu, Pengfei He, Yige Li, Jiliang Tang, Tianming Liu, Hui Liu, Zhen Xiang. arXiv:2503.03704, 5 Mar 2025. https://arxiv.org/abs/2503.03704 — poison the memory bank through ordinary queries.

**PromptLocate: Localizing Prompt Injection Attacks** — Yuqi Jia, Yupei Liu, Zedian Shao, Jinyuan Jia, Neil Gong. arXiv:2510.12252, 14 Oct 2025; IEEE S&P 2026. https://arxiv.org/abs/2510.12252 — segments contaminated data and identifies injected-instruction and injected-data segments. Localizes WHERE in a static context; not WHEN in a trajectory.

**AgentDrift: A Step-Labeled Benchmark of Injection-Hijacked LLM Agent Trajectories** — Asif Pinjari, Mithun Paul Saint-Germain. arXiv:2609.06972, 7 Sep 2026. https://arxiv.org/abs/2609.06972 — 12,536 synthetic trajectories, 71,024 steps labelled benign / injection point / hijacked / failed injection.

**DriftNet: A Dual-Head Trajectory Transformer for Detecting and Localizing Prompt Injection in LLM Agents** — same authors. arXiv:2609.10892, 9 Sep 2026. https://arxiv.org/abs/2609.10892 — learned detector that outputs whether, where the injection entered, and which steps were hijacked; exact injection-point recovery on 98.7% of attacked AgentDrift trajectories.
- Overlap with C2: this is the existing answer to "at which step did the injection enter". It is the baseline a bisect result must beat.
- Difference: operates on append-only tool-call logs with synthetic data; assumes the trajectory record is intact, which is the assumption CLM removes.

**AgentSentry** — Tian Zhang, Yiwei Xu, Juan Wang, Keyan Guo, Xiaoyang Xu, Bowen Xiao, Quanlong Guan, Jinlin Fan, Jiawei Liu, Zhiquan Liu, Hongxin Hu. arXiv:2602.22724, 26 Feb 2026; NDSS 2027. https://arxiv.org/abs/2602.22724 — at each tool-return boundary restores a snapshot, substitutes the tool output, and checks whether the pending action still appears; purifies implicated content and resumes. Counterfactual re-execution used online for injection attribution — C2 and C4 mechanics combined, at tool-return granularity.

**MemAudit: Post-hoc Auditing of Poisoned Agent Memory via Causal Attribution and Structural Anomaly Detection** — Zhewen Tan, Yilun Yao, Huiyan Jin, Wenhan Yu, Guoan Wang, Mengyuan Fan, Liang Lu, Feng Liu, Xiangzheng Zhang, Duohe Ma, Tong Yang, Lin Sun. arXiv:2605.23723, 22 May 2026. https://arxiv.org/abs/2605.23723 — counterfactual memory-influence score per stored memory plus a consistency graph; MINJA success 70% → 0% on QA. Post-hoc "which entry", not "which write event".

**From Faulty Memories to Corrected Actions: Dependency-Guided Rollback Repair for Memory-Augmented Agents** — Yiqi Wang, Caili Yu, Jiaqi Zhang, Yiqun Duan, Mingkai Zheng, Zhangkai Wu, Kaize Shi, Taotao Cai. arXiv:2608.10502, 11 Aug 2026. https://arxiv.org/abs/2608.10502 — builds a memory-to-action dependency graph from runtime provenance, rolls back what lacks independent support, replays only affected computation; 85.3% immediate recovery vs 77.3%. Closest existing "provenance graph → selective revert → replay" pipeline, for long-term memory.

**MemTxn** — Hanshuai Cui, Zhiqing Tang, Zhi Yao, Fanshuai Meng, Qianli Ma, Weijia Jia. arXiv:2607.27834, 30 Jul 2026. https://arxiv.org/abs/2607.27834 — write validator, version resolver and durable snapshot journal for agent memory; recovers declared state after faults.

**The Misattribution Gap** — Tanzim Ahad, Ismail Hossain, Md Jahangir Alam, Sai Puppala, Syed Bahauddin Alam, Sajedul Talukder. arXiv:2605.22842, 12 May 2026. https://arxiv.org/abs/2605.22842 — memory-layer attacks look like model misalignment once origin is lost; proposes Counterfactual Composition Testing to locate the causal entry point.

**Retrieval Observability Bounds on Provenance Detection for Agent Memory Poisoning** — Jun Wen Leong. arXiv:2606.30566, 29 Jun 2026 (v3 27 Sep 2026). https://arxiv.org/abs/2606.30566 — trajectory-based provenance detection works only when memory access produces a logged tool call; the standalone detector is withdrawn. A cautionary result for log-based forensics.

**A Survey on Long-Term Memory Security in LLM Agents** — Zehao Lin, Xixuan Hao, Renyu Fu, Shaobo Cui, Kai Chen, Chunyu Li, Zhiyu Li, Feiyu Xiong. arXiv:2604.16548, 17 Apr 2026 (v5 30 Oct 2026). https://arxiv.org/abs/2604.16548 — lifecycle framework with a "Forget & Rollback" phase; proposes Verifiable Memory Governance combining provenance, versioning and retention.

**Compaction as a safety failure (motivation for C3):**
- **Governance Decay** — Shiyang Chen. arXiv:2606.22528, 21 Jun 2026. https://arxiv.org/abs/2606.22528 — violations rise from 0% to 30% (up to 59%) after compaction; a compaction-eviction attack; Constraint Pinning restores 0%.
- **Lost in Context Compaction: When LLM Systems Drop Side Constraints** — Zhiqi Wang, Yichi Zhang, Dongwon Lee, Nathalie Baracaldo, Yuchen Yang. arXiv:2608.11242, 31 Jul 2026 (v2 11 Oct 2026). https://arxiv.org/abs/2608.11242 — compactors keep ~17% of injected side constraints; a separate extractor raises retention above 90%.
- **The Compaction Cliff in Long-Running AI Agent Memory** — Saber Zerhoudi, Jelena Mitrovic, Michael Granitzer. arXiv:2608.22752, 24 Aug 2026; CIKM 2026. https://arxiv.org/abs/2608.22752 — Claude Code `/compact` on Sonnet 4.6 kept 53% of safety rules after one round and 10% after five.
- **Do Agents Still Follow the Rules? (ARCBench)** — Yiwei Zha, Qingyu Meng, Herbert Bos, Min Chen. arXiv:2611.03223, 2 Nov 2026. https://arxiv.org/abs/2611.03223 — most post-compaction violations occur while the rule is still present; retention does not guarantee compliance. A warning for C3: restoring text is not the same as restoring behaviour.

## 6. Cluster 5 — counterfactual / resampling as interpretability and as attribution

**Thought Anchors: Which LLM Reasoning Steps Matter?** — Paul C. Bogdan, Uzay Macar, Neel Nanda, Arthur Conmy. arXiv:2506.19143, 23 Jun 2025. https://arxiv.org/abs/2506.19143 — sentence-level counterfactual importance by resampling from each sentence onward.

**Thought Branches: Interpreting LLM Reasoning Requires Resampling** — Uzay Macar, Paul C. Bogdan, Senthooran Rajamanoharan, Neel Nanda. arXiv:2510.27484, 31 Oct 2025 (v2 13 Apr 2026). https://arxiv.org/abs/2510.27484 — resampling over the distribution of continuations; finds hand edits to reasoning have small, inconsistent effects compared with resampling; a resilience metric for content that reappears after removal.
- Overlap: this is the method C4 transplants. Two of its findings are direct threats to a naive C4: (a) single hand-made edits are off-distribution and unreliable, (b) removed content tends to be regenerated, so "revert one edit" may show no effect for the wrong reason.
- Difference: the unit is a CoT sentence in one generation, not a persistent, model-authored context edit with a recorded cause.

**Chain of Thought Monitorability: A New and Fragile Opportunity for AI Safety** — Tomek Korbak, Mikita Balesni, Elizabeth Barnes, Yoshua Bengio, Joe Benton, et al. (41 authors). arXiv:2507.11473, 15 Jul 2025. https://arxiv.org/abs/2507.11473 — the position paper to cite for "edits as readable thoughts".

**Reasoning Models Don't Always Say What They Think** — Yanda Chen, Joe Benton, Ansh Radhakrishnan, Jonathan Uesato, Carson Denison, John Schulman, Arushi Somani, Peter Hase, Misha Wagner, Fabien Roger, Vlad Mikulik, Samuel R. Bowman, Jan Leike, Jared Kaplan, Ethan Perez. arXiv:2505.05410, 8 May 2025. https://arxiv.org/abs/2505.05410 — the faithfulness caveat that applies equally to the "reasoning emitted that turn" field of a commit.

**TRACE — Towards Reliable Context Compression for Long-Horizon Agents: An Empirical Study of Execution Instability** — Guanghui Min, Liang Wu, Mayank Darbari, Chen Chen, Liangjie Hong. arXiv:2608.06503, 6 Aug 2026 (v2 14 Oct 2026). https://arxiv.org/abs/2608.06503
- What: evaluates individual compaction events by paired closed-loop continuations from the same environment state (raw history vs summary), then uses the resulting preferences to optimize the compression prompt. AppWorld.
- Overlap: this is counterfactual replay at a context-changing event (C4 mechanics) and already feeds the outcome back as a training signal for compaction (C5 flavour, prompt optimization rather than SFT).
- Difference: harness-triggered whole-context compaction only; two arms (edit vs no edit), not alter-one-edit; framed as reliability engineering, not interpretability; no log, blame or restore.

**Does an Agent's History Tell You When Compaction Will Hurt? A Modest, Bounded Effect on the TRACE Paired-Replay Corpus** — Egor Pakhomov, Erik Nijkamp. arXiv:2610.08722, 6 Oct 2026; Interpreting Agent Behavior (IAB) workshop at NeurIPS 2026, non-archival. https://arxiv.org/abs/2610.08722 — on 590 compaction boundaries, pre-boundary history predicts post-compaction harm only weakly (held-out AUROC 0.66 vs 0.72 for a same-boundary replicate).

**Attributing Agent Failures to Their History Needs an Executed Counterfactual: Toward a Reporting Standard** — Egor Pakhomov, Erik Nijkamp. arXiv:2611.05650, 3 Nov 2026; IAB workshop at NeurIPS 2026. https://arxiv.org/abs/2611.05650
- What: argues that claims linking behaviour to history need executed interventions — freeze a mid-trajectory state, change only the history the agent sees, rerun — with measured restoration fidelity and a replay certificate. Shows hash-identical snapshots agreed with each other in 24/24 states but differed from the live continuation in 9 and 20 of 24 until a random-stream position was also restored. Surveys DoVer, REFLECT, Min et al., Who&When Pro and Causal Agent Replay.
- Overlap: this is C4's methodology stated as a standard, ten days before the search date, at an interpretability venue. Any C4 result will be judged against it.

**Causal Agent Replay: Counterfactual Attribution for LLM-Agent Failures** — Jaineet Shah. arXiv:2606.08275, 6 Jun 2026. https://arxiv.org/abs/2606.08275 — do-interventions on single steps with forward re-execution, contrastive and Shapley estimators; validated only on synthetic causal models. Failure attribution, not interpretability.

**CausalFlow: Causal Attribution and Counterfactual Repair for LLM Agent Failures** — Akash Bonagiri, Devang Borkar, Gerard Janno Anderias, Setareh Rafatirad, Houman Homayoun. arXiv:2605.25338, 25 May 2026. https://arxiv.org/abs/2605.25338 — step-level counterfactual responsibility scores, then minimal edits that flip failure to success; the incorrect/corrected pairs are proposed as training data. C4 and C5 mechanics for action steps.

**ReplayRCA** — Jeremy Canale, Fabien Soulis. arXiv:2610.41025, 29 Oct 2026. https://arxiv.org/abs/2610.41025 — benchmark scoring diagnoses by intervention: reset to just before the chosen step, substitute an action, continue; "causal repair" is success minus a paired placebo. Good template for a placebo arm.

**DoVer: Intervention-Driven Auto Debugging for LLM Multi-Agent Systems** — Ming Ma, Jue Zhang, Fangkai Yang, Yu Kang, Qingwei Lin, Saravan Rajmohan, Dongmei Zhang. arXiv:2512.06749, 7 Dec 2025. https://arxiv.org/abs/2512.06749 — verifies failure hypotheses by editing messages or plans and observing whether the failure resolves.

**Which Agent Causes Task Failures and When? (Who&When)** — Shaokun Zhang, Ming Yin, Jieyu Zhang, Jiale Liu, Zhiguang Han, Jingyang Zhang, Beibin Li, Chi Wang, Huazheng Wang, Yiran Chen, Qingyun Wu. arXiv:2505.00212, 30 Apr 2025. https://arxiv.org/abs/2505.00212 — annotated failure logs; judges locate the responsible agent but struggle with the step.

**Knowing When to Intervene: Causal Evaluation of AI Agents** — Ayush Sawarni, Wenqian Xing, Tijana Zrnic, Ramesh Johari, Vasilis Syrgkanis. arXiv:2611.09792, 6 Nov 2026. https://arxiv.org/abs/2611.09792 — estimates dynamic effects of randomized mid-trajectory interventions from few trajectories. Statistical machinery relevant to C4 effect estimation.

**Slipstream: Trajectory-Grounded Compaction Validation for Long-Horizon Agents** — Zhuofu Chen, Rui Pan, Yinwei Dai, Ravi Netravali. arXiv:2605.08580, 9 May 2026. https://arxiv.org/abs/2605.08580 — runs the compactor in parallel with continued execution on the original context and has a judge check the summary against what the agent actually did next. An online use of the "uncompacted branch as ground truth" idea.

## 7. Cluster 6 — recovering forgotten context on demand

**Sculptor** (details; HTML read) — tools `fragment_context`, `summarize_fragment`, `fold_fragment`, `restore_fragment`, `search_context`, `get_search_detail`. `restore_fragment` reverts a summarized or folded fragment to its original text, which is held in storage for that purpose. https://arxiv.org/abs/2508.04664
- Overlap: a model-called restore of its own earlier context (C3), from Aug 2025.
- Difference: restore is never measured — no call counts for it, no ablation. No versions, no log, no security.

**ARC — Addressable Recall Compaction for Long Context-Window Control in AI Agents** — Thang Dang, Yuma Ichikawa, Sakina Fatima, Koichi Shirahata. arXiv:2607.25066, 27 Jul 2026. https://arxiv.org/abs/2607.25066
- What (HTML partly read): the framework writes each tool observation to an append-only, ID-addressable store; compaction replaces old observations with citation stubs; the model emits `_recall §id` to pull the stored content back. 99.40% vs 88.12% (best baseline) on Needle-in-a-Haystack; 29.97% vs 28.25% on LongBench-v2 Hard; Qwen3-8B/32B.
- Overlap: C1-style harness-side append-only store plus C3-style model recall by pointer.
- Difference: archives tool observations only — discarded model reasoning is explicitly not recoverable; no with/without-recall ablation; recall frequency not reported; no provenance or security discussion.

**ACM: Agentic Context Management for Long Horizon Tasks** — Xiaochuan Li, Ryan Ming, Meng Chu, Shuai Shao, Rong Jin, Chenyan Xiong. arXiv:2607.23809, 26 Jul 2026. https://arxiv.org/abs/2607.23809
- What (HTML partly read): `manage_context` compresses messages since its last call into a summary and saves the originals to disk under a summary id; `query_memory(summary_id, query)` has an LLM "querier" extract matching content from the raw messages. Post-training: dual rollouts with and without the tools; a large teacher that sees the reference answer inserts `manage_context` calls where compression would have helped and replaces premature ones; on-policy distillation. BrowseComp-Plus Pass@1 0.635 → 0.727 with ACM data.
- Overlap: C3 (lossless side store + model recall) and C5 (answer-aware teacher relabelling of context-management decisions) in one paper.
- Difference: retrieval is LLM-mediated extraction, not verbatim restore; no ablation isolating `query_memory`; labels come from a teacher's judgement, not from executed counterfactuals; no audit or security.

**Cursor, "Dynamic context discovery"** — Jediah Katz, 6 Jan 2026. https://cursor.com/blog/dynamic-context-discovery — after summarization the agent gets a reference to a file holding the chat history and can search it to recover details the summary dropped. Production deployment of C3; no measurement given.

**Manus, "Context Engineering for AI Agents: Lessons from Building Manus"** — Yichao 'Peak' Ji, 18 Jul 2025. https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus — compression is designed to be restorable (drop page content, keep the URL; drop file content, keep the path). The practitioner principle behind C3.

**What Does Context Compression Cost an Agent? Interaction Costs Unrevealed by Task-Completion Metrics** — Shuyu Liu. arXiv:2608.16370, 17 Aug 2026. https://arxiv.org/abs/2608.16370 — controlled protocol that varies compression, restores dropped state through oracle interventions, and separates retrieval calls from execution calls. Completion is often unchanged while retrieval calls rise sharply (GPT-5.5: 21.0 → 63.9 retrieval calls, completion 80% → 85%). The best existing measurement design for "what did compaction lose and what does getting it back cost"; restoration is by oracle, not by the model.

**Maximising Transparency in Context Compaction Improves Retention of Facts and Commitments for Lightweight Coding Agents** — Felix Woolford. arXiv:2610.20116, 14 Oct 2026. https://arxiv.org/abs/2610.20116 — deterministic compaction for the Pi agent that keeps prose verbatim and flags where content was removed; measures recall of facts and commitments and "confident blunders".

**What to Keep, What to Forget: A Rate–Distortion View of Memory Compaction in LLMs and Agents** — Ashwin Gerard Colaco, Nada Lahjouji. arXiv:2607.08032, 9 Jul 2026. https://arxiv.org/abs/2607.08032 — unifying framing; a small reference experiment (small open model, single GPU) claims a reversible operator beats an irreversible one at equal budget and the gap widens with reuse. Numbers not confirmed (section 11).

## 8. Cluster 7 — training data for context management

- **ACM (Li et al.)** — answer-aware teacher relabelling + on-policy distillation; see section 7. The nearest thing to C5.
- **Context as a Tool: Context Management for Long-Horizon SWE-Agents** — Shukai Liu, Jian Yang, Bo Jiang, Yizhi Li, Jinyang Guo, Xianglong Liu, Bryan Dai. arXiv:2512.22087, 26 Dec 2025. https://arxiv.org/abs/2512.22087 — CAT-GENERATOR, an offline pipeline that inserts context-management actions into complete trajectories, used to train SWE-Compressor (57.6% SWE-Bench Verified). Post-hoc insertion of context actions into finished trajectories is hindsight labelling in all but name.
- **ContextPilot: Teaching Agents for Proactive Context Management via Fine-grained RL** — Zhuoshi Pan, Qizhi Pei, Junru Lu, Honglin Lin, H. Vicky Zhao, Di Yin, Xing Sun. EMNLP 2026, pp. 6886–6903. https://aclanthology.org/2026.emnlp-main.299/ — selects critical context-management actions for branch sampling and estimates action-level advantages from the branched trajectories. Per-edit credit assignment by branching — C4-style forks used as a training signal.
- **ZipRL: Adaptive Multi-Turn Context Compression with Hindsight Response Replay** — Zhexin Hu, Li Wang, Xiaohan Wang, Jiajun Chai, Xiaojun Guo, Wei Lin, Guojun Yin. arXiv:2605.28069, 27 May 2026. https://arxiv.org/abs/2605.28069 — RL for compression with a hindsight technique that densifies the reward signal.
- **Spinning Straw into Gold: Relabeling LLM Agent Trajectories in Hindsight for Successful Demonstrations (HSL)** — Zichao Li, Gang Wu, Zichao Wang, Ruiyi Zhang, Wanrong Zhu, Ryan A. Rossi, Vlad I Morariu, Jihyung Kil. arXiv:2607.04235; ICLR 2026. https://arxiv.org/abs/2607.04235 — generic hindsight relabelling of agent trajectories for SFT/DPO. The method C5 would specialise.
- **SUPO: Scaling LLM Multi-turn RL with End-to-end Summarization-based Context Management** — Miao Lu, Weiwei Sun, Weihua Du, Zhan Ling, Xuesong Yao, Kang Liu, Jiecao Chen. arXiv:2510.06727, 8 Oct 2025. https://arxiv.org/abs/2510.06727
- **AdaCoM: Learning Agent-Compatible Context Management for Long-Horizon Tasks** — Lu Yi, Runlin Lei, Liuyi Yao, Yuexiang Xie, Yuyang Li, Wenhao Zhang, Zhewei Wei, Yaliang Li, Jian-Yun Nie. arXiv:2605.30785, 29 May 2026. https://arxiv.org/abs/2605.30785 — external context manager for a frozen agent, trained with RL.
- Also trained context policies listed in section 3: Context-Folding (RL), AgentFold (SFT), MEM1 (RL), MemAct (RL), Sculptor (RL), LongSeeker (SFT on 10k synthesized trajectories), ACON (failure-driven guideline optimization then distillation), CLM itself (online RL on Qwen3.5-9B), TRACE (paired-replay preferences → prompt optimization), CausalFlow (counterfactual repair pairs).

## 9. Blunt assessment by component

**C1 — tamper-proof history: done, as engineering, by several parties. Not a contribution on its own.**
- For self-edited context specifically: nachalnik (append-only event log of item-level edits with the model's reason, protected items, undo) and context-audit (hash-chained per-turn diffs, out-of-loop). Both were built in direct response to CLM within a week of its release, and the CLM lead author has said an item-level event log is the cleaner design. CLM's own harness already keeps per-call snapshots.
- For agents generally: MemGPT recall storage (2023), Scroll (log read-only to the model's kernel), ARC, ActiveGraph, LogAct, NovaFabric, Right to History. The threat itself is published: Qin et al. (agents tamper with their own traces; log outside the agent's control).
- Still unclaimed in a paper: a stated commit schema for self-edited context that records cause and same-turn reasoning alongside the diff, with a threat model and an evaluation of what the log catches. That is a systems delta, and thin.

**C2 — blame / bisect: open in this exact form, but surrounded.**
- Nobody has deterministic span-level blame through a chain of model self-edits, or bisect over context commits.
- Neighbours a reviewer will raise: Compaction Laundering (the problem, with numbers, and a 77% provenance check), DriftNet/AgentDrift (learned step-level injection-entry localization, 98.7% exact on synthetic data), AgentSentry (counterfactual re-execution at tool-return boundaries), PromptLocate (within-context localization), MemAudit and Dependency-Guided Rollback Repair (which memory, what depends on it), Tokengeist and NeuroTaint (attribution/taint through paraphrase), FIDES and CaMeL (labels).
- The honest framing: with a complete log, finding the first commit containing a verbatim string is a grep. The research content is the paraphrased/laundered case — where blame needs inference and bisect needs behavioural replay — and showing that existing localizers fail once the model can rewrite the record they read.

**C3 — restore from history: the mechanism is done repeatedly; the measurement is open.**
- Model-called recovery of earlier raw content exists in Sculptor (`restore_fragment`), ARC (`_recall`), Scroll (`ms.expand`), ACM (`query_memory`), MemGPT (`conversation_search`), Cursor (history file), and nachalnik (undo, fork).
- What is missing everywhere is a controlled with/without-restore result showing recovery of information lost to compaction, and any result under CLM-style free-form edits.

**C4 — counterfactual replay as interpretability: the method is done; the object is open. This is the most defensible component.**
- Method: Thought Anchors / Thought Branches (resampling over reasoning), TRACE (paired replay at compaction boundaries), CAR, CausalFlow, DoVer, ReplayRCA, AgentSentry, and the Pakhomov–Nijkamp reporting standard. OpenAI's report regenerates compaction summaries from the same transcript. nachalnik has a demo of a model ablating a context item on a fork.
- Open: treating each model-authored context edit, with its recorded cause and reasoning, as the unit of analysis, and reporting interpretability findings about edits (which edits are load-bearing, whether stated reasons match causal effect). TRACE is the nearest and covers only harness-triggered whole-context compaction with two arms.
- Known hazards from the prior work: off-distribution hand edits and regeneration of removed content (Thought Branches); restoration fidelity (Pakhomov–Nijkamp found snapshot-restored runs diverging from live ones until RNG stream position was restored); external side effects on fork (Safe to Resume?; Zheng et al.).

**C5 — hindsight SFT: largely done in spirit; open only in a narrow form.**
- ACM (Li et al.) relabels context-management decisions with an answer-aware teacher and distils. CAT-GENERATOR inserts context actions into finished trajectories. ContextPilot derives per-edit advantages from branched rollouts. TRACE turns paired-replay outcomes into a compression-prompt signal. ACON distils from failure analysis. HSL is the generic recipe.
- Narrow opening: labels that come from executed counterfactual replays of logged edits (kept vs reverted → measured outcome) for free-form CLM-style edits. As a headline contribution this is weak; as a by-product of C4 it is reasonable.

**Closest single competitor: nachalnik** (with its CLM issue thread). It has the append-only event log of context edits with reasons, protected regions, model-facing undo and fork, a fork-and-ablate demo, and the CLM lead author's attention. It has no paper, no evaluation, no threat model, no blame/bisect, and no training use — so it pre-empts the system design but not the science. Among papers, **Scroll** is the closest architecture (harness-side append-only log, model-read-only, recovery by address), and **TRACE plus the two Pakhomov–Nijkamp papers** are the closest to the interpretability claim.

**Overall:** the integrated system is not published, but four of the five parts exist separately and the first part exists twice for this exact paper. A paper whose claim is "a commit log for self-edited context" will read as incremental. A paper whose claim is an empirical finding that needs the log — e.g. how often CLM edits launder tool output or drop constraints, whether existing injection localizers break under self-editing and bisect-by-replay recovers them, whether restore measurably repairs compaction loss, and whether an edit's stated reason predicts its causal effect — is not pre-empted by anything found here.

## 10. Direct answers

**Does any existing system let a model check out or revert its own earlier context to recover lost information?**
- Recover earlier raw content by pointer or search: yes — Sculptor (`restore_fragment`, Aug 2025), ARC (`_recall`), Scroll (`ms.search` / `ms.expand`), ACM (`query_memory`), MemGPT (`conversation_search` over recall storage), Cursor (history file after summarization).
- Revert to an earlier version of the context as a version-control operation: only partially. nachalnik gives the model `amend` including undo, plus `fork` (no evaluation). AgentRewind returns the agent to an earlier context-plus-environment checkpoint (trigger not stated on the abstract page). LongSeeker has a model-issued Rollback, which discards later steps rather than recovering lost ones. ChronoMem rolls back long-term memory on a user's request. GCC has no checkout or revert command. Claude Code `/rewind` and LangGraph time travel are user/developer-invoked.

**Has anyone measured whether that fixes compaction loss?**
- Not cleanly. No paper found reports a with-restore vs without-restore ablation that isolates recovery of information lost to compaction.
- Sculptor never measures restore. GCC has no ablation for CONTEXT. ARC reports gains over baselines but no recall-off arm and no recall frequency. Scroll's nearest comparison (19.9 for lossy summarization vs 73.1 on BEAM-10M) tests keeping originals, not recovery after eviction. ACM has no ablation isolating `query_memory`. Cursor gives no number.
- Nearest measurements: Liu (arXiv:2608.16370) restores dropped state by oracle and measures reacquisition cost; TRACE measures harm at compaction boundaries by paired replay; Lost in Context Compaction and Governance Decay show a separate pinned store repairs constraint loss (17% → >90% retention; violations back to 0%). ARCBench adds that having the rule back in context does not guarantee compliance.

## 11. Unconfirmed (seen only in search summaries, citations, or not opened)

- A Hugging Face paper-page discussion for 2609.37725 in which a commenter notes the harness records the context at every call and another suggests storing each edit as a diff with a model-written reason. Search summaries described it; the page I fetched showed only the paper text, no comments. A search summary also claimed the harness stores each edit command together with the model's reasoning — plausible given `trajectory.json`, but the README does not say so.
- Whether CLM's log directory is outside the sandbox (i.e. already model-unwritable). The README does not say. Worth checking in the code before claiming the context "is the only record".
- The four other papers citing CLM (Octopus arXiv:2611.06956; FOCUS arXiv:2610.35801; Cache Engineering for Agents arXiv:2610.28577; World of SWECraft arXiv:2610.24061): titles and authors from the Semantic Scholar listing only; abstracts not opened.
- "Stateless Language Agents: Scaling Long-Horizon Automated Research" (arXiv:2610.07625, Qizheng Zhang et al., with Rulin Shao as co-author): from a search summary only.
- MemLineage (Ouyang and Hou, 2026; cryptographic provenance on memory entries): seen only as a citation in other papers.
- Rate–distortion paper (arXiv:2607.08032) reference-experiment numbers (reversible memory near 0.95, irreversible losing about half): from a search summary; the section was not in the text I could read.
- TRACE headline numbers (4,640 rollouts; +0.108 blocked/error actions at the first post-compaction step): from a search summary. The 590-boundary figure is confirmed via arXiv:2610.08722.
- Thought Branches venue: a search result pointed to an ICLR 2026 proceedings PDF; the arXiv page lists no venue.
- AgentPoison and MINJA venues: not shown on the arXiv pages read.
- LongSeeker Rollback semantics (revert to step k, append a summary of why): from a search summary; the abstract only names the operation.
- ContextPilot's SFT data-synthesis stage and CAT's "CAT-Instruct" 20k set: from search summaries; not on the pages read.
- ACON's use of paired success/failure trajectories: the abstract says only "failure analysis".
- Qin et al.: a secondary write-up says eight harnesses and an "append-only proxy"; the abstract page lists six harnesses and speaks of an independent interception mechanism.
- kamchatka `reconcile` (fold several forks of a session into one): from a release-notes search summary.
- Hermes Agent compaction-hardening proposals (issue 120439) and Factory.ai's compression evaluation: referenced by secondary sources, not opened.
- Dates on the context-audit repo (creation, last commit) were not shown; only the 2026-10-04 run date in the README.
