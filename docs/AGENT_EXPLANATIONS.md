# Why the ranking chose to wait

In Learning Journal → Browse methods → Evidence ranking, choose Opposing signals and Explain this decision. The two directions compete for one exposure. Open the evidence under the decision to see its original receipt. Compare Indian cash with Sparse history. In the latter, too few resolved observations prevent selection even when the setup looks promising. All examples are synthetic.

For a saved paper ranking use Ranking history. The server reopens the pinned inputs and repeats selection. A changed implementation can display the original ranking but cannot issue a new explanation. The read-only explanation endpoint accepts one saved key or a fixed example. It derives the claims from that verified result, distinguishes actual paper locks from hypothetical comparisons and labels grouped alternatives. Expand each claim for its full evidence identifiers. These refer to the original paper receipt, input, ranking implementation or scored trial. The UI checks references against the open ranking.

One R equals 10,000 basis points of risk. For example, a net average of 3,000 less penalties of 800 for uncertainty, 250 for drawdown and 100 for turnover leaves 1,850 or 0.185R. That alone cannot clear a slot or exposure constraint. No explanation changes a score, position, active rule or order.

## Optional local experiment

The application uses deterministic explanations even if a model is installed. The benchmark runs separately and never reads a private ranking or accepts free-form prompts. In an isolated test profile with a loopback-only runtime and a separately verified local Q4_K_M Qwen2.5 7B installation, run

```text
python -B -m scripts.benchmark_agent_explanations --port 11434 --digest <trusted-full-sha256>
```

Use the port of that isolated instance. No automatic downloads, redirects or remote endpoints. Confirm that the runtime has no other workload before attributing changes in memory usage. The script samples whole-machine RAM and NVIDIA VRAM and reports model allocation separately. A cold first request counts toward latency. With only five observations, p95 is the slowest observation. Sampling may miss short peaks.

The test asks the model to copy the matching claim ID and first evidence reference from four choices. Schema correctness measures two unique string fields. Grounding additionally requires the exact ID and reference. A fabricated, duplicate, truncated or mismatched answer never becomes evidence. In the initial five synthetic cases all five responses matched the schema and only one matched the requested evidence. This small study does not support enabling model output. Neither a good score nor a successful run grants any authority.

To roll back the display, revert the explanation change as a unit. No stored ranking or schema changes are required.
